import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ChangeSet } from '@codemirror/state';

import { Composer } from './Composer';
import { CreativeTeamPicker } from './CreativeTeamPicker';
import { inviteBranchTeam } from '../../state/creativeTeam';
import * as simulationApi from '../../services/simulations';
import { usePlotNavigation } from '../plotNavigation';
import { emptyProjection, type AgentContextState } from '../../domain/agentStream';
import { projectContextUsage } from '../../domain/contextUsage';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore } from '../../state/artifacts';
import { useDocumentsStore, type DocumentDraft } from '../../state/documents';
import { useQuotedPassagesStore } from '../../state/quotedPassages';
import { useTreeStore } from '../../state/tree';
import { useSettingsStore, type ModelSettings } from '../../state/settings';
import { cancelTurn, fetchAgentSkills, fetchLatestAgentContextCompression, fetchMessageSubmission, sendMessage } from '../../services/agent';

vi.mock('../../services/retrieval', () => ({
  fetchProviderModels: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
}));

vi.mock('../../services/story', async () => {
  const actual = await vi.importActual<typeof import('../../services/story')>('../../services/story');
  return {
    ...actual,
    fetchStoryPositions: vi.fn(async () => ({
      kind: 'ok',
      positions: [
        {
          id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: 'ch_1', ordinal: 1,
          calendar_label: '', revision_id: 'rev_pos_1', metadata: {}, created_at: '', updated_at: '',
        },
        {
          id: 'pos_20', project_id: 'alpha', label: '读者读到第20章', chapter_id: null, ordinal: 20,
          calendar_label: '', revision_id: 'rev_pos_20', metadata: {}, created_at: '', updated_at: '',
        },
      ],
    })),
  };
});

vi.mock('../../services/agent', async () => {
  const actual = await vi.importActual<typeof import('../../services/agent')>('../../services/agent');
  return {
    ...actual,
    fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
    fetchAgentContextSuggestions: vi.fn(async () => ({ kind: 'ok', items: [], hasMore: false })),
    fetchAgentSkills: vi.fn(async () => ({ kind: 'ok', items: [], hasMore: false })),
    fetchLatestAgentContextCompression: vi.fn(async () => ({ kind: 'not-found' })),
    generateAgentSessionTitle: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    createAgentContextCompression: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    fetchAgentContextCompression: vi.fn(async () => ({ kind: 'not-found' })),
    confirmAgentContextCompression: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    cancelAgentContextCompression: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    createSession: vi.fn(),
    previewAgentContext: vi.fn(async () => ({
      kind: 'ok',
      preview: {
        project_id: 'alpha', session_id: 's1', scene: 'chapter_generation', chapter_id: 'ch_1', scope: 'author',
        context_version: 2, work_scope: 'project', knowledge_mode: 'author',
        fingerprint: 'ctx-fp', preparation_id: 'agentprep-ctx', viewer_filter_applied: false,
        purpose_applied: 'author_view',
        manifest: [{
          source_id: 'event:evt_1', type: 'event', label: '门外人现身', path: '',
          excerpt: '发生状态：计划中，尚未发生', selected: true, omitted_reason: '', omitted_code: '',
          included_chars: 16,
        }, {
          source_id: 'entity:hidden', type: 'entity', label: '未披露身份', path: '人物/未披露身份.md',
          excerpt: '绝不能展示的来源正文', selected: false, omitted_reason: '角色视角不可见', omitted_code: 'viewer_filtered',
        }],
        coverage_gaps: [{ kind: 'scope_unannotated', detail: '存在未标认知资料' }],
        budget: { selected_count: 1, used_chars: 16, max_chars: 50000 },
        pins: { resolved: [], refused: [] },
      },
    })),
    sendMessage: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    fetchMessageSubmission: vi.fn(),
    cancelTurn: vi.fn(async () => ({ kind: 'ok', turn: { id: 't1' } })),
    uploadAgentSkillArchive: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    setAuthorizationMode: vi.fn(async (_p: string, _s: string, mode: string) => ({
      kind: 'ok',
      session: { authorization_mode: mode },
    })),
  };
});

const draft = (overrides: Partial<DocumentDraft> = {}): DocumentDraft => ({
  documentId: 'd1',
  path: '章节/第一章.md',
  content: '夜色压下来。',
  fingerprint: 'fp-1',
  draft: '夜色压下来。',
  baseContent: '夜色压下来。',
  baseFingerprint: 'fp-1',
  dirty: false,
  selection: null,
  scrollTop: 0,
  revision: 0,
  localChanges: ChangeSet.empty('夜色压下来。'.length),
  sentSnapshot: null,
  ...overrides,
});

const defaultRunImport = useTreeStore.getState().runImport;

const acceptedSession = () => ({
  id: 's1',
  project_id: 'alpha',
  agent_id: 'story',
  chapter_id: 'ch_1',
  title: '第一章',
  context: {},
  authorization_mode: 'ask' as const,
  created_at: '',
  updated_at: '',
  archived: false,
});

it('运行中的中止入口由输入区提供，并发送当前回合的实际取消请求', async () => {
  vi.mocked(cancelTurn).mockClear();
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()], streams: {
    s1: { sessionId: 's1', projection: emptyProjection(), status: 'live', detail: null },
  } });
  useAgentStore.getState().ingestEvent('s1', { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} });
  render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: '中止当前请求' }));
  await waitFor(() => expect(cancelTurn).toHaveBeenCalledWith('alpha', 's1', 't1'));
  // HTTP 收下取消不等于已取消，终态仍等待服务端事件。
  expect(useAgentStore.getState().streams.s1.projection.turns.t1.outcome).toBe('running');
});

it('不再渲染旧版参考漏斗按钮、参考详情弹层与参考状态条', () => {
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()] });
  render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);
  expect(screen.queryByTestId('reference-panel-toggle')).toBeNull();
  expect(screen.queryByTestId('context-reference-panel')).toBeNull();
  expect(screen.queryByTestId('composer-reference-strip')).toBeNull();
});

beforeEach(() => {
  vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'not-found' });
  vi.mocked(sendMessage).mockReset();
  vi.mocked(sendMessage).mockResolvedValue({ kind: 'failed', detail: 'stubbed' });
  useAgentStore.getState().reset();
  useQuotedPassagesStore.getState().reset();
  useDocumentsStore.setState({ activeDocumentId: 'd1', openDocuments: [draft()] });
  useTreeStore.setState({ projectId: null, runImport: defaultRunImport });
});

const modeTrigger = () => screen.getByRole('button', { name: /^授权模式：/ });
const composerInput = () => screen.getByLabelText('创作要求') as HTMLTextAreaElement;

it('首页输入框跟随当前作品的新对话授权，切换作品时不沿用完全访问', () => {
  const home = (projectId: string) => <Composer projectId={projectId} sessionId={null} onOpenSettings={vi.fn()} />;
  const key = 'storyide.defaultAuthorizationMode.v2.alpha';
  try {
    const { rerender } = render(home('alpha'));
    window.localStorage.setItem(key, 'ask');
    act(() => { window.dispatchEvent(new Event('storyide:chat-defaults-changed')); });
    expect(modeTrigger().getAttribute('aria-label')).toContain('请求批准');
    window.localStorage.setItem(key, 'full');
    act(() => { window.dispatchEvent(new Event('storyide:chat-defaults-changed')); });
    expect(modeTrigger().getAttribute('aria-label')).toContain('完全访问');
    rerender(home('beta'));
    expect(modeTrigger().getAttribute('aria-label')).toContain('帮我批准');
  } finally {
    window.localStorage.removeItem(key);
  }
});

it.each([true, false])('剧情图已有草稿时，简短确认只引导作者审阅，卡片可见=%s', async visible => {
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()] });
  const plot = { projectId: 'alpha', sessionId: 's1', chapterId: 'ch_1', ref: { graph_id: 'g', revision: 2, node_ids: ['n'] } };
  usePlotNavigation.getState().attach(plot);
  useArtifactsStore.setState({ rows: [{
    artifact_id: 'a', project_id: 'alpha', session_id: 's1', turn_id: 't1', attempt_id: 'attempt',
    artifact_version: 1, kind: 'chapter_continuation', title: '第二章', target_chapter_id: 'ch_1',
    target_document_id: 'doc', base_fingerprint: null, content_ref: '', content_sha256: '', content_chars: 5,
    source_manifest: { plot_confirmation_id: 'c', plot_graph_id: 'g', plot_revision: 2 },
    status: 'staged', incomplete: false, applicable: true, applied_operation_id: null, created_at: '', updated_at: '',
  }] });
  const submission = (requestId: string) => ({
    submission_id: 'sub-plot', session_id: 's1', request_id: requestId, status: 'failed', turn_id: null,
    preparation_attempt: 1, error_code: 'plot_draft_ready', error_message: '草稿已生成，请在草稿卡上确认写入。',
    created_at: 'now', updated_at: 'now',
  });
  vi.mocked(sendMessage).mockImplementationOnce(async (_, message) => visible
    ? { kind: 'preparing', session: acceptedSession(), created: true, submission: {
      ...submission(message.requestId), status: 'preparing', error_code: '', error_message: '',
    } }
    : { kind: 'submission-terminal', session: acceptedSession(), submission: submission(message.requestId) });
  vi.mocked(fetchMessageSubmission).mockImplementation(async (_, __, id) => ({
    kind: 'ok', submission: { ...submission(id), turn: null },
  }));
  const write = vi.fn();
  try {
    render(<>
      {visible && <button id="plot-draft-a" onClick={write}>待审阅草稿</button>}
      <Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />
    </>);
    fireEvent.change(composerInput(), { target: { value: '可以' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    if (visible) {
      await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: '待审阅草稿' })), { timeout: 2500 });
    } else {
      const hint = await screen.findByText(/草稿已生成.*右栏.*正文对照/);
      expect(hint.closest('[role="status"]')).toBeTruthy();
    }
    expect(write).not.toHaveBeenCalled();
    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.plot_ref).toEqual(plot.ref);
    expect(composerInput().value).toBe('');
    expect(useAgentStore.getState().pending.s1).toBeUndefined();
    expect(useAgentStore.getState().detail).toBe('');
    expect(screen.queryByText('核对后重试')).toBeNull();
  } finally {
    act(() => usePlotNavigation.getState().attach(null));
    useArtifactsStore.getState().reset();
  }
});

it('剧情引用由上方剧情卡呈现，输入区不重复显示绑定和移除文案', () => {
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [acceptedSession()] });
  const plot = { projectId: 'alpha', sessionId: 's1', chapterId: 'ch_1' };
  usePlotNavigation.getState().attach(plot);
  try {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.queryByText('已绑定剧情编排章节')).toBeNull();
    act(() => usePlotNavigation.getState().attach({ ...plot, ref: { graph_id: 'g', revision: 1, node_ids: ['a'] } }));
    expect(screen.queryByText(/已引用剧情图/)).toBeNull();
    expect(screen.queryByText('移除引用')).toBeNull();
  } finally {
    act(() => usePlotNavigation.getState().attach(null));
  }
});

async function renderComposerAfterSearchDebounce() {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  try {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(120); });
  } finally {
    vi.useRealTimers();
  }
}

function contextState(revision: number, usedInputTokens: number, modelRequestId = `request-${revision}`): AgentContextState {
  return {
    schema_version: 1,
    revision,
    checkpoint_version: revision - 1,
    model_request_id: modelRequestId,
    provider: 'test-provider',
    model: 'test-model',
    context_window: 32_000,
    used_input_tokens: usedInputTokens,
    measurement_source: 'local_payload_counter',
    measurement_algorithm: 'context_token_estimator_v1',
    state: 'dispatched',
    before_compression_tokens: null,
    after_compression_tokens: null,
    output_reserve_tokens: 2_000,
    compression_threshold_tokens: 29_488,
    updated_at: '2026-10-14T00:00:00Z',
  };
}

