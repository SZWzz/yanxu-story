import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useTreeStore } from './tree';

const service = vi.hoisted(() => ({
  fetchDocumentTree: vi.fn(),
  fetchTrash: vi.fn(),
  readDocument: vi.fn(),
  trashPath: vi.fn(),
  restoreTrash: vi.fn(),
  movePath: vi.fn(),
  moveFolder: vi.fn(),
  createFolder: vi.fn(),
  importBatch: vi.fn(),
  exportBatch: vi.fn(),
}));

vi.mock('../services/documents', () => service);

const notes = (paths: string[]) => ({
  notes: paths.map((path) => ({
    name: path.split('/').pop()?.replace(/\.md$/, '') ?? path,
    path,
    folder: path.split('/').slice(0, -1).join('/'),
    modified: 'x',
    size: 2,
    type: 'note',
  })),
  folders: ['章节'],
});

const identity = (paths: string[]) =>
  paths.map((path, index) => ({
    document_id: `doc_${index + 1}`,
    path,
    needs_reassociation: false,
    trashed_at: null,
  }));

function ok(paths: string[]) {
  return { kind: 'ok', notes: notes(paths), documents: identity(paths) } as const;
}

beforeEach(() => {
  vi.clearAllMocks();
  useTreeStore.setState({
    status: 'idle',
    detail: '',
    projectId: null,
    tree: null,
    filter: '',
    expanded: [],
    selectedPath: null,
    trash: [],
    confirmation: null,
    lastError: '',
    imported: [],
    exported: [],
  });
  service.fetchTrash.mockResolvedValue({ kind: 'ok', entries: [] });
});

describe('load', () => {
  it('keeps the selection when the same path is still there', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/第一章.md', '资料.md']));
    const store = useTreeStore.getState();
    await store.load('alpha');
    store.select('章节/第一章.md');

    await useTreeStore.getState().load('alpha');

    expect(useTreeStore.getState().selectedPath).toBe('章节/第一章.md');
  });

  it('drops the selection when the file no longer exists, rather than pointing at a stranger', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/第一章.md']));
    await useTreeStore.getState().load('alpha');
    useTreeStore.getState().select('章节/第一章.md');

    service.fetchDocumentTree.mockResolvedValue(ok(['别的.md']));
    await useTreeStore.getState().load('alpha');

    expect(useTreeStore.getState().selectedPath).toBeNull();
  });

  it('reports an expired session instead of an empty tree', async () => {
    service.fetchDocumentTree.mockResolvedValue({ kind: 'unauthorized' });
    await useTreeStore.getState().load('alpha');
    expect(useTreeStore.getState().status).toBe('unauthorized');
    expect(useTreeStore.getState().tree).toBeNull();
  });
});

describe('trash', () => {
  it('shows the backend impact before deleting a non-empty folder', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/第一章.md']));
    await useTreeStore.getState().load('alpha');
    service.trashPath.mockResolvedValue({
      kind: 'needs-confirmation',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 1, chapter_ids: ['c1'], entries: 3 },
    });

    const outcome = await useTreeStore.getState().requestTrash('章节', 'op-1');

    expect(outcome).toBe('needs-confirmation');
    expect(useTreeStore.getState().confirmation).toEqual({
      path: '章节',
      operationId: 'op-1',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 1, chapter_ids: ['c1'], entries: 3 },
    });
    // Nothing was deleted yet.
    expect(service.trashPath).toHaveBeenCalledTimes(1);
  });

  it('sends confirm_children only on the confirmed retry', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/第一章.md']));
    await useTreeStore.getState().load('alpha');
    service.trashPath.mockResolvedValue({
      kind: 'needs-confirmation',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 0, chapter_ids: [], entries: 2 },
    });
    await useTreeStore.getState().requestTrash('章节', 'op-1');
    service.trashPath.mockResolvedValue({ kind: 'applied', trashId: 'op-1', trashedDocuments: 2, affectedChapters: [] });

    expect(await useTreeStore.getState().confirmTrash()).toBe('applied');
    expect(service.trashPath).toHaveBeenLastCalledWith('alpha', '章节', 'op-1', { confirmChildren: true });
    expect(useTreeStore.getState().confirmation).toBeNull();
  });

  it('keeps an unknown outcome visible instead of reporting a failure', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['a.md']));
    await useTreeStore.getState().load('alpha');
    service.trashPath.mockResolvedValue({ kind: 'unknown', detail: 'still running' });

    expect(await useTreeStore.getState().requestTrash('a.md', 'op-2')).toBe('failed');
    expect(useTreeStore.getState().lastError).toContain('结果未知');
  });
});

describe('restore', () => {
  it('恢复成功同样通知章节目录重读', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/一.md']));
    await useTreeStore.getState().load('alpha');
    const before = useTreeStore.getState().mutationEpoch;
    service.restoreTrash.mockResolvedValue({kind:'applied', restoredDocuments:1});
    expect(await useTreeStore.getState().restore('op-1','op-2')).toBe('applied');
    expect(useTreeStore.getState().mutationEpoch).toBe(before + 1);
  });
  it('says the original path is taken, and does not retry', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['a.md']));
    await useTreeStore.getState().load('alpha');
    service.restoreTrash.mockResolvedValue({ kind: 'target-exists', detail: 'restore target exists' });

    expect(await useTreeStore.getState().restore('op-1', 'op-2')).toBe('conflict');
    expect(useTreeStore.getState().lastError).toContain('同名');
    expect(service.restoreTrash).toHaveBeenCalledTimes(1);
  });
});

