import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { DocumentTree } from './DocumentTree';
import { useTreeStore } from '../../state/tree';
import { useDocumentsStore } from '../../state/documents';

const service = vi.hoisted(() => ({
  fetchDocumentTree: vi.fn(),
  fetchTrash: vi.fn(),
  readDocument: vi.fn(),
  trashPath: vi.fn(),
  restoreTrash: vi.fn(),
  movePath: vi.fn(),
  moveFolder: vi.fn(),
  createFolder: vi.fn(),
  createNote: vi.fn(),
  importBatch: vi.fn(),
  exportBatch: vi.fn(),
  downloadText: vi.fn(),
  searchNotes: vi.fn(),
}));

vi.mock('../../services/documents', () => service);

/** Mirrors what the backend actually answers: the folder list only holds folders
 * that exist, so a test cannot accidentally assert against a made-up tree. */
const notes = (paths: string[]) => {
  const folders = new Set<string>();
  for (const path of paths) {
    const parts = path.split('/');
    for (let index = 1; index < parts.length; index += 1) folders.add(parts.slice(0, index).join('/'));
  }
  return {
    notes: paths.map((path) => ({
      name: path.split('/').pop()?.replace(/\.md$/, '') ?? path,
      path,
      folder: path.split('/').slice(0, -1).join('/'),
      modified: 'x',
      size: 2,
      type: 'note',
    })),
    folders: [...folders],
  };
};

function treeResult(paths: string[]) {
  return {
    kind: 'ok',
    notes: notes(paths),
    documents: paths.map((path, index) => ({
      document_id: `doc_${index + 1}`,
      path,
      needs_reassociation: false,
      trashed_at: null,
    })),
  } as const;
}

function reset() {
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
  useDocumentsStore.getState().reset();
  service.fetchTrash.mockResolvedValue({ kind: 'ok', entries: [] });
}

async function rendered(onOpen = vi.fn()) {
  render(<DocumentTree projectId="alpha" onOpenDocument={onOpen} />);
  await waitFor(() => expect(screen.getByRole('tree')).toBeTruthy());
  return onOpen;
}

beforeEach(reset);