describe('composer task type', () => {
  it('输入框上方的多条提示在同一组内独立关闭，保留输入和其他提示', () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()] });
    useAgentStore.getState().setWorkflow('continuity_check');
    useAgentStore.getState().setDraft('s1', '核对灯塔出现的时间');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(screen.getByTestId('composer-document-import'), {
      target: { files: [new File([], '资料.md'), new File([], '工具.zip')] },
    });

    const hints = within(screen.getByRole('group', { name: '对话提示' }));
    expect(hints.getByTestId('workflow-hint').textContent).toContain('问题');
    expect(hints.getByRole('alert').textContent).toContain('技能包');
    expect(hints.queryByRole('textbox')).toBeNull();
    fireEvent.click(hints.getByRole('button', { name: '关闭导入错误' }));
    expect(hints.queryByRole('alert')).toBeNull();
    fireEvent.click(hints.getByRole('button', { name: '退出当前写作模式' }));
    expect(hints.queryByTestId('workflow-hint')).toBeNull();
    expect(composerInput().value).toBe('核对灯塔出现的时间');
  });

  it.each([
    { kind: 'outline_draft', chapter_id: 'ch_2', run_id: 'O1', result_hash: 'outline-hash', base_revision_id: 'r2' },
    { kind: 'blueprint_draft', chapter_id: 'ch_2', blueprint_revision_id: 'V1', blueprint_hash: 'bp-hash',
      base_revision_id: 'r2', book_revision_id: 'book-1', book_hash: 'book-hash' },
    { kind: 'candidate_review', chapter_id: 'ch_2', candidate_id: 'C1', candidate_hash: 'cand-hash', base_revision_id: 'r2' },
  ])('选定来源 $kind 后切换会话，预览和实际发送仍绑定同一原始来源及章节', async source => {
    const { previewAgentContext } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'accepted', session: acceptedSession(), created: true, turn: { id: 't1' },
    } as never);
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [acceptedSession()] });
    const agent = useAgentStore.getState();
    agent.setAuthorWorkflowSource(source);
    agent.setWorkflow(source.kind === 'candidate_review' ? '' : 'continue_chapter');
    agent.prefillComposer('先核对来源', { targetSessionId: 's1' });
    const composer = (session: string) => <Composer projectId="alpha" sessionId={session} onOpenSettings={vi.fn()} />;
    const { rerender } = render(composer('s1'));
    await waitFor(() => expect(composerInput().value).toBe('先核对来源'));
    rerender(composer('s2'));
    expect(screen.queryByText('移除来源')).toBeNull();
    rerender(composer('s1'));
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    const expected = {
      author_workflow_source: source, chapter_id: 'ch_2', work_scope: 'chapter',
      target_selection: { kind: 'chapter', id: 'ch_2' },
    };
    expect(vi.mocked(previewAgentContext).mock.calls.at(-1)?.[2]).toMatchObject(expected);
    const sent = vi.mocked(sendMessage).mock.calls[0][1];
    expect(sent.context).toMatchObject({ ...expected, context_preparation_id: 'agentprep-ctx' });
    expect(sent.workflow).toBe(source.kind === 'candidate_review' ? undefined : 'continue_chapter');
    expect(useAgentStore.getState().authorWorkflowSource).toBeNull();
  });

  it('可在输入框显式移除选定来源，保留作者文字', async () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [acceptedSession()] });
    const agent = useAgentStore.getState();
    agent.setAuthorWorkflowSource({ kind: 'outline_draft', chapter_id: 'ch_1', run_id: 'O1' });
    agent.setDraft('s1', '手写要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(screen.getByText('移除来源'));
    expect(composerInput().value).toBe('手写要求');
    expect(useAgentStore.getState().authorWorkflowSource).toBeNull();
  });
  it('submits ordinary conversation without preparing retrieval context', async () => {
    const { previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '随便聊聊这个人物。');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.change(composerInput(), { target: { value: '随便聊聊这个人物。' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(previewAgentContext).not.toHaveBeenCalled();
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).not.toHaveProperty('context_preparation_id');
  });

  it('keeps the chapter task summary collapsed until the author opens it', () => {
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/本章任务详情');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.queryByRole('region', { name: '本章任务详情' })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: /本章任务详情/ }));
    expect(screen.getByRole('region', { name: '本章任务详情' })).toBeTruthy();
  });

  it('工作流通过 slash 菜单选择，四项都在且默认不显示额外说明', () => {
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.getByRole('option', { name: /普通回答/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /按蓝图写章节/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /局部重写/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /审校并修订章节/ })).toBeTruthy();
    // 选中工作流后才出现提示；候选描述只在作者打开命令菜单时出现。
    expect(screen.queryByTestId('workflow-hint')).toBeNull();
  });

  it('will not let a passage rewrite be chosen without a quoted range', () => {
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const rewrite = screen.getByRole('option', { name: /局部重写/ }) as HTMLButtonElement;
    expect(rewrite.disabled).toBe(true);
    fireEvent.click(rewrite);
    expect(useAgentStore.getState().workflow).toBe('');
    // 选不上的那一档不许自己跳：什么都没发生，就没有需要解释掉的东西。
    expect(screen.queryByRole('alert')).toBeNull();

    // 有了真实引用，同一项就能选，且解释按需要出现。
    act(() => {
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'd1',
        path: '章节/第一章.md',
        fingerprint: 'fp-1',
        dirty: false,
        start: 0,
        end: 5,
        text: '夜色压下来',
        characters: 5,
      });
    });
    fireEvent.click(screen.getByRole('option', { name: /局部重写/ }));
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');
    // 解释按需出现：选了会改变结果的那一档才说，而不是常驻一行表单说明。
    expect(screen.getByTestId('workflow-hint').textContent).toContain('只替换你引用的那一段');
  });

  it('falls back to a plain answer when the quote a task depended on disappears', () => {
    act(() => {
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'd1',
        path: '章节/第一章.md',
        fingerprint: 'fp-1',
        dirty: false,
        start: 0,
        end: 5,
        text: '夜色压下来',
        characters: 5,
      });
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(screen.getByRole('option', { name: /局部重写/ }));
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');

    act(() => useQuotedPassagesStore.getState().clearPassages());
    expect(useAgentStore.getState().workflow).toBe('');
    // 作者必须被告知选择被谁挪走了，而不是眼看着控件自己跳。
    expect(screen.getByRole('alert').textContent).toContain('需要先引用一段文字');
  });

  it('leaves composer completely clean on passive editor selection', () => {
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.queryByTestId('composer-quoted-passages')).toBeNull();
    expect(screen.queryByTestId('composer-reference-strip')).toBeNull();
    expect(screen.queryByRole('group', { name: '选段操作' })).toBeNull();
  });

  it('sends the chosen task type on the wire', async () => {
    const { sendMessage } = await import('../../services/agent');
    useAgentStore.getState().setWorkflow('continuity_check');
    await useAgentStore.getState().submit('alpha', 's1');
    // An empty draft never reaches the server, so seed one first.
    useAgentStore.getState().setDraft('s1', '检查伏笔');
    await useAgentStore.getState().submit('alpha', 's1');
    vi.mocked(sendMessage).mockClear();
    await useAgentStore.getState().submit('alpha', 's1');
    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(sendMessage).mock.calls[0][1]).toMatchObject({ workflow: 'continuity_check' });
  });
});

vi.mock('../blueprint/services', async () => {
  const actual = await vi.importActual<typeof import('../blueprint/services')>('../blueprint/services');
  return {
    ...actual,
    fetchBlueprintChapters: vi.fn(async () => ({
      kind: 'ok',
      value: { items: [], next_cursor: null, has_more: false },
    })),
  };
});

describe('composer slash commands and target selection', () => {
  it('/plan 能找到计划入口，不会当作普通消息发送', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '/plan' } });
    expect(screen.getByRole('option', { name: /拟定执行计划/ })).toBeTruthy();
    expect(sendMessage).not.toHaveBeenCalled();
  });
  it('does not open the slash palette for text that is not a command', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.change(composerInput(), { target: { value: '/tmp' } });

    expect(screen.queryByRole('listbox', { name: '命令建议' })).toBeNull();
  });

  it('restores a reviewable compression preview when the session is reopened', async () => {
    const { fetchLatestAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-restored', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 9, expected_checkpoint_version: 0,
      summary: '恢复后仍能审阅的摘要。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const dialog = await screen.findByRole('dialog', { name: '对话摘要预览' });
    expect(dialog.textContent).toContain(operation.summary);
    expect(screen.getByRole('button', { name: '确认使用这份摘要' })).toBeTruthy();
    expect(fetchLatestAgentContextCompression).toHaveBeenCalledWith('alpha', 's1');
  });

  it('lets the author refresh a recovered running compression until its preview is ready', async () => {
    const { fetchAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-running', status: 'running' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: '',
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 9, expected_checkpoint_version: 0,
      summary: '', error_code: '', error_message: '', version: 1, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    vi.mocked(fetchAgentContextCompression).mockResolvedValue({
      kind: 'ok', operation: { ...operation, status: 'preview_ready', summary: '恢复完成的摘要。', version: 2 },
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const dialog = await screen.findByRole('dialog', { name: '对话摘要预览' });
    fireEvent.click(within(dialog).getByRole('button', { name: '检查摘要进度' }));

    expect(await screen.findByText('恢复完成的摘要。')).toBeTruthy();
    expect(fetchAgentContextCompression).toHaveBeenCalledWith('alpha', 's1', 'compress-running');
    expect(within(dialog).getByRole('button', { name: '确认使用这份摘要' })).toBeTruthy();
  });

  it('offers an explicit retry for a recovered unknown operation and preserves its lineage', async () => {
    const { createAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-unknown-retry', status: 'outcome_unknown' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 9, expected_checkpoint_version: 0,
      summary: '', error_code: 'process_restarted', error_message: '重启后无法确认摘要结果',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    vi.mocked(createAgentContextCompression).mockImplementation(async (_projectId, _sessionId, operationId) => ({
      kind: 'ok', operation: {
        ...operation, operation_id: operationId, status: 'preview_ready', summary: '重试后可审阅的摘要。',
        retry_of_operation_id: 'compress-unknown-retry',
      },
    }));
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: null, title: '未命名',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const dialog = await screen.findByRole('dialog', { name: '对话摘要预览' });
    expect(dialog.textContent).toContain('上一次整理结果仍然未知');
    fireEvent.click(within(dialog).getByRole('button', { name: '用原对话重试' }));

    await waitFor(() => expect(createAgentContextCompression).toHaveBeenCalledWith(
      'alpha', 's1', expect.stringMatching(/^compress-/),
      expect.objectContaining({ context_version: 2, knowledge_mode: 'author' }),
      expect.objectContaining({ retryOfOperationId: 'compress-unknown-retry' }),
    ));
    expect(await screen.findByText('重试后可审阅的摘要。')).toBeTruthy();
  });

  it('shows a generated compression summary and changes later context only after explicit confirmation', async () => {
    const {
      createAgentContextCompression,
      confirmAgentContextCompression,
      cancelAgentContextCompression,
    } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-ui-1', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 14, expected_checkpoint_version: 0,
      summary: '作者希望主角去灯塔找到父亲留下的信。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(createAgentContextCompression).mockImplementation(async (_projectId, _sessionId, operationId) => ({
      kind: 'ok', operation: { ...operation, operation_id: operationId },
    }));
    vi.mocked(createAgentContextCompression).mockClear();
    vi.mocked(confirmAgentContextCompression).mockResolvedValue({
      kind: 'ok', operation: { ...operation, status: 'confirmed', version: 3 },
    });
    vi.mocked(confirmAgentContextCompression).mockClear();
    vi.mocked(cancelAgentContextCompression).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /整理对话/ }));
    const dialog = await screen.findByRole('dialog', { name: '对话摘要预览' });
    expect(dialog.textContent).toContain(operation.summary);
    expect(dialog.textContent).toContain('14 条历史消息');
    expect(dialog.textContent).toContain('完整对话历史仍保留');
    expect(confirmAgentContextCompression).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: '确认使用这份摘要' }));
    await waitFor(() => expect(confirmAgentContextCompression).toHaveBeenCalledWith(
      'alpha', 's1', vi.mocked(createAgentContextCompression).mock.calls[0][2], 0,
      expect.objectContaining({ context_version: 2, knowledge_mode: 'author' }),
    ));
    expect(cancelAgentContextCompression).not.toHaveBeenCalled();
    expect(await screen.findByText(/接下来的对话将使用第 1 版摘要/)).toBeTruthy();
  });

  it('restores the context ring when a newer request usage arrives after confirmed compression', async () => {
    const { createAgentContextCompression, confirmAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-ring', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 14, expected_checkpoint_version: 0,
      summary: '供后续请求使用的压缩摘要。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(createAgentContextCompression).mockImplementation(async (_projectId, _sessionId, operationId) => ({
      kind: 'ok', operation: { ...operation, operation_id: operationId },
    }));
    vi.mocked(confirmAgentContextCompression).mockResolvedValue({
      kind: 'ok', operation: { ...operation, status: 'confirmed', version: 3 },
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
      streams: {
        s1: { sessionId: 's1', projection: emptyProjection(), status: 'live', detail: null },
      },
    });
    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 1,
      type: 'request_budget',
      status: 'accepted',
      payload: { context_state: contextState(1, 2_500) },
    }));
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const ring = screen.getByRole('progressbar', { name: '上下文使用' });
    expect(ring.getAttribute('aria-valuetext')).toContain('2,500');
    fireEvent.click(await screen.findByRole('option', { name: /整理对话/ }));
    const dialog = await screen.findByRole('dialog', { name: '对话摘要预览' });
    fireEvent.click(within(dialog).getByRole('button', { name: '确认使用这份摘要' }));
    await waitFor(() => expect(confirmAgentContextCompression).toHaveBeenCalled());
    expect(ring.getAttribute('aria-valuetext')).toBe('上下文容量未知');

    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 2,
      type: 'request_budget',
      status: 'accepted',
      payload: {
        model_request_id: 'request-2',
        context_window: 32_000,
        estimated_input_tokens: 2_000,
        context_state: contextState(2, 2_000),
      },
    }));
    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 3,
      type: 'context_usage',
      status: 'corrected',
      payload: { context_state: contextState(3, 1_875, 'request-2') },
    }));
    const latestProjection = useAgentStore.getState().streams.s1.projection;
    expect(latestProjection.contextState?.revision).toBe(3);
    expect(projectContextUsage(latestProjection, latestProjection.contextState)?.usedTokens).toBe(1_875);
    await waitFor(() => expect(ring.getAttribute('aria-valuetext')).toContain('1,875'));
  });

  it('grows the context ring as persisted assistant text follows the last dispatched request', () => {
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
      streams: {
        s1: { sessionId: 's1', projection: emptyProjection(), status: 'live', detail: null },
      },
    });
    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 1,
      type: 'request_budget',
      status: 'accepted',
      payload: {
        model_request_id: 'request-1',
        context_window: 32_000,
        estimated_input_tokens: 2_500,
        context_state: contextState(1, 2_500),
      },
    }));
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const ring = screen.getByRole('progressbar', { name: '上下文使用' });
    expect(ring.getAttribute('aria-valuetext')).toContain('2,500');

    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 2,
      type: 'assistant_message_delta',
      payload: { text_delta: '界'.repeat(200) },
    }));

    expect(ring.getAttribute('aria-valuetext')).toContain('2,700');
  });

  it('marks the context ring unknown when a persisted event is missing after the request anchor', () => {
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
      streams: {
        s1: { sessionId: 's1', projection: emptyProjection(), status: 'live', detail: null },
      },
    });
    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 1,
      type: 'request_budget',
      status: 'accepted',
      payload: {
        model_request_id: 'request-1',
        context_window: 32_000,
        estimated_input_tokens: 2_500,
        context_state: contextState(1, 2_500),
      },
    }));
    act(() => useAgentStore.getState().ingestEvent('s1', {
      sequence: 3,
      type: 'assistant_message_delta',
      payload: { text_delta: '界'.repeat(200) },
    }));
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const ring = screen.getByRole('progressbar', { name: '上下文使用' });
    expect(ring.getAttribute('aria-valuetext')).toContain('暂不可用');
  });

  it('lets the author check a lost compression response without generating a second operation', async () => {
    const { createAgentContextCompression, fetchAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-ui-unknown', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 3, expected_checkpoint_version: 1,
      summary: '应保留人物没有寄出的信。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(createAgentContextCompression).mockResolvedValue({ kind: 'unknown', detail: 'network' });
    vi.mocked(fetchAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    vi.mocked(createAgentContextCompression).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: null, title: '未命名',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /整理对话/ }));
    expect(await screen.findByText(/结果尚未确认/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '用原对话重试' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '检查摘要进度' }));

    expect(await screen.findByText(operation.summary)).toBeTruthy();
    expect(createAgentContextCompression).toHaveBeenCalledTimes(1);
    expect(fetchAgentContextCompression).toHaveBeenCalledWith(
      'alpha', 's1', vi.mocked(createAgentContextCompression).mock.calls[0][2],
    );
  });

  it('selects a project skill from the slash palette and sends only its reference', async () => {
    const { fetchAgentSkills, sendMessage } = await import('../../services/agent');
    vi.mocked(fetchAgentSkills).mockResolvedValue({
      kind: 'ok',
      items: [{ name: 'story-review', description: 'Review story material.', fingerprint: 'a'.repeat(64) }],
      hasMore: false,
    });
    vi.mocked(sendMessage).mockClear();
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'openai-compatible', model: 'story-model', status: 'ready',
        reasoningEffort: 'low', reasoningEffortOptions: [
          { value: 'low', label: 'Low' }, { value: 'high', label: 'High' },
        ],
      }),
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    await renderComposerAfterSearchDebounce();
    fireEvent.click(screen.getByRole('option', { name: /story-review/ }));
    expect(screen.getByText('技能 · story-review')).toBeTruthy();

    fireEvent.change(composerInput(), { target: { value: '按流程检查这一段' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1]).toMatchObject({
      skills: [{ name: 'story-review', fingerprint: 'a'.repeat(64) }],
    });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).not.toHaveProperty('reasoning_effort');
  });

  it('selects a supported one-shot reasoning level from the slash palette', async () => {
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'openai-compatible', model: 'story-model', status: 'ready',
        reasoningEffort: 'low', reasoningEffortOptions: [
          { value: 'low', label: 'Low' }, { value: 'high', label: 'High' },
        ],
      }),
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('option', { name: /思考强度 · High/ }));
    fireEvent.change(composerInput(), { target: { value: '按高强度检查这一段' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1]).toMatchObject({ reasoningEffort: 'high' });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).not.toHaveProperty('reasoning_effort');
  });

  it('labels GLM-4.7-Flash choices as a thinking mode in the slash palette', () => {
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'glm', model: 'glm-4.7-flash', reasoningEffort: 'high', effectiveReasoningEffort: 'enabled',
        reasoningEffortOptions: [
          { value: 'none', label: '关闭思考' },
          { value: 'enabled', label: '开启思考' },
        ],
      }),
    });
    useAgentStore.getState().setDraft('s1', '/思考模式');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const defaultThinking = screen.getByRole('option', { name: /思考模式 · 使用模型默认/ });
    expect(defaultThinking.textContent).toContain('当前模型默认：开启思考');
    expect(screen.getByRole('option', { name: /思考模式 · 开启思考/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /思考模式 · 关闭思考/ })).toBeTruthy();
  });

  it('shows workflows and targets in one command palette and selection never sends the draft', async () => {
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.getByRole('listbox', { name: '命令建议' })).toBeTruthy();
    expect(screen.getByRole('option', { name: /按蓝图写章节/ })).toBeTruthy();
    expect(screen.getByText('目标')).toBeTruthy();
    fireEvent.click(screen.getByRole('option', { name: /按蓝图写章节/ }));

    expect(useAgentStore.getState().workflow).toBe('continue_chapter');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('selecting the current chapter as target leaves the session binding alone and exposes task details secondarily', async () => {
    const { createSession, sendMessage } = await import('../../services/agent');
    vi.mocked(createSession).mockClear();
    vi.mocked(sendMessage).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/本章');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('option', { name: /成果目标：第一章/ }));

    expect(screen.getByRole('status', { name: '成果目标' }).textContent).toContain('第一章');
    expect(useAgentStore.getState().sessions[0].chapter_id).toBe('ch_1');
    expect(createSession).not.toHaveBeenCalled();
    fireEvent.change(composerInput(), { target: { value: '继续写结尾' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1]).toMatchObject({
      targetSelection: { kind: 'chapter', id: 'ch_1' },
    });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toHaveProperty('target_selection', {
      kind: 'chapter', id: 'ch_1',
    });
    fireEvent.click(screen.getByRole('button', { name: '打开本章任务详情' }));
    expect(screen.getByRole('region', { name: '本章任务详情' })).toBeTruthy();
    expect(screen.getByRole('button', {name:'收起本章任务详情'}).getAttribute('aria-expanded')).toBe('true');
    act(() => useAgentStore.getState().setWorkflow('continue_chapter'));
    expect(screen.queryByRole('region', { name:'本章任务详情' })).toBeNull();
    expect(screen.getByRole('button', {name:'打开本章任务详情'}).getAttribute('aria-expanded')).toBe('false');
  });

  it('opens settings from the palette without submitting the draft', async () => {
    const onOpenSettings = vi.fn();
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useAgentStore.getState().setDraft('s1', '/Agent');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={onOpenSettings} />);

    fireEvent.click(screen.getByRole('option', { name: /AI 助手设置/ }));

    expect(onOpenSettings).toHaveBeenCalledOnce();
    expect(sendMessage).not.toHaveBeenCalled();
  });
});

