import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { EditorView } from '@codemirror/view';
import { forgetEditorState } from '../components/editor/editorStateCache';
import { ProjectShell } from './ProjectShell';
import { createSession, fetchTimeline, sendMessage, streamAgentEvents } from '../services/agent';
import { useLayoutStore } from '../state/layout';
import { LAYOUT } from '../domain/layout';
import { useDocumentsStore } from '../state/documents';
import { readWorkspaceLocation } from '../state/workspaceLocation';
import { useAgentStore } from '../state/agent';
import { usePlotNavigation } from '../features/plotNavigation';
import { useChildInspectorStore } from '../state/childInspector';
import { useDraftReviewStore } from '../state/draftReview';
import { useDeliveryStore } from '../state/delivery';
import { useBlueprintStore } from '../features/blueprint/state';
import {
  acknowledgeDirty, closeSection, isSectionDirty, openSection, setLeavePrompt,
} from '../features/story/material-editing/materialEditCoordinator';
import { useTreeStore } from '../state/tree';
import { readDocument } from '../services/documents';
import { recoveryStore } from '../services/recovery';
import type { AppConfig } from '../services/config';
import { fetchReadiness } from '../features/onboarding/service';
import { fetchPendingCanonProposals, fetchPendingProposals } from '../services/version';
import { fetchBlueprintCurrent, fetchBlueprintDraft } from '../features/blueprint/services';
import { fetchSimulationRoom, fetchSimulationRooms, fetchSimulationEvents } from '../services/simulations';
import {
  fetchNotifications,
  markNotificationRead,
} from '../services/notifications';

vi.mock('../features/onboarding/service', () => ({ fetchReadiness: vi.fn() }));

// An uncontrolled revision makes a remount observable, independent of draft API calls.
vi.mock('../features/agent/DraftReviewPanel', () => ({
  DraftReviewPanel: () => <textarea aria-label="正文修订" />,
}));

// Real group-room REST calls are limited to mocked responses here; the browser
// gate covers the real backend. Empty defaults also keep unrelated shell tests offline.
vi.mock('../services/simulations', async () => ({
  ...(await vi.importActual<typeof import('../services/simulations')>('../services/simulations')),
  fetchSimulationRooms: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', rooms: [] } })),
  fetchSimulationRoom: vi.fn(async () => ({ kind: 'failed', detail: 'not mocked' })),
  fetchSimulationEvents: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', group_id: 'room-1', events: [] } })),
  fetchCustomAgents: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', agents: [] } })),
}));

vi.mock('../services/notifications', () => ({
  fetchNotifications: vi.fn(async () => ({
    kind: 'ok', notifications: [], unreadCount: 0, nextCursor: null, hasMore: false,
  })),
  markNotificationRead: vi.fn(async () => ({ kind: 'ok' })),
  markAllNotificationsRead: vi.fn(async () => ({ kind: 'ok' })),
  dismissNotification: vi.fn(async () => ({ kind: 'ok' })),
}));

// The shell owns the Agent connection (T14). Without this the layout cases below
// would race real fetch attempts and reconnect timers.
vi.mock('../services/agent', async () => ({
  ...(await vi.importActual<typeof import('../services/agent')>('../services/agent')),
  fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
  fetchChildTranscript: vi.fn(async () => ({ child_run_id: 'child', complete: true, steps: [], entry_count: 0 })),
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
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [], options: [] })),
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