describe('DocumentTree', () => {
  it('loads through the real service and renders folders before files', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md', '资料.md']));
    await rendered();

    expect(service.fetchDocumentTree).toHaveBeenCalledWith('alpha');
    // A collapsed folder contributes no descendant rows at all, so the root is exactly
    // the two declared entries.
    const items = screen.getAllByRole('treeitem');
    expect(items.map((item) => item.getAttribute('aria-level'))).toEqual(['1', '1']);
    expect(items[0].textContent).toContain('章节');
    expect(items[1].textContent).toContain('资料');

    fireEvent.click(items[0]);
    await waitFor(() => expect(screen.getAllByRole('treeitem')).toHaveLength(3));
    expect(
      screen.getByRole('treeitem', { name: /第一章/ }).getAttribute('aria-level'),
    ).toBe('2');
  });

  it('reveals a folder only when it is expanded, and says so in the accessibility tree', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();

    const folder = screen.getAllByRole('treeitem')[0];
    expect(folder.getAttribute('aria-expanded')).toBe('false');
    expect(screen.getAllByRole('treeitem')).toHaveLength(1);

    fireEvent.click(folder);

    await waitFor(() => expect(screen.getByText('第一章')).toBeTruthy());
    expect(screen.getAllByRole('treeitem')[0].getAttribute('aria-expanded')).toBe('true');
  });

  it('opens a document with its stable id, not its path', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    const onOpen = await rendered();

    fireEvent.click(screen.getByRole('treeitem'));

    expect(onOpen).toHaveBeenCalledWith({ documentId: 'doc_1', path: '资料.md' });
  });

  it('does not offer an unregistered file as openable', async () => {
    service.fetchDocumentTree.mockResolvedValue({
      kind: 'ok',
      notes: notes(['外部建的.md']),
      documents: [],
    });
    const onOpen = await rendered();

    fireEvent.click(screen.getByRole('treeitem'));

    expect(onOpen).not.toHaveBeenCalled();
    expect(screen.getByRole('treeitem').textContent).toContain('未登记');
  });

  it('walks the list with the arrow keys instead of requiring a mouse', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md', '资料.md']));
    await rendered();

    screen.getAllByRole('treeitem')[0].focus();
    const before = document.activeElement;
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'ArrowDown' });

    expect(document.activeElement).not.toBe(before);
    expect((document.activeElement as HTMLElement).dataset.path).toBe('资料.md');
  });

  it('expands with ArrowRight and collapses with ArrowLeft', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();

    const folder = screen.getAllByRole('treeitem')[0];
    folder.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'ArrowRight' });
    expect(folder.getAttribute('aria-expanded')).toBe('true');

    fireEvent.keyDown(screen.getByRole('tree'), { key: 'ArrowLeft' });
    expect(folder.getAttribute('aria-expanded')).toBe('false');
  });

  it('hands focus into the row menu and back to the row when the menu closes', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();

    const row = screen.getAllByRole('treeitem')[0];
    row.focus();
    fireEvent.keyDown(within(row).getByRole('button', { name: /的操作菜单$/ }), { key: 'ArrowDown' });

    const menu = await screen.findByRole('menu');
    const menuItems = within(menu).getAllByRole('menuitem');
    await waitFor(() => expect(document.activeElement, '菜单打开后首项应获得焦点').toBe(menuItems[0]));

    fireEvent.keyDown(menuItems[0], { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
    expect(document.activeElement).toBe(row);
  });

  it('moves through the create menu with arrow keys', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    await rendered();

    fireEvent.keyDown(screen.getByRole('button', { name: '新建文稿或目录' }), { key: 'ArrowDown' });
    const menu = await screen.findByRole('menu', { name: '新建文稿或目录' });
    const items = within(menu).getAllByRole('menuitem');
    await waitFor(() => expect(document.activeElement).toBe(items[0]));

    fireEvent.keyDown(items[0], { key: 'ArrowDown' });

    await waitFor(() => expect(document.activeElement).toBe(items[1]));
  });

  it('hands focus into the confirmation dialog and back to the row when it is dismissed', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();
    service.trashPath.mockResolvedValue({
      kind: 'needs-confirmation',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 0, chapter_ids: [], entries: 2 },
    });

    const row = screen.getAllByRole('treeitem')[0];
    row.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'Delete' });

    const dialog = await screen.findByRole('alertdialog');
    expect(dialog.contains(document.activeElement), 'aria-modal 的对话框拿到了焦点却没有进入').toBe(true);

    fireEvent.keyDown(dialog, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(row));
  });

  it('keeps the row it came from when the dialog is redrawn while it stays open', async () => {
    // The browser flow that lost focus: the dialog opens from a row menu, and the tree
    // refresh that follows hands the store a *new* confirmation object. Re-running the
    // effect must not re-capture the opener — at that moment focus is inside the dialog
    // itself, so re-capturing records "no row" and Escape drops the author at the top
    // of the document.
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();
    const impact = { path: '章节', kind: 'folder', documents: 2, chapters: 0, chapter_ids: [], entries: 2 };
    service.trashPath.mockResolvedValue({ kind: 'needs-confirmation', impact });

    const row = screen.getAllByRole('treeitem')[0];
    row.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'Delete' });
    await screen.findByRole('alertdialog');

    useTreeStore.setState({ confirmation: { path: '章节', impact, operationId: 'op-2' } });
    await waitFor(() => expect(screen.getByRole('alertdialog')).toBeTruthy());

    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(row));
  });

  it('shows the impact the backend reported before deleting a non-empty folder', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();
    service.trashPath.mockResolvedValue({
      kind: 'needs-confirmation',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 1, chapter_ids: ['c1'], entries: 3 },
    });

    const folder = screen.getAllByRole('treeitem')[0];
    folder.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'Delete' });

    const dialog = await screen.findByRole('alertdialog');
    // The numbers sit inside <strong>, so match the dialog's own text rather than a
    // single element's.
    expect(dialog.textContent).toContain('2 份文档');
    expect(dialog.textContent).toContain('1 个章节条目');
    expect(dialog.textContent).toContain('3 个项目');
    // The delete has not happened yet.
    expect(service.trashPath).toHaveBeenCalledTimes(1);
  });

  it('re-sends the delete with the confirmation the dialog stands for', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();
    service.trashPath.mockResolvedValueOnce({
      kind: 'needs-confirmation',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 0, chapter_ids: [], entries: 2 },
    });
    service.trashPath.mockResolvedValue({ kind: 'applied', trashId: 'op', trashedDocuments: 2, affectedChapters: [] });

    const folder = screen.getAllByRole('treeitem')[0];
    folder.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'Delete' });
    fireEvent.click(await screen.findByRole('button', { name: '确认移入回收区' }));

    await waitFor(() =>
      expect(service.trashPath).toHaveBeenLastCalledWith('alpha', '章节', expect.any(String), {
        confirmChildren: true,
      }),
    );
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
  });

  it('cancels without touching the backend', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();
    service.trashPath.mockResolvedValue({
      kind: 'needs-confirmation',
      impact: { path: '章节', kind: 'folder', documents: 2, chapters: 0, chapter_ids: [], entries: 2 },
    });

    const folder = screen.getAllByRole('treeitem')[0];
    folder.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'Delete' });
    fireEvent.click(await screen.findByRole('button', { name: '取消' }));

    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(service.trashPath).toHaveBeenCalledTimes(1);
  });

  it('offers from the menu the same move that drag-and-drop performs', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md', '散稿.md']));
    await rendered();
    service.movePath.mockResolvedValue({ kind: 'applied', documentId: 'doc_1', path: '第一章.md', movedChapters: 0 });

    fireEvent.click(screen.getByRole('treeitem', { name: /章节/ }));
    const nested = await screen.findByRole('treeitem', { name: /第一章/ });
    expect(nested.getAttribute('data-path')).toBe('章节/第一章.md');
    fireEvent.click(within(nested).getByRole('button', { name: '第一章 的操作菜单' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '移入根目录' }));

    expect(service.movePath).toHaveBeenCalledWith('alpha', '章节/第一章.md', '第一章.md', expect.any(String));
  });

  it('does not send a move for a file that is already at the destination', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md', '散稿.md']));
    await rendered();

    const loose = screen.getByRole('treeitem', { name: /散稿/ });
    fireEvent.click(within(loose).getByRole('button', { name: '散稿 的操作菜单' }));

    // The menu does not even offer a move it would refuse.
    expect(screen.queryByRole('menuitem', { name: '移入根目录' })).toBeNull();
    expect(service.movePath).not.toHaveBeenCalled();
  });

  it('renames through the backend, not by editing its own labels', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    await rendered();
    service.movePath.mockResolvedValue({ kind: 'applied', documentId: 'doc_1', path: '设定.md', movedChapters: 0 });

    const row = screen.getByRole('treeitem', { name: /资料/ });
    row.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'F2' });
    const input = await screen.findByLabelText('新的名称');
    fireEvent.change(input, { target: { value: '设定' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => expect(service.movePath).toHaveBeenCalled());
    expect(service.movePath).toHaveBeenCalledWith('alpha', '资料.md', '设定.md', expect.any(String));
  });

  it('restores from the trash panel and reports an unavailable entry instead of failing', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    service.fetchTrash.mockResolvedValue({
      kind: 'ok',
      entries: [
        { trash_id: 't1', kind: 'document', path: '旧稿.md', trashed_documents: 1, document_ids: ['d1'], available: true, trashed_at: 'x' },
        { trash_id: 't2', kind: 'document', path: '异机稿.md', trashed_documents: 1, document_ids: ['d2'], available: false, trashed_at: 'y' },
      ],
    });
    await rendered();

    fireEvent.click(screen.getByRole('button', { name: /回收区/ }));
    service.restoreTrash.mockResolvedValue({ kind: 'applied', restoredDocuments: 1 });
    fireEvent.click(screen.getByRole('button', { name: '恢复' }));

    await waitFor(() => expect(service.restoreTrash).toHaveBeenCalledWith('alpha', 't1', expect.any(String)));
    expect(screen.getByText('内容已不在本机')).toBeTruthy();
  });

  it('keeps every per-item import result on screen', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    await rendered();
    service.importBatch.mockResolvedValue({
      kind: 'ok',
      imported: 1,
      skipped: 0,
      conflicts: 1,
      rejected: 0,
      items: [
        { path: '甲.md', status: 'imported' },
        { path: '乙.md', status: 'conflict', error_code: 'already_exists' },
      ],
    });

    const file = document.querySelector('input[type="file"]') as HTMLInputElement;
    // jsdom's File carries no blob text(), which is the API the importer uses.
    fireEvent.change(file, { target: { files: [{ name: '甲.md', webkitRelativePath: '', text: async () => '# 甲\n' }] } });

    const report = await screen.findByLabelText('导入结果');
    expect(within(report).getByText('已导入')).toBeTruthy();
    expect(within(report).getByText(/同名冲突/)).toBeTruthy();
  });

  it('creates a distinct folder on each click, because names are all the author has', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    await rendered();

    service.createFolder.mockResolvedValue({ kind: 'ok' });
    // The tree must learn about the folder it just made before the next click, the way
    // a real load does; `rows` is what the name generator reads.
    // The next load answers as if the folder had landed, which is what the name
    // generator has to see before it can avoid repeating itself.
    const withFolder = {
      ...treeResult(['资料.md']),
      notes: { ...treeResult(['资料.md']).notes, folders: ['新文件夹'] },
    };
    service.fetchDocumentTree.mockResolvedValue(withFolder);

    // 「新建目录」在工具栏的「＋」菜单里（Figma 016）；菜单每点一次就收起，所以要点两次入口。
    const openMenu = () => fireEvent.click(screen.getByRole('button', { name: '新建文稿或目录' }));
    const clickItem = (name: string) => fireEvent.click(screen.getByRole('menuitem', { name }));
    openMenu();
    clickItem('新建目录');
    // Wait for the tree to show the folder, not merely for the call to start: the name
    // generator reads the rows the reload produced.
    await waitFor(() => expect(screen.getAllByRole('treeitem').length).toBe(2));
    openMenu();
    clickItem('新建目录');
    await waitFor(() => expect(service.createFolder).toHaveBeenCalledTimes(2));

    expect(service.createFolder).toHaveBeenNthCalledWith(1, 'alpha', '新文件夹');
    expect(service.createFolder).toHaveBeenNthCalledWith(2, 'alpha', '新文件夹 2');
  });

  it('shows a read failure as a failure, not as an empty project', async () => {
    service.fetchDocumentTree.mockResolvedValue({ kind: 'failed', detail: '后端未启动' });
    await rendered();

    expect(screen.getByText(/文件列表读取失败/)).toBeTruthy();
    expect(screen.queryByText('还没有文件')).toBeNull();
  });
});
describe('content search', () => {
  it('asks the server on Enter and renders the hit as text, never as HTML', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['伏笔.md']));
    await rendered();
    service.searchNotes.mockResolvedValue({
      kind: 'ok',
      hits: [
        {
          name: '伏笔',
          path: '伏笔.md',
          folder: '',
          matches: [{ line_number: 2, context: '那条河的<mark class="x">水声</mark>' }],
        },
      ],
      hasMore: false,
    });

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: '水声' } });
    fireEvent.keyDown(box, { key: 'Enter' });

    const section = await screen.findByLabelText('全文匹配');
    expect(service.searchNotes).toHaveBeenCalledWith('alpha', '水声');
    expect(section.textContent).toContain('伏笔.md 第 2 行');
    // The backend marks the hit with HTML. Injecting it would let a note run script in
    // the author's own workspace, so no <mark> may exist in the document.
    expect(section.querySelector('mark')).toBeNull();
  });

  it('opens the matched document through the tree identity, not a second lookup', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['伏笔.md']));
    const onOpen = await rendered();
    service.searchNotes.mockResolvedValue({
      kind: 'ok',
      hits: [{ name: '伏笔', path: '伏笔.md', folder: '', matches: [{ line_number: 1, context: '水声' }] }],
      hasMore: false,
    });

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: '水声' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    fireEvent.click(await screen.findByRole('button', { name: /伏笔\.md/ }));

    await waitFor(() => expect(onOpen).toHaveBeenCalledWith({ documentId: 'doc_1', path: '伏笔.md' }));
  });

  it('says so when the search fails, and clears with the box', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['伏笔.md']));
    await rendered();
    service.searchNotes.mockResolvedValue({ kind: 'failed', detail: 'search disabled' });

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: '水声' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    const section = await screen.findByLabelText('全文匹配');
    expect(section.textContent).toContain('全文检索失败');

    fireEvent.change(box, { target: { value: '' } });
    await waitFor(() => expect(screen.queryByLabelText('全文匹配')).toBeNull());
  });

  it('decodes HTML entities without leaking raw <mark> tags and handles duplicate line keys (W2A-T7)', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    service.fetchDocumentTree.mockResolvedValue(treeResult(['伏笔.md']));
    await rendered();
    service.searchNotes.mockResolvedValue({
      kind: 'ok',
      hits: [
        {
          name: '伏笔',
          path: '伏笔.md',
          folder: '',
          matches: [
            { line_number: 2, context: '他说&quot;<mark class="search-highlight">水声</mark>&quot;&amp;风声' },
            { line_number: 2, context: '又听到<mark class="search-highlight">水声</mark>' },
          ],
        },
      ],
      hasMore: false,
    });

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: '水声' } });
    fireEvent.keyDown(box, { key: 'Enter' });

    const section = await screen.findByLabelText('全文匹配');
    expect(section.textContent).toContain('他说"水声"&风声');
    expect(section.textContent).not.toContain('<mark');
    expect(section.textContent).not.toContain('&quot;');
    expect(section.textContent).not.toContain('&amp;');
    expect(section.querySelector('mark')).toBeNull();
    expect(errorSpy.mock.calls.some((args) => String(args[0]).includes('same key'))).toBe(false);
    errorSpy.mockRestore();
  });

  it('shows a clear hint when a 1-character search query is entered (W2A-T7)', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['伏笔.md']));
    await rendered();

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: '水' } });
    expect(screen.getByText(/至少输入 2 个字符/)).toBeTruthy();
  });
});