describe('composer project context mentions', () => {
  it('keeps an @chapter in the message and context without inviting an assistant by its title', async () => {
    const { fetchAgentContextSuggestions } = await import('../../services/agent');
    const label = '第二章 雨中来信';
    const content = '@' + label + ' 核对下第二章的上章结尾和下章开头';
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValueOnce({
      kind: 'ok', hasMore: false,
      items: [{ sourceId: 'chapter:ch_2', kind: 'chapter', label, detail: '书稿/第二章.md', selectable: true }],
    });
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()] });
    useAgentStore.getState().setDraft('s1', '@第二');
    await renderComposerAfterSearchDebounce();
    fireEvent.click(await screen.findByRole('option', { name: /^第二章 雨中来信/ }));
    fireEvent.change(composerInput(), { target: { value: content } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    const message = vi.mocked(sendMessage).mock.calls[0][1];
    expect(message.content).toBe(content);
    expect(message.context?.mentioned_references).toEqual([
      { source_id: 'chapter:ch_2', kind: 'chapter', label, detail: '书稿/第二章.md' },
    ]);
    expect(message.context?.creative_team).toBeUndefined();
  });

  it('adds a searchable @ reference as a removable context tag and keeps it after later search failure', async () => {
    const { fetchAgentContextSuggestions, previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockReset();
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValueOnce({
      kind: 'ok',
      items: [{
        sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true,
      }],
      hasMore: false,
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '读取 @示例');
    await renderComposerAfterSearchDebounce();
    expect(vi.mocked(fetchAgentContextSuggestions).mock.calls).toEqual([
      ['alpha', '示例', expect.objectContaining({ limit: 50, signal: expect.any(AbortSignal) })],
    ]);
    fireEvent.click(await screen.findByRole('option', { name: /^示例人物\s+角色$/ }));
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('示例人物');
    expect(vi.mocked(fetchAgentContextSuggestions)).toHaveBeenCalledWith(
      'alpha', '示例', expect.objectContaining({ limit: 50, signal: expect.any(AbortSignal) }),
    );

    vi.mocked(fetchAgentContextSuggestions).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    const input = composerInput();
    fireEvent.change(input, { target: { value: '读取 @不存在' } });
    input.setSelectionRange(input.value.length, input.value.length);
    fireEvent.select(input);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('示例人物');

    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockClear();
    fireEvent.change(composerInput(), { target: { value: '继续读示例人物' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(vi.mocked(sendMessage)).toHaveBeenCalled());
    expect(previewAgentContext).not.toHaveBeenCalled();
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toMatchObject({
      knowledge_mode: 'author',
      source_ids: [],
      mentioned_references: [
        { source_id: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色' },
      ],
    });

    fireEvent.click(screen.getByRole('button', { name: '移除引用或选项 角色：示例人物' }));
    expect(screen.queryByRole('list', { name: '本次使用的资料与选项' })).toBeNull();
  });

  it('sets an independent character knowledge mode from slash and carries it through preview, skills, and submission', async () => {
    const { fetchAgentContextSuggestions, fetchAgentSkills, previewAgentContext, sendMessage } =
      await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [{ sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true }],
      hasMore: false,
    });
    vi.mocked(fetchAgentSkills).mockResolvedValue({ kind: 'ok', items: [], hasMore: false });
    vi.mocked(sendMessage).mockResolvedValue({
      kind: 'accepted',
      session: acceptedSession(),
      turn: { id: 'turn_pov' },
    } as never);
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '继续写 /视角');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /人物.*示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('示例人物');

    const skillsInput = composerInput();
    fireEvent.change(skillsInput, { target: { value: '继续写 /' } });
    skillsInput.setSelectionRange(skillsInput.value.length, skillsInput.value.length);
    fireEvent.select(skillsInput);
    await waitFor(() => expect(vi.mocked(fetchAgentSkills)).toHaveBeenCalledWith(
      'alpha', 's1', expect.objectContaining({ viewer_entity_id: 'ent_character' }), '',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    ));

    fireEvent.change(composerInput(), { target: { value: '继续写这一章' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(vi.mocked(previewAgentContext)).toHaveBeenCalled());
    expect(vi.mocked(previewAgentContext).mock.calls.at(-1)?.[2]).toMatchObject({
      context_version: 2,
      knowledge_mode: 'character',
      viewer_entity_id: 'ent_character',
    });
    await waitFor(() => expect(vi.mocked(sendMessage)).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toMatchObject({
      context_version: 2,
      knowledge_mode: 'character',
      viewer_entity_id: 'ent_character',
      source_ids: [],
    });
  });

  it('keeps @ references independent from POV and preserves them when slash mode changes', async () => {
    const { fetchAgentContextSuggestions } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [{ sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true }],
      hasMore: false,
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '读取 @示例');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /^示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('作者');
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('示例人物');

    const input = composerInput();
    fireEvent.change(input, { target: { value: '读取 /视角' } });
    input.setSelectionRange(input.value.length, input.value.length);
    fireEvent.select(input);
    expect(screen.queryByRole('option', { name: /设为本次视角/ })).toBeNull();
    fireEvent.click(await screen.findByRole('option', { name: /人物.*示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('示例人物');
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('示例人物');

    fireEvent.change(composerInput(), { target: { value: '读取 @示例' } });
    const mentionInput = composerInput();
    mentionInput.setSelectionRange(mentionInput.value.length, mentionInput.value.length);
    fireEvent.select(mentionInput);
    fireEvent.click(await screen.findByRole('option', { name: /^示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('示例人物');

    fireEvent.change(composerInput(), { target: { value: '读取 /作者' } });
    const authorInput = composerInput();
    authorInput.setSelectionRange(authorInput.value.length, authorInput.value.length);
    fireEvent.select(authorInput);
    fireEvent.click(await screen.findByRole('option', { name: /^知识范围 · 作者/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('作者');
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('示例人物');
  });
});

describe('composer document import', () => {
  it('opens the picker and leaves the draft untouched when the chooser is canceled', () => {
    const importDocumentBatch = vi.fn();
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    useAgentStore.getState().setDraft('s1', '取消选择后保留我');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const picker = screen.getByTestId('composer-document-import') as HTMLInputElement;
    const click = vi.spyOn(picker, 'click');

    fireEvent.click(screen.getByRole('button', { name: '添加附件' }));

    expect(click).toHaveBeenCalledOnce();
    expect(importDocumentBatch).not.toHaveBeenCalled();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('取消选择后保留我');
  });

  it('imports Markdown from the plus button, adds successful documents as @ references, and preserves the draft', async () => {
    const importDocumentBatch = vi.fn(async (_projectId: string, _batchId: string, items: Array<{ path: string; content: string }>) => ({
      kind: 'ok' as const,
      imported: items.length,
      skipped: 0,
      conflicts: 0,
      rejected: 0,
      items: items.map((item) => ({
        path: item.path,
        status: 'imported' as const,
        document_id: 'doc_new',
      })),
    }));
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    useAgentStore.getState().setDraft('s1', '先保留这条写作要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '添加附件' }));
    const picker = screen.getByTestId('composer-document-import');
    expect(picker).toBeTruthy();
    expect((picker as HTMLInputElement).accept.split(',')).toEqual(['.md', 'text/markdown', '.zip', 'application/zip', 'application/x-zip-compressed']);

    fireEvent.change(picker as HTMLInputElement, {
      target: {
        files: [{
          name: '新章节.md',
          size: 20,
          webkitRelativePath: '章节/新章节.md',
          text: async () => '# 新章节\n正文',
        }],
      },
    });

    await waitFor(() => expect(importDocumentBatch).toHaveBeenCalledWith(
      'alpha',
      expect.stringMatching(/^import-/),
      [{ path: '章节/新章节.md', content: '# 新章节\n正文' }],
    ));
    expect(await screen.findByText('文档：新章节')).toBeTruthy();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('先保留这条写作要求');
    expect(screen.getByRole('list', { name: '文档导入结果' }).textContent).toContain('已导入');
  });

  it('reports conflict, unsupported format, and oversized files individually without attaching a conflict', async () => {
    const importDocumentBatch = vi.fn(async (_projectId: string, _batchId: string, items: Array<{ path: string; content: string }>) => ({
      kind: 'ok' as const,
      imported: 0,
      skipped: 0,
      conflicts: 1,
      rejected: 0,
      items: items.map((item) => ({ path: item.path, status: 'conflict' as const, error_code: 'already_exists' })),
    }));
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(screen.getByTestId('composer-document-import'), {
      target: {
        files: [
          { name: '冲突.md', size: 2, webkitRelativePath: '', text: async () => '正文' },
          { name: '不支持.txt', size: 2, webkitRelativePath: '', text: vi.fn() },
          { name: '超限.md', size: 2_000_001, webkitRelativePath: '', text: vi.fn() },
        ],
      },
    });

    const report = await screen.findByRole('list', { name: '文档导入结果' });
    expect(importDocumentBatch).toHaveBeenCalledWith(
      'alpha',
      expect.stringMatching(/^import-/),
      [{ path: '冲突.md', content: '正文' }],
    );
    expect(report.textContent).toContain('名称冲突');
    expect(report.textContent).toContain('unsupported_type');
    expect(report.textContent).toContain('too_large');
    expect(screen.queryByText('文档：冲突')).toBeNull();
  });

  it('does not add a context reference or clear the draft when import fails', async () => {
    const importDocumentBatch = vi.fn(async () => ({ kind: 'failed' as const, detail: 'network' }));
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    useAgentStore.getState().setDraft('s1', '断线时也保留这条要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '添加附件' }));
    const picker = screen.getByTestId('composer-document-import');
    fireEvent.change(picker as HTMLInputElement, {
      target: {
        files: [{ name: '未导入.md', size: 2, webkitRelativePath: '', text: async () => '正文' }],
      },
    });

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.queryByText('文档：未导入.md')).toBeNull();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('断线时也保留这条要求');
  });
});

describe('composer 授权表达（F03 / U02）', () => {
  it('候选限制只提交一次，已进入后台准备的请求也会重置下一条消息', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'preparing', created: true, session: acceptedSession(),
      submission: { status: 'preparing', request_id: 'p1' } as never,
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(modeTrigger());
    fireEvent.change(await screen.findByRole('combobox', { name: '这条消息允许的修改' }), {
      target: { value: 'candidate_only' },
    });
    fireEvent.change(composerInput(), { target: { value: '补充人物' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls[0][1].context).toMatchObject({ write_policy: 'candidate_only' });
    act(() => useAgentStore.setState({ pending: {}, submissions: {} }));
    expect(modeTrigger().textContent).not.toContain('本次只给候选');
  });

  it.each([
    ['no_write', '本次只读'],
    ['no_candidate', '本次不建候选'],
  ])('本次写入限制 %s 随消息提交，切换会话后清空，授权档不变', async (value, label) => {
    const { setAuthorizationMode } = await import('../../services/agent');
    vi.mocked(setAuthorizationMode).mockClear();
    const view = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(modeTrigger());
    const policy = await screen.findByRole('combobox', { name: '这条消息允许的修改' });
    fireEvent.change(policy, { target: { value } });
    expect(modeTrigger().textContent).toContain(label);
    fireEvent.change(composerInput(), { target: { value: 'Compare the characters' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toMatchObject({ write_policy: value });
    expect(setAuthorizationMode).not.toHaveBeenCalled();
    view.rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    expect(modeTrigger().textContent).not.toContain(label);
  });

  it('图标入口说明当前授权，改档要走服务端', async () => {
    const { setAuthorizationMode } = await import('../../services/agent');
    useAgentStore.setState({
      sessions: [
        {
          id: 's1',
          project_id: 'alpha',
          agent_id: 'story',
          chapter_id: null,
          title: '续写',
          context: {},
          authorization_mode: 'ask',
          created_at: '2026-09-25T00:00:00+00:00',
          updated_at: '2026-09-25T00:00:00+00:00',
          archived: false,
        },
      ],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(modeTrigger().getAttribute('aria-label')).toBe('授权模式：请求批准');
    // 默认档不常驻解释行。
    expect(screen.queryByText(/每次写入或修改项目内容前/)).toBeNull();

    fireEvent.click(modeTrigger());
    expect(await screen.findByRole('dialog', { name: '授权模式' })).toBeTruthy();
    const fullAccessOption = screen.getByRole('radio', { name: /完全访问权限/ }) as HTMLInputElement;
    expect(fullAccessOption.checked).toBe(false);
    fireEvent.click(fullAccessOption);
    expect(vi.mocked(setAuthorizationMode)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(setAuthorizationMode).mock.calls[0]).toEqual(['alpha', 's1', 'full']);
  });

  it('打开授权面板或查看选项不会改变授权', async () => {
    const { setAuthorizationMode } = await import('../../services/agent');
    vi.mocked(setAuthorizationMode).mockClear();
    useAgentStore.setState({
      sessions: [
        {
          id: 's1',
          project_id: 'alpha',
          agent_id: 'story',
          chapter_id: null,
          title: '续写',
          context: {},
          authorization_mode: 'ask',
          created_at: '2026-09-25T00:00:00+00:00',
          updated_at: '2026-09-25T00:00:00+00:00',
          archived: false,
        },
      ],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(modeTrigger());
    fireEvent.keyDown(await screen.findByRole('dialog', { name: '授权模式' }), { key: 'ArrowDown' });
    expect(setAuthorizationMode).not.toHaveBeenCalled();
    expect(useAgentStore.getState().sessions[0].authorization_mode).toBe('ask');
  });
});

/** 空 vault 的真形状（实测 `GET /api/story/model-settings`）：provider=offline、model 空。 */
const settings = (overrides: Partial<ModelSettings> = {}): ModelSettings => ({
  provider: 'offline',
  baseUrl: '',
  model: '',
  timeoutSeconds: 30,
  contextWindow: null,
  contextWindowSource: '',
  reasoningEffort: 'none',
  effectiveReasoningEffort: 'none',
  reasoningEffortFallback: null,
  reasoningEffortOptions: [{ value: 'none', label: '不推理' }],
  hasApiKey: false,
  secretStorage: 'none',
  status: 'offline',
  scope: '__global__',
  ...overrides,
});

describe('composer 模型摘要（F03 / U03）', () => {
  beforeEach(() => {
    useSettingsStore.setState({ projectId: 'alpha', settings: null, loading: false, status: 'idle', detail: '' });
  });

  const summary = () => screen.getByTestId('model-summary');

  it('服务端配好模型时只显示当前模型名', () => {
    // F01 实测到的那格假话：桩 provider 已经写进服务端配置且写入成功，
    // 界面仍然显示「未配置模型」—— 因为 Composer 硬传 models={[]}。
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'glm-5.3-flash', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toBe('glm-5.3-flash');
    expect(summary().textContent).not.toContain('openai');
    expect(summary().textContent).not.toContain('未配置模型');
  });

  it('模型配置就绪后预取模型目录，首次打开选择器无需再等远端请求', async () => {
    const { fetchProviderModels } = await import('../../services/retrieval');
    vi.mocked(fetchProviderModels).mockClear();
    localStorage.clear();
    useSettingsStore.setState({
      status: 'ready',
      settings: settings({
        provider: 'openai',
        baseUrl: 'https://api.openai.com/v1',
        model: 'glm-5.3-flash',
        status: 'configured',
        hasApiKey: true,
      }),
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    await waitFor(() => expect(fetchProviderModels).toHaveBeenCalledWith('alpha'));
  });

  it('没配模型时明说没配，并给出设置入口', () => {
    useSettingsStore.setState({ status: 'ready', settings: settings() });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('未配置模型');
    expect(screen.getByRole('button', { name: /模型设置/ })).toBeTruthy();
  });

  it('读取失败不等于没配：两句不同的话，不许塌成同一格', () => {
    useSettingsStore.setState({ status: 'failed', settings: null, detail: 'network' });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('读取模型配置失败');
    expect(summary().textContent).not.toContain('未配置模型');
  });

  it('还在读的时候不许先断言「没配」', () => {
    useSettingsStore.setState({ status: 'loading', settings: null });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('读取中');
    expect(summary().textContent).not.toContain('未配置模型');
  });

  it('不再摆一个永远点不动的模型下拉', () => {
    // 那是一个假 affordance：`models={[]}` 之下它只可能是禁用的，作者点了什么也发生不了。
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'glm-5.3-flash', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.queryByRole('combobox', { name: '模型' })).toBeNull();
  });

  it('带 provider 前缀的模型只显示短名，完整 id 留在 tooltip 与读屏标签里', () => {
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'deepseek', model: 'deepseek/deepseek-v4.1-flash', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(summary().textContent).toBe('deepseek-v4.1-flash');
    const trigger = summary().closest('button');
    expect(trigger?.getAttribute('title')).toBe('deepseek/deepseek-v4.1-flash');
    expect(trigger?.getAttribute('aria-label')).toContain('deepseek/deepseek-v4.1-flash');
  });

  it('授权控件带可见文字且不再显示旧参考漏斗按钮', () => {
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'glm-5.3-flash', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.getByTestId('authorization-mode-trigger').textContent).toContain('授权');
    expect(screen.queryByTestId('reference-panel-toggle')).toBeNull();
  });

  it('摘要只读：不许从浏览器提交 provider 权威字段', () => {
    // RTK §7：provider/baseUrl/model/密钥只能来自服务端配置快照。
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'm', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.queryByRole('combobox', { name: '模型' })).toBeNull();
    expect(summary().querySelector('select, input')).toBeNull();
  });
});

describe('composer 提交与草稿（F03 验收）', () => {
  it('请求待定期间第二次提交是空操作', async () => {
    const { sendMessage } = await import('../../services/agent');
    const mock = vi.mocked(sendMessage);
    const previous = mock.getMockImplementation();
    // 计数从这条用例起算：同一个模块级 mock 在本文件前一条用例里也被调过，
    // 不清零就会把邻居的调用记到我头上（第一版正是这样误判成"守卫没生效"）。
    mock.mockClear();
    // 故意让它悬着：`fireEvent` 会把微任务冲干净，若 mock 立刻 resolve，
    // 第二击时那一笔早已落地 —— 那样测的就不是"待定期间"（第一版就是这么误判过一次）。
    let resolveFirst!: (result: Awaited<ReturnType<typeof sendMessage>>) => void;
    mock.mockImplementation(() => new Promise((resolve) => { resolveFirst = resolve; }));
    useAgentStore.getState().setDraft('s1', '写一段');
    const store = useAgentStore.getState();
    const first = store.submit('alpha', 's1');
    const second = store.submit('alpha', 's1');
    expect(await second).toBe('in-flight');
    expect(mock).toHaveBeenCalledTimes(1);
    resolveFirst({ kind: 'failed', detail: 'stubbed' });
    await first;
    mock.mockImplementation(previous ?? (async () => ({ kind: 'failed', detail: 'stubbed' })));
  });

  it('首连失败保留原文并以同一请求和上下文显式重试', async () => {
    const agentService = await import('../../services/agent');
    const send = vi.mocked(agentService.sendMessage);
    const preview = vi.mocked(agentService.previewAgentContext);
    send.mockClear();
    preview.mockClear();
    send
      .mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({
        kind: 'accepted', created: false, session: acceptedSession(), turn: { id: 'turn_recovered' } as never,
      });
    useAgentStore.getState().setDraft('s1', '断线也要保留这句写作要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect((await screen.findByRole('alert')).textContent).toContain('发送结果待核对，已保留你的输入');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('断线也要保留这句写作要求');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).readOnly).toBe(true);
    expect(screen.getByRole('button', { name: '核对后重试' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '核对后重试' }));
    await waitFor(() => expect(useAgentStore.getState().pending.s1).toBeUndefined());
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.calls[1][1]).toEqual(send.mock.calls[0][1]);
    expect(preview).not.toHaveBeenCalled();
    expect(useAgentStore.getState().drafts.s1).toBe('');
  });

  it('切走再切回，草稿一字不丢', () => {
    useAgentStore.getState().setDraft('s1', '第一章的结尾');
    const { rerender } = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('第一章的结尾');
    rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('');
    rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('第一章的结尾');
  });

  it('会话还没落地时打的字不许丢', () => {
    // 点「新建创作任务」到 sessionId 真的回来之间有一小段窗口。以前 onChange 是
    // `if (sessionId) setDraft(...)`：那一段里打的字看起来进了框，实际一个字节都没存 ——
    // 发送键永远灰着，作者写好的那句话凭空消失。浏览器规格 novel-workflow 撞在这上面
    // （旧的 tab 控件慢一拍，把竞态掩盖了）。
    const { rerender } = render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);
    const box = screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: '先把这句写下来' } });
    expect(box.value).toBe('先把这句写下来');

    // 同一条 Composer 等到 sessionId 落地（不是重新挂载一个）。
    rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(useAgentStore.getState().drafts['s1']).toBe('先把这句写下来');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('先把这句写下来');
  });
});

describe('composer prefill from the manuscript side (B13)', () => {
  const settings = { sections: ['themes', 'style'], character_ids: [], base_revision_id: 'rev7' };
  const book = { ...acceptedSession(), chapter_id: null };
  const prompt = '请拟定全书蓝图提案，只改我选中的设定，交给我审阅。其他内容保留原样。';
  function prefillSettings() {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [book] });
    render(<Composer projectId="alpha" sessionId="s1" browsedChapterId="unrelated" onOpenSettings={vi.fn()} />);
    act(() => useAgentStore.getState().prefillComposer(prompt, { targetSessionId: 's1', chapterTask: {
      projectId: 'alpha', chapterId: null, title: '拟定全书设定', candidateOnly: true, bookSelection: settings,
    } }));
  }

  function prefillVoice() {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [book] });
    render(<Composer projectId="alpha" sessionId="s1" browsedChapterId="unrelated" onOpenSettings={vi.fn()} />);
    act(() => useAgentStore.getState().prefillComposer('为小满拟声音卡', { targetSessionId: 's1', chapterTask: {
      projectId: 'alpha', chapterId: null, title: '拟声音卡', candidateOnly: true, voiceTarget: 'ent_1', voiceName: '小满',
    } }));
  }

  it('声音卡目标只用于本轮预览和提交，基于人物而非全书蓝图', async () => {
    const { previewAgentContext } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockResolvedValueOnce({ kind: 'accepted', created: false, session: book, turn: { id: 't1' } as never });
    prefillVoice();
    expect(screen.getByRole('status', { name: '本次角色声音' }).textContent).toContain('小满');
    expect(sendMessage).not.toHaveBeenCalled();
    fireEvent.change(composerInput(), { target: { value: '补充她的语气' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledOnce());
    const expected = { query: '补充她的语气', voice_target: 'ent_1', write_policy: 'candidate_only', work_scope: 'project' };
    expect(previewAgentContext).toHaveBeenCalledWith('alpha', 's1', expect.objectContaining(expected));
    const sent = vi.mocked(sendMessage).mock.calls[0][1].context;
    expect(sent).toMatchObject(expected);
    expect(sent).not.toHaveProperty('book_selection');
    expect(sent).not.toHaveProperty('chapter_id');
    expect(useAgentStore.getState().composerTargets.s1.voiceTarget).toBeUndefined();
    expect(screen.queryByRole('status', { name: '本次角色声音' })).toBeNull();
  });

  it('取消声音卡目标会保留文字并收紧到只讨论', () => {
    prefillVoice();
    fireEvent.click(screen.getByRole('button', { name: '取消本次选择' }));
    expect(modeTrigger().textContent).toContain('本次只读');
    expect(composerInput().value).toBe('为小满拟声音卡');
    expect(useAgentStore.getState().composerTargets.s1.voiceTarget).toBeUndefined();
  });

  it('作者可复核并取消设定范围，保留文字只讨论', () => {
    prefillSettings();
    const scope = screen.getByRole('status', { name: '本次全书设定' });
    expect(scope.textContent).toContain('主题');
    expect(scope.textContent).toContain('文风');
    expect(scope.textContent).not.toContain('角色声音卡');
    expect(modeTrigger().textContent).toContain('本次只给候选');
    fireEvent.click(within(scope).getByRole('button', { name: '取消本次选择' }));
    expect(screen.queryByRole('status', { name: '本次全书设定' })).toBeNull();
    expect(composerInput().value).toBe(prompt);
    expect(modeTrigger().textContent).toContain('本次只读');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('本轮设定可收紧为只读，不能切换为不受限的写入', async () => {
    prefillSettings();
    fireEvent.click(modeTrigger());
    const picker = await screen.findByRole('combobox', { name: '这条消息允许的修改' }, { timeout: 4000 });
    expect(within(picker).getAllByRole('option').map(option => option.textContent)).toEqual(['只读', '只给候选']);
    fireEvent.change(picker, { target: { value: 'no_write' } });
    expect(screen.getByRole('status', { name: '本次全书设定' }).textContent).toContain('只讨论');
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls[0][1].context).toMatchObject({ write_policy: 'no_write', book_selection: settings });
  });

  it.each(['preview', 'send'])('切项目后到达的旧设定响应不能把原输入恢复到新作品（%s）', async phase => {
    const { previewAgentContext } = await import('../../services/agent');
    let resume!: () => void;
    const delayed = new Promise<void>(resolve => { resume = resolve; });
    const failure = async () => {
      await delayed;
      return { kind: 'failed' as const, detail: '过期的设定请求' };
    };
    if (phase === 'preview') vi.mocked(previewAgentContext).mockImplementationOnce(failure);
    else vi.mocked(sendMessage).mockImplementationOnce(failure);
    vi.mocked(previewAgentContext).mockClear();
    prefillSettings();
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(phase === 'preview' ? previewAgentContext : sendMessage).toHaveBeenCalledOnce());
    await act(async () => {
      useAgentStore.getState().forgetProject('alpha');
      useAgentStore.setState({ projectId: 'beta', sessions: [{ ...book, project_id: 'beta' }] });
      resume();
    });
    expect(useAgentStore.getState()).toMatchObject({ projectId: 'beta', drafts: {}, composerTargets: {}, detail: '' });
    expect(useAgentStore.getState().drafts.s1).toBeUndefined();
    expect(sendMessage).toHaveBeenCalledTimes(phase === 'preview' ? 0 : 1);
  });

  it('定向选择同时进入预览和发送，失联后核对原请求，下一条消息不继承', async () => {
    const { previewAgentContext } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    const send = vi.mocked(sendMessage);
    send.mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({ kind: 'accepted', created: false, session: book, turn: { id: 't1' } as never });
    prefillSettings();
    expect(previewAgentContext).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await screen.findByRole('button', { name: '核对后重试' });
    const context = { book_selection: settings, query: prompt, write_policy: 'candidate_only', work_scope: 'project' };
    expect(previewAgentContext).toHaveBeenCalledWith('alpha', 's1', expect.objectContaining(context));
    expect(JSON.stringify(vi.mocked(previewAgentContext).mock.calls[0])).not.toContain('小满');
    expect(JSON.stringify(send.mock.calls[0])).not.toContain('小满');
    expect(send.mock.calls[0][1].context).toMatchObject({ ...context, context_preparation_id: 'agentprep-ctx' });
    expect(send.mock.calls[0][1].context).not.toHaveProperty('chapter_id');
    expect(screen.getByRole('status', { name: '本次全书设定' }).textContent).toContain('主题、文风');
    fireEvent.click(screen.getByRole('button', { name: '核对后重试' }));
    await waitFor(() => expect(useAgentStore.getState().pending.s1).toBeUndefined());
    expect(send.mock.calls[1][1]).toEqual(send.mock.calls[0][1]);
    expect(previewAgentContext).toHaveBeenCalledOnce();
    expect(screen.queryByRole('status', { name: '本次全书设定' })).toBeNull();
    fireEvent.change(composerInput(), { target: { value: '接着聊' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(3));
    expect(send.mock.calls[2][1].context).not.toHaveProperty('book_selection');
    expect(send.mock.calls[2][1].context).not.toHaveProperty('write_policy');
  });

  it('切章时选段和 @ 资料留在原任务，不让另一章带走', async () => {
    const { fetchAgentContextSuggestions } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok', hasMore: false,
      items: [{ sourceId: 'entity:lin', kind: 'character', label: '林夜', detail: '角色', selectable: true }],
    });
    useAgentStore.setState({ projectId: 'alpha', sessions: [acceptedSession(), { ...acceptedSession(), id: 's2', chapter_id: 'ch_2' }] });
    const view = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '分析@林夜' } });
    fireEvent.click(await screen.findByRole('option', { name: /^林夜\s+角色$/ }));
    act(() => {
      useQuotedPassagesStore.getState().addPassage({ documentId: 'd1', path: '第一章.md', fingerprint: 'f',
        dirty: false, start: 0, end: 4, text: '第一章选段', characters: 5 });
    });
    view.rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    expect(screen.queryByTestId('composer-quoted-passage')).toBeNull();
    expect(screen.queryByRole('list', { name: '本次使用的资料与选项' })).toBeNull();
    view.rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.getByTestId('composer-quoted-passage').textContent).toContain('第一章选段');
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('林夜');
    view.rerender(<Composer projectId="beta" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.queryByTestId('composer-quoted-passage')).toBeNull();
    expect(screen.queryByRole('list', { name: '本次使用的资料与选项' })).toBeNull();
  });
  it('从空白剧情图请求编排，交给对应章的续写工作流并等待发送', async () => {
    useAgentStore.setState({ projectId: 'alpha', sessions: [
      { id: 'plan', project_id: 'alpha', agent_id: 'story', chapter_id: 'c1', title: '计划', context: {},
        authorization_mode: 'auto', created_at: '', updated_at: '', archived: false },
    ] });
    const view = render(<Composer projectId="alpha" sessionId="original" onOpenSettings={vi.fn()} />);
    act(() => useAgentStore.getState().prefillComposer('请编排剧情图', {
      targetSessionId: 'plan', chapterTask: { projectId: 'alpha', chapterId: 'c1', title: '初见', planPlot: true },
    }));
    view.rerender(<Composer projectId="alpha" sessionId="plan" onOpenSettings={vi.fn()} />);
    expect(composerInput().value).toBe('请编排剧情图');
    expect(useAgentStore.getState().composerTargets.plan.target).toMatchObject({ id: 'c1' });
    expect(usePlotNavigation.getState().attachment).toMatchObject({sessionId:'plan', chapterId:'c1', chapterTitle:'初见'});
    act(() => usePlotNavigation.getState().attach(null));
    expect(useAgentStore.getState().workflow).toBe('continue_chapter');
  });

  it('切章时目标留在原任务，返回仍能看见原草稿对应的目标', () => {
    const view = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    act(() => {
      const agent = useAgentStore.getState();
      agent.setDraft('s1', '接着原计划写');
      agent.prefillComposer('接着原计划写', { targetSessionId: 's1',
        blueprintTarget: { projectId: 'alpha', chapter: { id: 'ch1', title: '早市' } } });
    });
    expect(screen.getByText(/目标：早市/)).toBeTruthy();
    view.rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    expect(screen.queryByText(/目标：早市/)).toBeNull();
    view.rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(composerInput().value).toBe('接着原计划写');
    expect(screen.getByText(/目标：早市/)).toBeTruthy();
  });

  it('dismisses a stale append choice when a newer prefill replaces the draft', () => {
    useAgentStore.getState().setDraft('s1', '原先的草稿');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    act(() => useAgentStore.getState().prefillComposer('较早的建议', true));
    expect(screen.getByRole('button', { name: '追加到末尾' })).toBeTruthy();
    act(() => useAgentStore.getState().prefillComposer('最新的创作要求'));
    expect(useAgentStore.getState().drafts.s1).toBe('最新的创作要求');
    expect(screen.queryByRole('button', { name: '追加到末尾' })).toBeNull();
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('keeps the home draft across settings remounts and asks before replacing it', () => {
    const view = render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);
    fireEvent.change(screen.getByRole('textbox', { name: '创作要求' }), { target: { value: '我已经写好的要求' } });
    act(() => useAgentStore.getState().prefillComposer('新的开篇请求', true));
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('我已经写好的要求');
    fireEvent.click(screen.getByRole('button', { name: '追加到末尾' }));
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('我已经写好的要求\n\n新的开篇请求');
    view.unmount();
    render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('我已经写好的要求\n\n新的开篇请求');
  });
  it('does not replace an existing session draft with the preserved home draft', () => {
    useAgentStore.getState().setDraft('s1', '现有会话的未发送内容');
    const view = render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);
    fireEvent.change(screen.getByRole('textbox', { name: '创作要求' }), { target: { value: '首页另一条要求' } });
    view.rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(useAgentStore.getState().drafts.s1).toBe('现有会话的未发送内容');
    expect(useAgentStore.getState().homeDrafts.alpha).toBe('首页另一条要求');
  });
  it('takes a prefilled line into the bound session draft without sending it', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    act(() => {
      useAgentStore.getState().prefillComposer('讨论《第一章》（章 ch-1）：');
    });

    // 预填落在草稿槽里等作者改，不是替他发出去。
    expect(useAgentStore.getState().drafts['s1']).toBe('讨论《第一章》（章 ch-1）：');
    expect(useAgentStore.getState().composerRequest).toBeNull();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('讨论《第一章》（章 ch-1）：');
  });

  it('从蓝图带入的原句指向本章，跳到全书时清除旧章节目标，其他项目不能接管', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const prefill = (projectId: string, chapter: {id:string; title:string} | null) => act(() => {
      useAgentStore.getState().setDraft('s1','试写这段');
      useAgentStore.getState().prefillComposer('试写这段', {targetSessionId:'s1',blueprintTarget:{projectId,chapter}});
    });
    prefill('alpha',{id:'ch1',title:'早市'});
    expect(screen.getByText(/目标：早市/)).toBeTruthy();
    prefill('beta',{id:'other',title:'其他作品'});
    expect(screen.queryByText(/目标：其他作品/)).toBeNull();
    prefill('alpha',null);
    expect(screen.queryByText(/目标：早市/)).toBeNull();
  });

  it('已有蓝图请求时另一个动作等作者选择，不把要求写进上一段引文', () => {
    useAgentStore.getState().setDraft('s1','先试写上一场。');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    act(() => useAgentStore.getState().prefillComposer('另拟大纲', {
      preserveDraft:true, targetSessionId:'s1',blueprintTarget:{projectId:'alpha',chapter:{id:'ch2',title:'晚饭'}},
    }));
    expect(useAgentStore.getState().drafts.s1).toBe('先试写上一场。');
    expect(screen.queryByRole('button',{name:'追加到末尾'})).toBeNull();
    expect(screen.queryByText(/目标：晚饭/)).toBeNull();
    fireEvent.click(screen.getByRole('button',{name:'替换输入内容'}));
    expect(useAgentStore.getState().drafts.s1).toBe('另拟大纲');
    expect(screen.getByText(/目标：晚饭/)).toBeTruthy();
  });

  it('drops a prefill aimed at another session instead of writing it into this draft', () => {
    useAgentStore.getState().setDraft('s1', '这个会话原有的草稿');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    act(() => {
      useAgentStore.getState().prefillComposer('只给 s2 的请求', { targetSessionId: 's2' });
    });

    expect(useAgentStore.getState().drafts['s1']).toBe('这个会话原有的草稿');
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });

  it('clears a preserved prefill request after consuming it', () => {
    useAgentStore.getState().setDraft('s1', '已有草稿');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    act(() => {
      useAgentStore.getState().prefillComposer('追加的请求', {
        preserveDraft: true,
        targetSessionId: 's1',
      });
    });

    expect(useAgentStore.getState().composerRequest).toBeNull();
    expect(useAgentStore.getState().drafts['s1']).toBe('已有草稿');
  });

  it('keeps a prefill typed before a session exists, and writes it through once one lands', () => {
    const { rerender } = render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);

    act(() => {
      useAgentStore.getState().prefillComposer('审阅本章已保存正文：保存版本 rev-ch-1。');
    });
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('审阅本章已保存正文：保存版本 rev-ch-1。');

    rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(useAgentStore.getState().drafts['s1']).toBe('审阅本章已保存正文：保存版本 rev-ch-1。');
  });
});

describe('任务章与浏览章不一致（B10）', () => {
  const row = (id: string, chapterId: string | null, title: string) => ({
    id,
    project_id: 'alpha',
    agent_id: 'story',
    chapter_id: chapterId,
    title,
    context: {},
    authorization_mode: 'ask' as const,
    created_at: '',
    updated_at: '',
    archived: false,
  });

  it('不把要求悄悄发给另一章：先让作者选「新建本章会话」或「切到本章任务」', async () => {
    const onSelectTask = vi.fn();
    const onSessionCreated = vi.fn();
    const { createSession } = await import('../../services/agent');
    vi.mocked(createSession).mockResolvedValue({
      kind: 'ok',
      session: row('s_new', 'ch_2', '未命名任务'),
    });
    useAgentStore.setState({
      sessions: [row('s1', 'ch_1', '第一章任务'), row('s2', 'ch_2', '第二章任务')],
    });
    render(
      <Composer
        projectId="alpha"
        sessionId="s1"
        onOpenSettings={vi.fn()}
        browsedChapterId="ch_2"
        onSelectTask={onSelectTask}
        onSessionCreated={onSessionCreated}
      />,
    );

    const notice = await screen.findByTestId('chapter-mismatch-notice');
    expect(notice.textContent).toContain('对应的章节和当前蓝图不同');

    fireEvent.click(within(notice).getByRole('button', { name: '切到本章任务' }));
    expect(onSelectTask).toHaveBeenCalledWith('s2');

    fireEvent.click(within(notice).getByRole('button', { name: '新建本章对话' }));
    await waitFor(() =>
      expect(createSession).toHaveBeenCalledWith('alpha', expect.objectContaining({ chapterId: 'ch_2' })),
    );
    await waitFor(() => expect(onSessionCreated).toHaveBeenCalledWith('s_new'));
  });

  it('同一章时不打扰作者', async () => {
    useAgentStore.setState({ sessions: [row('s1', 'ch_2', '第二章任务')] });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} browsedChapterId="ch_2" />);

    expect(screen.queryByTestId('chapter-mismatch-notice')).toBeNull();
  });
});

it('新作品起步位于slash入口，不新增首页工作流，也不替作者发送', async () => {
  const { sendMessage } = await import('../../services/agent');
  vi.mocked(sendMessage).mockClear();
  useAgentStore.getState().setDraft('s1', '/新作品');
  render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
  fireEvent.click(await screen.findByRole('option', { name: /新作品起步/ }));
  await waitFor(() => expect((composerInput() as HTMLTextAreaElement).value).toContain('全书蓝图'));
  expect(sendMessage).not.toHaveBeenCalled();
});

describe('Wave 2D: home controls, /goal, non-blocking send & clickable context ring', () => {
  it('unlocks authorization mode & knowledge scope controls on home screen and carries chosen mode into first session', async () => {
    const { createSession, sendMessage } = await import('../../services/agent');
    vi.mocked(createSession).mockResolvedValue({
      kind: 'ok',
      session: {
        id: 'home_s1', project_id: 'alpha', agent_id: 'story', chapter_id: null,
        title: '新对话', context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      },
    });
    vi.mocked(sendMessage).mockResolvedValue({
      kind: 'ok',
      turn: { id: 't1', status: 'queued' },
    } as never);
    useAgentStore.setState({ projectId: 'alpha', status: 'ready', sessions: [], activeSessionId: null, homeDrafts: { alpha: '先帮我构思开篇' } });

    render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} onSessionCreated={vi.fn()} />);
    const authButton = screen.getByRole('button', { name: /授权模式：/ });
    expect((authButton as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByTestId('pov-status') as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByTestId('reference-panel-toggle')).toBeNull();

    fireEvent.click(authButton);
    fireEvent.click(await screen.findByRole('radio', { name: /请求批准/ }));
    fireEvent.click(screen.getByRole('button', { name: /发送/ }));

    await waitFor(() =>
      expect(createSession).toHaveBeenCalledWith('alpha', expect.objectContaining({ authorizationMode: 'ask' })),
    );
  });

  it('auto-creates a session and opens GoalPanel when /goal is triggered on home screen', async () => {
    const { createSession } = await import('../../services/agent');
    const onSessionCreated = vi.fn();
    const onOpenGoal = vi.fn();
    vi.mocked(createSession).mockResolvedValue({
      kind: 'ok',
      session: {
        id: 'goal_s1', project_id: 'alpha', agent_id: 'story', chapter_id: null,
        title: '创作目标', context: {}, authorization_mode: 'auto', created_at: '', updated_at: '', archived: false,
      },
    });
    useAgentStore.setState({ projectId: 'alpha', status: 'ready', sessions: [], activeSessionId: null, homeDrafts: { alpha: '' } });

    render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} onSessionCreated={onSessionCreated} onOpenGoal={onOpenGoal} />);
    fireEvent.change(composerInput(), { target: { value: '/goal' } });
    fireEvent.click(await screen.findByRole('option', { name: /开启目标模式/ }));
    await waitFor(() => expect(createSession).toHaveBeenCalled());
    await waitFor(() => expect(onSessionCreated).toHaveBeenCalledWith('goal_s1'));
    await waitFor(() => expect(onOpenGoal).toHaveBeenCalled());
  });

  it('sends quoted passages directly without calling previewAgentContext or showing the reference strip', async () => {
    const { previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockResolvedValue({
      kind: 'accepted',
      created: false,
      session: acceptedSession(),
      turn: { id: 't-ref', status: 'queued' },
    } as never);
    useQuotedPassagesStore.getState().addPassage({
      documentId: 'doc-ref',
      path: '01.md',
      fingerprint: 'fp-1',
      dirty: false,
      start: 0,
      end: 4,
      text: '一段正文',
      characters: 4,
    });
    useQuotedPassagesStore.getState().addPassage({
      documentId: 'doc-ref',
      path: '01.md',
      fingerprint: 'fp-1',
      dirty: false,
      start: 10,
      end: 14,
      text: '另一段落',
      characters: 4,
    });
    useAgentStore.setState({
      projectId: 'alpha', status: 'ready', activeSessionId: 's1',
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'auto', created_at: '', updated_at: '', archived: false,
      }],
      drafts: { s1: '帮我润色这两段' },
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.getAllByTestId('composer-quoted-passage')).toHaveLength(2);
    expect(screen.queryByTestId('composer-reference-strip')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /发送/ }));

    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(previewAgentContext).not.toHaveBeenCalled();
    expect(screen.queryByTestId('context-reference-panel')).toBeNull();
    expect(vi.mocked(sendMessage).mock.calls[0][1]).toMatchObject({
      context: {
        work_scope: 'project',
        quoted_passages: [
          { document_id: 'doc-ref', path: '01.md', fingerprint: 'fp-1', start: 0, end: 4, text: '一段正文' },
          { document_id: 'doc-ref', path: '01.md', fingerprint: 'fp-1', start: 10, end: 14, text: '另一段落' },
        ],
      },
    });
    await waitFor(() => expect(useQuotedPassagesStore.getState().passages).toHaveLength(0));
  });

  it('opens compression dialog when clicking the context usage ring', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const ring = screen.getByRole('button', { name: '查看用量与整理对话' });
    fireEvent.click(ring);
    expect(await screen.findByRole('dialog', { name: '对话摘要预览' })).toBeTruthy();
  });
});

