import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { EditorView } from '@codemirror/view';
import { ProjectShell } from './ProjectShell';
import { createSession, sendMessage } from '../services/agent';
import { useLayoutStore } from '../state/layout';
import { LAYOUT } from '../domain/layout';
import { useDocumentsStore } from '../state/documents';
import { readWorkspaceLocation } from '../state/workspaceLocation';
import { useAgentStore } from '../state/agent';
import { useTreeStore } from '../state/tree';
import { readDocument } from '../services/documents';
import type { AppConfig } from '../services/config';
import { fetchReadiness } from '../features/onboarding/service';

vi.mock('../features/onboarding/service', () => ({ fetchReadiness: vi.fn() }));

// The shell owns the Agent connection (T14). Without this the layout cases below
// would race real fetch attempts and reconnect timers.
vi.mock('../services/agent', async () => ({
  ...(await vi.importActual<typeof import('../services/agent')>('../services/agent')),
  fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
  fetchTimeline: vi.fn(async () => ({
    kind: 'ok',
    timeline: { session: { id: 's1' }, turns: [], events: [], last_sequence: 0, has_more: false },
  })),
  fetchAgentTasks: vi.fn(async () => ({
    kind: 'ok',
    tasks: [
      { task_id: 'long-1', project_id: 'alpha', title: '追踪线索', status: 'planned', control_version: 1, items: [], sessions: [], created_at: '', updated_at: '' },
      { task_id: 'long-2', project_id: 'alpha', title: '核对人物关系', status: 'planned', control_version: 1, items: [], sessions: [], created_at: '', updated_at: '' },
    ],
  })),
  fetchAgentTaskSummaries: vi.fn(async () => ({ kind: 'ok', summaries: [] })),
  fetchAgentTaskDecisions: vi.fn(async () => ({ kind: 'ok', decisions: [] })),
  streamAgentEvents: vi.fn(() => new Promise<void>(() => {})),
  createSession: vi.fn(async () => ({
    kind: 'ok',
    session: {
      id: 'sess-new', project_id: 'alpha', title: '按蓝图写章节', status: 'idle',
      authorization_mode: 'auto', created_at: '2026-12-12T00:00:00Z', updated_at: '2026-12-12T00:00:00Z',
      archived: false, pinned: false, chapter_id: null, last_turn_id: null,
    },
  })),
  sendMessage: vi.fn(async () => ({
    kind: 'accepted', created: true,
    session: {
      id: 'sess-new', project_id: 'alpha', title: '按蓝图写章节', status: 'running',
      authorization_mode: 'auto', created_at: '2026-12-12T00:00:00Z', updated_at: '2026-12-12T00:00:00Z',
      archived: false, pinned: false, chapter_id: null, last_turn_id: 'turn-1',
    },
    turn: { id: 'turn-1', session_id: 'sess-new', status: 'running', created_at: '2026-12-12T00:00:00Z', updated_at: '2026-12-12T00:00:00Z' },
  })),
}));

vi.mock('../services/documents', async () => ({
  ...(await vi.importActual<typeof import('../services/documents')>('../services/documents')),
  fetchDocumentTree: vi.fn(async () => ({
    kind: 'ok',
    notes: { notes: [{ name: '第一章.md', path: '章节/第一章.md', folder: '章节', modified: '', size: 0, type: 'text/markdown' }], folders: ['章节'] },
    documents: [{ document_id: 'review-d1', path: '章节/第一章.md', needs_reassociation: false, trashed_at: null }],
  })),
  fetchTrash: vi.fn(async () => ({ kind: 'ok', entries: [] })),
  readDocument: vi.fn(async () => ({ kind: 'failed', detail: 'not mocked' })),
}));

// 文稿侧就近动作要按服务端章节目录认这一章（B13）：只桩取目录这一个函数。
vi.mock('../services/story', async () => ({
  ...(await vi.importActual<typeof import('../services/story')>('../services/story')),
  fetchChapters: vi.fn(async () => ({
    kind: 'ok',
    chapters: [
      {
        id: 'ch-1',
        project_id: 'alpha',
        note_path: '章节/1.md',
        title: '第一章',
        status: 'draft',
        pov_entity_id: null,
        participant_entity_ids: [],
        contract: {},
        current_revision_id: 'rev-ch-1',
        content_hash: 'hash-ch-1',
        content_available: true,
        created_at: '',
        updated_at: '',
      },
    ],
  })),
}));

// B06 步骤 3 的量具：设置面板要「藏着但不拆」，切项目时脏表单要作者明确表态。
vi.mock('../services/retrieval', async () => ({
  ...(await vi.importActual<typeof import('../services/retrieval')>('../services/retrieval')),
  fetchStoryProject: vi.fn(async (projectId: string) => ({
    kind: 'ok' as const,
    project: { id: projectId, name: '灯塔计划', description: '', isImplicit: false },
  })),
}));

vi.mock('../services/projects', async () => ({
  ...(await vi.importActual<typeof import('../services/projects')>('../services/projects')),
  fetchProjectCatalog: vi.fn(async () => ({
    kind: 'ok' as const,
    catalog: {
      projects: [
        { id: 'alpha', name: 'Alpha 计划', description: '', isImplicit: false, conversations: 1, documents: 2 },
        { id: 'beta', name: 'Beta 计划', description: '', isImplicit: false, conversations: 0, documents: 0 },
      ],
      unclaimed: [],
    },
  })),
}));

vi.mock('../features/story/StoryPanel', () => ({
  StoryPanel: () => <section aria-label="故事资料" data-testid="story-workspace-content" />,
}));

vi.mock('../features/delivery/DeliveryPanel', () => ({
  DeliveryPanel: () => <section aria-label="交付工作区" data-testid="delivery-workspace-content" />,
}));

// 蓝图工作区在 shell 里是真组件：读取走服务层，测试里桩掉（B06）。
vi.mock('../features/blueprint/services', () => ({
  fetchBlueprintCurrent: vi.fn(async () => ({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      scope: { kind: 'book' },
      content: {
        kind: 'book', premise: '', themes: '', synopsis: '', structure: '', style_requirements: '',
        author_notes: '', references: [], thread_plans: [], chapter_notes: [],
      },
      adopted_revision_id: null,
      content_hash: 'hash_empty',
      alignment: 'empty',
      chapter_revision_id: null,
      chapter_updated_at: null,
      target_ref: {
        scope_key: 'book', current_content_hash: 'hash_empty',
        adopted_revision_id: null, book_revision_id: null, book_hash: null,
      },
      draft_source: null,
      diagnostics: [],
    },
  })),
  fetchBlueprintChapters: vi.fn(async () => ({
    kind: 'ok', value: { items: [], next_cursor: null, has_more: false },
  })),
  fetchBlueprintDrafts: vi.fn(async () => ({
    kind: 'ok', value: { items: [], next_cursor: null, has_more: false },
  })),
  fetchBlueprintHistory: vi.fn(async () => ({
    kind: 'ok', value: { items: [], next_cursor: null, has_more: false },
  })),
}));