describe('menus and project changes', () => {
  it('offers one move target per folder, which is the keyboard equivalent of a drop', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md', '散稿.md']));
    await rendered();
    service.movePath.mockResolvedValue({ kind: 'applied', documentId: 'doc_2', path: '章节/散稿.md', movedChapters: 0 });

    const loose = screen.getByRole('treeitem', { name: /散稿/ });
    fireEvent.click(within(loose).getByRole('button', { name: '散稿 的操作菜单' }));

    // Root is where it already is, so only the real target is offered.
    expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      '打开',
      '重命名',
      '移入 章节',
      '移入回收区',
    ]);
    fireEvent.click(screen.getByRole('menuitem', { name: '移入 章节' }));
    expect(service.movePath).toHaveBeenCalledWith('alpha', '散稿.md', '章节/散稿.md', expect.any(String));
  });

  it('leaves nothing of the previous project behind when the panel switches', async () => {
    service.fetchDocumentTree.mockImplementation(async (projectId: string) =>
      projectId === 'alpha' ? treeResult(['甲.md']) : treeResult([]),
    );
    service.searchNotes.mockResolvedValue({
      kind: 'ok',
      hits: [{ name: '甲', path: '甲.md', folder: '', matches: [{ line_number: 1, context: '水声' }] }],
      hasMore: false,
    });
    const { rerender } = render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(screen.queryAllByRole('treeitem')).toHaveLength(1));

    const box = screen.getByRole('searchbox');
    fireEvent.change(box, { target: { value: '水声' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await screen.findByLabelText('全文匹配');
    useTreeStore.setState({ imported: [{ path: '乙.md', status: 'imported' }] });
    await screen.findByLabelText('导入结果');

    // beta's load never resolves here, so this is exactly the window where the old
    // project's rows, hits and import report must already be gone.
    rerender(<DocumentTree projectId="beta" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(screen.queryAllByRole('treeitem')).toHaveLength(0));
    expect(screen.queryByLabelText('全文匹配')).toBeNull();
    expect(screen.queryByLabelText('导入结果')).toBeNull();
    expect(useTreeStore.getState().selectedPath).toBeNull();
    expect(useTreeStore.getState().projectId).toBe('beta');
  });
});