it('从起步进入正文时先保护原输入，确认后才切到原章节工作流和目标', async () => {
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()] });
  const guideService = await import('../creation-guidance/service');
  const read = vi.spyOn(guideService, 'readCreationGuide').mockResolvedValue({ kind: 'ok', value: {
    project_id: 'alpha', instance: 'guide-instance', eligible: false, phase: 'ready_to_write', fingerprint: 'f',
    control: { status: 'active', version: 3, skipped: [], source_book_revision_id: 'b1', target_chapter_id: 'ch_1' },
    facts: { manuscript: 'present', materials: true, book_alignment: 'adopted' },
    blueprint: { scope_key: 'book', draft_id: null, draft_revision: null, adopted_revision_id: 'b1', content_hash: 'h', source_changed: false },
    chapter: { id: 'ch_1', adopted_revision_id: 'c1', alignment: 'adopted' },
  } });
  try {
    useAgentStore.getState().setDraft('s1', '我正在输入的要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '起草正文草稿' }));
    await screen.findByRole('region', { name: '保留已有创作要求' });
    expect(useAgentStore.getState().workflow).toBe('');
    fireEvent.click(screen.getByRole('button', { name: '保留原内容' }));
    expect(composerInput().value).toBe('我正在输入的要求');
    expect(useAgentStore.getState().workflow).toBe('');
    fireEvent.click(screen.getByRole('button', { name: '起草正文草稿' }));
    fireEvent.click(await screen.findByRole('button', { name: '替换输入内容' }));
    await waitFor(() => expect(useAgentStore.getState().workflow).toBe('continue_chapter'));
    expect(composerInput().value).toContain('按目标章节蓝图起草正文');
    expect(composerInput().value).toContain('确认剧情图');
    expect(vi.mocked(sendMessage)).not.toHaveBeenCalled();
  } finally { read.mockRestore(); }
});