vi.mock('../services/version', () => ({
  fetchChapterRevisions: vi.fn(async () => ({ kind: 'ok', revisions: [] })),
  fetchChapterRevision: vi.fn(async () => ({ kind: 'not-found' })),
  fetchPendingProposals: vi.fn(async () => ({ kind: 'ok', proposals: [] })),
  fetchPendingCanonProposals: vi.fn(async () => ({ kind: 'ok', proposals: [] })),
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
  fetchChapterSettlement: vi.fn(async () => ({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      chapter_id: 'ch_1',
      effective_settlement: null,
      latest_settlement: null,
      history: [],
    },
  })),
  runChapterSettlement: vi.fn(),
  saveAuthorSettlement: vi.fn(),
  fetchLatestSeamReview: vi.fn(async () => ({ kind: 'ok', value: { seam_review: null } })),
  runChapterSeamReview: vi.fn(),
  waiveSeamFinding: vi.fn(),
  fetchLatestBlindReader: vi.fn(async () => ({ kind: 'ok', value: { blind_reader: null } })),
  runChapterBlindReader: vi.fn(),
  fetchObservationDigest: vi.fn(async () => ({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      drafting_cadence_mode: 'single_polish',
      pending_settlement_chapter_count: 0,
      pending_settlement_chapter_ids: [],
      unwaived_observation_count: 0,
      unwaived_observation_counts: { seam: 0, style: 0, blind_reader: 0 },
      pending_canon_proposal_count: 0,
      blocking_review_prompt: true,
      actions: ['run_settlements_batch'],
    },
  })),
  runObservationDigestSettlements: vi.fn(),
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
  fetchBlueprintOutline: vi.fn(async () => ({
    kind: 'ok', value: { items: [], next_cursor: null, has_more: false },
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
  fetchBlueprintDraft: vi.fn(async () => ({
    kind: 'ok', value: { content: { kind: 'book', premise: '新前提' } },
  })),
  adoptBlueprintDraft: vi.fn(async () => ({ kind: 'ok', value: {} })),
  rejectBlueprintProposal: vi.fn(async () => ({ kind: 'ok', value: {} })),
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

function deferred<T>() {
  let resolve!: (value: T | PromiseLike<T>) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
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

beforeEach(async () => {
  vi.clearAllMocks();
  vi.mocked(fetchReadiness).mockImplementation(async id => ({ project_id: id, scope: `shell:${id}`, exists: true, is_implicit: false, name: id, eligible: false, saved_chapter_path: null }));
  localStorage.clear();
  sessionStorage.clear();
  // Recovery records survive both Web Storage and the document store reset.
  await recoveryStore.remove('alpha', 'review-d1');
  forgetEditorState('review-d1');
  useLayoutStore.getState().reset();
  useDocumentsStore.getState().reset();
  useAgentStore.getState().reset();
  useDeliveryStore.getState().reset();
  useBlueprintStore.getState().reset();
  useTreeStore.setState({ projectId: null, tree: null, status: 'idle', selectedPath: null });
  useLayoutStore.getState().setProject('alpha');
  useLayoutStore.getState().setViewport(1600, 1000);
});

describe('ProjectShell', () => {
  it('旧版服务返回技术说明时也要先提醒作者保存文稿', async () => {
    renderShell({ config: { ...config, codeStale: true, codeStaleDetail: '后端源码在进程启动之后改过。' } });
    const notice = await screen.findByTestId('code-stale-notice');
    expect(notice.textContent).toBe('有更新尚未生效。请先保存文稿，再重启写作服务。');
    const tabs = screen.getByRole('tablist', { name: '已打开的对话标签' });
    expect(tabs.compareDocumentPosition(notice) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  function clickDocumentsBeforeReadiness() {
    const readiness = deferred<Awaited<ReturnType<typeof fetchReadiness>>>();
    vi.mocked(fetchReadiness).mockReturnValueOnce(readiness.promise);
    const props = {
      config, projectId: 'alpha', projectConfigured: false, hasConfiguredProjects: true,
      tasks: [], selectedTaskId: null, searchValue: '', onSearchChange: vi.fn(), onAuthorNavigate: vi.fn(),
      onNewTask: vi.fn(), onSelectTask: vi.fn(),
    };
    const view = renderShell(props);
    fireEvent.click(within(screen.getByTestId('app-nav-rail')).getByRole('button', { name: '文稿' }));
    const resolve = async (exists: boolean) => {
      await act(async () => readiness.resolve({
        project_id: 'alpha', scope: 'shell:alpha', exists, is_implicit: !exists,
        name: exists ? '甲' : '', eligible: !exists, saved_chapter_path: null,
      }));
    };
    return { props, view, resolve, readiness };
  }

  it('opens an early documents request once when the existing project becomes ready', async () => {
    const { props, resolve } = clickDocumentsBeforeReadiness();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
    await resolve(true);
    expect(useLayoutStore.getState().mode).toBe('maximized');
    expect(await screen.findByRole('region', { name: '文稿工作区' }, { timeout: 5000 })).toBeTruthy();
    expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull();
    expect(props.onAuthorNavigate).toHaveBeenCalledTimes(1);
    expect(createSession).not.toHaveBeenCalled();
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('uses the loaded catalog for early documents without replaying when onboarding also resolves', async () => {
    const { props, view, resolve } = clickDocumentsBeforeReadiness();
    view.rerender(<ProjectShell {...props} projectConfigured />);
    expect(useLayoutStore.getState().mode).toBe('maximized');
    await resolve(true);
    expect(props.onAuthorNavigate).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull();
  });

  it('does not let early documents replace a newer navigation', async () => {
    const { resolve } = clickDocumentsBeforeReadiness();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await resolve(true);
    expect(await screen.findByTestId('settings-page', {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('keeps the start page when the author opens it after an early documents request', async () => {
    const { resolve } = clickDocumentsBeforeReadiness();
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide', {}, { timeout: 5000 });
    await resolve(true);
    expect(useLayoutStore.getState().mode).toBe('split');
    expect(screen.getByTestId('document-start-guide')).toBe(start);
  });

  it('drops early documents on a project switch', async () => {
    const { props, view, resolve } = clickDocumentsBeforeReadiness();
    view.rerender(<ProjectShell {...props} projectId="beta" projectConfigured />);
    await resolve(true);
    expect(useLayoutStore.getState().dockOpen).toBe(false);
    expect(screen.queryByRole('dialog', { name: '初始化砚叙' })).toBeNull();
  });

  it('guides early documents to setup when no project exists', async () => {
    const { resolve } = clickDocumentsBeforeReadiness();
    await resolve(false);
    expect(await screen.findByRole('dialog', { name: '初始化砚叙' })).toBeTruthy();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('offers retry for early documents if neither catalog nor onboarding confirms the project', async () => {
    const { readiness } = clickDocumentsBeforeReadiness();
    await act(async () => readiness.reject(new Error('作品状态暂不可用')));
    expect(await screen.findByRole('button', { name: '重新读取作品状态' })).toBeTruthy();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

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
  it('首页保留五个并列入口，从侧栏打开文稿手写不启动模型', async () => {
    renderShell();
    const starters = within(await screen.findByRole('region', { name: '创作起步提示' }));
    expect(starters.queryByRole('button', { name: '更多任务' })).toBeNull();
    for (const name of [/从这个点子开始/, /按蓝图写章节/, /审校并修订章节/, /核对全书资料/, /发起多角色推演/]) {
      expect(starters.getByRole('button', { name })).toBeTruthy();
    }
    fireEvent.click(within(screen.getByTestId('app-nav-rail')).getByRole('button', { name: '文稿' }));
    expect(await screen.findByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(createSession).not.toHaveBeenCalled();
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('首页起步卡片点一下会建对话并交给工作面，而不是把提示词留在输入区', async () => {
    const onSelectTask = vi.fn();
    renderShell({ onSelectTask });
    const card = await screen.findByRole('button', { name: '开始写作任务：按蓝图写章节' });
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
    const focusButton = screen
      .getAllByRole('button', { name: '专注写作' })
      .find((element) => element.closest('details') === null);
    if (!focusButton) throw new Error('toolbar focus button not found');
    fireEvent.click(focusButton);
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

  it('does not apply a late discard choice to the new project’s active material', async () => {
    const oldSection = { projectId: 'alpha', entityId: 'ent', sectionId: 'profile' };
    const newSection = { ...oldSection, projectId: 'beta' };
    const pending = deferred<'discard'>();
    const ask = vi.fn(() => pending.promise);
    const change = vi.fn();
    const shell = (projectId: string) => <ProjectShell config={config} projectId={projectId}
      tasks={[]} selectedTaskId={null} searchValue="" onSearchChange={vi.fn()}
      onSelectTask={vi.fn()} onNewTask={vi.fn()} onSwitchProject={change} />;
    const view = render(shell('alpha'));
    setLeavePrompt(ask);
    try {
      openSection(oldSection);
      acknowledgeDirty(oldSection, true);
      fireEvent.click(screen.getByRole('button', { name: '切换项目' }));
      await chooseProject('Beta 计划');
      expect(ask).toHaveBeenCalledWith('switch-project');
      closeSection(oldSection);
      view.rerender(shell('beta'));
      openSection(newSection);
      acknowledgeDirty(newSection, true);
      await act(async () => { pending.resolve('discard'); });
      expect(change).not.toHaveBeenCalled();
      expect(isSectionDirty(newSection)).toBe(true);
    } finally {
      closeSection(oldSection);
      closeSection(newSection);
      setLeavePrompt(null);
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

  it('uses seamless edge-to-edge hairline layout without outer gutters', () => {
    renderShell();
    const root = document.querySelector('[data-resizing]');
    expect(root?.classList.contains('gap-0')).toBe(true);
    expect(root?.classList.contains('bg-canvas')).toBe(true);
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

  function reviewRecovery() {
    return {
      kind: 'document' as const, projectId: 'alpha', documentId: 'review-d1', path: '章节/第一章.md',
      draft: '先前遗留的本机草稿', baseFingerprint: 'body-v1', savedAt: new Date().toISOString(),
    };
  }

  async function openReviewFromTree() {
    const path = '章节/第一章.md';
    vi.mocked(readDocument).mockResolvedValue({
      kind: 'ok', path, content: '旧章节内容', fingerprint: 'body-v1', truncated: false,
    });
    useLayoutStore.getState().openDock();
    renderShell();
    await act(async () => { await useTreeStore.getState().load('alpha'); });
    await act(async () => { useDocumentsStore.getState().requestOpenPath(path); });
  }

  it('restores a matching local draft on first open', async () => {
    const local = reviewRecovery();
    // The editor cache may still hold a different version from a previous mount.
    useDocumentsStore.getState().openDocument({
      documentId: local.documentId, path: local.path, content: '之前的编辑器正文', fingerprint: 'body-v0',
    });
    useLayoutStore.getState().openDock();
    const previous = renderShell();
    await screen.findByLabelText('文档正文', {}, { timeout: 5000 });
    previous.unmount();
    useDocumentsStore.getState().reset();
    await recoveryStore.save(local);
    await openReviewFromTree();
    await waitFor(() => expect(useDocumentsStore.getDraft(local.documentId)).toMatchObject({
      draft: local.draft, baseContent: '旧章节内容', baseFingerprint: 'body-v1', dirty: true,
    }));
    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
  });

  it('keeps a newer path selection when a read from the previous mount returns late', async () => {
    const local = reviewRecovery();
    const pending = deferred<Awaited<ReturnType<typeof readDocument>>>();
    vi.mocked(readDocument).mockReturnValueOnce(pending.promise);
    useLayoutStore.getState().openDock();
    const first = renderShell();
    await act(async () => { await useTreeStore.getState().load('alpha'); });
    await act(async () => { useDocumentsStore.getState().requestOpenPath(local.path); });
    await waitFor(() => expect(readDocument).toHaveBeenCalledWith('alpha', local.documentId));
    first.unmount();
    useDocumentsStore.getState().requestOpenPath('第二章.md', undefined, 'alpha');
    renderShell();
    await act(async () => pending.resolve({
      kind: 'ok', path: local.path, content: '已离开的章节', fingerprint: 'v1', truncated: false,
    }));
    expect(useDocumentsStore.getState().activeDocumentId).not.toBe(local.documentId);
  });

  it.each(['alpha', 'beta'])('keeps an outstanding document read scoped to its project after remount in %s', async (projectId) => {
    const local = reviewRecovery();
    const pending = deferred<Awaited<ReturnType<typeof readDocument>>>();
    vi.mocked(readDocument).mockReturnValueOnce(pending.promise);
    useLayoutStore.getState().openDock();
    const view = renderShell();
    await act(async () => { await useTreeStore.getState().load('alpha'); });
    await act(async () => { useDocumentsStore.getState().requestOpenPath(local.path); });
    await waitFor(() => expect(readDocument).toHaveBeenCalledWith('alpha', local.documentId));
    view.unmount();
    useLayoutStore.getState().setProject(projectId);
    useLayoutStore.getState().openDock();
    renderShell({ projectId });
    await act(async () => pending.resolve({
      kind: 'ok', path: local.path, content: '甲项目的章节', fingerprint: 'body-v1', truncated: false,
    }));
    if (projectId === 'alpha') {
      expect(useDocumentsStore.getDraft(local.documentId)).toMatchObject({ projectId, draft: '甲项目的章节' });
    } else {
      expect(useDocumentsStore.getState().openDocuments).toEqual([]);
      expect(useDocumentsStore.getState().activeDocumentId).toBeNull();
    }
  });

  it.each(['edit', 'save'])('ignores a delayed local recovery after an author %s', async (action) => {
    const local = reviewRecovery();
    const pending = deferred<typeof local>();
    const load = vi.spyOn(recoveryStore, 'load').mockReturnValueOnce(pending.promise);
    try {
      await openReviewFromTree();
      await waitFor(() => expect(load).toHaveBeenCalledWith('alpha', local.documentId));
      act(() => {
        useDocumentsStore.getState().updateDraft(local.documentId, '作者刚修改的内容');
        if (action === 'save') useDocumentsStore.getState().markSaved(local.documentId, 'body-v2');
      });
      await act(async () => pending.resolve(local));
      expect(useDocumentsStore.getDraft(local.documentId)).toMatchObject({
        draft: '作者刚修改的内容', dirty: action === 'edit', baseFingerprint: action === 'edit' ? 'body-v1' : 'body-v2',
      });
      expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
    } finally {
      load.mockRestore();
    }
  });

  it('preserves a dirty open draft and refuses to locate fresh evidence in it', async () => {
    const path = '章节/第一章.md';
    await recoveryStore.save(reviewRecovery());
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
    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
    expect(useDocumentsStore.getState().editorSelectionRequest).toBeNull();
  });

  it('does not roll a clean document back when an older read returns after a save', async () => {
    const restoreRangeMeasurements = stubRangeMeasurements();
    try {
      const path = '章节/第一章.md';
      await recoveryStore.save(reviewRecovery());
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

  it('uses the surface background for the seamless conversation workspace', () => {
    renderShell();
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    expect(conversation.className).toContain('bg-surface');
  });

  it('shows dual-rail on chat and collapses to single-rail on other pages', () => {
    renderShell();
    expect(screen.getByTestId('app-nav-rail')).toBeTruthy();
    expect(screen.getByTestId('conversation-panel')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '交付' }));
    expect(screen.getByTestId('app-nav-rail')).toBeTruthy();
    expect(screen.queryByTestId('conversation-panel')).toBeNull();
  });

  it('opens the dock from the conversation header', () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
  });

  it('opens the documents navigation as a single full-screen original document workspace', async () => {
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
    expect(screen.queryByTestId('document-start-guide')).toBeNull();
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    expect(screen.getByTestId('manuscript-paper')).toBeTruthy();
  });

  it('opens a page docked on the right only from the start page, leaving navigation full-width', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '续写第八章', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).queryByRole('tab', { name: '文稿' })).toBeNull();

    fireEvent.click(within(within(start).getByRole('navigation', { name: '在右侧打开' })).getByRole('button', { name: '故事资料' }));
    expect(await screen.findByTestId('story-workspace-content')).toBeTruthy();
    // 停靠页不再重复页面自己的标题行，Dock 标签已经说明这是故事资料。
    expect(screen.queryByRole('heading', { name: '故事资料' })).toBeNull();
    expect(screen.getByRole('tab', { name: '故事资料' }).getAttribute('aria-selected')).toBe('true');
    expect(within(tabs).queryByRole('tab', { name: '文稿' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '关闭故事资料' }));
    expect(screen.queryByTestId('docked-story')).toBeNull();
    expect(await screen.findByTestId('document-start-guide')).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');

    fireEvent.click(within(screen.getByTestId('document-start-guide')).getByRole('button', { name: '文稿' }));
    expect(screen.queryByTestId('document-start-guide')).toBeNull();
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');
  });

  it('opens 开始 from the right header and its 文稿 entry returns to the original document workspace', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    expect(within(start).queryByRole('button', { name: /新建文稿/ })).toBeNull();
    expect(within(start).queryByRole('button', { name: /浏览文稿目录/ })).toBeNull();
    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    expect(screen.queryByTestId('document-start-guide')).toBeNull();
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    expect(screen.getByTestId('manuscript-paper')).toBeTruthy();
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

    // On non-chat pages (delivery), the conversation column collapses to single-rail.
    // Switch back to 对话 first to pick a conversation task.
    fireEvent.click(within(workspaceNav).getByRole('button', { name: '对话' }));
    fireEvent.click(within(screen.getByTestId('conversation-panel')).getByRole('button', { name: /续写第八章/ }));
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

  it('keeps a maximized comparison wide while opening another tab from inside the dock', async () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().toggleDockMaximized();
    renderShell();
    fireEvent.click(await screen.findByRole('button', { name: '打开新标签' }, { timeout: 5000 }));
    fireEvent.click(screen.getByRole('menuitem', { name: '本章' }));
    expect(await screen.findByTestId('docked-context')).toBeTruthy();
    expect(useLayoutStore.getState().mode).toBe('maximized');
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

    await screen.findByLabelText('文档正文', {}, { timeout: 5000 });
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

  it('keeps the draft when the dock collapses and reopens (collapse is not close)', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '章节/第一章.md',
      content: '原文',
      fingerprint: 'f1',
    });
    renderShell();

    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    const view = mountedEditor();
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: '写到一半的正文' } });

    fireEvent.click(screen.getByRole('button', { name: '收起文稿工作区' }));
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    fireEvent.click(screen.getByRole('tab', { name: '文稿' }));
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
    // The widest dock is what the panes have left after the dual rail and the conversation
    // minimum (1600 - 156 navRail - 264 conversationPanel - 8 gutter - 360 conversationMin).
    expect(useLayoutStore.getState().dockWidthPx).toBe(1600 - 156 - 264 - 8 - 360);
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
    expect(locked.parentElement?.title).toContain('返回任务后可调整文稿栏的位置');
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

  it('hides the 对话/文稿 switcher on non-chat single-pane workspaces', () => {
    useLayoutStore.getState().openDock();
    useLayoutStore.getState().setViewport(700, 900);
    renderShell();
    expect(screen.getByRole('navigation', { name: '工作面切换' })).toBeTruthy();
    fireEvent.click(within(screen.getByRole('navigation', { name: '项目内容' })).getByRole('button', { name: '故事资料' }));
    expect(screen.queryByRole('navigation', { name: '工作面切换' })).toBeNull();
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

  it('keeps the unsent composer text while opening and closing the team collaboration popover', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '继续写作', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });

    const composer = await screen.findByLabelText('创作要求');
    fireEvent.change(composer, { target: { value: '还没提交的段落线索' } });
    const trigger = screen.getByRole('button', { name: /智能体团队协作/ });
    expect(trigger.getAttribute('aria-haspopup')).toBe('dialog');
    expect(trigger.getAttribute('aria-expanded')).toBe('false');

    fireEvent.click(trigger);
    const popover = await screen.findByTestId('team-collaboration-panel');
    expect(popover.getAttribute('role')).toBe('dialog');
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    // Popover is anchored in the header bar, not inside the reading column.
    expect(popover.closest('header')).not.toBeNull();

    // Closing via Escape returns focus to the trigger button.
    fireEvent.keyDown(popover, { key: 'Escape' });
    expect(screen.queryByTestId('team-collaboration-panel')).toBeNull();
    expect(document.activeElement).toBe(trigger);

    // Clicking outside closes the popover.
    fireEvent.click(trigger);
    await screen.findByTestId('team-collaboration-panel');
    fireEvent.pointerDown(document.body);
    expect(screen.queryByTestId('team-collaboration-panel')).toBeNull();

    expect((composer as HTMLTextAreaElement).value).toBe('还没提交的段落线索');
    expect(useAgentStore.getState().drafts.s1).toBe('还没提交的段落线索');
  });

  it('closes the team collaboration popover when opening the more menu and vice versa', async () => {
    renderShell({
      tasks: [{ id: 's1', title: '继续写作', updatedAtLabel: '刚刚' }],
      selectedTaskId: 's1',
    });

    await screen.findByLabelText('创作要求');
    const teamTrigger = screen.getByRole('button', { name: /智能体团队协作/ });
    const moreTrigger = screen.getByRole('button', { name: '更多' });

    fireEvent.click(teamTrigger);
    expect(await screen.findByTestId('team-collaboration-panel')).toBeTruthy();

    fireEvent.click(moreTrigger);
    expect(screen.queryByTestId('team-collaboration-panel')).toBeNull();
    expect(screen.getByRole('menu', { name: '更多' })).toBeTruthy();

    fireEvent.click(teamTrigger);
    expect(screen.queryByRole('menu', { name: '更多' })).toBeNull();
    expect(await screen.findByTestId('team-collaboration-panel')).toBeTruthy();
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

describe('controlled inline app links', () => {
  const task = (id: string, title: string) => ({ id, title, updatedAtLabel: '刚刚' });
  const pending = (id: string, label: string) => ({
    id,
    scope_key: 'book',
    scope_kind: 'book' as const,
    scope_label: label,
    chapter_id: null,
    revision: 1,
    origin: 'ai',
    status: 'proposed',
    content_hash: 'h1',
    base_content_hash: 'h0',
    base_adopted_revision_id: null,
    source: { kind: 'agent_tool_call', id: 'call_1' },
    freshness: { state: 'fresh' },
    created_at: '2026-12-21T09:43:00+00:00',
    updated_at: '2026-12-21T09:43:00+00:00',
  });

  function seedLink(text: string) {
    act(() => {
      const store = useAgentStore.getState();
      store.ingestEvent('s1', {
        sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '下一步。' },
      });
      store.ingestEvent('s1', {
        sequence: 2, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: text },
      });
      store.ingestEvent('s1', {
        sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded', payload: {},
      });
    });
  }

  it('opens a blueprint chapter in the right dock while keeping the conversation', async () => {
    vi.mocked(fetchBlueprintCurrent).mockImplementation(async (_projectId, scopeKey) => {
      if (scopeKey !== 'chapter:ch-1') {
        return {
          kind: 'ok',
          value: {
            project_id: 'alpha',
            scope: { kind: 'book' },
            content: {
              kind: 'book', premise: '', themes: '', synopsis: '', structure: '',
              style_requirements: '', author_notes: '', references: [], thread_plans: [], chapter_notes: [],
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
        };
      }
      return {
        kind: 'ok',
        value: {
          project_id: 'alpha',
          scope: { kind: 'chapter', chapter_id: 'ch-1' },
          content: {
            kind: 'chapter', title: '第一章', purpose: '', goals: [], direction: '',
            outline: [], conflict_and_emotion: '', scene_beats: [], pov_entity_id: null, participant_entity_ids: [],
            thread_plans: [], references: [], author_notes: '',
          },
          adopted_revision_id: null,
          content_hash: 'hash_ch',
          alignment: 'empty',
          chapter_revision_id: null,
          chapter_updated_at: null,
          target_ref: {
            scope_key: 'chapter:ch-1', current_content_hash: 'hash_ch',
            adopted_revision_id: null, book_revision_id: null, book_hash: null,
          },
          draft_source: null,
          diagnostics: [],
        },
      };
    });
    renderShell({ tasks: [task('s1', '下午好')], selectedTaskId: 's1' });
    await screen.findByLabelText('创作要求');
    seedLink('[打开本章蓝图](yanxu://blueprint/chapter/ch-1?tab=workflow)');
    const link = await waitFor(() => {
      const found = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]');
      expect(found).not.toBeNull();
      return found as HTMLAnchorElement;
    });
    fireEvent.click(link);

    await waitFor(() => expect(screen.getByTestId('docked-blueprint')).toBeTruthy());
    expect(screen.getByLabelText('创作要求')).toBeTruthy();
    const rail = screen.getByTestId('app-nav-rail');
    expect(within(rail).getByRole('button', { name: '对话' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(rail).getByRole('button', { name: '蓝图' }).getAttribute('aria-pressed')).toBe('true');
    expect(useBlueprintStore.getState().scopeKey).toBe('chapter:ch-1');
    await act(async () => { await vi.dynamicImportSettled(); });
    expect(await screen.findByTestId('chapter-workflow-workspace')).toBeTruthy();
    expect(screen.getByRole('button', { name: '返回蓝图' })).toBeTruthy();
  });

  it('opens a delivery issue in the right dock and keeps the conversation', async () => {
    renderShell({ tasks: [task('s1', '下午好')], selectedTaskId: 's1' });
    await screen.findByLabelText('创作要求');
    seedLink('[处理交付问题](yanxu://delivery?chapter=ch-1&issue=chapter_not_completed)');
    const link = await waitFor(() => {
      const found = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]');
      expect(found).not.toBeNull();
      return found as HTMLAnchorElement;
    });
    fireEvent.click(link);

    await waitFor(() => expect(screen.getByTestId('docked-delivery')).toBeTruthy());
    expect(screen.getByLabelText('创作要求')).toBeTruthy();
    const rail = screen.getByTestId('app-nav-rail');
    expect(within(rail).getByRole('button', { name: '对话' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(rail).getByRole('button', { name: '交付' }).getAttribute('aria-pressed')).toBe('true');
    expect(useDeliveryStore.getState().focusTarget).toMatchObject({
      projectId: 'alpha',
      chapterId: 'ch-1',
      issue: 'chapter_not_completed',
    });
  });

  it('opens a blueprint proposal in the right dock, selects it, and reuses the panel for another link', async () => {
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [pending('bp-1', '第一版全书蓝图'), pending('bp-2', '第二版全书蓝图')],
    } as never);
    vi.mocked(fetchBlueprintDraft).mockResolvedValue({
      kind: 'ok', value: { content: { kind: 'book', premise: '新前提' } },
    } as never);
    renderShell({ tasks: [task('s1', '下午好')], selectedTaskId: 's1' });
    await screen.findByLabelText('创作要求');
    seedLink(
      '[审阅第二版](yanxu://version/proposals?proposal=bp-2) 和 [审阅第一版](yanxu://version/proposals?proposal=bp-1)',
    );
    const links = await waitFor(() => {
      const found = [...screen.getByTestId('answer-body').querySelectorAll('a[data-preview-link="app"]')];
      expect(found).toHaveLength(2);
      return found as HTMLAnchorElement[];
    });
    fireEvent.click(links[0]);

    await waitFor(() => expect(screen.getByTestId('docked-version')).toBeTruthy());
    // The dock mounts before its lazy version workspace can load the proposals.
    await act(async () => { await vi.dynamicImportSettled(); });
    expect(screen.getByLabelText('创作要求')).toBeTruthy();
    const rail = screen.getByTestId('app-nav-rail');
    expect(within(rail).getByRole('button', { name: '对话' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(rail).getByRole('button', { name: /版本管理/ }).getAttribute('aria-pressed')).toBe('true');
    await waitFor(() => {
      const rows = screen.getAllByTestId('version-proposal-row');
      expect(rows[1].getAttribute('aria-selected')).toBe('true');
    });

    fireEvent.click(links[1]);
    await waitFor(() => {
      const rows = screen.getAllByTestId('version-proposal-row');
      expect(rows[0].getAttribute('aria-selected')).toBe('true');
    });
    expect(screen.getAllByTestId('version-workspace')).toHaveLength(1);
  });

  it('pops a docked version workspace out to the full center with only one instance', async () => {
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok', proposals: [pending('bp-2', '第二版全书蓝图')],
    } as never);
    renderShell({ tasks: [task('s1', '下午好')], selectedTaskId: 's1' });
    await screen.findByLabelText('创作要求');
    seedLink('[审阅提案](yanxu://version/proposals?proposal=bp-2)');
    const link = await waitFor(() => {
      const found = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]');
      expect(found).not.toBeNull();
      return found as HTMLAnchorElement;
    });
    fireEvent.click(link);
    await screen.findByTestId('docked-version');
    fireEvent.click(screen.getByRole('button', { name: '在中栏全屏打开版本管理' }));
    await waitFor(() => expect(screen.getByTestId('version-pane')).toBeTruthy());
    await screen.findByTestId('version-workspace');
    expect(screen.getAllByTestId('version-workspace')).toHaveLength(1);
    expect(screen.queryByTestId('docked-version')).toBeNull();
  });

  it('opens a deterministic proposal link chip from chat in the right dock without hiding the conversation', async () => {
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [pending('bp-1', '第一版全书蓝图')],
    } as never);
    vi.mocked(fetchPendingCanonProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [{
        id: 'canon-1',
        kind: 'entity_create',
        status: 'pending',
        source_revision: 'r1',
        created_at: '2026-12-20T00:00:00Z',
        updated_at: '2026-12-20T00:00:00Z',
        operation_id: 's1:turn:call',
        affected: { entity_name: '顾宁' },
        after: { name: '顾宁', summary: '新设定' },
        payload: {},
      }],
    } as never);
    renderShell({ tasks: [task('s1', '下午好')], selectedTaskId: 's1' });
    await screen.findByLabelText('创作要求');

    act(() => {
      const store = useAgentStore.getState();
      store.ingestEvent('s1', {
        sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '新增设定' },
      });
      store.ingestEvent('s1', {
        sequence: 2, type: 'tool_requested', turn_id: 't1', payload: { tool_name: 'stage_entity_change', tool_call_id: 'c1', args: {} },
      });
      store.ingestEvent('s1', {
        sequence: 3,
        type: 'tool_finished',
        turn_id: 't1',
        status: 'succeeded',
        payload: {
          tool_name: 'stage_entity_change',
          tool_call_id: 'c1',
          outcome: 'success',
          result: {
            proposal_id: 'canon-1',
            affected: { entity_name: '顾宁' },
            link: 'yanxu://version/proposals?proposal=canon-1',
          },
        },
      });
      store.ingestEvent('s1', {
        sequence: 4, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '已完成暂存。' },
      });
      store.ingestEvent('s1', {
        sequence: 5, type: 'run_finished', turn_id: 't1', status: 'succeeded', payload: {},
      });
    });

    const bar = await screen.findByTestId('turn-proposal-links');
    fireEvent.click(within(bar).getByRole('button', { name: /顾宁/ }));

    await waitFor(() => expect(screen.getByTestId('docked-version')).toBeTruthy());
    expect(screen.getByLabelText('创作要求')).toBeTruthy();
    expect(screen.queryByTestId('version-pane')).toBeNull();
    await waitFor(() => {
      const canonRow = screen.getByTestId('version-canon-proposal-row');
      expect(canonRow.getAttribute('aria-selected')).toBe('true');
    });
    expect(screen.getByTestId('version-canon-proposal-detail')).toBeTruthy();
  });

  it('switches to a linked conversation and reports a missing one without moving', async () => {
    const onSelectTask = vi.fn();
    renderShell({
      tasks: [task('s1', '下午好'), task('s2', '另一条对话')],
      selectedTaskId: 's1',
      onSelectTask,
    });
    await screen.findByLabelText('创作要求');
    seedLink('[去另一条对话](yanxu://conversation/s2)');
    const link = await waitFor(() => {
      const found = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]');
      expect(found).not.toBeNull();
      return found as HTMLAnchorElement;
    });
    fireEvent.click(link);
    await waitFor(() => expect(onSelectTask).toHaveBeenCalledWith('s2'));
  });

  it('reports a missing conversation link without switching', async () => {
    const onSelectTask = vi.fn();
    renderShell({ tasks: [task('s1', '下午好')], selectedTaskId: 's1', onSelectTask });
    await screen.findByLabelText('创作要求');
    seedLink('[坏对话](yanxu://conversation/missing)');
    const link = await waitFor(() => {
      const found = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]');
      expect(found).not.toBeNull();
      return found as HTMLAnchorElement;
    });
    fireEvent.click(link);
    expect((await screen.findByTestId('app-link-notice')).textContent).toContain(
      '未找到对应对话，可能已被删除或不在当前项目中。',
    );
    expect(onSelectTask).not.toHaveBeenCalled();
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
    fireEvent.click(within(screen.getByTestId('conversation-panel')).getByRole('button', { name: /续写第八章/ }));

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
    fireEvent.click(within(screen.getByTestId('conversation-panel')).getByRole('button', { name: /续写第八章/ }));
    expect(onSelectTask).toHaveBeenCalledWith('s1');
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false);
  });
});

describe('B06：蓝图入口与工作位置提示', () => {
  it('opens the blueprint face from settings instead of leaving settings covering it', async () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    expect(await screen.findByTestId('settings-page')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '蓝图' }));

    // 设置只是被收起来了（实例留着），蓝图面真的显示出来。
    expect(screen.getByTestId('settings-pane').hasAttribute('hidden')).toBe(true);
    expect(await screen.findByRole('heading', { name: '全书大纲' })).toBeTruthy();
  });

  it('records the location hint as ids only, and leaves the document pane arrangement alone', async () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '蓝图' }));
    await screen.findByRole('heading', { name: '全书大纲' });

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

    expect(await screen.findByRole('heading', { name: '全书大纲' })).toBeTruthy();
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
    expect(screen.queryByRole('heading', { name: '全书大纲' })).toBeNull();
  });
  function manuscriptTask(id: string, chapter: string) {
    return {
      id, project_id: 'alpha', title: '已有对话', chapter_id: chapter, agent_id: 'story', context: {},
      authorization_mode: 'ask' as const, archived: false, created_at: '', updated_at: '',
    };
  }

  function renderManuscriptTask(selected: string | null) {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '章节/1.md',
      content: '正文',
      fingerprint: 'f1',
    });
    useLayoutStore.getState().openDock();
    function Shell() {
      const [current, select] = useState(selected);
      const sessions = useAgentStore(state => state.sessions);
      return <ProjectShell config={config} projectId="alpha" selectedTaskId={current}
        tasks={sessions.map(row => ({ id: row.id, title: row.title, updatedAtLabel: '刚刚' }))}
        searchValue="" onSearchChange={vi.fn()} onSelectTask={select} onNewTask={vi.fn()} />;
    }
    return render(<Shell />);
  }

  it('讨论本章会新建绑定本章的任务，保留首页文字，只预填不发送', async () => {
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: manuscriptTask('new-chat', 'ch-1') });
    useAgentStore.setState({ projectId: 'alpha', status: 'ready', homeDrafts: { alpha: '另一件事' } });
    renderManuscriptTask(null);

    fireEvent.click(await screen.findByRole('button', { name: '讨论本章' }));

    await waitFor(() => expect(createSession).toHaveBeenCalledWith('alpha', expect.objectContaining({ chapterId: 'ch-1' })));
    expect((await screen.findByRole('status', { name: '成果目标' })).textContent).toContain('第一章');
    const box = screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement;
    expect(box.value).toContain('讨论《第一章》');
    expect(box.value).not.toContain('ch-1');
    expect(useAgentStore.getState().drafts['new-chat']).toBe(box.value);
    expect(useAgentStore.getState().homeDrafts.alpha).toBe('另一件事');
    expect(useAgentStore.getState().composerRequest).toBeNull();
    // 预填不是发送：待发快照还是空的，作者自己决定按不按发送。
    expect(useAgentStore.getState().pending).toEqual({});
    expect(sendMessage).not.toHaveBeenCalled();
  });
  it('首页从点子起步保留原句，自动带到全书任务，能回到起点', async () => {
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: { ...manuscriptTask('book', ''), chapter_id: null } });
    useAgentStore.setState({ projectId: 'alpha', status: 'ready', homeDrafts: { alpha: '船底有半枚印信' } });
    renderManuscriptTask(null);
    fireEvent.click(await screen.findByRole('button', { name: '从这个点子开始' }));
    expect((screen.getByLabelText('灵感原句') as HTMLTextAreaElement).value).toBe('船底有半枚印信');
    fireEvent.click(screen.getByRole('button', { name: '带到起步对话' }));
    await waitFor(() => expect(useAgentStore.getState().drafts.book).toContain('「船底有半枚印信」'));
    expect(useAgentStore.getState().drafts.book).toContain('带我逐步梳理全书蓝图');
    expect(useAgentStore.getState().homeDrafts.alpha).toBe('船底有半枚印信');
    expect(sendMessage).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: '返回首页' })).toBeTruthy();
  });

  it('文稿审阅切到已有本章任务，旧任务草稿与剧情图引用保留，确认后只读发送本章', async () => {
    useAgentStore.setState({ projectId: 'alpha', status: 'ready',
      sessions: [manuscriptTask('s1', 'ch-2'), manuscriptTask('target', 'ch-1')],
      drafts: { s1: '第二章没写完', target: '第一章我的打算' } });
    const prior = { projectId: 'alpha', sessionId: 's1', chapterId: 'ch-2', chapterTitle: '第二章' };
    usePlotNavigation.getState().attach(prior);
    try {
      renderManuscriptTask('s1');
      fireEvent.click(await screen.findByRole('button', { name: /审阅已保存正文/ }));
      await screen.findByRole('region', { name: '保留已有创作要求' });
      expect(useAgentStore.getState().drafts).toEqual({ s1: '第二章没写完', target: '第一章我的打算' });
      expect(createSession).not.toHaveBeenCalled();
      expect(sendMessage).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: '保留原内容' }));
      expect(useAgentStore.getState().drafts.target).toBe('第一章我的打算');
      fireEvent.click(screen.getByRole('button', { name: /审阅已保存正文/ }));
      fireEvent.click(await screen.findByRole('button', { name: '替换输入内容' }));
      expect(screen.getByRole('status', { name: '成果目标' }).textContent).toContain('第一章');
      const text = useAgentStore.getState().drafts.target;
      expect(text).toContain('《第一章》');
      expect(text).toContain('rev-ch-1');
      expect(text).not.toContain('章 ch-1');
      fireEvent.click(screen.getByRole('button', { name: '发送' }));
      await waitFor(() => expect(sendMessage).toHaveBeenCalledWith('alpha', expect.objectContaining({
        sessionId: 'target', targetSelection: { kind: 'chapter', id: 'ch-1' }, context: expect.objectContaining({
          chapter_id: 'ch-1', work_scope: 'chapter', target_selection: { kind: 'chapter', id: 'ch-1' }, write_policy: 'no_write',
        }),
      })));
      expect(usePlotNavigation.getState().attachment).toBe(prior);
      expect(useAgentStore.getState().drafts.s1).toBe('第二章没写完');
    } finally {
      usePlotNavigation.getState().attach(null);
    }
  });

  it('讨论本章绕过已有蓝图引用的任务，建任务失败时仍保留原稿和来源', async () => {
    useAgentStore.setState({ projectId: 'alpha', status: 'ready', sessions: [manuscriptTask('s1', 'ch-1')], drafts: { s1: '原要求' } });
    const source = { kind: 'blueprint_draft', chapter_id: 'ch-2', blueprint_revision_id: 'r2' };
    useAgentStore.getState().setAuthorWorkflowSource(source, 'alpha', 's1');
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'failed', detail: '创建失败' });
    renderManuscriptTask('s1');
    fireEvent.click(await screen.findByRole('button', { name: '讨论本章' }));
    expect(await screen.findByText(/未能打开《第一章》的任务/)).toBeTruthy();
    expect(useAgentStore.getState().drafts).toEqual({ s1: '原要求' });
    expect(Object.values(useAgentStore.getState().authorWorkflowSources)).toContainEqual(source);
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('作者已离开时，迟到的本章任务不能拉回对话或预填正文', async () => {
    const creating = deferred<Awaited<ReturnType<typeof createSession>>>();
    vi.mocked(createSession).mockReturnValueOnce(creating.promise);
    useAgentStore.setState({ projectId: 'alpha', status: 'ready', homeDrafts: { alpha: '保留首页' } });
    renderManuscriptTask(null);
    fireEvent.click(await screen.findByRole('button', { name: '讨论本章' }));
    expect(createSession).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: '交付' }));
    await act(async () => creating.resolve({ kind: 'ok', session: manuscriptTask('late', 'ch-1') }));
    expect(await screen.findByTestId('delivery-workspace-content')).toBeTruthy();
    expect(useAgentStore.getState().homeDrafts.alpha).toBe('保留首页');
    expect(useAgentStore.getState().drafts.late).toBeUndefined();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
});