describe('rename and move', () => {
  it('follows the file to its new path so the selection does not strangle onto another document', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/旧名.md', '章节/别的.md']));
    await useTreeStore.getState().load('alpha');
    useTreeStore.getState().select('章节/旧名.md');
    service.movePath.mockResolvedValue({
      kind: 'applied',
      documentId: 'doc_1',
      path: '章节/新名.md',
      movedChapters: 0,
    });
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/新名.md', '章节/别的.md']));

    expect(await useTreeStore.getState().rename('章节/旧名.md', '章节/新名.md', 'op-3')).toBe(true);
    expect(useTreeStore.getState().selectedPath).toBe('章节/新名.md');
  });

  it('routes a folder to the folder endpoint and a file to the note endpoint', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/第一章.md']));
    await useTreeStore.getState().load('alpha');
    service.moveFolder.mockResolvedValue({ kind: 'applied', documentId: null, path: '卷贰', movedChapters: 1 });
    service.movePath.mockResolvedValue({ kind: 'applied', documentId: 'doc_1', path: 'x.md', movedChapters: 0 });

    await useTreeStore.getState().rename('章节', '卷贰', 'op-4');
    await useTreeStore.getState().rename('章节/第一章.md', 'x.md', 'op-5');

    expect(service.moveFolder).toHaveBeenCalledTimes(1);
    expect(service.movePath).toHaveBeenCalledTimes(1);
  });

  it('does not call the backend when the drop target is where it already is', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['章节/第一章.md']));
    await useTreeStore.getState().load('alpha');

    expect(await useTreeStore.getState().move('章节/第一章.md', '章节', 'op-6')).toBe(false);
    expect(service.movePath).not.toHaveBeenCalled();
  });
});

describe('import and export', () => {
  it('keeps every per-item result visible after a partial import', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['a.md']));
    await useTreeStore.getState().load('alpha');
    service.importBatch.mockResolvedValue({
      kind: 'ok',
      imported: 1,
      skipped: 0,
      conflicts: 1,
      rejected: 0,
      items: [
        { path: 'a.md', status: 'imported' },
        { path: 'b.md', status: 'conflict', error_code: 'already_exists' },
      ],
    });

    const result = await useTreeStore.getState().runImport('alpha', 'batch-1', [{ path: 'a.md', content: '# A\n' }]);

    expect(useTreeStore.getState().imported.map((item) => item.status)).toEqual(['imported', 'conflict']);
    expect(result.kind).toBe('ok');
    expect(service.importBatch).toHaveBeenCalledWith('alpha', 'batch-1', [{ path: 'a.md', content: '# A\n' }]);
  });

  it('returns an import for its explicit project without replacing another active project tree', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['alpha.md']));
    await useTreeStore.getState().load('alpha');
    service.importBatch.mockResolvedValue({
      kind: 'ok', imported: 1, skipped: 0, conflicts: 0, rejected: 0,
      items: [{ path: 'beta.md', status: 'imported', document_id: 'beta-document' }],
    });

    const result = await useTreeStore.getState().runImport('beta', 'batch-beta', [{ path: 'beta.md', content: '# B\n' }]);

    expect(result.kind).toBe('ok');
    expect(service.importBatch).toHaveBeenCalledWith('beta', 'batch-beta', [{ path: 'beta.md', content: '# B\n' }]);
    expect(useTreeStore.getState().projectId).toBe('alpha');
    expect(useTreeStore.getState().tree?.root.some((entry) => entry.path === 'alpha.md')).toBe(true);
    expect(useTreeStore.getState().tree?.root.some((entry) => entry.path === 'beta.md')).toBe(false);
  });

  it('flags a truncated export rather than quietly handing back less', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['a.md']));
    await useTreeStore.getState().load('alpha');
    service.exportBatch.mockResolvedValue({
      kind: 'ok',
      items: [{ path: 'a.md', status: 'exported', content: '# A\n' }],
      totalBytes: 4,
      truncated: true,
    });

    await useTreeStore.getState().runExport({ paths: ['a.md'] });

    expect(useTreeStore.getState().lastError).toContain('上限');
  });
});

describe('project switching', () => {
  it('clears the tree when the project it belonged to is left behind', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['a.md']));
    await useTreeStore.getState().load('alpha');
    useTreeStore.getState().select('a.md');

    useTreeStore.getState().forget('alpha');

    expect(useTreeStore.getState().tree).toBeNull();
    expect(useTreeStore.getState().selectedPath).toBeNull();
    expect(useTreeStore.getState().projectId).toBeNull();
  });

  it('leaves the other project state alone', async () => {
    service.fetchDocumentTree.mockResolvedValue(ok(['a.md']));
    await useTreeStore.getState().load('beta');

    useTreeStore.getState().forget('alpha');

    expect(useTreeStore.getState().tree).not.toBeNull();
  });

  it('ignores a slow old-project tree response after switching projects', async () => {
    let resolveAlpha!: (value: ReturnType<typeof ok>) => void;
    service.fetchDocumentTree.mockImplementation((projectId: string) => {
      if (projectId === 'alpha') {
        return new Promise((resolve) => {
          resolveAlpha = resolve;
        });
      }
      return Promise.resolve(ok(['beta.md']));
    });

    const alphaLoad = useTreeStore.getState().load('alpha');
    useTreeStore.getState().forget('alpha');
    await useTreeStore.getState().load('beta');
    resolveAlpha(ok(['alpha.md']));
    await alphaLoad;

    expect(useTreeStore.getState().projectId).toBe('beta');
    expect(useTreeStore.getState().tree?.root.some((entry) => entry.path === 'beta.md')).toBe(true);
    expect(useTreeStore.getState().tree?.root.some((entry) => entry.path === 'alpha.md')).toBe(false);
  });
});
