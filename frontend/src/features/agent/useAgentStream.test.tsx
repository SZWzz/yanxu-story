import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useAgentStream } from './useAgentStream';
import { fetchSessionPage, fetchTimeline, streamAgentEvents } from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import type { AgentEventPayload, StreamProjection } from '../../domain/agentStream';

type Handlers = {
  after: number;
  cursor?: string | null;
  signal?: AbortSignal;
  onEvent: (event: AgentEventPayload) => void;
  onStatus: (status: string, detail?: string) => void;
};

vi.mock('../../services/agent', () => ({
  streamAgentEvents: vi.fn(() => new Promise<void>(() => {})),
  fetchTimeline: vi.fn(),
  fetchSessionPage: vi.fn(),
}));

let calls: Handlers[] = [];

function Harness({ projectId, sessionId }: { projectId: string; sessionId: string | null }) {
  useAgentStream(projectId, sessionId);
  return null;
}

const timeline = (lastSequence = 0) => ({
  kind: 'ok' as const,
  timeline: {
    session: { id: 's1' },
    turns: [],
    events: [],
    last_sequence: lastSequence,
    has_more: false,
    event_epoch: 'epoch-1',
    event_cursor: `cursor-${lastSequence}`,
  },
});

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  calls = [];
  useAgentStore.getState().reset();
  vi.mocked(streamAgentEvents).mockImplementation(((_projectId: string, _sessionId: string, handlers: Handlers) => {
    calls.push(handlers);
    return new Promise<void>(() => {});
  }) as never);
  vi.mocked(fetchTimeline).mockResolvedValue(timeline() as never);
  vi.mocked(fetchSessionPage).mockResolvedValue({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false });
});

afterEach(() => {
  vi.useRealTimers();
});

async function mount(sessionId: string | null = 's1', projectId = 'alpha') {
  const view = render(<Harness projectId={projectId} sessionId={sessionId} />);
  // openSession() awaits the timeline before the stream is allowed to start.
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
  return view;
}