describe('B06 步骤 3：设置藏起来但实例留着，脏设置切项目要作者明确表态', () => {
  it('workspace 切换只是把设置收起来，不把作者写的表单扔掉', async () => {
    renderShell();
    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    await screen.findByTestId('settings-page');
    fireEvent.click(screen.getByRole('button', { name: '项目与工作区' }));
    const name = (await screen.findByRole('textbox', { name: '项目名字' })) as HTMLInputElement;
    fireEvent.change(name, { target: { value: '改到一半的名字' } });

    fireEvent.click(screen.getByRole('button', { name: '故事资料' }));

    const pane = screen.getByTestId('settings-pane');
    expect(pane.hasAttribute('hidden')).toBe(true);
    // inert：藏起来的面板不许再吃 Tab 与快捷键。
    expect(pane.hasAttribute('inert')).toBe(true);
    // 首次加载的工作面按需挂载，独立运行该用例时也应等它就绪。
    expect(await screen.findByTestId('story-workspace-content')).toBeTruthy();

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
    fireEvent.click(screen.getByRole('button', { name: '项目与工作区' }));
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
  it('从交付打开版本、设置与文稿时不再沿用背后的标题', async () => {
    renderShell({ projectName: '夜航船' });
    const rail = within(screen.getByTestId('app-nav-rail'));
    for (const name of ['交付', '版本管理', '设置', '文稿']) {
      fireEvent.click(rail.getByRole('button', { name }));
      await waitFor(() => expect(document.title).toBe(`${name} · 夜航船 · StoryIDE`));
    }
  });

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

  it('opens MemoryPanel directly from the task workspace More menu', async () => {
    renderShell({ tasks: [], selectedTaskId: null });

    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    const menuItem = screen.getByRole('menuitem', { name: '项目故事记忆' });
    fireEvent.click(menuItem);

    expect(await screen.findByTestId('memory-panel')).toBeTruthy();
  });
});


describe('ProjectShell unified group chat tabs', () => {
  it('never loads or stores the previously selected group tab in the next project', async () => {
    const room = {
      project_id: 'alpha', group_id: 'old-room', room_mode: 'group_chat',
      title: '甲项目讨论', cast: [], updated_at: 1_795_000_000, status: 'active',
    };
    vi.mocked(fetchSimulationRooms).mockResolvedValueOnce({
      kind: 'ok', value: { project_id: 'alpha', rooms: [room] },
    } as never);
    const props = {
      config, tasks: [], selectedTaskId: null, searchValue: '',
      onSearchChange: vi.fn(), onSelectTask: vi.fn(), onNewTask: vi.fn(),
    };
    const view = render(<ProjectShell {...props} projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: /甲项目讨论/ }));
    await waitFor(() => expect(fetchSimulationRoom).toHaveBeenCalledWith('alpha', 'old-room'));
    sessionStorage.setItem('storyide.openTabs.beta', JSON.stringify(['beta-task']));
    view.rerender(<ProjectShell {...props} projectId="beta" />);
    expect(fetchSimulationRoom).not.toHaveBeenCalledWith('beta', 'old-room');
    expect(fetchSimulationEvents).not.toHaveBeenCalledWith('beta', 'old-room');
    expect(sessionStorage.getItem('storyide.openTabs.beta')).toBe(JSON.stringify(['beta-task']));
  });

  it('opens group rooms inside the existing task conversation alongside normal sessions and keeps group ids off Agent requests', async () => {
    const onSelectTask = vi.fn();
    const room = {
      project_id: 'alpha', group_id: 'room-1', title: '第三章会诊', room_mode: 'group_chat',
      chapter_id: '', topology_kind: 'router', max_rounds: 3, scene_goal: '', director_rules: '',
      preset_id: '', status: 'active', last_error: '', updated_at: 1_795_000_000, turn_seq: 0,
      group_status: 'active',
      cast: [
        { actor_id: 'agent-a', role_kind: 'analyst', name: '连续性审校', persona_prompt: '', entity_id: '' },
        { actor_id: 'agent-b', role_kind: 'critic', name: '节奏编辑', persona_prompt: '', entity_id: '' },
      ],
    };
    vi.mocked(fetchSimulationRooms).mockResolvedValueOnce({
      kind: 'ok', value: { project_id: 'alpha', rooms: [room] },
    } as never);
    vi.mocked(fetchSimulationRoom).mockResolvedValue({ kind: 'ok', value: room } as never);
    vi.mocked(fetchSimulationEvents).mockResolvedValue({
      kind: 'ok', value: { project_id: 'alpha', group_id: 'room-1', events: [] },
    } as never);

    Object.defineProperty(window, 'innerWidth', { configurable: true, value: useLayoutStore.getState().viewportWidth });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: useLayoutStore.getState().viewportHeight });
    // Mirrors App's controlled selectedTaskId: normal tab selection changes
    // the prop, while a room selection clears it to null.
    function GroupTabsHarness() {
      const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
      return (
        <ProjectShell
          config={config}
          projectId="alpha"
          tasks={[{ id: 'normal-session', title: '普通章节对话', updatedAtLabel: '刚刚' }]}
          selectedTaskId={selectedTaskId}
          searchValue=""
          onSearchChange={vi.fn()}
          onSelectTask={(id) => { onSelectTask(id); setSelectedTaskId(id); }}
          onNewTask={vi.fn()}
        />
      );
    }
    render(<GroupTabsHarness />);
    // Open the ordinary session first. It stays open in the strip while a
    // room tab is later opened from the existing conversation sidebar.
    fireEvent.click(screen.getByTestId('sidebar-task-select'));
    await waitFor(() => expect(onSelectTask).toHaveBeenLastCalledWith('normal-session'));
    expect(screen.getByRole('tab', { name: '普通章节对话' }).getAttribute('aria-selected')).toBe('true');

    const groups = await screen.findByRole('region', { name: '群聊' });
    fireEvent.click(await within(groups).findByRole('button', { name: /第三章会诊/ }));
    await waitFor(() => expect(screen.getByTestId('group-chat-body')).toBeTruthy());
    const workspace = screen.getByRole('region', { name: '当前任务对话' });
    expect(within(workspace).getByRole('tab', { name: '第三章会诊' }).getAttribute('aria-selected')).toBe('true');
    expect(within(workspace).getByRole('tab', { name: '普通章节对话' }).getAttribute('aria-selected')).toBe('false');
    expect(onSelectTask).toHaveBeenLastCalledWith(null);

    // Switching via the shared tab strip returns to the normal Agent body
    // without leaving the shell or losing either tab.
    fireEvent.click(within(workspace).getByRole('tab', { name: '普通章节对话' }));
    await waitFor(() => expect(onSelectTask).toHaveBeenLastCalledWith('normal-session'));
    expect(screen.queryByTestId('group-chat-body')).toBeNull();
    expect(screen.getByTestId('composer')).toBeTruthy();
    expect(within(workspace).getByRole('tab', { name: '第三章会诊' })).toBeTruthy();

    fireEvent.click(within(workspace).getByRole('tab', { name: '第三章会诊' }));
    await waitFor(() => expect(screen.getByTestId('group-chat-body')).toBeTruthy());
    expect(onSelectTask).toHaveBeenLastCalledWith(null);
    // The room tab is only a tab identity; no single-Agent goal/timeline/stream
    // request may receive it. The mocked stream stays a silent Promise.
    expect(vi.mocked(fetchSimulationRoom).mock.calls.at(-1)?.[0]).toBe('alpha');
    expect(vi.mocked(fetchSimulationRoom).mock.calls.at(-1)?.[1]).toBe('room-1');
    for (const [project, sessionId] of [
      ...vi.mocked(streamAgentEvents).mock.calls.map(call => [call[0], call[1]]),
      ...vi.mocked(fetchTimeline).mock.calls.map(call => [call[0], call[1]]),
    ]) {
      expect(project).toBe('alpha');
      expect(String(sessionId)).not.toMatch(/^group_chat:/);
    }
    expect(vi.mocked(streamAgentEvents).mock.calls.some(call => call[1] === 'normal-session')).toBe(true);
  });

  it('drops a slow older group room poll instead of rolling the transcript back', async () => {
    const room = {
      project_id: 'alpha', group_id: 'room-race', title: '竞争群聊', room_mode: 'group_chat',
      chapter_id: '', topology_kind: 'router', max_rounds: 3, scene_goal: '', director_rules: '',
      preset_id: '', status: 'active', last_error: '', updated_at: 1_795_000_000, turn_seq: 0,
      group_status: 'active', cast: [{ actor_id: 'a', role_kind: 'analyst', name: 'A', persona_prompt: '', entity_id: '' }],
    };
    const older = deferred<Awaited<ReturnType<typeof fetchSimulationEvents>>>();
    const newer = deferred<Awaited<ReturnType<typeof fetchSimulationEvents>>>();
    vi.mocked(fetchSimulationRoom).mockResolvedValue({
      kind: 'ok', value: { ...room, cast: [{ ...room.cast[0], actor_id: 'ag-alice', name: '审校' }] },
    } as never);
    vi.mocked(fetchSimulationEvents)
      .mockResolvedValueOnce({ kind: 'ok', value: { project_id: 'alpha', group_id: 'room-race', events: [] } } as never)
      .mockReturnValue(older.promise as never);
    vi.mocked(fetchNotifications).mockResolvedValue({ kind: 'ok', notifications: [], unreadCount: 0, nextCursor: null, hasMore: false });
    function GroupRaceHarness() {
      const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
      return <ProjectShell config={config} projectId="alpha" tasks={[]} selectedTaskId={selectedTaskId} searchValue="" onSearchChange={vi.fn()} onSelectTask={(id) => setSelectedTaskId(id)} onNewTask={vi.fn()} />;
    }
    vi.mocked(fetchSimulationRooms).mockResolvedValue({
      kind: 'ok', value: { project_id: 'alpha', rooms: [room] },
    } as never);
    render(<GroupRaceHarness />);
    const groups = await screen.findByRole('region', { name: '群聊' });
    vi.mocked(fetchSimulationRooms).mockResolvedValue({
      kind: 'ok', value: { project_id: 'alpha', rooms: [room] },
    } as never);
    fireEvent.click(await within(groups).findByRole('button', { name: /竞争群聊/ }));
    await screen.findByTestId('group-chat-body', {}, { timeout: 3000 });
    // A second read starts while the first is still pending.
    vi.mocked(fetchSimulationEvents).mockReturnValue(newer.promise as never);
    // A room-change notification invokes the live poll callback immediately.
    vi.mocked(fetchSimulationEvents).mockReturnValue(newer.promise as never);
    act(() => { window.dispatchEvent(new Event('storyide:simulations-changed')); });
    await waitFor(() => expect(vi.mocked(fetchSimulationEvents).mock.calls.length).toBeGreaterThanOrEqual(2));
    const eventFrom = (id: number) => ({
      key: `evt-${id}`, revision: 1, actor_id: 'a', visibility: 'public' as const, created_at: id,
      value: { event_type: 'actor_message', run_id: 'r', round_index: 0, actor_id: 'a', name: 'A', public_text: `message-${id}` },
    });
    newer.resolve({ kind: 'ok', value: { project_id: 'alpha', group_id: 'room-race', events: [eventFrom(2) as never] } } as never);
    expect(await screen.findByText('message-2')).toBeTruthy();
    older.resolve({ kind: 'ok', value: { project_id: 'alpha', group_id: 'room-race', events: [eventFrom(1) as never] } } as never);
    await act(async () => { await Promise.resolve(); });
    expect(screen.getByText('message-2')).toBeTruthy();
    expect(screen.queryByText('message-1')).toBeNull();
  });

  it('keeps an optimistic notification read when a prior list response arrives late', async () => {
    const notification = {
      id: 'ntf-race', project_id: 'alpha', kind: 'proposal_pending', title: '待审提案',
      body: '', tone: 'info' as const, target: { section: 'version', tab: 'proposals' },
      created_at: new Date().toISOString(), read_at: null, read: false,
    };
    const pendingList = deferred<Awaited<ReturnType<typeof fetchNotifications>>>();
    vi.mocked(fetchNotifications).mockResolvedValueOnce({
      kind: 'ok', notifications: [notification], unreadCount: 1, nextCursor: null, hasMore: false,
    }).mockReturnValueOnce(pendingList.promise as never);
    const mark = deferred<Awaited<ReturnType<typeof markNotificationRead>>>();
    vi.mocked(markNotificationRead).mockReturnValueOnce(mark.promise as never);
    renderShell({ tasks: [] });
    await screen.findByRole('button', { name: '通知：1 条未读' });
    fireEvent(window, new Event('focus')); // starts a list read that will return the old unread state
    vi.mocked(fetchNotifications).mockResolvedValue({
      kind: 'ok', notifications: [notification], unreadCount: 1, nextCursor: null, hasMore: false,
    });
    fireEvent.click(screen.getByRole('button', { name: '通知：1 条未读' }));
    const dialog = await screen.findByRole('dialog', { name: '通知' });
    fireEvent.click(within(dialog).getByRole('button', { name: /将.*标为已读/ }));
    await waitFor(() => expect(markNotificationRead).toHaveBeenCalledWith('alpha', 'ntf-race'));
    expect(screen.getByRole('button', { name: '通知' })).toBeTruthy();
    pendingList.resolve({
      kind: 'ok', notifications: [notification], unreadCount: 1, nextCursor: null, hasMore: false,
    } as never);
    await act(async () => { await Promise.resolve(); });
    expect(screen.getByRole('button', { name: '通知' })).toBeTruthy();
    mark.resolve({ kind: 'ok' } as never);
  });
});