const config: AppConfig = {
  name: 'StoryIDE',
  version: '0.4.0',
  workspaceRoot: '/tmp/yanxu-test-vault',
  searchEnabled: true,
  demoMode: false,
  alreadyDonated: false,
  autosaveDelayMs: 1000,
  defaultTheme: 'storyide-dark',
  uploadMaxNoteMb: 10,
  sharePublicOrigin: '',
  story: { projectId: 'alpha', proposalsRequireReview: true, schemaVersion: 1 },
  authentication: { enabled: false },
};

/** The CodeMirror view behind the dock, reached through the public DOM lookup. */
function mountedEditor() {
  const host = screen.getByLabelText('文档正文').closest<HTMLElement>('.cm-editor');
  const view = host && EditorView.findFromDOM(host);
  if (!view) throw new Error('no CodeMirror view is mounted');
  return view;
}

function stubRangeMeasurements() {
  const rangePrototype = Range.prototype as unknown as {
    getClientRects?: unknown;
    getBoundingClientRect?: unknown;
  };
  const rectsDescriptor = Object.getOwnPropertyDescriptor(rangePrototype, 'getClientRects');
  const rectDescriptor = Object.getOwnPropertyDescriptor(rangePrototype, 'getBoundingClientRect');
  Object.defineProperty(rangePrototype, 'getClientRects', { configurable: true, value: () => [] });
  Object.defineProperty(rangePrototype, 'getBoundingClientRect', {
    configurable: true,
    value: () => new DOMRect(0, 0, 0, 0),
  });
  return () => {
    if (rectsDescriptor) Object.defineProperty(rangePrototype, 'getClientRects', rectsDescriptor);
    else delete rangePrototype.getClientRects;
    if (rectDescriptor) Object.defineProperty(rangePrototype, 'getBoundingClientRect', rectDescriptor);
    else delete rangePrototype.getBoundingClientRect;
  };
}

function renderShell(overrides: Partial<Parameters<typeof ProjectShell>[0]> = {}) {
  // The component also uses the actual browser width to close its narrow drawer.
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: useLayoutStore.getState().viewportWidth });
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: useLayoutStore.getState().viewportHeight });
  return render(
    <ProjectShell
      config={config}
      projectId="alpha"
      tasks={[]}
      selectedTaskId={null}
      searchValue=""
      onSearchChange={vi.fn()}
      onSelectTask={vi.fn()}
      onNewTask={vi.fn()}
      {...overrides}
    />,
  );
}

async function chooseProject(name: string) {
  const switcher = await screen.findByTestId('project-switcher');
  fireEvent.click(await within(switcher).findByRole('option', { name: new RegExp(name) }));
  fireEvent.click(within(switcher).getByRole('button', { name: '切换项目' }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchReadiness).mockImplementation(async id => ({ project_id: id, scope: `shell:${id}`, exists: true, is_implicit: false, name: id, eligible: false, saved_chapter_path: null }));
  localStorage.clear();
  useLayoutStore.getState().reset();
  useDocumentsStore.getState().reset();
  useAgentStore.getState().reset();
  useTreeStore.setState({ projectId: null, tree: null, status: 'idle', selectedPath: null });
  useLayoutStore.getState().setProject('alpha');
  useLayoutStore.getState().setViewport(1600, 1000);
});