it('已保存正文走审校工作流，作者点击发送后才提交绑定本章的只读请求', async () => {
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready',
    sessions: [{ ...acceptedSession(), chapter_id: null }] });
  const guideService = await import('../creation-guidance/service');
  const read = vi.spyOn(guideService, 'readCreationGuide').mockResolvedValue({ kind: 'ok', value: {
    project_id: 'alpha', instance: 'guide-instance', eligible: false, phase: 'existing_work', fingerprint: 'f',
    control: { status: 'active', version: 3, skipped: [], source_book_revision_id: null, target_chapter_id: 'ch_1' },
    facts: { manuscript: 'present', materials: true, book_alignment: 'empty' },
    blueprint: { scope_key: 'book', draft_id: null, draft_revision: null, adopted_revision_id: null, content_hash: 'h', source_changed: false },
    chapter: { id: 'ch_1', adopted_revision_id: 'c1', alignment: 'adopted', progress: {
      version: 1, chapter_id: 'ch_1', step: 'review_consistency', fingerprint: 'review1', alignment: 'adopted',
      blueprint_revision_id: 'c1', body: { state: 'present', revision_id: 'v1', fingerprint: 'hash' }, plot: null,
    } },
  } });
  try {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(screen.getByRole('button', { name: '只读检查一致性' }));
    await waitFor(() => expect(composerInput().value).toContain('一致性'));
    expect(sendMessage).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1]).toMatchObject({
      workflow: 'continuity_check',
      context: { write_policy: 'no_write', work_scope: 'chapter', chapter_id: 'ch_1' },
    });
  } finally { read.mockRestore(); }
});