describe('ProjectShell right workspace control', () => {
  it('keeps the original header sidebar-expand glyph on one button that toggles the real document dock', () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    // One right-workspace entry. The old duplicate page button and separate
    // inspector button are gone from the header.
    expect(within(conversation).getAllByRole('button', { name: /文稿/ })).toHaveLength(1);
    expect(within(conversation).queryByRole('button', { name: /检查器/ })).toBeNull();
    let toggle = within(conversation).getByRole('button', { name: '打开文稿' });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.getAttribute('aria-pressed')).toBeNull();
    const closedGlyph = toggle.querySelector('svg')?.outerHTML;
    expect(closedGlyph).toContain('viewBox="0 0 24 24"');
    expect(closedGlyph).toContain('M19 21L5 21C3.89543 21 3 20.1046 3 19L3 5C3 3.89543 3.89543 3 5 3L19 3C20.1046 3 21 3.89543 21 5L21 19C21 20.1046 20.1046 21 19 21Z');
    expect(closedGlyph).toContain('M9.5 21V3');
    expect(closedGlyph).toContain('M5.5 10L7.25 12L5.5 14');
    expect(toggle.className).toContain('project-button');

    fireEvent.click(toggle);
    expect(useLayoutStore.getState().dockOpen).toBe(true);
    expect(useLayoutStore.getState().mode).toBe('split');
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(within(screen.getByRole('region', { name: '文稿工作区' })).getByRole('button', { name: '收起文稿工作区' })).toBeTruthy();
    toggle = within(conversation).getByRole('button', { name: '收起文稿' });
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(toggle.getAttribute('aria-pressed')).toBeNull();
    // Same original sidebar-expand glyph on both sides; fill + label carry state.
    expect(toggle.querySelector('svg')?.outerHTML).toBe(closedGlyph);
    expect(toggle.className).toMatch(/bg-accent|bg-hover|bg-inset|bg-surface/);

    fireEvent.click(toggle);
    expect(useLayoutStore.getState().dockOpen).toBe(false);
    expect(useLayoutStore.getState().mode).toBe('task-only');
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();
    expect(within(conversation).getByRole('button', { name: '打开文稿' }).getAttribute('aria-expanded')).toBe('false');
  });

  it('opens only the 开始 tab from the right header until the document workspace is opened', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
    expect(within(tabs).queryByRole('tab', { name: '文稿' })).toBeNull();
    expect(within(tabs).queryByRole('button', { name: '关闭文稿' })).toBeNull();

    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');
  });

  it('shows only the 文稿 tab when the document workspace is opened from the left navigation', () => {
    renderShell();
    const workspaceNav = screen.getByRole('navigation', { name: '项目内容' });
    fireEvent.click(within(workspaceNav).getByRole('button', { name: '文稿' }));
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).queryByRole('tab', { name: '开始' })).toBeNull();
    expect(within(tabs).getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');
  });

  it('keeps the start page as the only document tab when a docked section is opened from it', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(within(start).getByRole('navigation', { name: '在右侧打开' })).getByRole('button', { name: '故事资料' }));
    expect(await screen.findByTestId('story-workspace-content')).toBeTruthy();
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).getByRole('tab', { name: '故事资料' }).getAttribute('aria-selected')).toBe('true');
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).queryByRole('tab', { name: '文稿' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '关闭故事资料' }));
    expect(await screen.findByTestId('document-start-guide')).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
  });

  it('marks the left 文稿 navigation only while the document workspace is actually visible', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const workspaceNav = screen.getByRole('navigation', { name: '项目内容' });
    const documentsButton = within(workspaceNav).getByRole('button', { name: '文稿' });
    expect(documentsButton.getAttribute('aria-pressed')).toBe('false');

    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    expect(documentsButton.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    expect(documentsButton.getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(screen.getByRole('tab', { name: '开始' }));
    expect(await screen.findByTestId('document-start-guide')).toBeTruthy();
    expect(documentsButton.getAttribute('aria-pressed')).toBe('false');
  });

  it('highlights only the active docked section in the left navigation', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    fireEvent.click(screen.getByRole('tab', { name: '开始' }));
    const startAgain = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(within(startAgain).getByRole('navigation', { name: '在右侧打开' })).getByRole('button', { name: '故事资料' }));
    await screen.findByTestId('story-workspace-content');
    const nav = screen.getByRole('navigation', { name: '项目内容' });
    expect(within(nav).getByRole('button', { name: '故事资料' }).getAttribute('aria-pressed')).toBe('true');

    // 故事资料标签还开着，但当前激活的是文稿；左侧不应同时高亮两个工作面。
    fireEvent.click(screen.getByRole('tab', { name: '文稿' }));
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    expect(within(nav).getByRole('button', { name: '故事资料' }).getAttribute('aria-pressed')).toBe('false');
    expect(within(nav).getByRole('button', { name: '文稿' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('closes only the 文稿 tab instead of collapsing the right dock', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).getByRole('tab', { name: '文稿' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '关闭文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(await screen.findByTestId('document-start-guide')).toBeTruthy();
    expect(within(tabs).queryByRole('tab', { name: '文稿' })).toBeNull();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');

    // Reopening the dock from the header must not resurrect the closed 文稿 tab.
    fireEvent.click(within(conversation).getByRole('button', { name: '收起文稿' }));
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    await screen.findByTestId('document-start-guide');
    expect(screen.queryByRole('tab', { name: '文稿' })).toBeNull();
  });

  it('returns to the start page when closing a docked section after the 文稿 tab was closed', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    const conversation = screen.getByRole('region', { name: '当前任务对话' });
    fireEvent.click(within(conversation).getByRole('button', { name: '打开文稿' }));
    const start = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(start).getByRole('button', { name: '文稿' }));
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    fireEvent.click(screen.getByRole('tab', { name: '开始' }));
    const startAgain = await screen.findByTestId('document-start-guide');
    fireEvent.click(within(within(startAgain).getByRole('navigation', { name: '在右侧打开' })).getByRole('button', { name: '故事资料' }));
    await screen.findByTestId('story-workspace-content');
    fireEvent.click(screen.getByRole('tab', { name: '文稿' }));
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    fireEvent.click(screen.getByRole('tab', { name: '故事资料' }));
    await screen.findByTestId('story-workspace-content');

    fireEvent.click(screen.getByRole('button', { name: '关闭文稿' }));
    expect(screen.queryByRole('tab', { name: '文稿' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '关闭故事资料' }));
    expect(await screen.findByTestId('document-start-guide')).toBeTruthy();
    expect(screen.getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
  });

  it('opens the document dock on demand from the header while keeping memory inspector in More', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    expect(screen.queryByRole('menuitem', { name: '多目标任务' })).toBeNull();
    fireEvent.click(screen.getByRole('menuitem', { name: '项目故事记忆' }));
    expect(await screen.findByTestId('agent-inspector-rail')).toBeTruthy();
    // Opening documents replaces the competing inspector; it does not stack both rails.
    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.queryByTestId('agent-inspector-rail')).toBeNull();
    // The inspector has no fake 文稿/检查器 tabs anymore.
    expect(screen.queryByRole('button', { name: '检查器' })).toBeNull();
  });
});


