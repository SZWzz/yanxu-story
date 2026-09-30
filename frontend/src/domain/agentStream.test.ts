import { describe, expect, it } from 'vitest';

import {
  applyEvents,
  emptyProjection,
  eventLabels,
  reduceTimeline,
  streamStatus,
  type AgentEventPayload,
} from './agentStream';

function event(sequence: number, type: string, extra: Partial<AgentEventPayload> = {}): AgentEventPayload {
  return {
    sequence,
    type,
    status: extra.status ?? '',
    turn_id: extra.turn_id ?? 'turn-1',
    run_id: extra.run_id ?? 'run-1',
    attempt_id: extra.attempt_id ?? '',
    payload: extra.payload ?? {},
  };
}

describe('stream projection', () => {
  it('keeps events ordered and deduplicated by sequence', () => {
    let state = emptyProjection();
    state = applyEvents(state, [event(1, 'run_queued'), event(2, 'run_started'), event(2, 'run_started')]);
    expect(state.events.map((item) => item.sequence)).toEqual([1, 2]);
    expect(state.lastSequence).toBe(2);
  });

  it('ignores a reconnect that replays frames from below the cursor', () => {
    let state = applyEvents(emptyProjection(), [
      event(1, 'run_queued'),
      event(2, 'run_started'),
      event(3, 'model_started'),
    ]);
    // The server resumed from `after=0`; nothing may be added or reordered.
    state = applyEvents(state, [event(1, 'run_queued'), event(2, 'run_started')]);
    expect(state.events.map((item) => item.sequence)).toEqual([1, 2, 3]);
    expect(state.lastSequence).toBe(3);
  });

  it('marks a hole instead of silently continuing past it', () => {
    const state = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(4, 'run_finished')]);
    expect(state.missingFrom).toBe(2);
    expect(state.missingTo).toBe(3);
    // A gap is shown as an explicit state; it must not be reported as a live stream.
    expect(streamStatus(state)).not.toBe('live');
  });

  it('clears the gap once a resync fills it', () => {
    let state = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(4, 'run_finished')]);
    state = applyEvents(state, [event(2, 'run_started'), event(3, 'model_started')]);
    expect(state.events.map((item) => item.sequence)).toEqual([1, 2, 3, 4]);
    expect(state.missingFrom).toBeNull();
  });

  it('collapses streamed text into one answer per turn', () => {
    const state = applyEvents(emptyProjection(), [
      // 后端契约（`agent_runtime/event_projection.py` 与 pre-P10 的 agent_service 同一格）：
      // delta 的键是 text_delta，不是 text。夹具原来喂 text，等于替界面把错配藏住了。
      event(1, 'assistant_message_delta', { payload: { text_delta: '夜色' } }),
      event(2, 'assistant_message_delta', { payload: { text_delta: '降临' } }),
      event(3, 'assistant_message_completed', { payload: { text: '夜色降临。' } }),
    ]);
    expect(state.turns['turn-1'].assistantText).toBe('夜色降临。');
  });

  it('streams the author-facing text from deltas alone', () => {
    // 只有 delta、没有 completed：这条才真的证明「作者一边跑一边看见字」。
    // 上面那条 collapse 用例被 completed 事件兜住了，界面读错键也照样绿 —— 就是它把
    // 「payload.text_delta」与「textOf(payload, 'text')」的错配藏了整整一个版本。
    const state = applyEvents(emptyProjection(), [
      event(1, 'run_started'),
      event(2, 'assistant_message_delta', { payload: { text_delta: '夜色' } }),
      event(3, 'assistant_message_delta', { payload: { text_delta: '降临' } }),
    ]);
    expect(state.turns['turn-1'].assistantText).toBe('夜色降临');
  });

  it('keeps a completed answer when the deltas arrived after it', () => {
    const state = applyEvents(emptyProjection(), [
      event(1, 'assistant_message_completed', { payload: { text: '定稿' } }),
      event(2, 'assistant_message_delta', { payload: { text_delta: '迟到的增量' } }),
    ]);
    expect(state.turns['turn-1'].assistantText).toBe('定稿');
  });

  it('reports the five terminal outcomes distinctly', () => {
    const terminal: Array<[string, string]> = [
      ['run_finished', 'succeeded'],
      ['run_failed', 'failed'],
      ['run_canceled', 'canceled'],
      ['run_expired', 'expired'],
      ['run_unknown', 'unknown'],
    ];
    for (const [type, expected] of terminal) {
      const state = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(2, type)]);
      expect(state.turns['turn-1'].outcome).toBe(expected);
    }
  });

  it('surfaces a provider failure with its real code instead of an empty answer', () => {
    // Payload keys are the backend's own: agent_service emits run_failed as
    // {code, message, retryable, partial_text, degraded}.
    const state = applyEvents(emptyProjection(), [
      event(1, 'run_queued'),
      event(2, 'run_started'),
      event(3, 'run_failed', {
        payload: {
          code: 'provider_unavailable',
          message: '没有配置可用的 Agent 模型服务（诊断：provider=offline）',
          retryable: true,
          partial_text: null,
          degraded: false,
        },
      }),
    ]);
    const turn = state.turns['turn-1'];
    expect(turn.outcome).toBe('failed');
    expect(turn.errorCode).toBe('provider_unavailable');
    expect(turn.errorMessage).toBe('没有配置可用的 Agent 模型服务（诊断：provider=offline）');
    // An empty assistantText must not be rendered as "the model answered nothing".
    expect(turn.assistantText).toBe('');
  });

  it('exposes a waiting interaction so approval UI has something to act on', () => {
    const state = applyEvents(emptyProjection(), [
      event(1, 'run_started'),
      // The durable run_waiting row carries only the kind; the full pending
      // interaction comes from the turn row, which is why the stream re-reads the
      // timeline the moment a turn starts waiting.
      event(2, 'run_waiting', { payload: { kind: 'approval' } }),
    ]);
    expect(state.turns['turn-1'].waiting).toEqual({ kind: 'approval' });
    expect(streamStatus(state)).toBe('waiting');
  });

  it('treats a heartbeat as liveness, not content', () => {
    const state = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(1, 'heartbeat')]);
    expect(state.events).toHaveLength(1);
    expect(state.lastSequence).toBe(1);
    expect(streamStatus(state)).toBe('running');
  });

  it('follows the newest turn only, so a stale turn cannot dim a live one', () => {
    let state = applyEvents(emptyProjection(), [
      event(1, 'run_queued', { turn_id: 'turn-a' }),
      event(2, 'run_finished', { turn_id: 'turn-a' }),
      event(3, 'run_queued', { turn_id: 'turn-b' }),
    ]);
    expect(streamStatus(state)).toBe('running');
    state = applyEvents(state, [event(4, 'run_finished', { turn_id: 'turn-b' })]);
    expect(streamStatus(state)).toBe('idle');
  });

  it('labels a run_unknown differently from a run with no events yet', () => {
    const unknown = applyEvents(emptyProjection(), [event(1, 'run_unknown')]);
    expect(eventLabels(unknown.turns['turn-1'])).toContain('未确认');
    expect(eventLabels(emptyProjection().turns['x'] ?? { outcome: 'none' })).toBe('等待中');
  });

  it('keeps retry lineage when the same attempt moves from queued to running', () => {
    const state = applyEvents(emptyProjection(), [
      event(1, 'run_failed', {
        attempt_id: 'attempt-1',
        payload: { code: 'provider_failed' },
      }),
      event(2, 'run_retry', {
        attempt_id: 'attempt-2',
        run_id: 'run-2',
        status: 'queued',
        payload: { attempt_no: 2, retry_of_attempt_id: 'attempt-1' },
      }),
      event(3, 'run_started', {
        attempt_id: 'attempt-2',
        run_id: 'run-2',
        status: 'running',
      }),
    ]);

    expect(state.turns['turn-1'].attempts.find((attempt) => attempt.id === 'attempt-2')).toMatchObject({
      attempt_no: 2,
      trigger: 'retry',
      status: 'running',
      retry_of_attempt_id: 'attempt-1',
    });
  });
});

