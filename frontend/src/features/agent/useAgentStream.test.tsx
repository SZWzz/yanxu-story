import { act, render, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { triggerAgentStreamReconnect, useAgentStream } from './useAgentStream';
import { fetchArtifact, fetchSessionPage, fetchTimeline, replayTimelineEvents, streamAgentEvents } from '../../services/agent';
import { useArtifactsStore } from '../../state/artifacts';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { useAgentStore } from '../../state/agent';
import { usePlotNavigation } from '../plotNavigation';
import type { AgentEventPayload, StreamProjection } from '../../domain/agentStream';
import { ChapterSeamReviewPanel } from '../blueprint/ChapterSeamReviewPanel';
import { ChapterSettlementPanel } from '../blueprint/ChapterSettlementPanel';
import { ChapterBlindReaderPanel } from '../blueprint/ChapterBlindReaderPanel';
import { ChapterWorkflowDigestBar } from '../blueprint/ChapterWorkflowDigestBar';
import * as workflow from '../blueprint/services';

type Handlers = {
  after: number;
  cursor?: string | null;
  signal?: AbortSignal;
  onEvent: (event: AgentEventPayload) => void;
  onStatus: (status: string, detail?: string) => void;
};

vi.mock('../../services/agent', () => ({
  streamAgentEvents: vi.fn(() => new Promise<void>(() => {})),
  fetchArtifact: vi.fn(),
  fetchTimeline: vi.fn(),
  replayTimelineEvents: vi.fn(),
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
  useArtifactsStore.getState().reset();
  useChapterReadVersions.getState().reset();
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
  it.each(['run_canceled', 'run_expired', 'run_unknown', 'artifact_revised'])(
    '图已打开时 %s 触发一次重读，不跳回旧章', async type => {
      await mount();
      const { refresh, request } = usePlotNavigation.getState();
      const event = { sequence: 1, type, turn_id: 'draft', payload: {} };
      await act(async () => {
        calls[0].onEvent(event);
        calls[0].onEvent(event);
      });
      expect(usePlotNavigation.getState().refresh).toBe(refresh + 1);
      expect(usePlotNavigation.getState().request).toBe(request);
    },
  );
  it.each(['实时', '重连补拉'])('%s 收到其他页面写入后只核对一次对应的成果与章节，保留其他预览', async mode => {
    await mount();
    const applied = { project_id: 'alpha', session_id: 's1', artifact_id: 'a2', turn_id: 't1',
      artifact_version: 1, status: 'applied', applied_result: { chapter_id: 'two' } };
    const preview = { kind: 'refused', status: 'stale', detail: '其他草稿' } as const;
    useArtifactsStore.setState({ projectId: 'alpha', sessionId: 's1', status: 'ready',
      rows: [{ ...applied, status: 'staged' } as never], previews: { other: preview, a2: preview } });
    vi.mocked(fetchArtifact).mockResolvedValue({ kind: 'ok', artifact: applied } as never);
    const event = { sequence: 1, type: 'artifact_applied', status: 'succeeded', turn_id: 't1',
      payload: { artifact_id: 'a2', artifact_version: 1, path: '第二章.md' } };
    if (mode === '实时') {
      await act(async () => {
        calls[0].onEvent(event);
        calls[0].onEvent(event);
      });
    } else {
      const history = { ...event, sequence: 2, payload: { artifact_id: 'old-history' } };
      vi.mocked(fetchTimeline).mockResolvedValueOnce({
        kind: 'ok', timeline: { ...timeline(2).timeline, events: [event, history] },
      } as never);
      await act(async () => calls[0].onStatus('cursor-expired'));
    }
    expect(fetchArtifact).toHaveBeenCalledTimes(1);
    expect(fetchArtifact).toHaveBeenCalledWith('alpha', 's1', 'a2');
    expect(useArtifactsStore.getState().rows).toEqual([applied]);
    expect(useArtifactsStore.getState().previews).toEqual({ other: preview });
    expect(useChapterReadVersions.getState().epochFor({ projectId: 'alpha', chapterId: 'two' })).toBe(1);
  });
  it('补拉断线期间完成的核对、切回会话补上新回顾，不重放已收到的刷新', async () => {
    const { result } = renderHook(() => [
      useChapterWorkflowChanges('alpha', 'seam', 'three')[0],
      useChapterWorkflowChanges('alpha', 'settlement', 'two')[0],
      useChapterWorkflowChanges('alpha', 'settlement', 'three')[0],
      useChapterWorkflowChanges('alpha', 'digest')[0],
      useChapterWorkflowChanges('beta', 'digest')[0],
    ]);
    const tool = (sequence: number, tool_name: string, chapter_id: string, status: string): AgentEventPayload => ({
      sequence, type: 'tool_finished', turn_id: 't1', status: 'succeeded',
      payload: { tool_name, result: { project_id: 'alpha', chapter_id, status } },
    });
    const seam = tool(1, 'run_chapter_seam_review', 'three', 'completed');
    const failed = tool(2, 'run_chapter_settlement', 'three', 'failed');
    const settled = tool(3, 'run_chapter_settlement', 'two', 'settled');
    const view = await mount();
    vi.mocked(fetchTimeline).mockResolvedValueOnce({
      kind: 'ok', timeline: { ...timeline(2).timeline, event_watermark: 2 },
    } as never);
    vi.mocked(replayTimelineEvents).mockImplementationOnce(async (_, __, options) => {
      options.onPage?.([seam, failed]);
      options.onPage?.([seam, failed]);
      return { kind: 'ok', events: [seam, failed], historyTruncated: false, lastSequence: 2 };
    });
    await act(async () => calls[0].onStatus('cursor-expired'));
    expect(result.current).toEqual([1, 0, 0, 1, 0]);
    view.unmount();
    vi.mocked(fetchTimeline).mockResolvedValue({
      kind: 'ok', timeline: { ...timeline(3).timeline, events: [seam, failed, settled] },
    } as never);
    await mount();
    expect(result.current).toEqual([1, 1, 0, 2, 0]);
    await act(async () => useAgentStore.getState().refreshSession('alpha', 's1'));
    expect(result.current).toEqual([1, 1, 0, 2, 0]);
  });
  it('缺帧时也处理直接收到的完成事件，补拉相同事件不会二次刷新', async () => {
    const { result } = renderHook(() => useChapterWorkflowChanges('alpha', 'blind', 'three')[0]);
    await mount();
    const event = { sequence: 3, type: 'tool_finished', status: 'succeeded', turn_id: 't1',
      payload: { tool_name: 'run_blind_reader_review', result: { project_id: 'alpha', chapter_id: 'three', status: 'completed' } } };
    const first = { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} };
    const second = { ...first, sequence: 2, type: 'tool_requested' };
    vi.mocked(fetchTimeline).mockResolvedValueOnce({
      kind: 'ok', timeline: { ...timeline(3).timeline, events: [first, second, event] },
    } as never);
    await act(async () => {
      calls[0].onEvent(first);
      calls[0].onEvent(event);
    });
    expect(result.current).toBe(1);
  });
  it('只在本项目工作流工具落地后重读相应面板，不重复处理旧帧', async () => {
    await mount();
    const seam = vi.spyOn(workflow, 'fetchLatestSeamReview').mockResolvedValue({kind:'ok', value:{seam_review:null}});
    const blind = vi.spyOn(workflow, 'fetchLatestBlindReader').mockResolvedValue({kind:'ok', value:{blind_reader:null}});
    const settlement = vi.spyOn(workflow, 'fetchChapterSettlement').mockResolvedValue({kind:'ok', value:{
      project_id:'alpha', chapter_id:'two', effective_settlement:null, latest_settlement:null, history:[],
    }});
    const digest = vi.spyOn(workflow, 'fetchObservationDigest').mockResolvedValue({ kind: 'ok', value: {
      project_id: 'alpha', drafting_cadence_mode: 'single_polish', pending_settlement_chapter_ids: [],
      pending_settlement_chapter_count: 0, pending_canon_proposal_count: 0, unwaived_observation_count: 0,
      unwaived_observation_counts: {seam:0, style:0, blind_reader:0}, blocking_review_prompt:false, actions:[],
    }});
    const counts = () => [seam, blind, settlement, digest].map(spy => spy.mock.calls.length);
    const send = async (sequence: number, tool: string, chapter = 'two', status = 'succeeded') => {
      await act(async () => calls[0].onEvent({sequence, type:'tool_finished', turn_id:'t1', status,
        payload:{tool_name:tool, result:{project_id:'alpha', chapter_id:chapter}}}));
    };
    try {
      await act(async () => {
        render(<>
          <ChapterSeamReviewPanel projectId="alpha" chapterId="two" />
          <ChapterSeamReviewPanel projectId="beta" chapterId="two" />
          <ChapterBlindReaderPanel projectId="alpha" chapterId="two" />
          <ChapterSettlementPanel projectId="alpha" chapterId="two" />
          <ChapterWorkflowDigestBar projectId="alpha" />
        </>);
      });
      await send(1,'read_chapter_settlement');
      await send(2,'run_chapter_seam_review','two','failed');
      expect(counts()).toEqual([2,1,1,1]);
      await send(3,'run_chapter_seam_review');
      await send(3,'run_chapter_seam_review');
      expect(counts()).toEqual([3,1,1,2]);
      await send(4,'run_chapter_seam_review','three');
      await send(5,'run_blind_reader_review');
      await send(6,'run_chapter_settlement');
      expect(counts()).toEqual([3,2,2,5]);
      await send(7,'create_story_audit');
      await send(8,'propose_canon_from_settlement');
      expect(counts()).toEqual([3,2,3,7]);
    } finally {
      vi.restoreAllMocks();
    }
  });
  it('章节生成记录变化让剧情面板重读，不影响其他章节或待办', async () => {
    const { result } = renderHook(() => [
      useChapterWorkflowChanges('alpha', 'narrative', 'three')[0],
      useChapterWorkflowChanges('alpha', 'plot', 'three')[0],
      useChapterWorkflowChanges('alpha', 'plot', 'two')[0],
      useChapterWorkflowChanges('alpha', 'digest')[0],
    ]);
    await mount();
    act(() => calls[0].onEvent({ sequence: 1, type: 'tool_finished', status: 'succeeded',
      payload: { tool_name: 'create_story_narrative_run', result: { project_id: 'alpha', chapter_id: 'three' } } }));
    expect(result.current).toEqual([1, 1, 0, 0]);
  });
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
    const { refresh } = usePlotNavigation.getState();
    const before = vi.mocked(fetchTimeline).mock.calls.length;
    act(() => {
      calls[0].onEvent({ sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} });
      calls[0].onEvent({ sequence: 4, type: 'run_finished', turn_id: 't1', payload: {} });
    });
    await act(async () => {
      await Promise.resolve();
    });
    expect(vi.mocked(fetchTimeline).mock.calls.length).toBe(before + 1);
    expect(usePlotNavigation.getState().refresh).toBe(refresh + 1);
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
    const { refresh } = usePlotNavigation.getState();
    vi.mocked(fetchTimeline).mockResolvedValueOnce(timeline(4) as never);

    act(() => calls[0].onStatus('cursor-expired', 'expired'));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(vi.mocked(fetchTimeline)).toHaveBeenCalledTimes(2);
    expect(calls).toHaveLength(2);
    expect(calls[1].cursor).toBe('cursor-4');
    expect(usePlotNavigation.getState().refresh).toBe(refresh + 1);
    expect(useAgentStore.getState().streams.s1?.projection.lastSequence).toBe(4);
  });

  it('refreshes on recovery_required without counting its watermark as a durable event', async () => {
    await mount();
    vi.mocked(fetchTimeline).mockResolvedValueOnce(timeline(1) as never);
    await act(async () => {
      calls[0].onEvent({ type: 'recovery_required', sequence: 1 });
    });
    expect(fetchTimeline).toHaveBeenCalledTimes(2);
    expect(calls[1].cursor).toBe('cursor-1');
    expect(useAgentStore.getState().streams.s1.projection.events).toEqual([]);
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

  it('releases the active session when switching from the conversation to a non-agent tab', async () => {
    const view = await mount();
    act(() => calls[0].onStatus('open'));
    view.rerender(<Harness projectId="alpha" sessionId={null} />);
    expect(calls[0].signal?.aborted).toBe(true);
    expect(useAgentStore.getState().activeSessionId).toBeNull();
    expect(useAgentStore.getState().streams.s1.status).toBe('closed');
  });

  it('drops old SSE callbacks and retries after the store starts a new generation', async () => {
    await mount();
    await act(async () => {
      useAgentStore.getState().reset();
      await useAgentStore.getState().openSession('alpha', 's1');
      calls[0].onEvent({ sequence: 1, type: 'run_started', turn_id: 'old' });
      calls[0].onStatus('failed', 'old network error');
      vi.advanceTimersByTime(1_000);
    });
    expect(calls).toHaveLength(1);
    expect(useAgentStore.getState().streams.s1.status).toBe('connecting');
    expect(useAgentStore.getState().streams.s1.projection.events).toEqual([]);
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

  it('recovers the approval snapshot before manual reconnect after an initial timeline failure', async () => {
    vi.mocked(fetchTimeline).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await mount();
    const waiting = { kind: 'approval', items: [{ interaction_id: 'i1', tool_call_id: 'c1' }] };
    vi.mocked(fetchTimeline).mockResolvedValueOnce({
      kind: 'ok',
      timeline: {
        ...timeline(8).timeline,
        turns: [{ id: 't1', status: 'waiting_user', pending_interaction: waiting }],
      },
    });
    await act(async () => {
      triggerAgentStreamReconnect('alpha', 's1');
    });
    expect(fetchTimeline).toHaveBeenCalledTimes(2);
    expect(calls).toHaveLength(1);
    expect(calls[0].cursor).toBe('cursor-8');
    expect(useAgentStore.getState().streams.s1.projection.turns.t1.waiting).toEqual(waiting);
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