describe('agent stream wiring', () => {
  it('resumes from the cursor it already holds and reports liveness', async () => {
    vi.mocked(fetchTimeline).mockResolvedValueOnce(timeline(7) as never);
    await mount();
    expect(calls).toHaveLength(1);
    expect(calls[0].cursor).toBe('cursor-7');
    expect(useAgentStore.getState().streams.s1?.status).toBe('connecting');

    act(() => calls[0].onStatus('open'));
    expect(useAgentStore.getState().streams.s1?.status).toBe('live');
  });

  it('reconnects after a drop and resumes from the newest seen sequence', async () => {
    await mount();
    act(() => {
      calls[0].onStatus('open');
      calls[0].onEvent({ sequence: 1, type: 'run_started', turn_id: 't1', cursor: 'cursor-1', payload: {} });
      calls[0].onStatus('retry', 'network');
    });
    expect(useAgentStore.getState().streams.s1?.status).toBe('retry');

    await act(async () => {
      vi.advanceTimersByTime(900);
    });
    expect(calls).toHaveLength(1);

    await act(async () => {
      vi.advanceTimersByTime(200);
      await Promise.resolve();
    });
    expect(calls).toHaveLength(2);
    expect(calls[1].cursor).toBe('cursor-1');
  });

  it('reconnects after a transport failure instead of staying failed', async () => {
    // 旧行为把 'failed' 当终态：一次断网后该会话永远不再收事件。
    await mount();
    act(() => calls[0].onStatus('open'));
    act(() => calls[0].onStatus('failed', 'network down'));
    expect(useAgentStore.getState().streams.s1?.status).toBe('retry');

    await act(async () => {
      vi.advanceTimersByTime(1_000);
      await Promise.resolve();
    });
    expect(calls).toHaveLength(2);
  });

  it('does not hammer the server: the retry delay grows', async () => {
    await mount();
    act(() => calls[0].onStatus('retry', 'first'));
    await act(async () => {
      vi.advanceTimersByTime(1_000);
      await Promise.resolve();
    });
    expect(calls).toHaveLength(2);
    act(() => calls[1].onStatus('retry', 'second'));
    await act(async () => {
      vi.advanceTimersByTime(1_500);
      await Promise.resolve();
    });
    expect(calls).toHaveLength(2);
    await act(async () => {
      vi.advanceTimersByTime(600);
      await Promise.resolve();
    });
    expect(calls).toHaveLength(3);
  });

  it('never reconnects an unauthenticated stream', async () => {
    await mount();
    act(() => calls[0].onStatus('unauthorized'));
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(calls).toHaveLength(1);
    expect(useAgentStore.getState().streams.s1?.status).toBe('unauthorized');
  });

  it('re-reads the durable timeline when a frame is missing', async () => {
    await mount();
    const before = vi.mocked(fetchTimeline).mock.calls.length;
    act(() => {
      calls[0].onEvent({ sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} });
      calls[0].onEvent({ sequence: 4, type: 'run_finished', turn_id: 't1', payload: {} });
    });
    await act(async () => {
      await Promise.resolve();
    });
    expect(vi.mocked(fetchTimeline).mock.calls.length).toBe(before + 1);
  });

  it('re-reads the timeline when a turn starts waiting, so approval has its details', async () => {
    await mount();
    const before = vi.mocked(fetchTimeline).mock.calls.length;
    vi.mocked(fetchTimeline).mockResolvedValueOnce({
      kind: 'ok',
      timeline: {
        session: { id: 's1' },
        turns: [
          {
            id: 't1',
            status: 'waiting_user',
            pending_interaction: { kind: 'approval', tool: 'write_document', path: '章节/第八章.md' },
          },
        ],
        events: [],
        last_sequence: 2,
        has_more: false,
      },
    } as never);

    act(() => {
      calls[0].onEvent({ sequence: 1, type: 'run_started', turn_id: 't1', payload: {} });
      // The durable run_waiting row only carries the kind — the tool, path and diff
      // the author is being asked to approve live on the turn row.
      calls[0].onEvent({ sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'approval' } });
    });
    await act(async () => {
      await Promise.resolve();
    });

    expect(vi.mocked(fetchTimeline).mock.calls.length).toBe(before + 1);
    expect(useAgentStore.getState().streams.s1?.projection.turns.t1.waiting).toMatchObject({
      tool: 'write_document',
      path: '章节/第八章.md',
    });
  });

  it('replaces an expired cursor with a fresh snapshot before reconnecting', async () => {
    await mount();
    vi.mocked(fetchTimeline).mockResolvedValueOnce(timeline(4) as never);

    act(() => calls[0].onStatus('cursor-expired', 'expired'));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(vi.mocked(fetchTimeline)).toHaveBeenCalledTimes(2);
    expect(calls).toHaveLength(2);
    expect(calls[1].cursor).toBe('cursor-4');
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(4);
  });

  it('ignores a late frame from the connection invalidated by recovery', async () => {
    await mount();
    vi.mocked(fetchTimeline).mockResolvedValueOnce(timeline(4) as never);
    act(() => calls[0].onStatus('cursor-expired', 'expired'));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    act(() => calls[0].onEvent({ sequence: 99, type: 'run_finished', turn_id: 't1', payload: {} }));

    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(4);
    expect(useAgentStore.getState().streams.s1?.projection.events).toHaveLength(0);
  });

  it('aborts the previous session’s connection when the author switches', async () => {
    const first = await mount('s1');
    const signal = calls[0].signal!;
    expect(signal.aborted).toBe(false);

    first.rerender(<Harness projectId="alpha" sessionId="s2" />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(signal.aborted).toBe(true);
    expect(useAgentStore.getState().streams.s1?.status).toBe('closed');
    expect(calls.at(-1)!.signal).not.toBe(signal);
  });

  it('ignores a late capability status from the previous project and session', async () => {
    const first = await mount('s1', 'alpha');
    first.rerender(<Harness projectId="beta" sessionId="s2" />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(useAgentStore.getState().activeSessionId).toBe('s2');
    act(() => calls[0].onEvent({
      sequence: 1,
      type: 'capability_status_changed',
      turn_id: 't1',
      payload: {
        status_schema_version: 1,
        request_id: 'cap_00000000000000000000000000000001',
        source_tool_call_id: 'call-old-project',
        capability: 'materials.apply',
        declaration_state: 'active',
        reason_code: 'declarations_activated',
        approval_requirement: 'none_by_mode',
        next_action: 'continue',
        exposure_version: 1,
      },
    }));

    const state = useAgentStore.getState();
    expect(state.streams.s1?.projection.lastSequence).toBe(0);
    expect(state.streams.s1?.projection.turns.t1).toBeUndefined();
    expect(state.streams.s2?.projection.lastSequence).toBe(0);
    expect(state.streams.s2?.projection.turns.t1).toBeUndefined();
  });

  it('aborts on unmount so a closed panel holds no stream open', async () => {
    const view = await mount();
    const signal = calls[0].signal!;
    view.unmount();
    expect(signal.aborted).toBe(true);
  });

  it('drops events for a session that is no longer on screen', async () => {
    await mount();
    const projection: StreamProjection = useAgentStore.getState().streams.s1!.projection;
    expect(projection.lastSequence).toBe(0);
    act(() => calls[0].onEvent({ sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} }));
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(1);
  });

  it('does not open an SSE stream when openSession fails or returns unauthorized (W2D-T5)', async () => {
    vi.mocked(fetchTimeline).mockResolvedValueOnce({ kind: 'unauthorized' } as never);
    await mount('s-unauth');
    expect(calls).toHaveLength(0);
    expect(useAgentStore.getState().streams['s-unauth']?.status).toBe('unauthorized');

    vi.mocked(fetchTimeline).mockResolvedValueOnce({ kind: 'failed', detail: 'boom' } as never);
    await mount('s-fail');
    expect(calls).toHaveLength(0);
    expect(useAgentStore.getState().streams['s-fail']?.status).toBe('failed');
  });

  it('lets reconnectNow cancel backoff and reconnect immediately (W2D-T5)', async () => {
    const { triggerAgentStreamReconnect } = await import('./useAgentStream');
    await mount();
    expect(calls).toHaveLength(1);
    act(() => calls[0].onStatus('retry', 'network'));
    expect(calls).toHaveLength(1);

    await act(async () => {
      triggerAgentStreamReconnect('alpha', 's1');
      await Promise.resolve();
    });
    expect(calls).toHaveLength(2);
  });

  it('backs off and re-syncs instead of tight-looping connect when cursor-expired recovery fails (#7)', async () => {
    await mount();
    expect(calls).toHaveLength(1);
    // Recovery fails (returns failed timeline).
    vi.mocked(fetchTimeline).mockResolvedValueOnce({ kind: 'failed', detail: 'recovery_down' } as never);
    act(() => calls[0].onStatus('cursor-expired', 'expired'));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    // Must NOT immediately call connect() with the expired cursor.
    expect(calls).toHaveLength(1);
    expect(useAgentStore.getState().streams.s1?.status).toBe('retry');

    // Recovery succeeds after backoff timer fires.
    vi.mocked(fetchTimeline).mockResolvedValueOnce(timeline(12) as never);
    await act(async () => {
      vi.advanceTimersByTime(1_000);
      await Promise.resolve();
      await Promise.resolve();
    });
    // After successful resync, connect() is called once with the fresh cursor.
    expect(calls).toHaveLength(2);
    expect(calls[1].cursor).toBe('cursor-12');
  });

  it('stops reconnecting when cursor-expired recovery returns unauthorized (#7)', async () => {
    await mount();
    expect(calls).toHaveLength(1);
    vi.mocked(fetchTimeline).mockResolvedValueOnce({ kind: 'unauthorized' } as never);
    act(() => calls[0].onStatus('cursor-expired', 'expired'));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(useAgentStore.getState().streams.s1?.status).toBe('unauthorized');
    await act(async () => {
      vi.advanceTimersByTime(30_000);
      await Promise.resolve();
    });
    expect(calls).toHaveLength(1);
  });
});