describe('timeline hydration', () => {
  it('seeds the projection from a durable timeline', () => {
    const state = reduceTimeline({
      session: { id: 's1', title: '续写' },
      turns: [
        {
          id: 'turn-1',
          status: 'failed',
          prompt: '写一段',
          assistant_text: '',
          error_code: 'provider_unavailable',
          error_message: '没有配置可用的 Agent 模型服务',
          attempt_count: 1,
          pending_interaction: null,
        },
      ],
      events: [event(1, 'run_queued'), event(2, 'run_failed', { payload: { code: 'provider_unavailable' } })],
      last_sequence: 2,
      has_more: false,
      next_cursor: 2,
    });
    expect(state.lastSequence).toBe(2);
    expect(state.turns['turn-1'].outcome).toBe('failed');
    expect(state.turns['turn-1'].errorCode).toBe('provider_unavailable');
    expect(state.turns['turn-1'].prompt).toBe('写一段');
  });

  it('can restore the same event snapshot repeatedly without duplicating its answer', () => {
    const snapshot = {
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'succeeded', prompt: '续写', assistant_text: '完整回答' }],
      events: [],
      last_sequence: 18,
      has_more: false,
      event_protocol_version: 1,
      event_epoch: 'epoch-a',
      event_cursor: 'cursor-18',
    };

    const first = reduceTimeline(snapshot);
    const restored = reduceTimeline(snapshot, first);

    expect(restored.turns['turn-1'].assistantText).toBe('完整回答');
    expect(restored.events).toHaveLength(0);
    expect(restored.eventEpoch).toBe('epoch-a');
    expect(restored.eventCursor).toBe('cursor-18');
  });

  it('keeps what the author has already seen when the page is older', () => {
    const live = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(2, 'run_started')]);
    const merged = reduceTimeline(
      {
        session: { id: 's1' },
        turns: [],
        events: [event(1, 'run_queued')],
        last_sequence: 1,
        has_more: false,
        next_cursor: 1,
      },
      live,
    );
    expect(merged.events.map((item) => item.sequence)).toEqual([1, 2]);
    expect(merged.lastSequence).toBe(2);
  });

  it('hydrates a turn whose events have already been trimmed', () => {
    // The durable timeline always lists the turns; the event page may start after
    // them. A turn that appears only in `turns` is the normal first paint of an old
    // session, not an edge case.
    const state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 't1', status: 'running', prompt: '把结尾改冷一点', assistant_text: '' }],
      events: [],
      last_sequence: 3,
      has_more: false,
    });
    expect(state.turns.t1).toMatchObject({ outcome: 'running', prompt: '把结尾改冷一点' });
    expect(state.lastSequence).toBe(3);
  });

  it('places every turn where the durable journal puts it, not where it arrived', () => {
    // 一千条历史的会话打开时是两页互不重叠的数据：事件页是**最旧**的 sequence，回合页是
    // **最新**的行。按"谁先到"排会把作者最新的一条夹在中间，所以位置只能认 sequence。
    let state = reduceTimeline({
      session: { id: 's1' },
      turns: [
        { id: 't900', status: 'succeeded', prompt: '第 900 次提问', assistant_text: '第 900 条回答' },
        { id: 't901', status: 'succeeded', prompt: '第 901 次提问', assistant_text: '第 901 条回答' },
      ],
      events: [
        event(1, 'assistant_message_completed', { turn_id: 't0', payload: { text: '第 0 条回答' } }),
        event(2, 'run_finished', { turn_id: 't0' }),
        event(3, 'assistant_message_completed', { turn_id: 't1', payload: { text: '第 1 条回答' } }),
        event(4, 'run_finished', { turn_id: 't1' }),
      ],
      last_sequence: 4,
      has_more: true,
    });
    expect(state.order).toEqual(['t0', 't1', 't900', 't901']);

    state = applyEvents(state, [
      event(5, 'assistant_message_completed', { turn_id: 't2', payload: { text: '第 2 条回答' } }),
      event(6, 'run_finished', { turn_id: 't2' }),
    ]);
    expect(state.order).toEqual(['t0', 't1', 't2', 't900', 't901']);
    // 追上真实游标之后，最后一条必须是最新的那一条。
    state = applyEvents(state, [
      event(4501, 'assistant_message_completed', { turn_id: 't900', payload: { text: '第 900 条回答' } }),
      event(4502, 'run_finished', { turn_id: 't900' }),
      event(4503, 'assistant_message_completed', { turn_id: 't901', payload: { text: '第 901 条回答' } }),
      event(4504, 'run_finished', { turn_id: 't901' }),
    ]);
    expect(state.order.at(-1)).toBe('t901');
  });
});