describe('ProjectShell inspector and document dock exclusivity', () => {
  const draftTarget = { projectId: 'alpha', sessionId: 's1', turnId: 't', artifactId: 'a1' };
  const task = { id: 's1', title: '起草第一章', updatedAtLabel: '刚刚' };
  const childTarget = { projectId: 'alpha', sessionId: 's1', turnId: 't', childRunId: 'child' };

  it('正文对照和协作助手共用右栏，切换标签保留修订，关闭后逐层返回', async () => {
    renderShell({ tasks: [task], selectedTaskId: task.id });
    act(() => useDraftReviewStore.getState().openDraft(draftTarget));
    const tabs = within(await screen.findByRole('tablist', { name: '已打开文档' }, { timeout: 5000 }));
    const review = tabs.getByRole('tab', { name: '正文对照' });
    expect(review.getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('button', { name: '在中栏全屏打开正文对照' })).toBeNull();
    const revision = within(screen.getByTestId('docked-draft')).getByRole('textbox');
    fireEvent.change(revision, { target: { value: '门外有雪。' } });
    act(() => useChildInspectorStore.getState().openChild(childTarget));
    const child = tabs.getByRole('tab', { name: '协作助手' });
    expect(child.getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('textbox', { name: '正文修订' })).toBeNull();
    expect(useDraftReviewStore.getState().active).toBe(false);
    fireEvent.click(review);
    expect(screen.getByDisplayValue('门外有雪。')).toBe(revision);
    expect(useChildInspectorStore.getState().active).toBe(false);
    fireEvent.click(tabs.getByRole('button', { name: '关闭正文对照' }));
    expect(screen.queryByTestId('docked-draft')).toBeNull();
    expect(child.getAttribute('aria-selected')).toBe('true');
    fireEvent.click(tabs.getByRole('button', { name: '关闭协作助手' }));
    expect(useLayoutStore.getState().dockOpen).toBe(false);
  });

  it('关闭后台协作助手不打断正文对照，收起对照后恢复已打开的文稿', async () => {
    useLayoutStore.getState().openDock();
    renderShell({ tasks: [task], selectedTaskId: task.id });
    const tabs = within(await screen.findByRole('tablist', { name: '已打开文档' }, { timeout: 5000 }));
    act(() => useChildInspectorStore.getState().openChild(childTarget));
    act(() => useDraftReviewStore.getState().openDraft(draftTarget));
    fireEvent.click(tabs.getByRole('button', { name: '关闭协作助手' }));
    expect(tabs.getByRole('tab', { name: '正文对照' }).getAttribute('aria-selected')).toBe('true');
    act(() => useDraftReviewStore.getState().closeDraft());
    expect(tabs.getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');
    expect(useLayoutStore.getState().dockOpen).toBe(true);
  });

  it('窄屏正文对照可切回对话再继续修改，关闭后回到对话', async () => {
    renderShell({ tasks: [task], selectedTaskId: task.id });
    act(() => {
      useDraftReviewStore.getState().openDraft(draftTarget);
      useLayoutStore.getState().setViewport(390, 844);
    });
    const nav = within(screen.getByRole('navigation', { name: '工作面切换' }));
    const review = nav.getByRole('tab', { name: '正文对照' });
    expect(review.getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('region', { name: '当前任务对话' })).toBeNull();
    fireEvent.change(await screen.findByRole('textbox', { name: '正文修订' }), { target: { value: '夜雪' } });
    fireEvent.click(nav.getByRole('tab', { name: '对话' }));
    expect(useDraftReviewStore.getState().active).toBe(false);
    expect(screen.getByRole('region', { name: '当前任务对话' })).toBeTruthy();
    fireEvent.click(review);
    expect(screen.getByDisplayValue('夜雪')).toBeTruthy();
    expect(useDraftReviewStore.getState().active).toBe(true);
    act(() => useDraftReviewStore.getState().closeDraft());
    expect(screen.getByRole('region', { name: '当前任务对话' })).toBeTruthy();
  });

  it('正文对照只接收当前项目会话的请求，切换会话后清理选择', () => {
    const props = {
      config, projectId: 'alpha', tasks: [task, { ...task, id: 's2' }], selectedTaskId: task.id,
      searchValue: '', onSearchChange: vi.fn(), onSelectTask: vi.fn(), onNewTask: vi.fn(),
    };
    const shell = renderShell(props);
    act(() => useDraftReviewStore.getState().openDraft({ ...draftTarget, projectId: 'beta' }));
    act(() => useDraftReviewStore.getState().openDraft({ ...draftTarget, sessionId: 's2' }));
    expect(useLayoutStore.getState().dockOpen).toBe(false);
    act(() => useDraftReviewStore.getState().openDraft(draftTarget));
    expect(screen.getByTestId('docked-draft')).toBeTruthy();
    shell.rerender(<ProjectShell {...props} selectedTaskId="s2" />);
    expect(screen.queryByTestId('docked-draft')).toBeNull();
    expect(useDraftReviewStore.getState().selected).toBeNull();
  });

  it('点击调用时若窗口刚变窄，布局更新后仍直接进入协作助手', () => {
    renderShell({ tasks: [{ id: 's1', title: '检查线索', updatedAtLabel: '刚刚' }], selectedTaskId: 's1' });
    act(() => {
      useChildInspectorStore.getState().openChild({
        projectId: 'alpha', sessionId: 's1', turnId: 't', childRunId: 'child',
      });
      useLayoutStore.getState().setViewport(390, 844);
    });
    const nav = within(screen.getByRole('navigation', { name: '工作面切换' }));
    expect(nav.getByRole('tab', { name: '协作助手' }).getAttribute('aria-selected')).toBe('true');
    fireEvent.click(nav.getByRole('tab', { name: '对话' }));
    expect(screen.getByRole('region', { name: '当前任务对话' })).toBeTruthy();
    expect(useChildInspectorStore.getState().active).toBe(false);
  });

  it('子代理在窄屏使用可用宽度，收起后回到原对话', async () => {
    useLayoutStore.getState().setDockWidth(700);
    useLayoutStore.getState().setViewport(390, 800);
    renderShell({ tasks: [{ id: 's1', title: '核对时间', updatedAtLabel: '刚刚' }], selectedTaskId: 's1' });
    act(() => useChildInspectorStore.getState().openChild({
      projectId: 'alpha', sessionId: 's1', turnId: 't', childRunId: 'child',
    }));
    const header = await screen.findByRole('region', { name: '文稿工作区' }, { timeout: 5000 });
    expect(header.parentElement?.style.width).toBe('100%');
    expect(screen.queryByRole('region', { name: '当前任务对话' })).toBeNull();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.getByRole('region', { name: '当前任务对话' })).toBeTruthy();
  });

  it('子代理与未保存文稿共用右栏，切换标签和放大后保留两份草稿', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1', path: '章节/第一章.md', content: '原文', fingerprint: 'f1',
    });
    useLayoutStore.getState().openDock();
    renderShell({ tasks: [{ id: 's1', title: '续写第八章', updatedAtLabel: '刚刚' }], selectedTaskId: 's1' });
    await screen.findByLabelText('文档正文', {}, { timeout: 5000 });
    const editor = mountedEditor();
    editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: '未保存的正文' } });
    act(() => useChildInspectorStore.getState().openChild(
      { projectId: 'alpha', sessionId: 's1', turnId: 't', childRunId: 'child' },
      [{ child_run_id: 'child', profile: 'readonly-analysis', status: 'succeeded', instruction: '核对日期',
        tools: [], material_refs: [], budget_unit: 'model_requests', budget_reserved: 0, budget_used: 1 }],
    ));
    const tabs = within(await screen.findByRole('tablist', { name: '已打开文档' }));
    expect(tabs.getByRole('tab', { name: '文稿' })).toBeTruthy();
    const child = tabs.getByRole('tab', { name: '协作助手' });
    expect(child.getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByTestId('agent-inspector-rail')).toBeNull();
    fireEvent.change(await screen.findByRole('textbox', { name: '追问协作助手' }), { target: { value: '日期有误吗' } });
    fireEvent.click(tabs.getByRole('tab', { name: /第一章/ }));
    expect(mountedEditor().state.doc.toString()).toBe('未保存的正文');
    fireEvent.click(child);
    fireEvent.click(screen.getByRole('button', { name: '放大' }));
    expect(await screen.findByDisplayValue('日期有误吗')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '返回任务' }));
    fireEvent.click(tabs.getByRole('button', { name: '关闭协作助手' }));
    expect(screen.queryByTestId('child-run-inspector')).toBeNull();
    expect(mountedEditor().state.doc.toString()).toBe('未保存的正文');
  });

  it('keeps inspectors only in More, swaps the real dock instead of stacking right columns, and preserves inspector draft when leaving', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '项目故事记忆' }));
    expect(await screen.findByTestId('agent-inspector-rail')).toBeTruthy();
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '打开文稿' }));
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.queryByTestId('agent-inspector-rail')).toBeNull();
    expect(useLayoutStore.getState().dockOpen).toBe(true);
    // Returning to an inspector closes the competing dock first, never showing both.
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '项目故事记忆' }));
    expect(await screen.findByTestId('agent-inspector-rail')).toBeTruthy();
    expect(screen.queryByRole('region', { name: '文稿工作区' })).toBeNull();
    expect(useLayoutStore.getState().dockOpen).toBe(false);
    // The sidebar glyph remains the single right-workspace entry and reports its closed state.
    expect(screen.getByRole('button', { name: '打开文稿' }).getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByRole('button', { name: '检查器' })).toBeNull();
  });

  it('closes an open inspector before opening the dock, keeping the same button and glyph across states', async () => {
    renderShell({ tasks: [], selectedTaskId: null });
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '项目故事记忆' }));
    expect(await screen.findByTestId('memory-panel')).toBeTruthy();
    const button = screen.getByRole('button', { name: '打开文稿' });
    const glyph = button.querySelector('svg')?.outerHTML;
    fireEvent.click(button);
    expect(screen.getByRole('region', { name: '文稿工作区' })).toBeTruthy();
    expect(screen.queryByTestId('agent-inspector-rail')).toBeNull();
    const dockToggle = screen.getByRole('button', { name: '收起文稿' });
    expect(dockToggle.getAttribute('aria-expanded')).toBe('true');
    expect(dockToggle.querySelector('svg')?.outerHTML).toBe(glyph);
  });
});