describe('tree refresh', () => {
  it('reuses the ready same-project tree when the dock mounts again', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['perf/章节-0037.md']));
    const first = render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    fireEvent.click(await screen.findByRole('treeitem', { name: /perf/ }));
    await screen.findByRole('treeitem', { name: /章节-0037/ });
    expect(service.fetchDocumentTree).toHaveBeenCalledTimes(1);

    first.unmount();
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await screen.findByRole('treeitem', { name: /章节-0037/ });

    expect(service.fetchDocumentTree).toHaveBeenCalledTimes(1);
  });

  it('re-reads structure and identity when the author asks, so an externally created file can appear', async () => {
    reset();
    service.fetchDocumentTree.mockResolvedValueOnce(treeResult(['甲.md']));
    service.fetchDocumentTree.mockResolvedValueOnce(treeResult(['甲.md', '外部新建.md']));
    const { container } = render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(service.fetchDocumentTree).toHaveBeenCalledTimes(1));
    expect(container.textContent).not.toContain('外部新建');

    fireEvent.click(screen.getByRole('button', { name: '刷新' }));

    await waitFor(() => expect(service.fetchDocumentTree).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole('treeitem', { name: /外部新建/ })).toBeTruthy());
  });

  it('keeps the previous listing and says why when the refresh fails', async () => {
    reset();
    service.fetchDocumentTree.mockResolvedValueOnce(treeResult(['甲.md']));
    service.fetchDocumentTree.mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(service.fetchDocumentTree).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: '刷新' }));

    await waitFor(() => expect(service.fetchDocumentTree).toHaveBeenCalledTimes(2));
    expect(screen.getByRole('treeitem', { name: /甲/ })).toBeTruthy();
    expect(screen.getByText(/文件列表读取失败：连接中断/)).toBeTruthy();
  });

  it('creates a new document and puts the caret in its name right away', async () => {
    // Figma 016：新建后立刻进入重命名态，而不是落一个「未命名文稿.md」让作者自己去找。
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md']));
    service.createNote.mockResolvedValue({ kind: 'ok' });
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByRole('treeitem').length).toBe(1));

    // 建完重新读树时，服务端会多出这一条 —— 模拟它，重命名输入框才有落点。
    service.fetchDocumentTree.mockResolvedValue(treeResult(['资料.md', '未命名文稿.md']));
    fireEvent.click(screen.getByRole('button', { name: '新建文稿或目录' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '新建文稿' }));

    await waitFor(() => expect(service.createNote).toHaveBeenCalledWith(
      'alpha', '未命名文稿.md', expect.stringContaining('# 未命名文稿'), expect.any(String),
    ));
    // 重命名输入框已经开在那份新文稿上。
    const input = await screen.findByRole('textbox', { name: '新的名称' });
    expect((input as HTMLInputElement).value).toBe('未命名文稿');
  });

  it('空目录不显示导出和全书替换，保留新建与导入入口', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult([]));
    await rendered();
    await screen.findByText('还没有文件');
    expect(screen.queryByRole('button', { name: '导出全部' })).toBeNull();
    expect(screen.queryByRole('button', { name: '全书替换' })).toBeNull();
    expect(screen.getByRole('button', { name: '新建文稿或目录' })).toBeTruthy();
  });

  it('筛选和折叠目录不改变全书导出范围', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    await rendered();
    await screen.findByRole('treeitem', { name: /章节/ });
    const archive = screen.getByRole('button', { name: '导出全部' });
    expect(archive.hasAttribute('disabled')).toBe(false);
    fireEvent.change(screen.getByPlaceholderText('查找'), { target: { value: '无匹配' } });
    await screen.findByText('没有匹配的文件');
    expect(screen.getByRole('button', { name: '导出全部' }).hasAttribute('disabled')).toBe(false);
  });

  it('labels the cross-project replace action clearly as 全书替换', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(service.fetchDocumentTree).toHaveBeenCalledTimes(1));

    expect(screen.getByRole('button', { name: '全书替换' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '替换' })).toBeNull();
  });

  it('does not render the clear symbol inside an empty search box', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['章节/第一章.md']));
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    await waitFor(() => expect(service.fetchDocumentTree).toHaveBeenCalledTimes(1));

    const input = screen.getByRole('searchbox', { name: '按名称查找文件' });
    expect(screen.queryByRole('button', { name: '清空搜索' })).toBeNull();

    fireEvent.change(input, { target: { value: '第一' } });
    expect(screen.getByRole('button', { name: '清空搜索' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '清空搜索' }));
    expect(screen.queryByRole('button', { name: '清空搜索' })).toBeNull();
  });

  it('creates a new folder inside the selected folder and enters inline rename (W3B-T4)', async () => {
    service.fetchDocumentTree.mockResolvedValue({
      ...treeResult(['章节/第一章.md']),
      notes: { ...treeResult(['章节/第一章.md']).notes, folders: ['章节'] },
    });
    service.createFolder.mockResolvedValue({ kind: 'ok' });
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    const folderRow = await screen.findByRole('treeitem', { name: /章节/ });
    fireEvent.click(folderRow);

    service.fetchDocumentTree.mockResolvedValue({
      ...treeResult(['章节/第一章.md']),
      notes: { ...treeResult(['章节/第一章.md']).notes, folders: ['章节', '章节/新文件夹'] },
    });
    fireEvent.click(screen.getByRole('button', { name: '新建文稿或目录' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '新建目录' }));

    await waitFor(() => expect(service.createFolder).toHaveBeenCalledWith('alpha', '章节/新文件夹'));
    const renameInput = await screen.findByRole('textbox', { name: '新的名称' });
    expect((renameInput as HTMLInputElement).value).toBe('新文件夹');
  });

  it('computes unique note names from all entries and auto-expands collapsed folder on create (W3B-T4)', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['卷一/未命名文稿.md']));
    service.createNote.mockResolvedValue({ kind: 'ok' });
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    const folderRow = await screen.findByRole('treeitem', { name: /卷一/ });
    // Keep 卷一 collapsed (only select it via store without expanding).
    useTreeStore.getState().select('卷一');
    expect(folderRow.getAttribute('aria-expanded')).toBe('false');

    service.fetchDocumentTree.mockResolvedValue(treeResult(['卷一/未命名文稿.md', '卷一/未命名文稿 2.md']));
    fireEvent.click(screen.getByRole('button', { name: '新建文稿或目录' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '新建文稿' }));

    await waitFor(() => expect(service.createNote).toHaveBeenCalledWith(
      'alpha', '卷一/未命名文稿 2.md', expect.stringContaining('# 未命名文稿 2'), expect.any(String),
    ));
    const input = await screen.findByRole('textbox', { name: '新的名称' });
    expect((input as HTMLInputElement).value).toBe('未命名文稿 2');
  });

  it('allows dragging a nested file back to root (W3B-T4)', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['卷一/第一章.md']));
    service.movePath.mockResolvedValue({ kind: 'applied', documentId: 'doc_1', path: '第一章.md', movedChapters: 0 });
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    const folderRow = await screen.findByRole('treeitem', { name: /卷一/ });
    fireEvent.click(folderRow);
    await screen.findByRole('treeitem', { name: /第一章/ });

    const tree = screen.getByRole('tree');
    fireEvent.drop(tree, {
      dataTransfer: { getData: () => '卷一/第一章.md' },
    });

    await waitFor(() => expect(service.movePath).toHaveBeenCalledWith('alpha', '卷一/第一章.md', '第一章.md', expect.any(String)));
  });

  it('resets rename draft to current entry.name when pressing F2 after an external rename (W3B-T4)', async () => {
    service.fetchDocumentTree.mockResolvedValue(treeResult(['旧名.md']));
    render(<DocumentTree projectId="alpha" onOpenDocument={vi.fn()} />);
    const row = await screen.findByRole('treeitem', { name: /旧名/ });
    row.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'F2' });
    const firstInput = await screen.findByRole('textbox', { name: '新的名称' });
    fireEvent.change(firstInput, { target: { value: '半截草稿' } });
    fireEvent.keyDown(firstInput, { key: 'Escape' });

    service.fetchDocumentTree.mockResolvedValue(treeResult(['新名.md']));
    await useTreeStore.getState().load('alpha');
    const updatedRow = await screen.findByRole('treeitem', { name: /新名/ });
    updatedRow.focus();
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'F2' });
    const secondInput = await screen.findByRole('textbox', { name: '新的名称' });
    expect((secondInput as HTMLInputElement).value).toBe('新名');
  });
});