describe('ProjectShell', () => {
  it('moves first-use initialization into a modal and restores the original homepage after dismissing it', async () => {
    vi.mocked(fetchReadiness).mockResolvedValueOnce({ project_id: 'alpha', scope: 'shell:new', exists: false, is_implicit: true, name: '', eligible: true, saved_chapter_path: null });
    renderShell({ projectConfigured: false });
    await screen.findByRole('dialog', { name: '初始化砚叙' }, { timeout: 5000 });
    expect(document.querySelector('[aria-label="作品起步指南"]')).toBeNull();
    expect(screen.queryByText('已有内容？使用创作工具')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^稍后设置$/ }));
    await screen.findByRole('heading', { name: '可以从这里开始' });
    expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull();
  });
  it('首页起步卡片点一下会建对话并交给工作面，而不是把提示词留在输入区', async () => {
    const onSelectTask = vi.fn();
    renderShell({ onSelectTask });
    const card = await screen.findByRole('button', { name: '启动工作流：按蓝图写章节' });
    fireEvent.click(card);

    await waitFor(() => expect(createSession).toHaveBeenCalledWith('alpha', expect.objectContaining({ title: '按蓝图写章节' })));
    // 提交发生在会话真的成为当前会话之后（组件里由 effect 触发）；这里量的是"交出去"。
    await waitFor(() => expect(onSelectTask).toHaveBeenCalledWith('sess-new'));
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('Ctrl K优先于编辑器快捷键，不删正文，长按重复也不透传到编辑器', async () => {
    useDocumentsStore.getState().openDocument({ projectId: 'alpha', documentId: 'quick-priority', path: '章节/1.md', content: '这段正文不应被快捷键删除', fingerprint: 'f1' });
    useLayoutStore.getState().openDock();
    renderShell();
    await screen.findByRole('textbox', { name: '文档正文' }, { timeout: 5000 });
    const editor = mountedEditor();
    const nativeBinding = vi.fn((event: KeyboardEvent) => { event.preventDefault(); event.stopPropagation(); });
    editor.contentDOM.addEventListener('keydown', nativeBinding);
    fireEvent.keyDown(editor.contentDOM, { key: 'k', ctrlKey: true });
    expect(await screen.findByRole('dialog', { name: '搜索与跳转' })).toBeTruthy();
    expect(nativeBinding).not.toHaveBeenCalled();
    fireEvent.keyDown(editor.contentDOM, { key: 'k', ctrlKey: true, repeat: true });
    expect(nativeBinding).not.toHaveBeenCalled();
    expect(editor.state.doc.toString()).toBe('这段正文不应被快捷键删除');
    editor.contentDOM.removeEventListener('keydown', nativeBinding);
  });
  it('⌘K打开当前项目快开，取消后回到原编辑器且不改变文稿选区', async () => {
    useDocumentsStore.getState().openDocument({ projectId: 'alpha', documentId: 'quick-d1', path: '章节/1.md', content: '保留这个选区', fingerprint: 'f1' });
    useLayoutStore.getState().openDock();
    renderShell();
    await screen.findByRole('textbox', { name: '文档正文' }, { timeout: 5000 });
    const view = mountedEditor();
    act(() => view.dispatch({ selection: { anchor: 1, head: 4 } }));
    view.focus();
    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const dialog = await screen.findByRole('dialog', { name: '搜索与跳转' });
    fireEvent.click(within(dialog).getByRole('button', { name: '关闭' }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: '搜索与跳转' })).toBeNull());
    expect(mountedEditor()).toBe(view);
    expect(view.state.selection.main.from).toBe(1);
    expect(view.state.selection.main.to).toBe(4);
  });
  it('专注模式只改变展示，Escape返回原布局且原编辑器、草稿、选区与撤销保留', async () => {
    useDocumentsStore.getState().openDocument({ projectId: 'alpha', documentId: 'focus-d1', path: '章节/1.md', content: '原文', fingerprint: 'f1' });
    useLayoutStore.getState().openDock();
    renderShell();
    await screen.findByRole('textbox', { name: '文档正文' });
    const view = mountedEditor();
    act(() => view.dispatch({ changes: { from: 2, insert: '专注续写' }, selection: { anchor: 1, head: 3 } }));
    const before = useLayoutStore.getState().mode;
    fireEvent.click(screen.getByRole('button', { name: '文稿更多选项' }));
    fireEvent.click(screen.getByRole('button', { name: '专注写作' }));
    expect(screen.queryByRole('complementary', { name: '项目与创作任务' })).toBeNull();
    expect(screen.getByRole('button', { name: '退出专注' })).toBeTruthy();
    expect(mountedEditor()).toBe(view);
    expect(view.state.selection.main.from).toBe(1);
    fireEvent.keyDown(screen.getByRole('textbox', { name: '文档正文' }), { key: 'Escape' });
    expect(screen.getByRole('complementary', { name: '项目与创作任务' })).toBeTruthy();
    expect(useLayoutStore.getState().mode).toBe(before);
    expect(mountedEditor()).toBe(view);
    expect(view.state.doc.toString()).toBe('原文专注续写');
  });
  it('opens documents from the idle home as a full writing surface', async () => {
    useDocumentsStore.getState().openDocument({ projectId: 'alpha', documentId: 'review-d1', path: '章节/第一章.md', content: '作者草稿', fingerprint: 'f' });
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '继续写作：第一章.md' }));
    await screen.findByRole('region', { name: '文稿工作区' }, { timeout: 5000 });
    expect(useLayoutStore.getState().dockMaximized).toBe(true);
  });

  it('animates the composer into its task position without a forced layout read', () => {
    const animation = { cancel: vi.fn(), onfinish: null } as unknown as Animation;
    const animate = vi.fn(() => animation);
    const animateDescriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'animate');
    Object.defineProperty(HTMLElement.prototype, 'animate', { configurable: true, value: animate });
    const offsetHeightDescriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
    let forcedComposerLayoutReads = 0;
    if (offsetHeightDescriptor?.get) {
      Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
        configurable: true,
        get: function (this: HTMLElement) {
          if (this.querySelector('[data-testid="composer"]')) forcedComposerLayoutReads += 1;
          return offsetHeightDescriptor.get?.call(this) ?? 0;
        },
      });
    }
    const originalGetBoundingClientRect = HTMLElement.prototype.getBoundingClientRect;
    let composerRectReads = 0;
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this.querySelector('[data-testid="composer"]')) {
        composerRectReads += 1;
        return new DOMRect(0, composerRectReads === 1 ? 600 : 500, 400, 100);
      }
      return originalGetBoundingClientRect.call(this);
    });

    function Harness() {
      const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
      return (
        <ProjectShell
          config={config}
          projectId="alpha"
          tasks={[{ id: 's1', title: '示例任务', updatedAtLabel: '刚刚' }]}
          selectedTaskId={selectedTaskId}
          searchValue=""
          onSearchChange={vi.fn()}
          onSelectTask={setSelectedTaskId}
          onNewTask={vi.fn()}
        />
      );
    }

    try {
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: /示例任务/u }));

      expect(animate).toHaveBeenCalledWith(
        [
          { transform: 'translate3d(0px, 100px, 0)' },
          { transform: 'translate3d(0, 0, 0)' },
        ],
        { duration: 480, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
      );
      expect(forcedComposerLayoutReads).toBe(0);
      expect(screen.getByRole('region', { name: '当前任务对话' }).querySelector('textarea')).not.toBeNull();
    } finally {
      vi.restoreAllMocks();
      if (animateDescriptor) Object.defineProperty(HTMLElement.prototype, 'animate', animateDescriptor);
      else Reflect.deleteProperty(HTMLElement.prototype, 'animate');
      if (offsetHeightDescriptor) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', offsetHeightDescriptor);
      else Reflect.deleteProperty(HTMLElement.prototype, 'offsetHeight');
    }
  });

  it('首次没有位置提示时，单独切换作品也记录新作品与当前工作面', async () => {
    function SwitchingShell() {
      const [projectId, setProjectId] = useState('alpha');
      return <ProjectShell config={config} projectId={projectId} tasks={[]} selectedTaskId={null}
        searchValue="" onSearchChange={vi.fn()} onSelectTask={vi.fn()} onNewTask={vi.fn()}
        onSwitchProject={setProjectId} />;
    }
    render(<SwitchingShell />);
    expect(readWorkspaceLocation()).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '切换项目' }));
    await chooseProject('Beta 计划');
    await waitFor(() => expect(readWorkspaceLocation()).toMatchObject({
      projectId: 'beta', section: 'task', sessionId: null, blueprintScopeKey: null,
    }));
  });

  it('does not overwrite a saved workspace location before App resolves the restore hint', () => {
    localStorage.setItem('storyide:workspace-location', JSON.stringify({
      v: 1,
      projectId: 'alpha',
      section: 'graph',
      sessionId: null,
      blueprintScopeKey: null,
    }));

    renderShell();

    expect(readWorkspaceLocation()?.section).toBe('graph');
  });

  it('keeps an 8px gutter between the sidebar rail and the main workspace', () => {
    renderShell();
    const root = document.querySelector('[data-resizing]');
    expect(root?.classList.contains('gap-2')).toBe(true);
  });

  it('refreshes a clean open document before locating fresh review evidence', async () => {
    const restoreRangeMeasurements = stubRangeMeasurements();
    const path = '章节/第一章.md';
    const currentBody = '开篇，密信内容在这里。';
    vi.mocked(readDocument).mockResolvedValue({
      kind: 'ok', path, content: currentBody, fingerprint: 'body-v2', truncated: false,
    });
    useDocumentsStore.getState().openDocument({
      documentId: 'review-d1', path, content: '旧章节内容', fingerprint: 'body-v1',
    });
    useLayoutStore.getState().openDock();
    renderShell();

    await act(async () => {
      await useTreeStore.getState().load('alpha');
    });
    try {
      await act(async () => {
        useDocumentsStore.getState().requestOpenPath(path, {
          start: 3, end: 7, quote: '密信内容', expectedFingerprint: 'body-v2',
        });
      });

      await waitFor(() => {
        expect(useDocumentsStore.getDraft('review-d1')).toMatchObject({
          draft: currentBody, baseContent: currentBody, baseFingerprint: 'body-v2', dirty: false,
        });
      });
      await screen.findByLabelText('文档正文', {}, { timeout: 5000 });
      await waitFor(() => expect(mountedEditor().state.selection.main).toMatchObject({ anchor: 3, head: 7 }));
      expect(mountedEditor().state.doc.toString()).toBe(currentBody);
    } finally {
      restoreRangeMeasurements();
    }
  });

  it('preserves a dirty open draft and refuses to locate fresh evidence in it', async () => {
    const path = '章节/第一章.md';
    vi.mocked(readDocument).mockResolvedValue({
      kind: 'ok', path, content: '开篇，密信内容在这里。', fingerprint: 'body-v2', truncated: false,
    });
    useDocumentsStore.getState().openDocument({
      documentId: 'review-d1', path, content: '旧章节内容', fingerprint: 'body-v1',
    });
    useDocumentsStore.getState().updateDraft('review-d1', '作者未保存的修改');
    useLayoutStore.getState().openDock();
    renderShell();

    await act(async () => {
      await useTreeStore.getState().load('alpha');
    });
    await act(async () => {
      useDocumentsStore.getState().requestOpenPath(path, {
        start: 3, end: 7, quote: '密信内容', expectedFingerprint: 'body-v2',
      });
    });

    await waitFor(() => {
      expect(useDocumentsStore.getDraft('review-d1')).toMatchObject({
        draft: '作者未保存的修改', baseContent: '旧章节内容', baseFingerprint: 'body-v1', dirty: true,
      });
      expect(screen.getByText('审稿证据对应的章节版本已变化，已打开当前文稿但未定位。')).toBeTruthy();
    });
    expect(useDocumentsStore.getState().editorSelectionRequest).toBeNull();
  });

  it('does not roll a clean document back when an older read returns after a save', async () => {
    const restoreRangeMeasurements = stubRangeMeasurements();
    try {
      const path = '章节/第一章.md';
      let resolveRead: (value: Awaited<ReturnType<typeof readDocument>>) => void = () => undefined;
      vi.mocked(readDocument).mockReturnValue(new Promise((resolve) => { resolveRead = resolve; }));
      useDocumentsStore.getState().openDocument({
        documentId: 'review-d1', path, content: '旧章节内容', fingerprint: 'body-v1',
      });
      useLayoutStore.getState().openDock();
      renderShell();

      await act(async () => {
        await useTreeStore.getState().load('alpha');
      });
      await act(async () => {
        useDocumentsStore.getState().requestOpenPath(path, {
          start: 0, end: 5, quote: '旧章节内容', expectedFingerprint: 'body-v1',
        });
      });
      await waitFor(() => expect(readDocument).toHaveBeenCalledTimes(1));

      act(() => {
        useDocumentsStore.getState().updateDraft('review-d1', '作者保存的新章节内容');
        useDocumentsStore.getState().markSaved('review-d1', 'body-v2');
      });
      await act(async () => {
        resolveRead({
          kind: 'ok', path, content: '旧章节内容', fingerprint: 'body-v1', truncated: false,
        });
      });

      await waitFor(() => {
        expect(useDocumentsStore.getDraft('review-d1')).toMatchObject({
          draft: '作者保存的新章节内容',
          baseContent: '作者保存的新章节内容',
          baseFingerprint: 'body-v2',
          dirty: false,
        });
      });
      expect(useDocumentsStore.getState().editorSelectionRequest).toBeNull();
      expect(mountedEditor().state.doc.toString()).toBe('作者保存的新章节内容');
    } finally {
      restoreRangeMeasurements();
    }
  });

  it('consumes a cross-workspace path and evidence selection queued before the dock mounts', async () => {
    const restoreRangeMeasurements = stubRangeMeasurements();
    const path = '章节/第一章.md';
    const body = '开篇，密信内容在这里。';
    vi.mocked(readDocument).mockResolvedValue({
      kind: 'ok', path, content: body, fingerprint: 'body-v2', truncated: false,
    });
    renderShell();

    await act(async () => {
      await useTreeStore.getState().load('alpha');
    });
    try {
      act(() => {
        // Story/Timeline callers can queue a path before React mounts the lazy dock.
        useDocumentsStore.getState().requestOpenPath(path, {
          start: 3, end: 7, quote: '密信内容', expectedFingerprint: 'body-v2',
        });
      });
      expect(useDocumentsStore.getState().openRequest?.path).toBe(path);

      act(() => useLayoutStore.getState().openDock());

      await waitFor(() => {
        expect(useDocumentsStore.getState().openRequest).toBeNull();
        expect(useDocumentsStore.getDraft('review-d1')).toMatchObject({
          draft: body, baseContent: body, baseFingerprint: 'body-v2', dirty: false,
        });
        expect(mountedEditor().state.selection.main).toMatchObject({ anchor: 3, head: 7 });
      });
      expect(useDocumentsStore.getDraft('review-d1')?.draft).toBe(body);
    } finally {
      restoreRangeMeasurements();
    }
  });

  it('starts with the document dock collapsed', () => {
    renderShell();
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('uses the Figma surface background and window radius for the conversation workspace', () => {
    renderShell();
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    expect(conversation.className).toContain('bg-surface');
    expect(conversation.className).toContain('rounded-window');
  });

  it('opens the dock from the conversation header', () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
  });

  it('opens the documents navigation as a single full-screen workspace', () => {
    renderShell();

    const workspaceNav = screen.getByRole('navigation', { name: '项目内容' });
    const graphButton = within(workspaceNav).getByRole('button', { name: '图谱' });
    fireEvent.click(graphButton);
    expect(graphButton.getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(within(workspaceNav).getByRole('button', { name: '文稿' }));

    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '当前任务对话' })).toBeNull();
    expect(screen.queryByRole('separator', { name: '调整文稿工作区宽度' })).toBeNull();
    expect(within(workspaceNav).getByRole('button', { name: '文稿' }).getAttribute('aria-pressed')).toBe('true');
    expect(graphButton.getAttribute('aria-pressed')).toBe('false');
  });

  it('moves story and delivery into the left navigation while preserving both document entries', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '续写第八章', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });

    const workspaceNav = screen.getByRole('navigation', { name: '项目内容' });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    const storyButton = within(workspaceNav).getByRole('button', { name: '故事资料' });
    const deliveryButton = within(workspaceNav).getByRole('button', { name: '交付' });

    expect(within(conversation).queryByRole('button', { name: '故事资料' })).toBeNull();
    expect(within(conversation).queryByRole('button', { name: '交付' })).toBeNull();
    expect(within(conversation).getByRole('button', { name: '打开文稿' })).toBeTruthy();
    // 首屏 101 把「文稿」也收进「项目内容」四格，跟故事资料/图谱/交付 并列。
    expect(within(workspaceNav).getByRole('button', { name: '文稿' })).toBeTruthy();

    fireEvent.click(storyButton);
    expect(storyButton.getAttribute('aria-pressed')).toBe('true');
    expect(await screen.findByTestId('story-workspace-content')).toBeTruthy();

    fireEvent.click(deliveryButton);
    expect(deliveryButton.getAttribute('aria-pressed')).toBe('true');
    expect(await screen.findByTestId('delivery-workspace-content')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /续写第八章/ }));
    await waitFor(() => expect(storyButton.getAttribute('aria-pressed')).toBe('false'));
    expect(deliveryButton.getAttribute('aria-pressed')).toBe('false');
    expect(screen.queryByTestId('delivery-workspace-content')).toBeNull();

    fireEvent.click(within(workspaceNav).getByRole('button', { name: '文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
  });

  it('closes the narrow drawer after choosing story or delivery and shows the chosen workspace', () => {
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(390, 844);
      useLayoutStore.getState().setSidebarCollapsed(true);
    });
    renderShell({
      tasks: [{ id: 's1', title: '续写第八章', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });

    fireEvent.click(screen.getByRole('button', { name: '展开任务侧栏' }));
    expect(useLayoutStore.getState().sidebarIsDrawer).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '故事资料' }));

    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);
    expect(screen.getByTestId('story-workspace-content')).toBeTruthy();
  });

  it('从全屏文稿查故事资料时保留正文并排、草稿和原文稿宽度', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '章节/第一章.md',
      content: '原文内容',
      fingerprint: 'f1',
    });
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(700);
    useLayoutStore.getState().toggleDockMaximized();
    renderShell();

    const view = mountedEditor();
    view.dispatch({
      changes: { from: 0, to: view.state.doc.length, insert: '未保存正文' },
      selection: { anchor: 3, head: 5 },
    });
    view.scrollDOM.scrollTop = 180;
    fireEvent.scroll(view.scrollDOM);
    fireEvent.click(screen.getByRole('button', { name: '故事资料' }));

    expect(useLayoutStore.getState().mode).toBe('split');
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
    expect(await screen.findByTestId('story-workspace-content')).toBeTruthy();
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(useDocumentsStore.getDraft('d1')?.draft).toBe('未保存正文');
    expect(useDocumentsStore.getDraft('d1')?.dirty).toBe(true);

    const workspaceNav = screen.getByRole('navigation', { name: '项目内容' });
    fireEvent.click(within(workspaceNav).getByRole('button', { name: '文稿' }));
    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(mountedEditor().state.doc.toString()).toBe('未保存正文');
  });

  it('keeps the draft when the dock collapses and reopens (collapse is not close)', () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '章节/第一章.md',
      content: '原文',
      fingerprint: 'f1',
    });
    renderShell();

    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    const view = mountedEditor();
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: '写到一半的正文' } });

    fireEvent.click(screen.getByRole('button', { name: '收起文稿工作区' }));
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(mountedEditor().state.doc.toString()).toBe('写到一半的正文');
    expect(useDocumentsStore.getDraft('d1')?.dirty).toBe(true);
  });

  it('resizes the dock from the keyboard on the separator', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(700);
    renderShell();

    const separator = screen.getByRole('separator', { name: '调整文稿工作区宽度' });
    expect(separator.getAttribute('tabindex')).toBe('0');
    expect(separator.getAttribute('aria-valuenow')).toBe('700');

    fireEvent.keyDown(separator, { key: 'ArrowLeft' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(740);
    fireEvent.keyDown(separator, { key: 'ArrowRight' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
    fireEvent.keyDown(separator, { key: 'End' });
    // The widest dock is what the panes have left after the rail and the conversation
    // minimum — not the window minus the conversation.
    expect(useLayoutStore.getState().dockWidthPx).toBe(1600 - 240 - 24 - 360);
  });

  it('follows the separator’s geometry when the writing side is on the left', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(700);
    useLayoutStore.getState().setDockSide('left');
    renderShell();

    const separator = screen.getByRole('separator', { name: '调整文稿工作区宽度' });
    // 靠左时向右拉才是变宽（靠右时正好相反）；Home / End 仍然是“最窄 / 最宽”。
    fireEvent.keyDown(separator, { key: 'ArrowRight' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(740);
    fireEvent.keyDown(separator, { key: 'ArrowLeft' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
    fireEvent.keyDown(separator, { key: 'Home' });
    expect(useLayoutStore.getState().dockWidthPx).toBe(LAYOUT.dockMinPx);
  });

  it('draws the dock on the side the author picked, without moving the separator off it', () => {
    useLayoutStore.getState().openDock();
    renderShell();

    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    const rightDock = screen.getByRole('region', { name: '文稿工作区' });
    // 默认靠右：会话在前、文稿在后。
    expect(conversation.compareDocumentPosition(rightDock) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '文稿栏停靠方向' }));
    expect(useLayoutStore.getState().dockSide).toBe('left');

    const leftDock = screen.getByRole('region', { name: '文稿工作区' });
    expect(leftDock.compareDocumentPosition(conversation) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('greys the dock-side control without adding explanatory text while only one pane is on screen', async () => {
    useLayoutStore.getState().openDock();
    renderShell();

    const control = await screen.findByRole('button', { name: '文稿栏停靠方向' }) as HTMLButtonElement;
    expect(control.disabled).toBe(false);
    expect(control.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(screen.getByRole('button', { name: '放大' }));
    const locked = await screen.findByRole('button', { name: '文稿栏停靠方向' }) as HTMLButtonElement;
    expect(locked.disabled).toBe(true);
    expect(locked.parentElement?.title).toContain('停靠方向等返回任务后再改');
    expect(screen.queryByTestId('dock-side-locked')).toBeNull();
  });

  it('maximizes and returns without losing the chosen width', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(700);
    renderShell();

    fireEvent.click(screen.getByRole('button', { name: '放大' }));
    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(screen.getByRole('button', { name: '返回任务' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '返回任务' }));
    expect(useLayoutStore.getState().mode).toBe('split');
    expect(useLayoutStore.getState().dockWidthPx).toBe(700);
  });

  it('switches to a single pane instead of squeezing four columns', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(700, 900);
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('single-pane');
    const switcher = screen.getByRole('navigation', { name: '工作面切换' });
    expect(switcher).toBeTruthy();

    // Figma 203：底栏里的分段控件是 对话 / 文稿（不再是浮着的小药丸）。
    fireEvent.click(within(switcher).getByRole('tab', { name: '对话' }));
    expect(useLayoutStore.getState().pane).toBe('task');
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();

    fireEvent.click(within(switcher).getByRole('tab', { name: '文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
  });

  it('does not steal focus or auto-open when agent activity arrives', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '续写第八章', updatedAtLabel: '2026-09-20 11:00' }],
      selectedTaskId: 's1',
    });
    const composer = await screen.findByLabelText('创作要求');
    act(() => composer.focus());
    expect(document.activeElement).toBe(composer);

    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 1,
        type: 'assistant_message_delta',
        turn_id: 't1',
        // 真契约的键（后端发 text_delta）：这条用例本来就是「文本要真的在屏幕上」，
        // 键写错时它替界面的 bug 作保。
        payload: { text_delta: '我读到第三章有一个伏笔没有回收。' },
      });
    });

    // §3.2: the arriving text is on screen, and it moved neither the caret nor the
    // layout. Asserting the render too keeps this from passing on an empty timeline.
    expect(screen.getByText(/伏笔没有回收/)).toBeTruthy();
    expect(document.activeElement).toBe(composer);
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('keeps the unsent composer text while switching the active multi-target task', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '继续写作', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });

    const composer = await screen.findByLabelText('创作要求');
    fireEvent.change(composer, { target: { value: '还没提交的段落线索' } });
    // 「多目标任务」收进了页头的「更多」菜单（Figma 101/102 页头只有 文稿 与 ⋯）。
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '多目标任务' }));
    const selector = await screen.findByRole('combobox', { name: '选择多目标任务' });
    await waitFor(() => expect(selector.querySelectorAll('option')).toHaveLength(2));
    fireEvent.change(selector, { target: { value: 'long-2' } });

    expect((composer as HTMLTextAreaElement).value).toBe('还没提交的段落线索');
    expect(useAgentStore.getState().drafts.s1).toBe('还没提交的段落线索');
  });

  it('shows exactly one face in single-pane mode', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(700, 900);
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('single-pane');
    // Rendering both let the dock's fixed width push the conversation off screen.
    const dockVisible = Boolean(screen.queryByRole('region', { name: '文稿工作区' }));
    const taskVisible = Boolean(screen.queryByRole('region', { name: '当前任务对话' }));
    expect(dockVisible && taskVisible).toBe(false);
    expect(dockVisible || taskVisible).toBe(true);
  });

  it('shows both faces side by side when there is room to split', () => {
    useLayoutStore.getState().openDock();
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('split');
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.getByRole('region', { name: '当前任务对话' })).toBeTruthy();
    expect(screen.getByRole('separator', { name: '调整文稿工作区宽度' })).toBeTruthy();
  });

  it('shows only the dock when maximized', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().toggleDockMaximized();
    renderShell();

    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '当前任务对话' })).toBeNull();
    expect(screen.queryByRole('separator')).toBeNull();
  });

  it('lets the conversation shrink instead of forcing the page wider', () => {
    // §3.2 的 360px 对话下限由 store 保证：split 时 `clampDockWidth` 把文稿最宽压到「余量 − 360」
    // （state/layout.test.ts 里那条 dock 判据守着）。section 上再挂一道硬 `min-w-[360px]` 是第二份真相，
    // 而单面模式下窗口可能只有 390px —— 那道硬下限正是 F01 量到的 6px 页面级横溢的来源。
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setDockWidth(1240);
    renderShell();
    const workspace = screen.getByRole('region', { name: '当前任务对话' });
    expect(workspace.className).toContain('min-w-0');
    expect(workspace.className).not.toContain('min-w-[360px]');
  });
});