it('切到人物视角时收起作者起步提示，不继续读取作者全局事实', async () => {
  const guideService = await import('../creation-guidance/service');
  const read = vi.spyOn(guideService, 'readCreationGuide').mockResolvedValue({ kind: 'ok', value: {
    project_id: 'alpha', instance: 'i', eligible: true, phase: 'exploring', fingerprint: 'f',
    control: { status: 'active', version: 1, skipped: [], source_book_revision_id: null, target_chapter_id: null },
    facts: { manuscript: 'absent', materials: false, book_alignment: 'empty' },
    blueprint: { scope_key: 'book', draft_id: null, draft_revision: null, adopted_revision_id: null, content_hash: 'h', source_changed: false }, chapter: null,
  } });
  const { fetchAgentContextSuggestions } = await import('../../services/agent');
  vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({ kind: 'ok', items: [
    { sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true },
  ], hasMore: false });
  try {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    await screen.findByTestId('creation-guide-toggle');
    fireEvent.change(composerInput(), { target: { value: '/视角' } });
    fireEvent.click(await screen.findByRole('option', { name: /人物.*示例人物/ }));
    expect(screen.queryByRole('region', { name: '新作品起步' })).toBeNull();
    const calls = read.mock.calls.length;
    fireEvent.focus(window);
    await act(async () => {});
    expect(read).toHaveBeenCalledTimes(calls);
  } finally { read.mockRestore(); }
});

describe('Composer 交互增强（会话隔离、选段锁定与拖拽上传）', () => {
  it('在已有会话之间切换时重置 workflow，不串台到下一条任务', async () => {
    useAgentStore.setState({
      sessions: [
        { id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: null, title: '任务一', context: {}, authorization_mode: 'auto', created_at: '', updated_at: '', archived: false },
        { id: 's2', project_id: 'alpha', agent_id: 'story', chapter_id: null, title: '任务二', context: {}, authorization_mode: 'auto', created_at: '', updated_at: '', archived: false },
      ],
    });
    const { rerender } = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    act(() => {
      useAgentStore.getState().setWorkflow('continue_chapter');
    });
    expect(useAgentStore.getState().workflow).toBe('continue_chapter');

    rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    await waitFor(() => expect(useAgentStore.getState().workflow).toBe(''));
  });

  it('支持逐条移除引用和清空全部引用，并保持编辑器选区不影响', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    act(() => {
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'd1', path: '章节/第一章.md', fingerprint: 'fp-1', dirty: false,
        start: 0, end: 5, text: '夜色压下来', characters: 5,
      });
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'd1', path: '章节/第一章.md', fingerprint: 'fp-1', dirty: false,
        start: 6, end: 11, text: '风停在门外', characters: 5,
      });
    });

    expect(screen.getAllByTestId('composer-quoted-passage')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: '移除引用 第一章 第 1–5 字' }));
    expect(screen.getAllByTestId('composer-quoted-passage')).toHaveLength(1);

    act(() => {
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'd1', path: '章节/第一章.md', fingerprint: 'fp-1', dirty: false,
        start: 0, end: 5, text: '夜色压下来', characters: 5,
      });
    });
    expect(screen.getAllByTestId('composer-quoted-passage')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: '清空全部引用' }));
    await waitFor(() => expect(screen.queryByTestId('composer-quoted-passages')).toBeNull());
  });

  it('支持直接拖拽 Skill ZIP 到输入区附加', async () => {
    const { uploadAgentSkillArchive } = await import('../../services/agent');
    vi.mocked(uploadAgentSkillArchive).mockResolvedValue({
      kind: 'ok',
      attachment: { archiveId: 'a'.repeat(32), filename: 'demo-skill.zip', sha256: 'b'.repeat(64), sizeBytes: 10 },
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const zip = new File([new Uint8Array(10)], 'demo-skill.zip', { type: 'application/zip' });
    fireEvent.drop(screen.getByTestId('composer'), { dataTransfer: { files: [zip], types: ['Files'] } });

    await waitFor(() => expect(uploadAgentSkillArchive).toHaveBeenCalledWith('alpha', 's1', zip));
    expect(await screen.findByText('技能包 · demo-skill.zip')).toBeTruthy();
  });
});

