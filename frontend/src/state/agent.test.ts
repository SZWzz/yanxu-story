import { usePlotNavigation } from '../features/plotNavigation';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as simulation from '../services/simulations';
import { getDefaultNewChatAgent, setDefaultNewChatAgent } from './chatDefaults';

import { useAgentStore } from '../state/agent';
import {
  cancelMessageSubmission,
  cancelTurn,
  createSession,
  deleteSession,
  fetchSessionPage,
  fetchMessageSubmission,
  fetchTimeline,
  replayTimelineEvents,
  patchSession,
  retryTurn,
  regenerateTurn,
  resolveInteraction,
  retryMessageSubmission,
  sendMessage,
  setAuthorizationMode,
} from '../services/agent';
import { emptyProjection, type AgentEventPayload } from '../domain/agentStream';
import type { AgentSessionRow } from '../services/agent';

vi.mock('../services/agent', () => ({
  fetchSessionPage: vi.fn(),
  fetchMessageSubmission: vi.fn(),
  cancelMessageSubmission: vi.fn(),
  retryMessageSubmission: vi.fn(),
  fetchTimeline: vi.fn(),
  replayTimelineEvents: vi.fn(),
  createSession: vi.fn(),
  generateAgentSessionTitle: vi.fn(() => Promise.resolve({ kind: 'failed', detail: 'disabled' })),
  patchSession: vi.fn(),
  deleteSession: vi.fn(),
  setAuthorizationMode: vi.fn(),
  sendMessage: vi.fn(),
  cancelTurn: vi.fn(),
  retryTurn: vi.fn(),
  regenerateTurn: vi.fn(),
  resolveInteraction: vi.fn(),
  streamAgentEvents: vi.fn(),
}));

const session = (id: string, overrides: Partial<AgentSessionRow> = {}): AgentSessionRow => ({
  id,
  project_id: 'alpha',
  agent_id: 'a1',
  chapter_id: null,
  title: `任务 ${id}`,
  context: {},
  authorization_mode: 'ask',
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
  archived: false,
  ...overrides,
});

const page = (sessions: AgentSessionRow[], nextCursor: string | null = null, hasMore = false) => ({
  kind: 'ok' as const,
  sessions,
  nextCursor,
  hasMore,
});

function projection(events: AgentEventPayload[]) {
  let state = emptyProjection();
  for (const event of events) {
    state = useAgentStore.getState().ingestEvent('s1', { turn_id: 't1', ...event });
  }
  return state;
}

it('核对后台任务时，已经切回的会话和其他项目都不接收旧结果', async () => {
  const store = useAgentStore.getState();
  useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's3', sessions: [
    session('s1', { attention: 'running' }), session('s2', { attention: 'queued' }), session('s3'),
  ] });
  vi.mocked(fetchSessionPage).mockImplementationOnce(async () => {
    useAgentStore.setState({ activeSessionId: 's1' });
    return page([session('s1', { attention: 'failed' }), session('s2', { project_id: 'beta', attention: null })]);
  });
  await store.refreshBackgroundAttention('alpha', new AbortController().signal);
  expect(useAgentStore.getState().sessions.map(row => row.attention)).toEqual(['running', 'queued', undefined]);
});

it('子智能体自动执行时保持运行标记，真正需要作者时才显示待确认', async () => {
  const store = useAgentStore.getState();
  await store.loadSessions('alpha');
  await store.openSession('alpha', 's1');
  const attention = () => useAgentStore.getState().sessions.find(row => row.id === 's1')?.attention;
  const child = { kind: 'child_wait', tool_call_id: 'read' };
  const approval = { kind: 'approval', tool_call_id: 'write' };
  store.ingestEvent('s1', { sequence: 1, type: 'run_started', turn_id: 't1' });
  store.ingestEvent('s1', { sequence: 2, type: 'child_wait_registered', turn_id: 't1', payload: { calls: [child] } });
  expect(attention()).toBe('running');
  store.ingestEvent('s1', { sequence: 3, type: 'run_waiting', turn_id: 't1', payload: { kind: 'child_wait' } });
  expect(attention()).toBe('running');
  store.ingestEvent('s1', { sequence: 4, type: 'run_waiting', turn_id: 't1', payload: { items: [child, approval] } });
  expect(attention()).toBe('waiting');
  store.ingestEvent('s1', { sequence: 5, type: 'run_waiting', turn_id: 't1', payload: {
    items: [child, { ...approval, status: 'resolved' }],
  } });
  expect(attention()).toBe('running');
  store.ingestEvent('s1', { sequence: 6, type: 'run_finished', turn_id: 't1', status: 'succeeded' });
  expect(attention()).toBeNull();
});

it('当前章排队、开始和完成会同步侧栏标记，其他章不受影响', async () => {
  const store = useAgentStore.getState();
  await store.loadSessions('alpha');
  await store.openSession('alpha', 's1');
  const flags = () => useAgentStore.getState().sessions.map(row => row.attention ?? null);
  store.ingestEvent('s1', { sequence: 1, type: 'run_queued', turn_id: 't1', status: 'queued' });
  expect(flags()).toEqual(['queued', null]);
  store.ingestEvent('s1', { sequence: 2, type: 'run_started', turn_id: 't1', status: 'running' });
  expect(flags()).toEqual(['running', null]);
  store.ingestEvent('s1', { sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded' });
  expect(flags()).toEqual([null, null]);
});

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.getState().reset();
  vi.mocked(fetchSessionPage).mockResolvedValue(page([session('s1'), session('s2')]));
  vi.mocked(fetchTimeline).mockResolvedValue({
    kind: 'ok',
    timeline: { session: session('s1'), turns: [], events: [], last_sequence: 0, has_more: false },
  });
});