describe('F06 第 1 片：弹层要像弹层，抽屉选中后要let作者看正文', () => {
  const aTask = [{ id: 's1', title: '续写第八章', updatedAtLabel: '刚刚' }];

  it('设置是一整块工作面：打开时焦点进去、Esc 关掉并回到打开它的控件', async () => {
    renderShell({ tasks: aTask });
    const opener = screen.getByRole('button', { name: '设置' });
    opener.focus();
    fireEvent.click(opener);

    const page = await screen.findByTestId('settings-page');
    // 它不是弹层了：不再报 aria-modal，但焦点还是得进去。
    expect(page.getAttribute('aria-modal')).toBeNull();
    expect(page.contains(document.activeElement)).toBe(true);

    fireEvent.keyDown(window, { key: 'Escape' });
    // B06 步骤 3 改了这里的契约：关掉只是**收起展示**，面板实例与表单留着（hidden + inert）。
    const paneAfterEscape = screen.getByTestId('settings-pane');
    expect(paneAfterEscape.hasAttribute('hidden')).toBe(true);
    expect(paneAfterEscape.hasAttribute('inert')).toBe(true);
    // 关掉之后焦点回到原处，而不是掉回 body —— 否则键盘作者要从头 Tab 一遍。
    expect(document.activeElement).toBe(opener);
  });

  it('设置页自己带出口，点面板里面不会误关', async () => {
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    const page = await screen.findByTestId('settings-page');

    fireEvent.click(page);
    expect(await screen.findByTestId('settings-page')).toBeTruthy();

    fireEvent.click(within(page).getByRole('button', { name: '返回工作区' }));
    expect(screen.getByTestId('settings-pane').hasAttribute('hidden')).toBe(true);
  });

  it('手机打开设置会收起抽屉，返回时焦点落在收起后的设置入口', async () => {
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(390, 844);
      useLayoutStore.getState().setSidebarCollapsed(true);
    });
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '展开任务侧栏' }));
    screen.getByRole('button', { name: '设置' }).focus();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(document.activeElement).toBe(screen.getByRole('button', { name: '设置' }));
  });

  it('手机从放大文稿进入设置后切到任务面，保留打开的文稿', async () => {
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(390, 844);
      useLayoutStore.getState().openDock();
      useLayoutStore.getState().toggleDockMaximized();
    });
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    expect(useLayoutStore.getState().pane).toBe('task');
    expect(useLayoutStore.getState().dockOpen).toBe(true);
    expect(useLayoutStore.getState().dockMaximized).toBe(false);
  });

  it('设置与版本管理互斥：从版本点设置，版本页让出中栏', async () => {
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '版本管理' }));
    expect(await screen.findByTestId('version-pane')).toBeTruthy();
    expect(screen.getByRole('button', { name: '版本管理' }).getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');

    expect(screen.queryByTestId('version-pane')).toBeNull();
    expect(screen.getByTestId('settings-pane').hasAttribute('hidden')).toBe(false);
    expect(screen.getByRole('button', { name: '版本管理' }).getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByRole('button', { name: '设置' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('设置与版本管理互斥：从设置点版本，设置只是收起、表单实例还在', async () => {
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');

    fireEvent.click(screen.getByRole('button', { name: '版本管理' }));
    expect(await screen.findByTestId('version-pane')).toBeTruthy();

    const settingsPane = screen.getByTestId('settings-pane');
    expect(settingsPane.hasAttribute('hidden')).toBe(true);
    expect(screen.getByRole('button', { name: '设置' }).getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByRole('button', { name: '版本管理' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('打开版本管理先收起文稿栏：历史拿整块中栏，草稿不丢', async () => {
    act(() => {
      useLayoutStore.getState().setViewport(1512, 950);
      useLayoutStore.getState().openDock();
    });
    expect(useLayoutStore.getState().dockOpen).toBe(true);
    renderShell({ tasks: aTask });

    fireEvent.click(screen.getByRole('button', { name: '版本管理' }));
    await screen.findByTestId('version-pane');

    expect(useLayoutStore.getState().dockOpen).toBe(false);
    expect(useLayoutStore.getState().mode).toBe('task-only');
  });

  it('设置与文稿并排只在放得下时保留：1280 让文稿栏退场，1600 保留', async () => {
    act(() => {
      useLayoutStore.getState().setViewport(1280, 900);
      useLayoutStore.getState().openDock();
    });
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    expect(useLayoutStore.getState().dockOpen).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: '返回工作区' }));
    act(() => {
      useLayoutStore.getState().setViewport(1600, 950);
      useLayoutStore.getState().openDock();
    });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    expect(useLayoutStore.getState().dockOpen).toBe(true);
  });

  it('任务更多菜单支持方向键和 Escape，关闭后焦点回到入口', async () => {
    renderShell({ tasks: aTask, selectedTaskId: 's1' });
    const trigger = screen.getByRole('button', { name: '更多' });
    fireEvent.click(trigger);
    const menu = screen.getByRole('menu', { name: '更多' });
    const items = within(menu).getAllByRole('menuitem');
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(items[0], { key: 'ArrowDown' });
    expect(document.activeElement).toBe(items[1]);
    fireEvent.keyDown(items[1], { key: 'Escape' });
    expect(screen.queryByRole('menu', { name: '更多' })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('点击任务更多菜单外部会收起菜单', () => {
    renderShell({ tasks: aTask });
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole('menu', { name: '更多' })).toBeNull();
  });

  it('抽屉里选中一格之后抽屉收起，正文不被自己的列表盖住', () => {
    // F02 第 3 片把这条推给 F06，量具当时就记着："选中之后抽屉仍然盖在正文上"。
    // 窄屏上作者点任务是为了看这一格的回答，列表还压在回答上等于白点。
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(390, 844);
      useLayoutStore.getState().setSidebarCollapsed(true);
    });
    const onSelectTask = vi.fn();
    renderShell({ tasks: aTask, onSelectTask });

    fireEvent.click(screen.getByRole('button', { name: '展开任务侧栏' }));
    expect(useLayoutStore.getState().sidebarIsDrawer).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /续写第八章/ }));

    expect(onSelectTask).toHaveBeenCalledWith('s1');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);
  });

  it('宽屏（侧栏是常驻栏）选任务不该把侧栏收起来', () => {
    // 对照：这条不许被上一刀顺手做坏 —— 常驻栏收起是作者自己的决定，不是选任务的副作用。
    act(() => {
      useLayoutStore.getState().hydrate();
      useLayoutStore.getState().setViewport(1440, 900);
      useLayoutStore.getState().setSidebarCollapsed(false);
    });
    const onSelectTask = vi.fn();
    renderShell({ tasks: aTask, onSelectTask });
    fireEvent.click(screen.getByRole('button', { name: /续写第八章/ }));
    expect(onSelectTask).toHaveBeenCalledWith('s1');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false);
  });
});