describe('Composer @ 与 / 增强修复', () => {
  it('supports English slash aliases including /compact and /compac', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const input = composerInput();

    fireEvent.change(input, { target: { value: '/compac' } });
    expect(screen.getByRole('option', { name: /整理对话/ })).toBeTruthy();

    fireEvent.change(input, { target: { value: '/压缩上下文' } });
    expect(screen.getByRole('option', { name: /整理对话/ })).toBeTruthy();
    fireEvent.change(input, { target: { value: '/settings' } });
    expect(screen.getByRole('option', { name: /AI 助手设置/ })).toBeTruthy();

    fireEvent.change(input, { target: { value: '/review' } });
    expect(screen.getByRole('option', { name: /审校并修订章节/ })).toBeTruthy();

    fireEvent.change(input, { target: { value: '/draft' } });
    expect(screen.getByRole('option', { name: /按蓝图写章节/ })).toBeTruthy();

    fireEvent.change(input, { target: { value: '/canon' } });
    expect(screen.getByRole('option', { name: /补全故事设定/ })).toBeTruthy();

    fireEvent.change(input, { target: { value: '/rewrite' } });
    expect(screen.getByRole('option', { name: /局部重写/ })).toBeTruthy();
  });

  it('keeps the slash menu open while typing an async skill name and preserves backend tag-matched skills', async () => {
    const { fetchAgentSkills } = await import('../../services/agent');
    let resolveSkills: ((value: { kind: 'ok'; items: Array<{ name: string; description: string; fingerprint: string }>; hasMore: boolean }) => void) | null = null;
    vi.mocked(fetchAgentSkills).mockReset();
    vi.mocked(fetchAgentSkills).mockImplementation(() => new Promise((resolve) => {
      resolveSkills = resolve;
    }));
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const input = composerInput();

    fireEvent.change(input, { target: { value: '/' } });
    fireEvent.change(input, { target: { value: '/skill review' } });
    await waitFor(() => expect(vi.mocked(fetchAgentSkills).mock.calls.at(-1)?.[3]).toBe('review'));

    await act(async () => {
      resolveSkills?.({
        kind: 'ok',
        items: [{ name: 'tag-only-helper', description: '通用助手', fingerprint: 'c'.repeat(64) }],
        hasMore: false,
      });
    });

    expect(await screen.findByRole('option', { name: /tag-only-helper/ })).toBeTruthy();
  });

  it('keeps the previous project’s documents out of the target palette during a switch', () => {
    useTreeStore.setState({
      projectId: 'alpha', status: 'ready',
      tree: { orphaned: [], root: [{
        kind: 'document', id: 'old', documentId: 'old', name: '甲的底稿.md', path: '甲的底稿.md',
        modified: '', size: 0, type: 'text/markdown', tags: [],
      }] },
    });
    const view = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '/target' } });
    expect(screen.getByRole('option', { name: /甲的底稿/ })).toBeTruthy();
    view.rerender(<Composer projectId="beta" sessionId="s2" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '/target' } });
    expect(screen.getByRole('option', { name: /未指定目标/ })).toBeTruthy();
    expect(screen.queryByRole('option', { name: /甲的底稿/ })).toBeNull();
    // load() updates the project ID before replacing the previous root.
    act(() => useTreeStore.setState({ projectId: 'beta', status: 'loading' }));
    expect(screen.queryByRole('option', { name: /甲的底稿/ })).toBeNull();
  });

  it('finds documents beyond the first 12 directly in the slash menu', () => {
    const nodes = Array.from({ length: 15 }, (_, index) => ({
      kind: 'document' as const,
      id: `doc-${index + 1}`,
      documentId: `doc-${index + 1}`,
      name: index === 14 ? '终章伏笔清单.md' : `note-${String(index + 1).padStart(2, '0')}.md`,
      path: index === 14 ? 'notes/终章伏笔清单.md' : `notes/note-${String(index + 1).padStart(2, '0')}.md`,
      modified: '', size: 0, type: 'text/markdown', tags: [],
    }));
    useTreeStore.setState({
      projectId: 'alpha', status: 'ready',
      tree: { orphaned: [], root: nodes },
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '/终章伏笔' } });
    expect(screen.getByRole('option', { name: /终章伏笔清单/ })).toBeTruthy();
  });

  it('shows hasMore truncation notice for @ mentions and enforces the 8-skill limit', async () => {
    const { fetchAgentContextSuggestions, fetchAgentSkills } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [{ sourceId: 'entity:e1', kind: 'character', label: '甲', detail: '角色', selectable: true }],
      hasMore: true,
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '@甲' } });
    expect(await screen.findByRole('option', { name: /仅显示前 50 项/ })).toBeTruthy();

    vi.mocked(fetchAgentSkills).mockResolvedValue({
      kind: 'ok',
      items: Array.from({ length: 9 }, (_, index) => ({
        name: `skill-${index + 1}`,
        description: `技能 ${index + 1}`,
        fingerprint: String(index + 1).repeat(64).slice(0, 64),
      })),
      hasMore: false,
    });
    fireEvent.change(composerInput(), { target: { value: '/' } });
    for (let i = 1; i <= 8; i += 1) {
      fireEvent.click(await screen.findByRole('option', { name: new RegExp(`skill-${i}\\b`) }));
      fireEvent.change(composerInput(), { target: { value: '/' } });
    }
    const ninth = await screen.findByRole('option', { name: /skill-9\b/ }) as HTMLButtonElement;
    expect(ninth.disabled).toBe(true);
    expect(screen.getByRole('option', { name: /最多选择 8 个技能/ })).toBeTruthy();
  });

  it('does not insert plain-text displayToken for slash commands and exposes a removable reasoning-effort chip', async () => {
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'openai-compatible', model: 'story-model', status: 'ready',
        reasoningEffort: 'low', reasoningEffortOptions: [
          { value: 'low', label: 'Low' }, { value: 'high', label: 'High' },
        ],
      }),
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const input = composerInput();

    fireEvent.change(input, { target: { value: '/' } });
    fireEvent.click(screen.getByRole('option', { name: /思考强度 · High/ }));
    expect(input.value).toBe('');
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('思考强度 · High');

    fireEvent.click(screen.getByRole('button', { name: '移除引用或选项 思考强度 · High' }));
    expect(screen.queryByRole('list', { name: '本次使用的资料与选项' })).toBeNull();
  });

  it('clears @ selectedReferences on accepted send while keeping sticky targetSelection', async () => {
    const { fetchAgentContextSuggestions, sendMessage } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [{ sourceId: 'entity:ent_ref', kind: 'character', label: '林夜', detail: '角色', selectable: true }],
      hasMore: false,
    });
    vi.mocked(sendMessage).mockResolvedValue({
      kind: 'accepted',
      session: acceptedSession(),
      turn: { id: 'turn_clear' },
    } as never);
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const input = composerInput();

    fireEvent.change(input, { target: { value: '/本章' } });
    fireEvent.click(screen.getByRole('option', { name: /成果目标：第一章/ }));
    expect(input.value).toBe('');
    expect(screen.getByRole('status', { name: '成果目标' }).textContent).toContain('持续生效');

    fireEvent.change(input, { target: { value: '分析@林夜' } });
    fireEvent.click(await screen.findByRole('option', { name: /^林夜\s+角色$/ }));
    expect(input.value).toBe('分析@林夜 ');
    expect(screen.getByRole('list', { name: '本次使用的资料与选项' }).textContent).toContain('林夜');

    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByRole('list', { name: '本次使用的资料与选项' })).toBeNull());
    expect(screen.getByRole('status', { name: '成果目标' }).textContent).toContain('第一章');
  });
});