describe('新对话的作者设置', () => {
  const editor = {
    project_id: 'alpha', agent_id: 'editor', name: '潮汐编辑', role_kind: 'critic', enabled: true,
  } as simulation.CustomAgent;
  const binding = {
    custom_agent_id: editor.agent_id, custom_agent_name: editor.name, custom_agent_role_kind: editor.role_kind,
  };
  beforeEach(() => {
    setDefaultNewChatAgent('alpha', editor.agent_id);
    vi.spyOn(simulation, 'fetchAgent').mockResolvedValue({ kind: 'ok', value: editor });
  });
  afterEach(() => {
    setDefaultNewChatAgent('alpha', null);
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it.each(['shortcut', 'home'])('%s 使用项目默认智能体，保留创作范围和授权', async entry => {
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: session('s1', { context: binding }) });
    const store = useAgentStore.getState();
    const id = entry === 'shortcut'
      ? await store.createSession('alpha', '')
      : await store.createAndOpen('alpha', '', 'ch1', { context: { knowledge_mode: 'author' }, authorizationMode: 'ask' });
    expect(createSession).toHaveBeenCalledWith('alpha', {
      title: '', context: { ...binding, ...(entry === 'home' ? { knowledge_mode: 'author' } : {}) },
      ...(entry === 'home' ? { authorizationMode: 'ask', chapterId: 'ch1' } : { authorizationMode: 'auto' }),
    });
    expect(id).toBe('s1');
  });

  it('主动选择的其他智能体优先，且不把项目的选择用到其他作品', async () => {
    const context = { custom_agent_id: 'other' };
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: session('s1', { context }) });
    await useAgentStore.getState().createSession('alpha', '', null, context);
    expect(createSession).toHaveBeenCalledWith('alpha', { title: '', authorizationMode: 'auto', context });
    expect(simulation.fetchAgent).not.toHaveBeenCalled();
    await useAgentStore.getState().loadSessions('beta');
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: session('s2', { project_id: 'beta' }) });
    await useAgentStore.getState().createSession('beta', '');
    expect(createSession).toHaveBeenLastCalledWith('beta', { title: '', authorizationMode: 'auto' });
  });

  it.each([{ agent_id: 'other' }, { project_id: 'beta' }, { enabled: false }, { name: '' }])(
    '默认智能体无效时不降级到主执笔 %j', async mismatch => {
      vi.mocked(simulation.fetchAgent).mockResolvedValue({ kind: 'ok', value: { ...editor, ...mismatch } });
      expect(await useAgentStore.getState().createSession('alpha', '')).toBeNull();
      expect(createSession).not.toHaveBeenCalled();
      expect(useAgentStore.getState().detail).toMatch(/默认智能体.*设置/);
      expect(getDefaultNewChatAgent('alpha')).toBe('editor');
    },
  );

  it('读取默认智能体期间切换作品，拒绝再为旧作品创建会话', async () => {
    await useAgentStore.getState().loadSessions('alpha');
    vi.mocked(simulation.fetchAgent).mockImplementation(async () => {
      await useAgentStore.getState().loadSessions('beta');
      return { kind: 'ok', value: editor };
    });
    expect(await useAgentStore.getState().createSession('alpha', '')).toBeNull();
    expect(createSession).not.toHaveBeenCalled();
    expect(useAgentStore.getState().detail).toBe('');
  });

  it('核对默认智能体时另一页已收紧权限，不沿用发送时显示的完全访问', async () => {
    const key = 'storyide.defaultAuthorizationMode.v2.alpha';
    vi.mocked(createSession).mockResolvedValue({ kind: 'ok', session: session('s1', { context: binding }) });
    window.localStorage.setItem(key, 'full');
    vi.mocked(simulation.fetchAgent).mockImplementationOnce(async () => {
      window.localStorage.setItem(key, 'ask');
      return { kind: 'ok', value: editor };
    });
    const result = await useAgentStore.getState().createAndOpen('alpha', '', null, { authorizationMode: 'full' });
    expect(createSession).not.toHaveBeenCalled();
    expect(result).toBeNull();
    expect(useAgentStore.getState().detail).toMatch(/设置已变化/);
  });

  it.each([{ project_id: 'beta', context: binding }, { context: {} }])('回执与所选作品或智能体不一致时不打开会话 %j', async response => {
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: session('wrong', response) });
    expect(await useAgentStore.getState().createAndOpen('alpha', '')).toBeNull();
    expect(useAgentStore.getState().detail).toMatch(/未确认/);
    expect(useAgentStore.getState().sessions).toEqual([]);
    expect(fetchTimeline).not.toHaveBeenCalled();
  });

  it('旧全局完全访问不能自动授权给其他作品，已选择的请求批准保留', async () => {
    setDefaultNewChatAgent('alpha', null);
    for (const value of ['full', 'ask']) {
      window.localStorage.setItem('storyide.defaultAuthorizationMode.v1', value);
      vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: session('s1') });
      await useAgentStore.getState().createSession('alpha', '');
      expect(createSession).toHaveBeenLastCalledWith('alpha', { title: '', authorizationMode: 'ask' });
    }
  });
});

describe('session list', () => {
  it('跨项目同会话编号不能重发、轮询或取消携带原始来源快照的请求', async () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1')] });
    const store = useAgentStore.getState();
    store.setAuthorWorkflowSource({ kind: 'outline_draft', chapter_id: 'ch_1', run_id: 'O1' });
    store.setDraft('s1', '核对提纲');
    vi.mocked(sendMessage).mockResolvedValue({ kind: 'failed', detail: 'network' });
    await store.submit('alpha', 's1');
    await store.loadSessions('beta');
    expect(await store.submit('beta', 's1')).toBe('context-stale');
    expect(await store.refreshPendingSubmission('beta', 's1')).toBe('no-draft');
    expect(await store.cancelPendingSubmission('beta', 's1')).toBe('not-found');
    expect(sendMessage).toHaveBeenCalledTimes(1);
  });

  it('预览以后重新选定来源即中止原请求，保留新来源和草稿', async () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1')] });
    const store = useAgentStore.getState();
    store.setAuthorWorkflowSource({ kind: 'outline_draft', chapter_id: 'ch_1', run_id: 'O1' });
    store.setDraft('s1', '先核对来源');
    const preview = useAgentStore.getState().authorWorkflowSource;
    const next = { kind: 'blueprint_draft', chapter_id: 'ch_1', blueprint_revision_id: 'V1' };
    store.setAuthorWorkflowSource(next);
    expect(await store.submit('alpha', 's1', null, {
      scene: 'chapter_generation', authorWorkflowSource: preview,
      sourceIds: [], excludedSourceIds: [], contextPreparationId: 'prev',
    })).toBe('context-stale');
    expect(sendMessage).not.toHaveBeenCalled();
    expect(useAgentStore.getState()).toMatchObject({ drafts: { s1: '先核对来源' }, authorWorkflowSource: next });
  });

  it('同会话编号跨项目加载时清除活动来源，回到原项目仍可读取原选定来源', async () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1')] });
    const store = useAgentStore.getState();
    const source = { kind: 'candidate_review', chapter_id: 'ch_1', candidate_id: 'C1' };
    store.setAuthorWorkflowSource(source);
    await store.loadSessions('beta');
    expect(useAgentStore.getState().authorWorkflowSource).toBeNull();
    await store.loadSessions('alpha');
    expect(useAgentStore.getState().authorWorkflowSource).toEqual(source);
    store.reset();
    expect(useAgentStore.getState().authorWorkflowSources).toEqual({});
  });

  it('选定来源只随本项目和本会话的消息发送，不会被其他请求清掉', async () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1'), session('s2')] });
    const source = { kind: 'outline_draft', chapter_id: 'ch_1', run_id: 'O1', result_hash: 'h' };
    const store = useAgentStore.getState();
    store.setAuthorWorkflowSource(source);
    store.setDraft('s2', '另一段对话');
    vi.mocked(sendMessage).mockResolvedValueOnce({ kind: 'accepted', session: session('s2'), turn: { id: 't' } } as never);
    expect(await store.submit('alpha', 's2')).toBe('accepted');
    expect(vi.mocked(sendMessage).mock.calls[0][1].context).not.toHaveProperty('author_workflow_source');
    expect(useAgentStore.getState().authorWorkflowSource).toEqual(source);
  });

  it('未知结果重试使用原始来源快照，接受旧请求不会抹去新选择', async () => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1')] });
    const source = { kind: 'outline_draft', chapter_id: 'ch_1', run_id: 'O1', result_hash: 'h' };
    const newer = { ...source, run_id: 'O2' };
    const store = useAgentStore.getState();
    store.setAuthorWorkflowSource(source);
    store.setDraft('s1', '按原版编排');
    vi.mocked(sendMessage).mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({ kind: 'accepted', session: session('s1'), turn: { id: 't1' } } as never);
    expect(await store.submit('alpha', 's1')).toBe('outcome-unknown');
    store.setAuthorWorkflowSource(newer);
    expect(await store.submit('alpha', 's1')).toBe('accepted');
    expect(vi.mocked(sendMessage).mock.calls[1][1].context).toHaveProperty('author_workflow_source', source);
    expect(useAgentStore.getState().authorWorkflowSource).toEqual(newer);
  });
  it('loads the first page in the named project', async () => {
    await useAgentStore.getState().loadSessions('alpha');
    const state = useAgentStore.getState();
    expect(state.status).toBe('ready');
    expect(state.sessions.map((row) => row.id)).toEqual(['s1', 's2']);
    expect(fetchSessionPage).toHaveBeenCalledWith('alpha', { limit: 20, archive: 'active', search: '' });
  });

  it('appends a cursor page instead of replacing what is on screen', async () => {
    vi.mocked(fetchSessionPage)
      .mockResolvedValueOnce(page([session('s1')], 'cur-1', true))
      .mockResolvedValueOnce(page([session('s2')], null, false));
    const store = useAgentStore.getState();
    await store.loadSessions('alpha');
    expect(useAgentStore.getState().hasMore).toBe(true);

    await useAgentStore.getState().loadMore();

    expect(useAgentStore.getState().sessions.map((row) => row.id)).toEqual(['s1', 's2']);
    expect(useAgentStore.getState().hasMore).toBe(false);
    expect(fetchSessionPage).toHaveBeenLastCalledWith('alpha', {
      limit: 20,
      archive: 'active',
      search: '',
      cursor: 'cur-1',
    });
  });

  it('keeps a failed load from looking like an empty project', async () => {
    vi.mocked(fetchSessionPage).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await useAgentStore.getState().loadSessions('alpha');
    expect(useAgentStore.getState().status).toBe('failed');
    expect(useAgentStore.getState().detail).toBe('network');
  });

  it('says “需要登录” separately from “没有任务”', async () => {
    vi.mocked(fetchSessionPage).mockResolvedValueOnce({ kind: 'unauthorized' });
    await useAgentStore.getState().loadSessions('alpha');
    expect(useAgentStore.getState().status).toBe('unauthorized');
  });

  it('refuses to paint results from a project the author already left', async () => {
    let resolvePage: (value: unknown) => void = () => {};
    vi.mocked(fetchSessionPage).mockImplementationOnce(
      () => new Promise((resolve) => (resolvePage = resolve)) as never,
    );
    void useAgentStore.getState().loadSessions('alpha');
    // Switching projects bumps the generation: the in-flight answer is stale.
    useAgentStore.getState().reset();
    resolvePage(page([session('s1', { project_id: 'alpha' })]));
    await Promise.resolve();
    await Promise.resolve();
    expect(useAgentStore.getState().sessions).toEqual([]);
  });

  it('re-searches from the first page rather than filtering one page locally', async () => {
    const store = useAgentStore.getState();
    await store.loadSessions('alpha');
    await useAgentStore.getState().setSearch('alpha', '续写');
    expect(fetchSessionPage).toHaveBeenLastCalledWith('alpha', {
      limit: 20,
      archive: 'active',
      search: '续写',
    });
  });
});