describe('B06：蓝图入口与工作位置提示', () => {
  it('opens the blueprint face from settings instead of leaving settings covering it', async () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    expect(screen.getByTestId('settings-page')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '蓝图' }));

    // 设置只是被收起来了（实例留着），蓝图面真的显示出来。
    expect(screen.getByTestId('settings-pane').hasAttribute('hidden')).toBe(true);
    expect(await screen.findByRole('heading', { name: '全书蓝图' })).toBeTruthy();
  });

  it('records the location hint as ids only, and leaves the document pane arrangement alone', async () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '蓝图' }));
    await screen.findByRole('heading', { name: '全书蓝图' });

    const hint = readWorkspaceLocation();
    expect(hint).toMatchObject({
      projectId: 'alpha',
      section: 'blueprint',
      blueprintScopeKey: 'book',
    });
    // 恢复提示不包含正文/hash：只存身份。
    expect(Object.keys(hint ?? {}).sort()).toEqual([
      'blueprintScopeKey', 'projectId', 'section', 'sessionId', 'v',
    ]);
  });

  it('restores the blueprint section from a valid hint when the shell mounts', async () => {
    renderShell({ initialSection: 'blueprint' });

    expect(await screen.findByRole('heading', { name: '全书蓝图' })).toBeTruthy();
  });

  it('never lets a late hint override the section the author just picked', async () => {
    const props = {
      config,
      projectId: 'alpha',
      tasks: [],
      selectedTaskId: null,
      searchValue: '',
      onSearchChange: vi.fn(),
      onSelectTask: vi.fn(),
      onNewTask: vi.fn(),
    };
    const view = render(<ProjectShell {...props} initialSection={null} />);

    fireEvent.click(screen.getByRole('button', { name: '交付' }));
    expect(await screen.findByTestId('delivery-workspace-content')).toBeTruthy();

    view.rerender(<ProjectShell {...props} initialSection="blueprint" />);

    expect(await screen.findByTestId('delivery-workspace-content')).toBeTruthy();
    expect(screen.queryByRole('heading', { name: '全书蓝图' })).toBeNull();
  });
  it('turns a manuscript-side action into a composer prefill instead of sending it', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '章节/1.md',
      content: '正文',
      fingerprint: 'f1',
    });
    useLayoutStore.getState().openDock();
    renderShell();

    fireEvent.click(await screen.findByRole('button', { name: '讨论本章' }));

    expect(useAgentStore.getState().composerRequest?.text).toContain('章 ch-1');
    const box = (await screen.findByRole('textbox', { name: '创作要求' })) as HTMLTextAreaElement;
    expect(box.value).toContain('讨论《第一章》');
    // 预填不是发送：待发快照还是空的，作者自己决定按不按发送。
    expect(useAgentStore.getState().pending).toEqual({});
  });
});