describe('ProjectShell notification inbox', () => {
  it('shows an empty inbox after dismissing the last item while the opening refresh is pending', async () => {
    const list = {
      kind: 'ok' as const, unreadCount: 1, nextCursor: null, hasMore: false,
      notifications: [{
        id: 'ntf-dismiss', project_id: 'alpha', kind: 'proposal_pending', title: '待审提案',
        body: '', tone: 'info' as const, target: { section: 'version', tab: 'proposals' },
        created_at: new Date().toISOString(), read_at: null, read: false,
      }],
    };
    const pending = deferred<typeof list>();
    vi.mocked(fetchNotifications).mockResolvedValueOnce(list).mockReturnValueOnce(pending.promise);
    renderShell();
    fireEvent.click(await screen.findByRole('button', { name: '通知：1 条未读' }));
    const inbox = within(screen.getByRole('dialog', { name: '通知' }));
    fireEvent.click(inbox.getByRole('button', { name: '全部标为已读' }));
    fireEvent.click(inbox.getByRole('button', { name: /移除通知/ }));
    await act(async () => { pending.resolve(list); });
    expect(inbox.queryByText('待审提案')).toBeNull();
    expect(inbox.queryByRole('status', { name: '正在读取通知' })).toBeNull();
    expect(inbox.getByText('还没有通知')).toBeTruthy();
  });

  it('finishes a visible inbox refresh when a newer background read supersedes it', async () => {
    const empty = { kind: 'ok' as const, notifications: [], unreadCount: 0, nextCursor: null, hasMore: false };
    const pending = deferred<typeof empty>();
    vi.mocked(fetchNotifications).mockResolvedValueOnce(empty).mockReturnValueOnce(pending.promise).mockResolvedValueOnce(empty);
    renderShell();
    fireEvent.click(await screen.findByRole('button', { name: '通知' }));
    const inbox = within(screen.getByRole('dialog', { name: '通知' }));
    expect(inbox.getByRole('status', { name: '正在读取通知' })).toBeTruthy();
    await act(async () => { fireEvent(window, new Event('focus')); });
    expect(inbox.queryByRole('status', { name: '正在读取通知' })).toBeNull();
    expect(inbox.getByText('还没有通知')).toBeTruthy();
    await act(async () => { pending.resolve(empty); });
  });

  it('opens the real inbox from the bell, marks a notification read, and routes proposal notifications', async () => {
    const notification = {
      id: 'ntf-1', project_id: 'alpha', kind: 'proposal_pending',
      title: '设定提案等待审阅', body: '查看「故事事实」提案，再决定是否采用。', tone: 'info' as const,
      target: { section: 'version', tab: 'proposals', proposalId: 'proposal-1' },
      created_at: new Date().toISOString(), read_at: null, read: false,
    };
    vi.mocked(fetchNotifications).mockResolvedValue({
      kind: 'ok', notifications: [notification], unreadCount: 1, nextCursor: null, hasMore: false,
    });
    renderShell({ tasks: [] });
    const bell = await screen.findByRole('button', { name: '通知：1 条未读' });
    fireEvent.click(bell);
    const dialog = await screen.findByRole('dialog', { name: '通知' });
    expect(within(dialog).getByText('设定提案等待审阅')).toBeTruthy();
    fireEvent.click(within(dialog).getByText('设定提案等待审阅').closest('button')!);
    await waitFor(() => expect(markNotificationRead).toHaveBeenCalledWith('alpha', 'ntf-1'));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: '通知' })).toBeNull());
    await waitFor(() => expect(screen.getByTestId('version-pane')).toBeTruthy());
    vi.mocked(fetchNotifications).mockResolvedValue({
      kind: 'ok', notifications: [], unreadCount: 0, nextCursor: null, hasMore: false,
    });
  });
});