describe('session detail and stream state', () => {
  it('opens one session at a time and closes the previous stream', async () => {
    await useAgentStore.getState().openSession('alpha', 's1');
    expect(useAgentStore.getState().activeSessionId).toBe('s1');
    expect(useAgentStore.getState().streams.s1?.status).toBe('connecting');

    await useAgentStore.getState().openSession('alpha', 's2');
    const state = useAgentStore.getState();
    expect(state.activeSessionId).toBe('s2');
    expect(state.streams.s1?.status).toBe('closed');
    expect(state.streams.s2?.status).toBe('connecting');
  });

  it('keeps the new session live if a regeneration response arrives after the switch', async () => {
    const agent = useAgentStore.getState();
    await agent.openSession('alpha', 's1');
    let finish!: (value: unknown) => void;
    vi.mocked(regenerateTurn).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }) as never);
    const pending = agent.requestRegenerate('alpha', 's1', 't1');
    await agent.openSession('alpha', 's2');
    agent.setStreamStatus('s2', 'live');
    useAgentStore.setState({ detail: '新会话仍在核对请求' });
    finish({ kind: 'ok', turn: { id: 't1' } });
    await pending;
    expect(useAgentStore.getState().activeSessionId).toBe('s2');
    expect(useAgentStore.getState().streams.s2.status).toBe('live');
    expect(useAgentStore.getState().detail).toBe('新会话仍在核对请求');
    expect(fetchTimeline).toHaveBeenCalledTimes(2);
  });

  it('does not reopen a project from a late panel refresh even if session ids match', async () => {
    const agent = useAgentStore.getState();
    await agent.openSession('beta', 's1');
    agent.setStreamStatus('s1', 'live');
    await agent.refreshSession('alpha', 's1');
    expect(useAgentStore.getState().projectId).toBe('beta');
    expect(useAgentStore.getState().streams.s1.status).toBe('live');
    expect(fetchTimeline).toHaveBeenCalledTimes(1);
  });

  it('keeps a late approval, retry or cancel error out of the new conversation', async () => {
    const agent = useAgentStore.getState();
    await agent.openSession('alpha', 's1');
    const failed = { kind: 'failed' as const, detail: '上一会话操作失败' };
    vi.mocked(cancelTurn).mockResolvedValueOnce(failed);
    vi.mocked(resolveInteraction).mockResolvedValueOnce(failed);
    vi.mocked(retryTurn).mockResolvedValueOnce(failed);
    const pending = [
      agent.requestCancel('alpha', 's1', 't1'),
      agent.requestInteraction('alpha', 's1', 't1', { decision: 'reject' }),
      agent.requestRetry('alpha', 's1', 't1'),
    ];
    await agent.openSession('alpha', 's2');
    expect(await Promise.all(pending)).toEqual(['failed', 'failed', 'failed']);
    expect(useAgentStore.getState().detail).toBe('');
  });

  it('reports expired authentication consistently for cancellation and retry', async () => {
    const agent = useAgentStore.getState();
    await agent.openSession('alpha', 's1');
    vi.mocked(cancelTurn).mockResolvedValueOnce({ kind: 'unauthorized' });
    vi.mocked(retryTurn).mockResolvedValueOnce({ kind: 'unauthorized' });
    expect(await agent.requestCancel('alpha', 's1', 't1')).toBe('unauthorized');
    expect(await agent.requestRetry('alpha', 's1', 't1')).toBe('unauthorized');
  });

  it('keeps live deltas and the newer cursor when an in-flight refresh returns an older snapshot', async () => {
    const agent = useAgentStore.getState();
    const snapshot = {
      turns: [{ id: 't1', status: 'running', prompt: '继续', assistant_text: '雨' }],
      last_sequence: 2,
      has_more: false,
      event_epoch: 'epoch-1',
      event_cursor: 'cursor-2',
    };
    vi.mocked(fetchTimeline).mockResolvedValue({ kind: 'ok', timeline: snapshot });
    await agent.openSession('alpha', 's1');
    agent.setStreamStatus('s1', 'live');
    const refresh = agent.refreshSession('alpha', 's1');
    agent.ingestEvent('s1', {
      sequence: 3, cursor: 'cursor-3', type: 'assistant_message_delta', turn_id: 't1',
      payload: { text_delta: '停了。' },
    });
    await refresh;
    const stream = useAgentStore.getState().streams.s1;
    expect(stream.projection.turns.t1.assistantText).toBe('雨停了。');
    expect(stream.projection.eventCursor).toBe('cursor-3');
    expect(stream.status).toBe('live');

    // A snapshot behind the cursor at request start still signals a restore.
    await agent.refreshSession('alpha', 's1');
    expect(useAgentStore.getState().streams.s1.projection.turns.t1.assistantText).toBe('雨');
    expect(useAgentStore.getState().streams.s1.projection.eventCursor).toBe('cursor-2');
  });

  it('hydrates the projection from the timeline before the stream speaks', async () => {
    vi.mocked(fetchTimeline).mockResolvedValueOnce({
      kind: 'ok',
      timeline: {
        session: session('s1'),
        turns: [{ id: 't1', status: 'failed', error_code: 'provider_unavailable', prompt: '写一段' }],
        events: [{ sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} }],
        last_sequence: 1,
        has_more: false,
      },
    });
    await useAgentStore.getState().openSession('alpha', 's1');
    const stream = useAgentStore.getState().streams.s1;
    expect(stream?.projection.turns.t1.outcome).toBe('failed');
    expect(stream?.projection.turns.t1.errorCode).toBe('provider_unavailable');
    expect(stream?.projection.lastSequence).toBe(1);
  });

  it('aborts the previous session open request when switching sessions rapidly', async () => {
    let firstSignal: AbortSignal | undefined;
    let resolveFirst: (value: unknown) => void = () => {};
    vi.mocked(fetchTimeline)
      .mockImplementationOnce((_projectId, _sessionId, _after, signal) => {
        firstSignal = signal;
        return new Promise((resolve) => { resolveFirst = resolve; }) as never;
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        timeline: {
          session: session('s2'),
          turns: [{ id: 't2', status: 'succeeded', prompt: 's2', assistant_text: 'ok2' }],
          events: [],
          last_sequence: 5,
          has_more: false,
          event_epoch: 'epoch-2',
          event_cursor: 'cursor-5',
        },
      });

    const p1 = useAgentStore.getState().openSession('alpha', 's1');
    const p2 = useAgentStore.getState().openSession('alpha', 's2');
    expect(firstSignal?.aborted).toBe(true);

    await p2;
    resolveFirst({
      kind: 'ok',
      timeline: {
        session: session('s1'),
        turns: [{ id: 't1', status: 'succeeded', prompt: 'stale', assistant_text: 'stale' }],
        events: [],
        last_sequence: 99,
        has_more: false,
      },
    });
    await p1;

    expect(useAgentStore.getState().activeSessionId).toBe('s2');
    expect(useAgentStore.getState().streams.s2?.projection.lastSequence).toBe(5);
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence ?? 0).toBe(0);
  });

  it('uses incremental after cursor when switching back to a cached session, while refreshSession forces full recovery', async () => {
    vi.mocked(fetchTimeline)
      .mockResolvedValueOnce({
        kind: 'ok',
        timeline: {
          session: session('s1'),
          turns: [{ id: 't1', status: 'succeeded', prompt: 'hi', assistant_text: 'hello' }],
          events: [{ sequence: 1, type: 'run_finished', turn_id: 't1', payload: {} }],
          last_sequence: 10,
          has_more: false,
          event_epoch: 'epoch-1',
          event_cursor: 'cursor-10',
        },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        timeline: {
          session: session('s2'),
          turns: [],
          events: [],
          last_sequence: 3,
          has_more: false,
          event_epoch: 'epoch-2',
          event_cursor: 'cursor-3',
        },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        timeline: {
          events: [{ sequence: 11, type: 'model_started', turn_id: 't1', payload: {} }],
          last_sequence: 11,
          has_more: false,
        },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        timeline: {
          session: session('s1'),
          turns: [{ id: 't1', status: 'succeeded', prompt: 'hi', assistant_text: 'hello-fresh' }],
          events: [],
          last_sequence: 12,
          has_more: false,
          event_epoch: 'epoch-1',
          event_cursor: 'cursor-12',
        },
      });

    await useAgentStore.getState().openSession('alpha', 's1');
    await useAgentStore.getState().openSession('alpha', 's2');
    await useAgentStore.getState().openSession('alpha', 's1');

    const calls = vi.mocked(fetchTimeline).mock.calls;
    expect(calls[0][2]).toBeUndefined();
    expect(calls[1][2]).toBeUndefined();
    expect(calls[2][2]).toBe(10);
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(11);
    expect(useAgentStore.getState().streams.s1?.projection.turns.t1.assistantText).toBe('hello');

    await useAgentStore.getState().refreshSession('alpha', 's1');
    expect(calls[3][2]).toBeUndefined();
    expect(useAgentStore.getState().streams.s1?.projection.turns.t1.assistantText).toBe('hello-fresh');
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(12);
  });

  it('renders recovery snapshot immediately before background replay completes and aborts replay on switch', async () => {
    let replaySignal: AbortSignal | undefined;
    let replayOnPage: ((events: AgentEventPayload[]) => void) | undefined;
    let resolveReplay: (value: unknown) => void = () => {};

    vi.mocked(fetchTimeline).mockImplementationOnce(async (_projectId, _sessionId, _after, _signal, options) => {
      const snapshot = {
        session: session('s1'),
        turns: [{ id: 't1', status: 'succeeded', prompt: '写一段', assistant_text: '完整回答' }],
        events: [],
        last_sequence: 5,
        has_more: false,
        replay_from_sequence: 0,
        earliest_replayable_sequence: 1,
        event_protocol_version: 1,
        event_epoch: 'epoch-1',
        event_cursor: 'cursor-5',
        event_watermark: 5,
      };
      options?.onSnapshot?.(snapshot);
      return { kind: 'ok', timeline: snapshot };
    });
    vi.mocked(replayTimelineEvents).mockImplementationOnce((_projectId, _sessionId, opts) => {
      replaySignal = opts.signal;
      replayOnPage = opts.onPage;
      return new Promise((resolve) => { resolveReplay = resolve; }) as never;
    });

    // openSession resolves immediately with authoritative turns, while replay is still in flight.
    await useAgentStore.getState().openSession('alpha', 's1');
    const afterSnapshot = useAgentStore.getState().streams.s1!.projection;
    expect(afterSnapshot.turns.t1.assistantText).toBe('完整回答');
    expect(afterSnapshot.lastSequence).toBe(5);
    expect(afterSnapshot.events).toHaveLength(0);
    expect(replaySignal?.aborted).toBe(false);

    // Background page arrives incrementally without wiping the authoritative turn.
    replayOnPage?.([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'model_started', turn_id: 't1', payload: {} },
    ]);
    const midReplay = useAgentStore.getState().streams.s1!.projection;
    expect(midReplay.events.map((e) => e.sequence)).toEqual([1, 2]);
    expect(midReplay.turns.t1.assistantText).toBe('完整回答');
    expect(midReplay.turns.t1.outcome).toBe('succeeded');
    expect(midReplay.lastSequence).toBe(5);

    // Switching sessions immediately aborts the in-flight replay and drops late pages.
    await useAgentStore.getState().openSession('alpha', 's2');
    expect(replaySignal?.aborted).toBe(true);
    replayOnPage?.([{ sequence: 3, type: 'model_started', turn_id: 't1', payload: {} }]);
    resolveReplay({ kind: 'aborted', events: [], historyTruncated: true, lastSequence: 2 });
    await Promise.resolve();
    expect(useAgentStore.getState().streams.s1!.projection.events.map((e) => e.sequence)).toEqual([1, 2]);
  });

  it('records the stream lifecycle so the UI can be truthful about liveness', () => {
    useAgentStore.getState().setStreamStatus('s1', 'live');
    expect(useAgentStore.getState().streams.s1?.status).toBe('live');
    useAgentStore.getState().setStreamStatus('s1', 'retry', 'network');
    expect(useAgentStore.getState().streams.s1).toMatchObject({ status: 'retry', detail: 'network' });
  });

  it('ignores an event for a session the author has left', () => {
    useAgentStore.getState().setStreamStatus('s1', 'live');
    useAgentStore.getState().closeStream('s1');
    const before = useAgentStore.getState().streams.s1?.projection.lastSequence ?? 0;
    useAgentStore.getState().ingestEvent('s1', { sequence: 9, type: 'run_finished', turn_id: 't1', payload: {} });
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(before);
  });

  it('accumulates events through the projection reducer', () => {
    useAgentStore.getState().setStreamStatus('s1', 'live');
    projection([
      { sequence: 1, type: 'run_queued' },
      { sequence: 2, type: 'assistant_message_delta', payload: { text: '夜色' } },
      { sequence: 3, type: 'assistant_message_completed', payload: { text: '夜色降临。' } },
    ]);
    const stream = useAgentStore.getState().streams.s1!;
    expect(stream.projection.turns.t1.assistantText).toBe('夜色降临。');
    expect(stream.projection.lastSequence).toBe(3);
  });
});