describe('B06 步骤 3：设置藏起来但实例留着，脏设置切项目要作者明确表态', () => {
  it('workspace 切换只是把设置收起来，不把作者写的表单扔掉', async () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    fireEvent.click(screen.getByRole('button', { name: '项目' }));
    const name = (await screen.findByRole('textbox', { name: '项目名字' })) as HTMLInputElement;
    fireEvent.change(name, { target: { value: '改到一半的名字' } });

    fireEvent.click(screen.getByRole('button', { name: '故事资料' }));

    const pane = screen.getByTestId('settings-pane');
    expect(pane.hasAttribute('hidden')).toBe(true);
    // inert：藏起来的面板不许再吃 Tab 与快捷键。
    expect(pane.hasAttribute('inert')).toBe(true);
    // 与此同时真正被选中的那个工作面要露出来。
    expect(screen.getByTestId('story-workspace-content')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    expect(pane.hasAttribute('hidden')).toBe(false);
    expect(pane.hasAttribute('inert')).toBe(false);
    expect((screen.getByRole('textbox', { name: '项目名字' }) as HTMLInputElement).value).toBe('改到一半的名字');
  });

  it('脏设置拦下项目切换，作者说「放弃」之后才真的切', async () => {
    const onSwitchProject = vi.fn();
    renderShell({ onSwitchProject });
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    fireEvent.click(screen.getByRole('button', { name: '项目' }));
    fireEvent.change(await screen.findByRole('textbox', { name: '项目名字' }), {
      target: { value: '改到一半的名字' },
    });

    fireEvent.click(screen.getByRole('button', { name: '切换项目' }));
    await chooseProject('Beta 计划');

    // 明确留在：一个请求都没发出去，设置面重新显示出来让作者保存。
    expect(onSwitchProject).not.toHaveBeenCalled();
    expect(screen.getByTestId('settings-switch-prompt')).toBeTruthy();
    expect(readWorkspaceLocation()).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '留在设置' }));
    expect(screen.queryByTestId('settings-switch-prompt')).toBeNull();
    expect(screen.getByTestId('settings-pane').hasAttribute('hidden')).toBe(false);

    // 再来一次，这回明确放弃：表单回到服务端那一版，然后才切。
    fireEvent.click(screen.getByRole('button', { name: '切换项目' }));
    await chooseProject('Beta 计划');
    fireEvent.click(screen.getByRole('button', { name: '放弃改动并切换' }));

    expect(onSwitchProject).toHaveBeenCalledWith('beta');
    expect((screen.getByRole('textbox', { name: '项目名字' }) as HTMLInputElement).value).toBe('灯塔计划');
  });

  it('关闭项目切换器后把焦点还给打开它的按钮', async () => {
    renderShell({ onSwitchProject: vi.fn() });
    const trigger = screen.getByRole('button', { name: '切换项目' });
    trigger.focus();
    fireEvent.click(trigger);
    const switcher = await screen.findByTestId('project-switcher');
    fireEvent.click(await within(switcher).findByRole('button', { name: '关闭' }));

    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });
});