describe('Composer 选段引用与预检失败反馈', () => {
  it('surfaces previewAgentContext refused (413) and network timeout errors inline and restores the draft for rewrite_selection', async () => {
    const { previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    act(() => {
      useQuotedPassagesStore.getState().quoteForRewrite({
        documentId: 'd1', path: '章节/第一章.md', fingerprint: 'fp-1', dirty: false,
        start: 0, end: 5, text: '夜色压下来', characters: 5,
      });
    });
    useAgentStore.getState().setDraft('s1', '请润色这段描写');
    vi.mocked(previewAgentContext).mockResolvedValueOnce({
      kind: 'refused',
      status: 413,
      message: '选段内容过大，请缩短后重试',
    } as never);

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect((await screen.findByRole('alert')).textContent).toContain('准备参考资料失败：选段内容过大，请缩短后重试');
    expect(composerInput().value).toBe('请润色这段描写');
    expect(sendMessage).not.toHaveBeenCalled();

    vi.mocked(previewAgentContext).mockResolvedValueOnce({ kind: 'failed', detail: 'network' } as never);
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect((await screen.findByRole('alert')).textContent).toContain('整理选中段落的参考资料超时或网络失败，输入已保留，请重试。');
    expect(composerInput().value).toBe('请润色这段描写');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('passes submitted draft text as query to previewAgentContext on rewrite_selection and does not spuriously block on stale preview when reference panel is closed', async () => {
    const { previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockResolvedValue({ kind: 'ok', turn: { id: 't-query', status: 'queued' } } as never);
    act(() => {
      useQuotedPassagesStore.getState().quoteForRewrite({
        documentId: 'd1', path: '章节/第一章.md', fingerprint: 'fp-1', dirty: false,
        start: 0, end: 5, text: '夜色压下来', characters: 5,
      });
    });
    useAgentStore.getState().setDraft('s1', '旧草稿');
    vi.mocked(previewAgentContext).mockResolvedValueOnce({
      kind: 'ok',
      preview: {
        project_id: 'alpha', session_id: 's1', scene: 'chapter_generation', chapter_id: 'ch_1', scope: 'author',
        context_version: 2, work_scope: 'selection', knowledge_mode: 'inherit',
        fingerprint: 'fp-fresh', preparation_id: 'prep-fresh', viewer_filter_applied: false,
        purpose_applied: 'author_view', manifest: [], coverage_gaps: [],
        budget: { selected_count: 0, used_chars: 0, max_chars: 50000 }, pins: { resolved: [], refused: [] },
      },
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const input = composerInput();
    fireEvent.change(input, { target: { value: '请把这段改得更紧凑' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => expect(previewAgentContext).toHaveBeenCalled());
    expect(vi.mocked(previewAgentContext).mock.calls.at(-1)?.[2]).toMatchObject({
      query: '请把这段改得更紧凑',
      workflow: 'rewrite_selection',
    });
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(screen.queryByText('资料有更新，请确认后再发送。')).toBeNull();
  });

  it('focuses composer input when a passage is quoted and preserves quoted passages across new conversation creation when preview fails', async () => {
    const { createSession, previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(createSession).mockResolvedValueOnce({
      kind: 'ok',
      session: {
        id: 'new_s1', project_id: 'alpha', agent_id: 'story', chapter_id: null, title: '新对话',
        context: {}, authorization_mode: 'auto', created_at: '', updated_at: '', archived: false,
      },
    } as never);
    vi.mocked(previewAgentContext).mockResolvedValueOnce({ kind: 'failed', detail: 'network' } as never);
    vi.mocked(sendMessage).mockClear();
    useAgentStore.setState({ activeSessionId: null, sessions: [], homeDrafts: { alpha: '帮我改写' } });

    const { rerender } = render(
      <Composer
        projectId="alpha"
        sessionId={null}
        onOpenSettings={vi.fn()}
        onSessionCreated={(id) => {
          rerender(<Composer projectId="alpha" sessionId={id} onOpenSettings={vi.fn()} />);
        }}
      />,
    );
    const input = composerInput();
    expect(document.activeElement).not.toBe(input);

    act(() => {
      useQuotedPassagesStore.getState().quoteForRewrite({
        documentId: 'd1', path: '章节/第一章.md', fingerprint: 'fp-1', dirty: false,
        start: 0, end: 5, text: '夜色压下来', characters: 5,
      });
    });

    await waitFor(() => expect(document.activeElement).toBe(input));
    expect(input.getAttribute('placeholder')).toContain('引用段落');
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');

    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('超时或网络失败'));
    expect(screen.getAllByTestId('composer-quoted-passage')).toHaveLength(1);
    expect(screen.getByTestId('composer-quoted-passage').textContent).toContain('夜色压下来');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('clears quoted passages immediately on send while in-flight, snapshots them onto the optimistic message, and restores them on failure only if empty', async () => {
    const { sendMessage } = await import('../../services/agent');
    let resolveSend!: (value: unknown) => void;
    vi.mocked(sendMessage).mockImplementationOnce(
      () => new Promise((resolve) => {
        resolveSend = resolve;
      }) as never,
    );
    act(() => {
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'doc-1',
        path: '章节/第一章.md',
        fingerprint: 'fp-1',
        dirty: false,
        start: 2,
        end: 8,
        text: '被立即清走',
        characters: 5,
      });
    });
    useAgentStore.setState({
      projectId: 'alpha',
      status: 'ready',
      activeSessionId: 's1',
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'auto', created_at: '', updated_at: '', archived: false,
      }],
      drafts: { s1: '润色这段' },
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.getAllByTestId('composer-quoted-passage')).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    // While sendMessage is still pending, passages are already cleared from Composer and snapshotted on optimistic message.
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(useQuotedPassagesStore.getState().passages).toHaveLength(0);
    expect(screen.queryByTestId('composer-quoted-passages')).toBeNull();
    expect(useAgentStore.getState().optimisticMessages.s1?.quotedPassages).toMatchObject([
      { path: '章节/第一章.md', start: 2, end: 8, text: '被立即清走' },
    ]);

    // When submission fails and user has not added new passages, restore the snapshot.
    await act(async () => {
      resolveSend({ kind: 'failed', detail: 'boom' });
    });
    await waitFor(() => expect(useQuotedPassagesStore.getState().passages).toHaveLength(1));
    expect(useQuotedPassagesStore.getState().passages[0]?.text).toBe('被立即清走');

    // If the user adds a new passage while the next request is in-flight, failure must NOT overwrite it.
    let resolveSecond!: (value: unknown) => void;
    vi.mocked(sendMessage).mockImplementationOnce(
      () => new Promise((resolve) => {
        resolveSecond = resolve;
      }) as never,
    );
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(2));
    expect(useQuotedPassagesStore.getState().passages).toHaveLength(0);

    act(() => {
      useQuotedPassagesStore.getState().addPassage({
        documentId: 'doc-2',
        path: '章节/第二章.md',
        fingerprint: 'fp-2',
        dirty: false,
        start: 0,
        end: 4,
        text: '新加引用',
        characters: 4,
      });
    });

    await act(async () => {
      resolveSecond({ kind: 'failed', detail: 'boom-2' });
    });
    expect(useQuotedPassagesStore.getState().passages.map((item) => item.text)).toEqual(['新加引用']);
  });
});

describe('一次创作请求的协作范围', () => {
  beforeEach(() => {
    vi.mocked(fetchAgentSkills).mockClear().mockResolvedValue({ kind: 'ok', items: [], hasMore: false });
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', status: 'ready', sessions: [acceptedSession()] });
    vi.mocked(sendMessage).mockResolvedValue({
      kind: 'accepted', session: acceptedSession(), created: true, turn: { id: 't-team' },
    } as never);
    vi.spyOn(simulationApi, 'fetchCustomAgents').mockClear().mockResolvedValue({ kind: 'ok', value: {
      project_id: 'alpha', agents: [
        { agent_id: 'x', name: '灯下', role_kind: 'analyst', provider_route: 'local-openai', model: 'book-test',
          auto_participate: false, specialties: ['悬疑'] },
        { agent_id: 'y', name: '角色', role_kind: 'character', entity_id: 'story-character' },
      ],
    } } as never);
  });

  it('仅展开指定协作时读取正文审读名单，按中文点名后只传本轮角色标识', async () => {
    vi.mocked(fetchAgentSkills).mockResolvedValue({
      kind: 'ok', items: [], hasMore: false,
      proseReviewers: ['expert_deai', 'expert_style_consistency', 'unknown_role'],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '对照第一章看看这章的语言。' } });
    fireEvent.click(screen.getByTestId('pov-status'));
    fireEvent.click(await screen.findByRole('button', { name: /本轮协作.*按需/ }));
    expect(fetchAgentSkills).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '指定协作' }));
    const group = within(await screen.findByRole('group', { name: '正文审读' }));
    expect(vi.mocked(fetchAgentSkills).mock.calls[0].slice(0, 4)).toEqual(['alpha', 's1', {}, 'expert-']);
    expect(group.getAllByRole('checkbox')).toHaveLength(2);
    fireEvent.click(group.getByRole('checkbox', { name: /去 AI 味专家/ }));
    fireEvent.click(group.getByRole('checkbox', { name: /文风一致性检查专家/ }));
    expect(screen.getByText(/2 位助手共最多 6 次/)).toBeTruthy();
    expect(fetchAgentSkills).toHaveBeenCalledTimes(1);
    const summary = screen.getByRole('button', { name: /本轮协作.*指定协作/ });
    fireEvent.click(summary);
    expect(summary.textContent).toContain('去 AI 味专家、文风一致性检查专家');
    fireEvent.keyDown(summary, { key: 'Escape' });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team).toEqual({
      mode: 'selected', subagent_types: ['expert_deai', 'expert_style_consistency'],
    });
  });

  async function inviteReview() {
    vi.mocked(fetchAgentSkills).mockResolvedValue({
      kind: 'ok', items: [], hasMore: false, proseReviewers: ['expert_deai'],
    });
    fireEvent.change(composerInput(), { target: { value: '核对选中的文字。' } });
    fireEvent.click(screen.getByTestId('pov-status'));
    fireEvent.click(await screen.findByRole('button', { name: /本轮协作.*按需/ }));
    fireEvent.click(screen.getByRole('button', { name: '指定协作' }));
    const reviewer = await screen.findByRole('checkbox', { name: /去 AI 味专家/ });
    fireEvent.click(reviewer);
    return reviewer;
  }

  it.each([
    ['核对选中的文字。', undefined],
    ['请文风一致性检查专家看看。', { mode: 'auto' }],
    ['请两位助手各看一个问题。', { mode: 'auto' }],
  ])('取消最后一位后回到按需，仍保留输入中的协作要求 · %s', async (text, expected) => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const reviewer = await inviteReview();
    fireEvent.click(reviewer);
    expect(screen.queryByText(/2 位助手共最多 6 次/)).toBeNull();
    const auto = screen.getByRole('button', { name: '按需' });
    expect(auto.getAttribute('aria-pressed')).toBe('true');
    fireEvent.keyDown(auto, { key: 'Escape' });
    expect(sendMessage).not.toHaveBeenCalled();
    expect(composerInput().value).toBe('核对选中的文字。');
    fireEvent.change(composerInput(), { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team).toEqual(expected);
  });

  it('重新读取后专家被停用，关闭菜单也不会送出失效点名，仍可只请主执笔', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.keyDown(await inviteReview(), { key: 'Escape' });
    vi.mocked(fetchAgentSkills).mockResolvedValue({ kind: 'ok', items: [], hasMore: false, proseReviewers: [] });
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('pov-status')));
    fireEvent.click(screen.getByTestId('pov-status'));
    const group = await screen.findByRole('group', { name: '正文审读' });
    fireEvent.keyDown(within(group).getByRole('checkbox', { name: /已不可用/ }), { key: 'Escape' });
    expect((screen.getByRole('button', { name: '发送' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole('alert').textContent).toContain('已不可用');
    fireEvent.keyDown(composerInput(), { key: 'Enter' });
    expect(sendMessage).not.toHaveBeenCalled();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('pov-status')));
    fireEvent.click(screen.getByTestId('pov-status'));
    const solo = await screen.findByRole('button', { name: '仅主执笔' });
    fireEvent.click(solo);
    expect(solo.getAttribute('aria-pressed')).toBe('true');
    fireEvent.keyDown(solo, { key: 'Escape' });
    expect(screen.getByTestId('pov-status').textContent).toContain('仅主执笔');
    expect(composerInput().value).toBe('核对选中的文字。');
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team).toEqual({ mode: 'solo' });
  });

  it('正文点名后换目标不能直接审另一章，回到原章可继续发送', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.keyDown(await inviteReview(), { key: 'Escape' });
    act(() => useAgentStore.setState({ composerTargets: {
      s1: { projectId: 'alpha', target: { kind: 'chapter', id: 'ch_2', label: '第二章' } },
    } }));
    fireEvent.keyDown(composerInput(), { key: 'Enter' });
    expect(sendMessage).not.toHaveBeenCalled();
    expect(screen.getByRole('alert').textContent).toContain('审读目标');
    fireEvent.click(screen.getByRole('button', { name: '清除目标' }));
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team)
      .toMatchObject({ mode: 'selected', subagent_types: ['expert_deai'] });
  });

  it('切到续写时保留明确点名并阻止误发，切到另一个会话时不带去旧邀请', async () => {
    const second = { ...acceptedSession(), id: 's2', chapter_id: 'ch_2', title: '第二章' };
    useAgentStore.setState({ sessions: [acceptedSession(), second] });
    const view = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.keyDown(await inviteReview(), { key: 'Escape' });
    act(() => useAgentStore.getState().setWorkflow('continue_chapter'));
    expect(screen.getByRole('alert').textContent).toContain('审读目标');
    fireEvent.keyDown(composerInput(), { key: 'Enter' });
    expect(sendMessage).not.toHaveBeenCalled();
    act(() => useAgentStore.setState({ activeSessionId: 's2' }));
    view.rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByTestId('pov-status').textContent).not.toContain('指定协作');
    expect(composerInput().value).toBe('');
    expect(useAgentStore.getState().drafts.s1).toBe('核对选中的文字。');
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'accepted', session: second, created: true, turn: { id: 't-second' },
    } as never);
    fireEvent.change(composerInput(), { target: { value: '看第二章。' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team).toBeUndefined();
  });

  it('切换文档后加选其他人不能带走原章的审读邀请或中止正在运行的请求', async () => {
    vi.mocked(cancelTurn).mockClear();
    useAgentStore.setState({ streams: {
      s1: { sessionId: 's1', projection: emptyProjection(), status: 'live', detail: null },
    } });
    useAgentStore.getState().ingestEvent('s1', { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    await inviteReview();
    act(() => useAgentStore.setState({ composerTargets: {
      s1: { projectId: 'alpha', target: { kind: 'document', id: 'doc-2', label: '第二章原稿' } },
    } }));
    const other = await screen.findByRole('checkbox', { name: /灯下/ });
    fireEvent.click(other);
    fireEvent.keyDown(other, { key: 'Escape' });
    const replace = screen.getByRole('button', { name: '中止并改发' }) as HTMLButtonElement;
    expect(replace.disabled).toBe(true);
    fireEvent.click(replace);
    expect(cancelTurn).not.toHaveBeenCalled();
    expect(sendMessage).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '取消邀请' }));
    expect(composerInput().value).toBe('核对选中的文字。');
    expect(replace.disabled).toBe(false);
  });

  it('指定协作里的停用项目助手和消失的会话角色仍可取消，不把人物扮演者列入候选', async () => {
    vi.mocked(simulationApi.fetchCustomAgents).mockResolvedValue({ kind: 'ok', value: {
      project_id: 'alpha', agents: [
        { agent_id: 'off', name: '停用项目助手', enabled: false },
        { agent_id: 'actor', name: '不应展示', role_kind: 'actor' },
      ],
    } } as never);
    const change = vi.fn();
    const team = { mode: 'selected' as const, custom_agent_ids: ['off'], subagent_types: ['deleted_session_role'] };
    render(<CreativeTeamPicker projectId="alpha" sessionId="s1" value={team} onChange={change} />);
    const unavailable = await screen.findByRole('checkbox', { name: /停用项目助手/ });
    expect(screen.queryByText('不应展示')).toBeNull();
    fireEvent.click(unavailable);
    expect(change).toHaveBeenCalledWith({ ...team, custom_agent_ids: [] });
    fireEvent.click(screen.getByRole('checkbox', { name: /deleted_session_role/ }));
    expect(change).toHaveBeenCalledWith({ ...team, subagent_types: [] });
  });

  it('独立推演不邀请正文审读，换会话忽略迟到的专家名单和同名角色', async () => {
    let finish!: (result: Awaited<ReturnType<typeof fetchAgentSkills>>) => void;
    vi.mocked(fetchAgentSkills)
      .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
      .mockResolvedValueOnce({ kind: 'ok', items: [], hasMore: false, proseReviewers: ['expert_deai'] });
    const view = (sessionId: string, independent = false) =>
      <CreativeTeamPicker projectId="alpha" sessionId={sessionId} onChange={vi.fn()}
        sessionContext={{ subagent_definitions: { expert_style_consistency: { profile: 'readonly-analysis' } } }}
        value={{ mode: 'selected', independent_branches: independent }} />;
    const picker = render(view('s1', true));
    expect(fetchAgentSkills).not.toHaveBeenCalled();
    expect(screen.queryByText(/expert_style_consistency/)).toBeNull();
    picker.rerender(view('s1'));
    picker.rerender(view('s2'));
    await screen.findByRole('checkbox', { name: /去 AI 味专家/ });
    await act(async () => finish({
      kind: 'ok', items: [], hasMore: false, proseReviewers: ['expert_style_consistency'],
    }));
    expect(screen.queryByRole('checkbox', { name: /文风一致性检查专家/ })).toBeNull();
    expect(screen.getByRole('checkbox', { name: /去 AI 味专家/ })).toBeTruthy();
  });

  it('名单读取失败可重试，已点名的专家被停用时仍能取消点名', async () => {
    const change = vi.fn();
    vi.mocked(fetchAgentSkills).mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({ kind: 'ok', items: [], hasMore: false, proseReviewers: [] });
    render(<CreativeTeamPicker projectId="alpha" sessionId={null} onChange={change}
      value={{ mode: 'selected', subagent_types: ['expert_deai'] }} />);
    expect((await screen.findByRole('alert')).textContent).toContain('正文审读');
    const toggle = screen.getByRole('button', { name: /本轮协作.*指定协作/ });
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    await screen.findByText(/已不可用/);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(change).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('checkbox', { name: /去 AI 味专家/ }));
    expect(change).toHaveBeenCalledWith({ mode: 'selected', subagent_types: [] });
  });

  it('点名显示模型和用量，提交成功后重新按需分配', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '聊一下这个线索。' } });
    expect(screen.queryByText(/主执笔 · 按需/)).toBeNull();
    expect(screen.queryByRole('button', { name: /本轮协作/ })).toBeNull();
    expect(simulationApi.fetchCustomAgents).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('pov-status'));
    fireEvent.click(await screen.findByRole('button', { name: /本轮协作.*按需/ }));
    fireEvent.click(screen.getByRole('button', { name: '指定协作' }));
    fireEvent.click(await screen.findByRole('checkbox', { name: /灯下/ }));
    expect(screen.getByText(/book-test/)).toBeTruthy();
    expect(screen.getByText(/最多 3 次/)).toBeTruthy();
    expect(screen.queryByRole('checkbox', { name: /角色/ })).toBeNull();
    fireEvent.keyDown(screen.getByRole('button', {name: '指定协作'}), { key: 'Escape' });
    expect(screen.getByTestId('pov-status').textContent).toContain('指定协作');
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context).toMatchObject({
      creative_team: { mode: 'selected', custom_agent_ids: ['x'] },
    });
    expect(screen.queryByRole('button', { name: /本轮协作/ })).toBeNull();
    expect(screen.getByTestId('pov-status').textContent).not.toContain('指定协作');
  });

  it.each([true, false])('独立推演的邀请跟预填一起生效或取消，保留旧稿=%s', async keep => {
    const store = useAgentStore.getState();
    store.setDraft('s1', '原来的提问');
    store.prefillComposer('两位助手分别推演', { targetSessionId: 's1', preserveDraft: true,
      blueprintTarget: { projectId: 'alpha', chapter: { id: 'ch_1', title: '晚饭' } } });
    inviteBranchTeam('alpha', 's1', 'ch_1', { graph_id: 'g', revision: 2, route_id: 'r', node_ids: ['a'] });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(sendMessage).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole('button', { name: keep ? '保留原内容' : '替换输入内容' }));
    expect(composerInput().value).toBe(keep ? '原来的提问' : '两位助手分别推演');
    if (!keep) expect(screen.getByTestId('pov-status').textContent).toContain('独立推演');
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    const context = vi.mocked(sendMessage).mock.calls[0][1].context;
    if (keep) expect(context?.creative_team).toBeUndefined();
    else expect(context?.creative_team).toMatchObject({
      mode: 'selected', independent_branches: true, graph_ref: { graph_id: 'g', revision: 2, node_ids: ['a'] },
    });
    expect(context?.plot_ref).toBeUndefined();
  });

  it.each([
    ['看看资料有没有矛盾', false], ['请后台核查这两条资料', false],
    ['原来的提问', false], ['请生成大纲', true], ['请@灯下 看看资料', true],
    ['只让主执笔处理', true], ['请小雪和阿成分别看看', true], ['两个助手分头分析', true],
  ])('按需协作只附在创作及明确邀请上，%s', async (text, creative) => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team)
      .toEqual(creative ? { mode: 'auto' } : undefined);
  });

  it('只让主执笔处理时独立发送偏好，切换工作流隐藏普通协作', async () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '请生成大纲' } });
    expect(screen.queryByText(/主执笔 · 按需/)).toBeNull();
    expect(screen.queryByRole('button', { name: /本轮协作/ })).toBeNull();
    expect(simulationApi.fetchCustomAgents).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('pov-status'));
    fireEvent.click(await screen.findByRole('button', { name: /本轮协作.*按需/ }));
    fireEvent.click(screen.getByRole('button', { name: '仅主执笔' }));
    fireEvent.keyDown(screen.getByRole('button', {name: '仅主执笔'}), { key: 'Escape' });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1));
    expect(vi.mocked(sendMessage).mock.calls[0][1].context?.creative_team).toEqual({ mode: 'solo' });
    act(() => useAgentStore.getState().setWorkflow('continue_chapter'));
    expect(screen.queryByRole('button', { name: /本轮协作/ })).toBeNull();
  });
});