describe('composer and turn actions', () => {
  const bookSelection = { sections: ['themes'], character_ids: [], base_revision_id: null };
  const selected = { projectId: 'alpha', writePolicy: 'candidate_only' as const, bookSelection };
  const bookContext = { scene: 'chapter_generation' as const, sourceIds: [], excludedSourceIds: [],
    contextPreparationId: 'prep', writePolicy: selected.writePolicy, bookSelection };

  it('预览之后选定的设定发生变化或作者收紧权限，中止旧请求', async () => {
    const store = useAgentStore.getState();
    vi.mocked(sendMessage).mockResolvedValue({ kind: 'failed', detail: '不应提交' });
    useAgentStore.setState({ projectId: 'alpha', sessions: [session('s1')], drafts: { s1: '只拟主题' } });
    for (const target of [
      { ...selected, bookSelection: { ...bookSelection, sections: ['notes'] } },
      { ...selected, writePolicy: 'no_write' as const },
    ]) {
      useAgentStore.setState({ composerTargets: { s1: target } });
      expect(await store.submit('alpha', 's1', null, bookContext)).toBe('context-stale');
    }
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it.each(['queued', 'canceled', 'poll-canceled', 'unknown', 'new-choice'])('后台核对只处理原请求绑定的设定（%s）', async route => {
    const store = useAgentStore.getState();
    useAgentStore.setState({ projectId: 'alpha', sessions: [session('s1')], composerTargets: { s1: selected } });
    store.beginOptimisticMessage('s1', '只拟主题');
    const submission = { submission_id: 'sub', session_id: 's1', request_id: 'r', status: 'preparing',
      turn_id: null, preparation_attempt: 1, error_code: '', error_message: '', created_at: 'now', updated_at: 'now' };
    vi.mocked(sendMessage).mockResolvedValueOnce({ kind: 'preparing', created: true, session: session('s1'), submission });
    expect(await store.submit('alpha', 's1', null, bookContext, undefined, {
      submittedContent: '只拟主题', draftSnapshot: '只拟主题',
    })).toBe('preparing');
    const request = useAgentStore.getState().pending.s1;
    expect(request.context.book_selection).toEqual(bookSelection);
    const snapshot = { ...submission, request_id: request.requestId };
    const newer = { ...bookSelection, sections: ['notes'] };
    if (route === 'new-choice') {
      useAgentStore.setState({ composerTargets: { s1: { ...selected, bookSelection: newer } }, drafts: { s1: '改备注' } });
    }
    if (route === 'unknown') {
      vi.mocked(fetchMessageSubmission).mockResolvedValue({ kind: 'ok',
        submission: { ...snapshot, status: 'outcome_unknown', turn: null } });
      expect(await store.refreshPendingSubmission('alpha', 's1')).toBe('outcome-unknown');
      expect(await store.submit('alpha', 's1')).toBe('outcome-unknown');
      expect(useAgentStore.getState().pending.s1).toBe(request);
      expect(useAgentStore.getState().drafts.s1).toBe('只拟主题');
      expect(retryMessageSubmission).not.toHaveBeenCalled();
      expect(sendMessage).toHaveBeenCalledOnce();
      return;
    }
    if (route === 'poll-canceled') {
      vi.mocked(fetchMessageSubmission).mockResolvedValueOnce({ kind: 'ok',
        submission: { ...snapshot, status: 'canceled', turn: null } });
      await store.refreshPendingSubmission('alpha', 's1');
    } else if (route === 'canceled') {
      vi.mocked(cancelMessageSubmission).mockResolvedValueOnce({ kind: 'ok',
        submission: { ...snapshot, status: 'canceled', turn: null } });
      expect(await store.cancelPendingSubmission('alpha', 's1')).toBe('ok');
    } else {
      vi.mocked(fetchMessageSubmission).mockResolvedValueOnce({ kind: 'ok',
        submission: { ...snapshot, status: 'queued', turn_id: 't1', turn: { id: 't1', session_id: 's1', status: 'queued' } } });
      expect(await store.refreshPendingSubmission('alpha', 's1')).toBe('accepted');
    }
    const state = useAgentStore.getState();
    expect(state.pending.s1).toBeUndefined();
    expect(state.optimisticMessages.s1).toBeUndefined();
    expect(state.composerTargets.s1.bookSelection).toEqual(route === 'new-choice' ? newer : undefined);
    expect(state.composerTargets.s1.writePolicy).toBe(route === 'new-choice' ? 'candidate_only' : route.endsWith('canceled') ? 'no_write' : undefined);
    expect(state.drafts.s1).toBe(route === 'new-choice' ? '改备注' : route.endsWith('canceled') ? '只拟主题' : '');
  });

  it.each(['direct', 'poll', 'retry'])('已生成的剧情草稿只定位原稿，不创建回合或保留重试（%s）', async route => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1')] });
    const store = useAgentStore.getState();
    store.setStreamStatus('s1', 'live');
    store.setDraft('s1', '可以');
    store.beginOptimisticMessage('s1', '可以');
    const ref = { graph_id: 'g', revision: 2, node_ids: ['n'] };
    const submission = (requestId: string) => ({
      submission_id: 'sub-plot', session_id: 's1', request_id: requestId,
      status: 'failed', turn_id: null, preparation_attempt: 1, error_code: 'plot_draft_ready',
      error_message: '草稿已生成，请在草稿卡上确认写入。', created_at: 'now', updated_at: 'now',
    });
    vi.mocked(retryMessageSubmission).mockResolvedValue({ kind: 'failed', detail: '不应重试' });
    vi.mocked(sendMessage).mockImplementationOnce(async (_, message) => route === 'direct'
      ? { kind: 'submission-terminal', session: session('s1'), submission: submission(message.requestId) }
      : { kind: 'preparing', session: session('s1'), created: true, submission: {
        ...submission(message.requestId), status: 'preparing', error_code: '', error_message: '',
      } });
    let result = await store.submit('alpha', 's1', null, {
      scene: 'chapter_generation', plotRef: ref, sourceIds: [], excludedSourceIds: [],
    });
    if (route !== 'direct') {
      expect(result).toBe('preparing');
      store.setDraft('s1', '准备期间输入的新内容');
      vi.mocked(fetchMessageSubmission).mockImplementationOnce(async (_, __, id) => ({
        kind: 'ok', submission: { ...submission(id), turn: null },
      }));
      result = route === 'poll'
        ? await store.refreshPendingSubmission('alpha', 's1')
        : await store.submit('alpha', 's1');
    }
    expect(result).toBe('plot-draft-ready');
    const state = useAgentStore.getState();
    expect(state.pending.s1).toBeUndefined();
    expect(state.optimisticMessages.s1).toBeUndefined();
    expect(state.submissions.s1).toBeUndefined();
    expect(state).toMatchObject({
      detail: '',
      drafts: { s1: route === 'direct' ? '' : '准备期间输入的新内容' },
      streams: { s1: { projection: { order: [] } } },
    });
    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(retryMessageSubmission).not.toHaveBeenCalled();
  });

  it('sends with a stable request id and keeps the draft until the turn starts', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'accepted',
      created: true,
      session: session('s1'),
      turn: { id: 't1', session_id: 's1', status: 'queued' },
    });
    useAgentStore.getState().setDraft('s1', '写一段开头');
    const result = await useAgentStore.getState().submit('alpha', 's1');
    expect(result).toBe('accepted');
    expect(sendMessage).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ sessionId: 's1', content: '写一段开头' }),
    );
    expect(useAgentStore.getState().drafts.s1).toBe('');
  });

  it('puts the author’s own message in the transcript as soon as the turn is accepted', async () => {
    await useAgentStore.getState().openSession('alpha', 's1');
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'accepted',
      created: true,
      session: session('s1'),
      turn: { id: 't1', session_id: 's1', status: 'queued' },
    });
    useAgentStore.getState().setDraft('s1', '写一段开头');
    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('accepted');

    const projection = useAgentStore.getState().streams.s1!.projection;
    // The durable run_queued row carries only the request id, so without this the
    // failure that follows would name no sentence to belong to.
    expect(projection.turns.t1).toMatchObject({ prompt: '写一段开头', outcome: 'running' });
    // It is not a server frame: the cursor stays where the stream left it.
    expect(projection.lastSequence).toBe(0);
  });

  it('keeps the text when the server returns a known send failure', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({ kind: 'failed', detail: 'internal_server_error' });
    useAgentStore.getState().setDraft('s1', '不能丢的一段');
    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('failed');
    expect(useAgentStore.getState().drafts.s1).toBe('不能丢的一段');
  });

  it('retains the immutable draft while the durable submission is preparing', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'preparing',
      created: true,
      session: session('s1'),
      submission: {
        submission_id: 'submission-1', session_id: 's1', request_id: 'request-1',
        status: 'compacting', turn_id: null, preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
      },
    });
    useAgentStore.getState().setDraft('s1', '这条输入在准备完成前要保留');

    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('preparing');
    expect(useAgentStore.getState().pending.s1?.requestId).toBe(vi.mocked(sendMessage).mock.calls[0][1].requestId);
    expect(useAgentStore.getState().drafts.s1).toBe('这条输入在准备完成前要保留');
    expect(useAgentStore.getState().submissions.s1?.status).toBe('compacting');
  });

  it('reconciles a preparing submission by id and clears only the original draft when queued', async () => {
    useAgentStore.setState({ sessions: [session('s1')] });
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'preparing', created: true, session: session('s1'),
      submission: {
        submission_id: 'submission-2', session_id: 's1', request_id: 'request-2',
        status: 'preparing', turn_id: null, preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
      },
    });
    useAgentStore.getState().setDraft('s1', '原始内容');
    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('preparing');
    const requestId = useAgentStore.getState().pending.s1?.requestId;
    useAgentStore.getState().setDraft('s1', '准备期间新写的内容');
    vi.mocked(fetchMessageSubmission).mockResolvedValueOnce({
      kind: 'ok',
      submission: {
        submission_id: 'submission-2', session_id: 's1', request_id: requestId!,
        status: 'queued', turn_id: 'turn-2', preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
        turn: { id: 'turn-2', session_id: 's1', status: 'queued' },
      },
    } as never);

    expect(await useAgentStore.getState().refreshPendingSubmission('alpha', 's1')).toBe('accepted');
    expect(fetchMessageSubmission).toHaveBeenCalledWith('alpha', 's1', requestId);
    expect(useAgentStore.getState().drafts.s1).toBe('准备期间新写的内容');
    expect(useAgentStore.getState().pending.s1).toBeUndefined();
  });

  it.each([false, true])('后台受理编排后只收起本次的待编排卡和写作模式，新引用 %s', async changed => {
    useAgentStore.setState({ projectId: 'alpha', activeSessionId: 's1', sessions: [session('s1')], workflow: 'continue_chapter' });
    const planned = {projectId:'alpha',sessionId:'s1',chapterId:'c3'};
    usePlotNavigation.getState().attach(planned);
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'preparing', created: true, session: session('s1'),
      submission: {
        submission_id: 'submission-2', session_id: 's1', request_id: 'request-2',
        status: 'preparing', turn_id: null, preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
      },
    });
    useAgentStore.getState().setDraft('s1', '原始内容');
    expect(await useAgentStore.getState().submit('alpha', 's1', null, {chapterId:'c3', scene:'chapter_generation', sourceIds:[], excludedSourceIds:[]})).toBe('preparing');
    const requestId = useAgentStore.getState().pending.s1?.requestId;
    expect(usePlotNavigation.getState().attachment).toBe(planned);
    const newer = { ...planned, chapterTitle:'刚刚重新选择' };
    if (changed) usePlotNavigation.getState().attach(newer);
    vi.mocked(fetchMessageSubmission).mockResolvedValueOnce({
      kind: 'ok',
      submission: {
        submission_id: 'submission-2', session_id: 's1', request_id: requestId!,
        status: 'queued', turn_id: 'turn-2', preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
        turn: { id: 'turn-2', session_id: 's1', status: 'queued' },
      },
    } as never);

    expect(await useAgentStore.getState().refreshPendingSubmission('alpha', 's1')).toBe('accepted');
    expect(fetchMessageSubmission).toHaveBeenCalledWith('alpha', 's1', requestId);
    expect(usePlotNavigation.getState().attachment).toBe(changed ? newer : null);
    expect(useAgentStore.getState().workflow).toBe(changed ? 'continue_chapter' : '');
    usePlotNavigation.getState().attach(null);
    expect(useAgentStore.getState().pending.s1).toBeUndefined();
  });

  it('retries a terminal preparation through its explicit retry endpoint and reuses the request id', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'submission-terminal', session: session('s1'),
      submission: {
        submission_id: 'submission-3', session_id: 's1', request_id: 'request-3',
        status: 'failed', turn_id: null, preparation_attempt: 1,
        error_code: 'provider_unavailable', error_message: '暂时不可用', created_at: 'now', updated_at: 'now',
      },
    });
    useAgentStore.getState().setDraft('s1', '保留原请求');
    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('submission-terminal');
    const requestId = useAgentStore.getState().pending.s1?.requestId;
    vi.mocked(fetchMessageSubmission).mockResolvedValueOnce({
      kind: 'ok',
      submission: {
        submission_id: 'submission-3', session_id: 's1', request_id: requestId!,
        status: 'failed', turn_id: null, preparation_attempt: 1,
        error_code: 'provider_unavailable', error_message: '暂时不可用', created_at: 'now', updated_at: 'now',
        turn: null,
      },
    } as never);
    vi.mocked(retryMessageSubmission).mockResolvedValueOnce({
      kind: 'accepted', created: false, session: session('s1'), turn: { id: 'turn-3' },
    } as never);

    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('accepted');
    expect(fetchMessageSubmission).toHaveBeenCalledWith('alpha', 's1', requestId);
    expect(retryMessageSubmission).toHaveBeenCalledWith('alpha', 's1', requestId);
    expect(useAgentStore.getState().drafts.s1).toBe('');
  });

  it('cancels durable preparation without discarding the editable draft', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'preparing', created: true, session: session('s1'),
      submission: {
        submission_id: 'submission-4', session_id: 's1', request_id: 'request-4',
        status: 'compacting', turn_id: null, preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
      },
    });
    useAgentStore.getState().setDraft('s1', '取消后仍然保留');
    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('preparing');
    const requestId = useAgentStore.getState().pending.s1?.requestId;
    vi.mocked(cancelMessageSubmission).mockResolvedValueOnce({
      kind: 'ok',
      submission: {
        submission_id: 'submission-4', session_id: 's1', request_id: requestId!,
        status: 'canceled', turn_id: null, preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now', turn: null,
      },
    } as never);

    expect(await useAgentStore.getState().cancelPendingSubmission('alpha', 's1')).toBe('ok');
    expect(cancelMessageSubmission).toHaveBeenCalledWith('alpha', 's1', requestId);
    expect(useAgentStore.getState().drafts.s1).toBe('取消后仍然保留');
    expect(useAgentStore.getState().pending.s1).toBeUndefined();
  });

  it('keeps a network-uncertain request and reuses its exact payload on retry', async () => {
    vi.mocked(sendMessage)
      .mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({
        kind: 'accepted', created: false, session: session('s1'), turn: { id: 'turn_recovered' },
      } as never);
    useAgentStore.getState().setDraft('s1', '第一次连接失败也不能丢掉原文');
    useAgentStore.getState().setWorkflow('continue_chapter');
    const initialContext = {
      scene: 'chapter_generation' as const,
      sourceIds: ['event:evt_1'],
      excludedSourceIds: ['entity:secret'],
      contextPreparationId: 'preparation_1',
      contextFingerprint: 'fingerprint_1',
    };

    expect(await useAgentStore.getState().submit('alpha', 's1', null, initialContext)).toBe('outcome-unknown');
    const originalRequest = vi.mocked(sendMessage).mock.calls[0][1];
    expect(useAgentStore.getState().drafts.s1).toBe('第一次连接失败也不能丢掉原文');
    expect(useAgentStore.getState().pending.s1?.requestId).toBe(originalRequest.requestId);
    expect(useAgentStore.getState().submitting.s1).toBe(false);

    useAgentStore.getState().setWorkflow('continuity_check');
    expect(await useAgentStore.getState().submit('alpha', 's1', null, {
      scene: 'continuity_review', sourceIds: [], excludedSourceIds: [],
    })).toBe('accepted');
    expect(vi.mocked(sendMessage).mock.calls[1][1]).toEqual(originalRequest);
    expect(useAgentStore.getState().drafts.s1).toBe('');
    expect(useAgentStore.getState().pending.s1).toBeUndefined();
    expect(useAgentStore.getState().submitting.s1).toBe(false);
  });

  it('freezes one-shot reasoning and skill selections into the idempotent retry snapshot', async () => {
    vi.mocked(sendMessage)
      .mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({
        kind: 'accepted', created: false, session: session('s1'), turn: { id: 'turn_options' },
      } as never);
    useAgentStore.getState().setDraft('s1', '按指定流程复核');
    const options = {
      scene: 'chapter_generation' as const,
      sourceIds: [], excludedSourceIds: [],
      reasoningEffort: 'high',
      skills: [{ name: 'story-review', fingerprint: 'a'.repeat(64) }],
    };

    expect(await useAgentStore.getState().submit('alpha', 's1', null, options)).toBe('outcome-unknown');
    const originalRequest = vi.mocked(sendMessage).mock.calls[0][1];
    expect(originalRequest).toMatchObject({
      reasoningEffort: 'high', skills: [{ name: 'story-review', fingerprint: 'a'.repeat(64) }],
    });
    expect(originalRequest.context).not.toHaveProperty('reasoning_effort');

    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('accepted');
    expect(vi.mocked(sendMessage).mock.calls[1][1]).toEqual(originalRequest);
  });

  it('keeps the request id when an accepted response cannot be validated', async () => {
    vi.mocked(sendMessage)
      .mockResolvedValueOnce({ kind: 'unknown', detail: 'malformed submission payload' })
      .mockResolvedValueOnce({
        kind: 'accepted', created: false, session: session('s1'), turn: { id: 'turn_recovered' },
      } as never);
    useAgentStore.getState().setDraft('s1', '回执不可读时也不能重复创建任务');
    const originalContext = {
      scene: 'chapter_generation' as const,
      sourceIds: ['event:evt_1'],
      excludedSourceIds: [],
      contextPreparationId: 'preparation_1',
      contextFingerprint: 'fingerprint_1',
    };

    expect(await useAgentStore.getState().submit('alpha', 's1', null, originalContext)).toBe('outcome-unknown');
    const originalRequest = vi.mocked(sendMessage).mock.calls[0][1];
    expect(useAgentStore.getState().pending.s1?.requestId).toBe(originalRequest.requestId);
    expect(useAgentStore.getState().drafts.s1).toBe('回执不可读时也不能重复创建任务');

    expect(await useAgentStore.getState().submit('alpha', 's1', null, {
      scene: 'continuity_review', sourceIds: [], excludedSourceIds: [],
    })).toBe('accepted');
    expect(vi.mocked(sendMessage).mock.calls[1][1]).toEqual(originalRequest);
    expect(useAgentStore.getState().pending.s1).toBeUndefined();
    expect(useAgentStore.getState().drafts.s1).toBe('');
  });

  it('tells the author a request id was reused with different content', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'request-conflict',
      message: 'request_id was already used with different content',
    });
    useAgentStore.getState().setDraft('s1', '改过的内容');
    expect(await useAgentStore.getState().submit('alpha', 's1')).toBe('request-conflict');
    expect(useAgentStore.getState().detail).toContain('request_id');
  });

  it('sends the selection context with the message, not as a separate note', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'accepted',
      created: true,
      session: session('s1'),
      turn: { id: 't1', session_id: 's1', status: 'queued' },
    });
    useAgentStore.getState().setDraft('s1', '接着写');
    await useAgentStore.getState().submit('alpha', 's1', {
      documentId: 'd1',
      path: '章节/第一章.md',
      fingerprint: 'f1',
      dirty: true,
      start: 0,
      end: 3,
      text: '第一段',
      words: 3,
      characters: 3,
    });
    const args = vi.mocked(sendMessage).mock.calls.at(-1)![1];
    expect(args.context).toEqual({
      context_version: 2,
      work_scope: 'selection',
      knowledge_mode: 'author',
      selection: {
        document_id: 'd1',
        path: '章节/第一章.md',
        fingerprint: 'f1',
        dirty: true,
        start: 0,
        end: 3,
        text: '第一段',
      },
      scene: 'chapter_generation',
      query: '接着写',
      source_ids: [],
      excluded_source_ids: [],
    });
  });

  it('sends the preview scene and pin/exclude IDs to the turn', async () => {
    vi.mocked(sendMessage).mockResolvedValueOnce({
      kind: 'accepted',
      created: true,
      session: session('s1'),
      turn: { id: 't1', session_id: 's1', status: 'queued' },
    });
    useAgentStore.getState().setDraft('s1', '检查这条线索');
    await useAgentStore.getState().submit('alpha', 's1', null, {
      scene: 'continuity_review',
      sourceIds: ['event:evt_1'],
      excludedSourceIds: ['fact:fact_1'],
      storyPositionId: 'pos_1',
      readerPositionId: 'reader_20',
      contextPreparationId: 'agentprep-ctx',
      contextFingerprint: 'ctx-fp',
    });

    expect(vi.mocked(sendMessage).mock.calls.at(-1)![1].context).toEqual({
      context_version: 2,
      work_scope: 'project',
      knowledge_mode: 'author',
      scene: 'continuity_review',
      query: '检查这条线索',
      source_ids: ['event:evt_1'],
      excluded_source_ids: ['fact:fact_1'],
      story_position_id: 'pos_1',
      reader_position_id: 'reader_20',
      context_preparation_id: 'agentprep-ctx',
      context_fingerprint: 'ctx-fp',
    });
  });

  it('changes authorization on the session and reflects it locally at once', async () => {
    vi.mocked(setAuthorizationMode).mockResolvedValueOnce({ kind: 'ok', session: session('s1', { authorization_mode: 'auto' }) });
    await useAgentStore.getState().setMode('alpha', 's1', 'auto');
    expect(setAuthorizationMode).toHaveBeenCalledWith('alpha', 's1', 'auto');
    expect(useAgentStore.getState().sessions.find((row) => row.id === 's1')?.authorization_mode).toBe('auto');
  });

  it('rolls a rejected mode change back instead of lying about it', async () => {
    await useAgentStore.getState().loadSessions('alpha');
    vi.mocked(setAuthorizationMode).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await useAgentStore.getState().setMode('alpha', 's1', 'full');
    expect(useAgentStore.getState().sessions.find((row) => row.id === 's1')?.authorization_mode).toBe('ask');
    expect(useAgentStore.getState().detail).toBe('network');
  });

  it('acts on the turn the row names, never on a newer one', async () => {
    vi.mocked(cancelTurn).mockResolvedValueOnce({
      kind: 'ok',
      turn: { id: 't9', session_id: 's1', status: 'canceled' },
    });
    await useAgentStore.getState().openSession('alpha', 's1');
    useAgentStore.getState().ingestEvent('s1', { sequence: 1, type: 'run_queued', turn_id: 't8', payload: {} });
    useAgentStore.getState().ingestEvent('s1', { sequence: 2, type: 'run_queued', turn_id: 't9', payload: {} });
    expect(await useAgentStore.getState().requestCancel('alpha', 's1', 't8')).toBe('ok');
    // A button on the t8 row that cancelled t9 would be the worst kind of surprise.
    expect(cancelTurn).toHaveBeenCalledWith('alpha', 's1', 't8');

    vi.mocked(retryTurn).mockResolvedValueOnce({
      kind: 'ok',
      turn: { id: 't8', session_id: 's1', status: 'queued' },
    });
    expect(await useAgentStore.getState().requestRetry('alpha', 's1', 't8')).toBe('ok');
    expect(retryTurn).toHaveBeenCalledWith('alpha', 's1', 't8');
  });

  it('reports a turn the server does not know instead of guessing', async () => {
    vi.mocked(cancelTurn).mockResolvedValueOnce({ kind: 'not-found' });
    await useAgentStore.getState().openSession('alpha', 's1');
    expect(await useAgentStore.getState().requestCancel('alpha', 's1', 'gone')).toBe('not-found');
    expect(useAgentStore.getState().detail).toBe('not-found');
  });
});

