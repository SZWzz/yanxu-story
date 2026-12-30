import { beforeEach, describe, expect, it, vi } from 'vitest';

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

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.getState().reset();
  vi.mocked(fetchSessionPage).mockResolvedValue(page([session('s1'), session('s2')]));
  vi.mocked(fetchTimeline).mockResolvedValue({
    kind: 'ok',
    timeline: { session: session('s1'), turns: [], events: [], last_sequence: 0, has_more: false },
  });
});

describe('session list', () => {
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