/**
 * 2026-11-22 审计 P2-3：没有 `<main>` 地标，也没有跳过链接。
 *
 * 键盘作者原本要先过 15 个侧栏控件才到正文；读屏用户也没有"主要内容"可跳。
 */
describe('ProjectShell · 地标与跳过导航', () => {
  it('有唯一的 main 地标，且跳过链接指向它', () => {
    renderShell();
    const mains = document.querySelectorAll('main');
    expect(mains).toHaveLength(1);
    expect(mains[0].id).toBe('workspace-main');
    const skip = screen.getByRole('link', { name: '跳到正文' });
    expect(skip.getAttribute('href')).toBe('#workspace-main');
  });

  it('main 里装的是工作面，不是侧栏', () => {
    renderShell();
    const main = document.querySelector('main')!;
    expect(main.contains(document.querySelector('aside[aria-label="项目与创作任务"]'))).toBe(false);
  });
});

/**
 * 2026-11-22 审计 P2-9：`document.title` 从不更新。
 *
 * 多标签的作者分不清哪个窗口是哪一章 —— 标题一直是应用名。
 */
describe('ProjectShell · 标签页标题', () => {
  it('选中任务后标题是「任务 · 作品 · 应用名」', () => {
    renderShell({
      projectName: '夜航船',
      tasks: [{ id: 'task-1', title: '第一章 夜航', updatedAtLabel: '刚刚', attention: null, archived: false }],
      selectedTaskId: 'task-1',
    });
    expect(document.title).toBe('第一章 夜航 · 夜航船 · StoryIDE');
  });

  it('没有选中任务时标题退回「作品 · 应用名」', () => {
    renderShell({ projectName: '夜航船', tasks: [], selectedTaskId: null });
    expect(document.title).toBe('夜航船 · StoryIDE');
  });

  it('作品名缺失时不留空段', () => {
    renderShell({ tasks: [], selectedTaskId: null });
    expect(document.title).toBe('StoryIDE');
  });

  it('切到图谱/蓝图/交付时标题带上工作面', () => {
    renderShell({ projectName: '夜航船', tasks: [], selectedTaskId: null });
    expect(document.title).toBe('夜航船 · StoryIDE');

    for (const [label, expected] of [
      ['图谱', '图谱 · 夜航船 · StoryIDE'],
      ['蓝图', '蓝图 · 夜航船 · StoryIDE'],
      ['交付', '交付 · 夜航船 · StoryIDE'],
      ['故事资料', '故事资料 · 夜航船 · StoryIDE'],
    ] as const) {
      fireEvent.click(screen.getByRole('button', { name: label }));
      expect(document.title, `切到「${label}」后标题没带工作面`).toBe(expected);
    }

    // 回任务面时不重复写「任务」。
    fireEvent.click(screen.getByRole('button', { name: '首页' }));
    expect(document.title).toBe('夜航船 · StoryIDE');
  });
});