describe('archive and rename', () => {
  it('archives with the version it rendered, and re-reads the page after', async () => {
    vi.mocked(fetchSessionPage).mockResolvedValue(page([session('s1')]));
    await useAgentStore.getState().loadSessions('alpha');
    vi.mocked(patchSession).mockResolvedValueOnce({ kind: 'ok', session: session('s1', { archived: true }) });
    vi.mocked(fetchSessionPage).mockResolvedValue(page([]));

    expect(await useAgentStore.getState().setArchived('alpha', 's1', true)).toBe('ok');
    expect(patchSession).toHaveBeenCalledWith('alpha', 's1', {
      archived: true,
      expectedUpdatedAt: '2026-09-20T10:00:00+00:00',
    });
  });

  it('says “还在跑” instead of hiding a busy session', async () => {
    await useAgentStore.getState().loadSessions('alpha');
    vi.mocked(patchSession).mockResolvedValueOnce({ kind: 'running' });
    expect(await useAgentStore.getState().setArchived('alpha', 's1', true)).toBe('running');
    expect(useAgentStore.getState().sessions.find((row) => row.id === 's1')?.archived).toBe(false);
  });

  it('deletes only archived rows, closes their stream and clears session drafts', async () => {
    const archived = session('s1', { archived: true });
    vi.mocked(fetchSessionPage).mockResolvedValue(page([archived, session('s2')]));
    await useAgentStore.getState().loadSessions('alpha');
    await useAgentStore.getState().openSession('alpha', 's1');
    useAgentStore.getState().setDraft('s1', '稍后继续的草稿');
    vi.mocked(deleteSession).mockResolvedValueOnce({ kind: 'ok' });
    vi.mocked(fetchSessionPage).mockResolvedValue(page([session('s2')]));

    expect(await useAgentStore.getState().deleteSession('alpha', 's1')).toBe('ok');
    expect(deleteSession).toHaveBeenCalledWith('alpha', 's1', archived.updated_at);
    expect(useAgentStore.getState().sessions.map((row) => row.id)).toEqual(['s2']);
    expect(useAgentStore.getState().activeSessionId).toBeNull();
    expect(useAgentStore.getState().streams.s1).toBeUndefined();
    expect(useAgentStore.getState().drafts.s1).toBeUndefined();
  });

  it('refuses to call the server for a conversation that is still active', async () => {
    await useAgentStore.getState().loadSessions('alpha');
    expect(await useAgentStore.getState().deleteSession('alpha', 's1')).toBe('not-archived');
    expect(deleteSession).not.toHaveBeenCalled();
  });

  it('creates a session and opens it, rather than queueing an invisible task', async () => {
    vi.mocked(createSession).mockResolvedValueOnce({ kind: 'ok', session: session('new-1') });
    const id = await useAgentStore.getState().createAndOpen('alpha', '新任务');
    expect(id).toBe('new-1');
    expect(useAgentStore.getState().activeSessionId).toBe('new-1');
    expect(fetchTimeline).toHaveBeenCalled();
  });

  it('creates a chapter-bound session without changing the existing session binding', async () => {
    vi.mocked(fetchSessionPage).mockResolvedValue(page([session('existing', { chapter_id: 'chapter_2' })]));
    await useAgentStore.getState().loadSessions('alpha');
    vi.mocked(createSession).mockResolvedValueOnce({
      kind: 'ok',
      session: session('chapter-task', { chapter_id: 'chapter_1' }),
    });

    const id = await useAgentStore.getState().createAndOpen('alpha', '写作：第一章', 'chapter_1');

    expect(createSession).toHaveBeenCalledWith('alpha', {
      title: '写作：第一章',
      chapterId: 'chapter_1',
      authorizationMode: 'auto',
    });
    expect(id).toBe('chapter-task');
    expect(useAgentStore.getState().activeSessionId).toBe('chapter-task');
    expect(useAgentStore.getState().sessions.find((row) => row.id === 'chapter-task')?.chapter_id).toBe('chapter_1');
    expect(useAgentStore.getState().sessions.find((row) => row.id === 'existing')?.chapter_id).toBe('chapter_2');
  });

  it('drops everything when the project changes so no row can cross over', async () => {
    await useAgentStore.getState().loadSessions('alpha');
    await useAgentStore.getState().openSession('alpha', 's1');
    useAgentStore.getState().forgetProject('alpha');
    const state = useAgentStore.getState();
    expect(state.sessions).toEqual([]);
    expect(state.streams).toEqual({});
    expect(state.activeSessionId).toBeNull();
  });

  it('keeps the newer search response when an older loadSessions resolves last', async () => {
    let resolveFirst!: (value: ReturnType<typeof page>) => void;
    vi.mocked(fetchSessionPage).mockImplementationOnce(
      () => new Promise((resolve) => {
        resolveFirst = resolve;
      }),
    );
    vi.mocked(fetchSessionPage).mockResolvedValueOnce(page([session('new-result')]));

    const first = useAgentStore.getState().setSearch('alpha', 'old');
    const second = useAgentStore.getState().setSearch('alpha', 'new');
    await second;
    resolveFirst(page([session('old-result')]));
    await first;

    expect(useAgentStore.getState().sessions.map((row) => row.id)).toEqual(['new-result']);
  });
});

describe('composer prefill requests', () => {
  it('does not bump the token for empty text', () => {
    useAgentStore.getState().prefillComposer('先写一句');
    const first = useAgentStore.getState().composerRequest;
    expect(first?.token).toBe(1);
    useAgentStore.getState().prefillComposer('   ');
    expect(useAgentStore.getState().composerRequest).toEqual(first);
  });

  it('keeps the boolean form and accepts a target session', () => {
    useAgentStore.getState().prefillComposer('保留草稿', true);
    expect(useAgentStore.getState().composerRequest).toMatchObject({
      text: '保留草稿',
      preserveDraft: true,
    });
    useAgentStore.getState().prefillComposer('只给这个会话', { targetSessionId: 's1' });
    expect(useAgentStore.getState().composerRequest).toMatchObject({
      text: '只给这个会话',
      targetSessionId: 's1',
    });
    useAgentStore.getState().clearComposerRequest();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
});

describe('generation guards on in-flight mutations (#24a)', () => {
  it('ignores stale submit, cancel, interaction, retry, and regenerate responses after project switch', async () => {
    let resolveSend!: (value: unknown) => void;
    let resolveCancel!: (value: unknown) => void;
    let resolveInteract!: (value: unknown) => void;
    let resolveRetry!: (value: unknown) => void;
    let resolveRegen!: (value: unknown) => void;

    vi.mocked(sendMessage).mockImplementationOnce(() => new Promise((r) => { resolveSend = r; }) as never);
    vi.mocked(cancelTurn).mockImplementationOnce(() => new Promise((r) => { resolveCancel = r; }) as never);
    vi.mocked(resolveInteraction).mockImplementationOnce(() => new Promise((r) => { resolveInteract = r; }) as never);
    vi.mocked(retryTurn).mockImplementationOnce(() => new Promise((r) => { resolveRetry = r; }) as never);
    vi.mocked(regenerateTurn).mockImplementationOnce(() => new Promise((r) => { resolveRegen = r; }) as never);

    useAgentStore.setState({ projectId: 'alpha' });
    useAgentStore.getState().setDraft('s1', '老项目草稿');
    const submitP = useAgentStore.getState().submit('alpha', 's1');
    const cancelP = useAgentStore.getState().requestCancel('alpha', 's1', 't1');
    const interactP = useAgentStore.getState().requestInteraction('alpha', 's1', 't1', {
      interactionId: 'i1',
      toolCallId: 'c1',
      decision: 'approve',
    });
    const retryP = useAgentStore.getState().requestRetry('alpha', 's1', 't1');
    const regenP = useAgentStore.getState().requestRegenerate('alpha', 's1', 't1');

    // Switch project (bumps generation and clears state).
    useAgentStore.getState().forgetProject('alpha');
    useAgentStore.setState({ projectId: 'beta', detail: 'new-project-detail' });

    resolveSend({ kind: 'failed', detail: 'old-submit-error' });
    resolveCancel({ kind: 'failed', detail: 'old-cancel-error' });
    resolveInteract({ kind: 'failed', detail: 'old-interaction-error' });
    resolveRetry({ kind: 'failed', detail: 'old-retry-error' });
    resolveRegen({ kind: 'failed', detail: 'old-regen-error' });

    await Promise.all([submitP, cancelP, interactP, retryP, regenP]);
    expect(useAgentStore.getState().detail).toBe('new-project-detail');
    expect(useAgentStore.getState().projectId).toBe('beta');
  });
});
