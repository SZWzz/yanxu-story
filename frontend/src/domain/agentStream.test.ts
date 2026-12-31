import { describe, expect, it } from 'vitest';

import {
  applyEvents,
  emptyProjection,
  eventLabels,
  mergeReplayEvents,
  reduceTimeline,
  streamStatus,
  type AgentContextState,
  type AgentEventPayload,
} from './agentStream';

function event(sequence: number, type: string, extra: Partial<AgentEventPayload> = {}): AgentEventPayload {
  return {
    sequence,
    type,
    ...(extra.cursor !== undefined ? { cursor: extra.cursor } : {}),
    status: extra.status ?? '',
    turn_id: extra.turn_id ?? 'turn-1',
    run_id: extra.run_id ?? 'run-1',
    attempt_id: extra.attempt_id ?? '',
    payload: extra.payload ?? {},
  };
}

function contextState(revision: number, usedInputTokens: number): AgentContextState {
  return {
    schema_version: 1,
    revision,
    checkpoint_version: 0,
    model_request_id: `request-${revision}`,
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

describe('stream projection', () => {
  it('hydrates the durable context state, follows new requests, and ignores an older recovery response', () => {
    const latest = contextState(2, 7_300);
    const initial = reduceTimeline({ context_state: latest });
    const live = applyEvents(initial, [event(1, 'request_budget', {
      status: 'accepted',
      payload: { context_state: contextState(3, 2_100) },
    })]);
    const recovered = reduceTimeline({ context_state: latest }, live);

    expect(initial.contextState).toEqual(latest);
    expect(live.contextState?.used_input_tokens).toBe(2_100);
    expect(recovered.contextState?.revision).toBe(3);
    expect(recovered.contextState?.used_input_tokens).toBe(2_100);
  });

  it('applies late provider usage corrections and ignores stale context revisions', () => {
    let state = applyEvents(emptyProjection(), [event(1, 'request_budget', {
      status: 'accepted',
      payload: { context_state: contextState(1, 2_100) },
    })]);
    state = applyEvents(state, [event(2, 'context_usage', {
      status: 'corrected',
      payload: { context_state: contextState(2, 1_875) },
    })]);

    expect(state.contextState?.revision).toBe(2);
    expect(state.contextState?.used_input_tokens).toBe(1_875);

    state = applyEvents(state, [event(3, 'context_usage', {
      status: 'corrected',
      payload: { context_state: contextState(1, 999) },
    })]);
    expect(state.contextState?.revision).toBe(2);
    expect(state.contextState?.used_input_tokens).toBe(1_875);
  });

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

  it('requires plot confirmation before replay and accepts unambiguous public failures without attempt IDs', () => {
    const failed = {
      id: 'turn-1', status: 'failed', error_code: 'provider_invalid_output',
      attempts: [{ id: 'a1', attempt_no: 1 }], attempt_count: 1,
    };
    const plot = reduceTimeline({ turns: [{ ...failed, context: { _plot_confirmation_id: 'confirmation' } }] });
    expect(plot.turns['turn-1'].retryable).toBe(false);
    const publicEvent = {
      sequence: 4, type: 'run_failed', turn_id: 'turn-1',
      payload: { code: 'provider_invalid_output', partial_text: null, retryable: false },
    };
    const single = reduceTimeline({ turns: [failed] });
    expect(mergeReplayEvents(single, [publicEvent]).turns['turn-1']).toMatchObject({
      retryable: false, answerRejected: true,
    });
    const later = reduceTimeline({ turns: [{
      ...failed, attempts: [{ id: 'a2', attempt_no: 2 }], attempt_count: 2, assistant_text: '第二次写出的内容',
    }] });
    expect(mergeReplayEvents(later, [publicEvent]).turns['turn-1'].assistantText).toBe('第二次写出的内容');
  });

  it('removes rejected streamed output from the answer without dropping the events, including after recovery', () => {
    const events = [
      event(1, 'run_started', { attempt_id: 'a1' }),
      event(2, 'assistant_message_delta', { payload: { text_delta: 'stream error: stream disconnected ' } }),
      event(3, 'assistant_message_delta', { payload: { text_delta: 'before completion: error decoding response body' } }),
      event(4, 'run_failed', { attempt_id: 'a1', payload: {
        code: 'provider_invalid_output', message: '模型的回复无法使用', partial_text: null, retryable: false,
      } }),
    ];
    const live = applyEvents(emptyProjection(), events.slice(0, 3));
    const rejected = applyEvents(live, events.slice(3));
    const snapshot = {
      turns: [{
        id: 'turn-1', status: 'failed', error_code: 'provider_invalid_output',
        assistant_text: live.turns['turn-1'].assistantText, attempts: [{ id: 'a1', attempt_no: 1 }],
      }],
      last_sequence: 4,
    };
    expect(snapshot.turns[0].assistant_text).toContain('stream disconnected');
    const recovered = mergeReplayEvents(reduceTimeline(snapshot), events);
    for (const state of [rejected, reduceTimeline(snapshot, rejected), recovered, reduceTimeline(snapshot, recovered)]) {
      expect(state.turns['turn-1']).toMatchObject({ outcome: 'failed', errorCode: 'provider_invalid_output', assistantText: '', retryable: false });
      expect(state.events).toEqual(events);
    }
    const retry = applyEvents(rejected, [
      event(5, 'run_retry', { attempt_id: 'a2' }),
      event(6, 'assistant_message_delta', { attempt_id: 'a2', payload: { text_delta: '重试的正文' } }),
    ]);
    expect(retry.turns['turn-1'].assistantText).toBe('重试的正文');
    expect(retry.turns['turn-1'].retryable).toBeUndefined();
    const later = reduceTimeline({ turns: [{
      ...snapshot.turns[0], assistant_text: '可用的部分正文', attempts: [{ id: 'a2', attempt_no: 2 }],
    }] }, recovered);
    expect(later.turns['turn-1'].assistantText).toBe('可用的部分正文');
    expect(later.turns['turn-1'].retryable).toBeUndefined();
  });

  it.each([
    ['run_failed', { code: 'provider_invalid_output', partial_text: '可保留的正文' }],
    ['run_failed', { code: 'provider_invalid_output' }],
    ['run_failed', { code: 'provider_timeout', partial_text: null }],
    ['run_canceled', { code: 'provider_invalid_output', partial_text: null }],
  ] as const)('keeps valid or unclassified partial text for %s %j', (type, payload) => {
    const state = applyEvents(emptyProjection(), [
      event(1, 'assistant_message_delta', { payload: { text_delta: '可保留的正文' } }),
      event(2, type, { payload }),
    ]);
    expect(state.turns['turn-1'].assistantText).toBe('可保留的正文');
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

  it('恢复后台任务时保留服务端结果未确认状态，不能继续显示运行中', () => {
    const known = applyEvents(emptyProjection(), [event(1, 'run_started')]);
    const resumed = reduceTimeline({ turns: [{ id: 'turn-1', status: 'outcome_unknown' }], events: [] }, known);
    expect(resumed.turns['turn-1'].outcome).toBe('unknown');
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

  it('restores an ask-user-question card without letting an incomplete turn row erase waiting state', () => {
    const state = reduceTimeline({
      events: [
        event(1, 'run_queued', { payload: { prompt: '开始创作第一章吧' } }),
        event(2, 'user_question_required', {
          status: 'waiting_user',
          payload: {
            calls: [{
              tool_name: 'ask_user_question',
              tool_call_id: 'call-question-1',
              args: {
                question: '标题按哪个年数写？',
                options: ['改成五年', '保留三年并说明含义'],
              },
            }],
          },
        }),
        event(3, 'run_waiting', { status: 'waiting_user', payload: { kind: 'question' } }),
      ],
      // A live waiting turn can be missing these fields in the turn-row projection.
      turns: [{ id: 'turn-1', prompt: '开始创作第一章吧', assistant_text: '需要先确认标题。' }],
      last_sequence: 3,
    });

    expect(state.turns['turn-1'].outcome).toBe('waiting');
    expect(state.turns['turn-1'].waiting).toEqual({
      kind: 'question',
      items: [{
        kind: 'question',
        tool_name: 'ask_user_question',
        tool_call_id: 'call-question-1',
        args: {
          question: '标题按哪个年数写？',
          options: ['改成五年', '保留三年并说明含义'],
        },
      }],
    });
    expect(streamStatus(state)).toBe('waiting');
  });

  it('keeps child_wait_registered as child_wait instead of turning it into an author question', () => {
    const state = reduceTimeline({
      events: [
        event(1, 'run_queued', { payload: { prompt: '核查全书' } }),
        event(2, 'child_wait_registered', {
          status: 'waiting_user',
          payload: {
            calls: [{
              tool_name: 'delegate_readonly_analysis',
              tool_call_id: 'call-child-1',
              args: { instruction: '检查设定' },
              metadata: { kind: 'child_wait', child_run_id: 'child-1' },
            }],
          },
        }),
        event(3, 'run_waiting', { status: 'waiting_user', payload: { kind: 'child_wait' } }),
      ],
      turns: [{ id: 'turn-1', prompt: '核查全书' }],
      last_sequence: 3,
    });

    expect(state.turns['turn-1'].outcome).toBe('waiting');
    expect(state.turns['turn-1'].waiting?.kind).toBe('child_wait');
    expect((state.turns['turn-1'].waiting?.items as Array<Record<string, unknown>>)?.[0]?.kind).toBe('child_wait');
  });

  it('treats a heartbeat as liveness, not content', () => {
    const state = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(1, 'heartbeat')]);
    expect(state.events).toHaveLength(1);
    expect(state.lastSequence).toBe(1);
    expect(streamStatus(state)).toBe('running');
  });

  it('keeps the last durable event when the heartbeat arrives before historical replay', () => {
    const snapshot = reduceTimeline({ last_sequence: 4, event_cursor: 'cursor-4' });
    const connected = applyEvents(snapshot, [event(4, 'heartbeat', { cursor: 'cursor-4' })]);
    const finished = event(4, 'run_finished');
    const replayed = mergeReplayEvents(connected, [finished]);
    expect(replayed.events).toEqual([finished]);
    expect(replayed.eventCursor).toBe('cursor-4');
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

  it('merges capability status events and snapshots by their durable status sequence', () => {
    const queued = {
      status_schema_version: 1,
      request_id: 'cap_00000000000000000000000000000001',
      source_tool_call_id: 'call-1',
      capability: 'materials.apply',
      declaration_state: 'queued',
      reason_code: 'awaiting_batch_boundary',
      approval_requirement: 'none_by_mode',
      next_action: 'wait_batch',
      exposure_version: 0,
    };
    const active = {
      ...queued,
      declaration_state: 'active',
      reason_code: 'declarations_activated',
      next_action: 'continue',
      exposure_version: 1,
    };
    let state = applyEvents(emptyProjection(), [
      event(1, 'capability_status_changed', { payload: queued }),
      event(2, 'capability_status_changed', { payload: active }),
    ]);

    expect(state.turns['turn-1'].capabilityStatuses[queued.request_id]).toMatchObject({
      declaration_state: 'active',
      status_sequence: 2,
    });

    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'running', capability_statuses: [{ ...queued, status_sequence: 1 }] }],
      events: [event(1, 'capability_status_changed', { payload: queued })],
      last_sequence: 1,
    }, state);
    expect(state.turns['turn-1'].capabilityStatuses[queued.request_id].declaration_state).toBe('active');

    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'running', capability_statuses: [{ ...active, status_sequence: 3 }] }],
      events: [],
      last_sequence: 3,
    }, state);
    expect(state.turns['turn-1'].capabilityStatuses[queued.request_id]).toMatchObject({
      declaration_state: 'active',
      status_sequence: 3,
    });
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

describe('只读子任务进入回合投影（HA05）', () => {
  const childRun = {
    child_run_id: 'child-1',
    status: 'succeeded',
    profile: 'readonly-analysis',
    instruction: '整理冲突点',
    tools: ['get_material_detail'],
    material_refs: ['entity-1'],
    budget_unit: 'model_requests',
    budget_reserved: 2,
    budget_used: 1,
    result: { findings: '冲突在时间线。', sources: ['entity-1'], truncated: false },
    result_version: { 'entity-1': 'rev-3' },
  };

  it('carries the child runs from the durable row onto the turn view', () => {
    const state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'running', child_runs: [childRun] }],
      events: [],
      last_sequence: 0,
    }, emptyProjection());

    expect(state.turns['turn-1'].childRuns).toHaveLength(1);
    expect(state.turns['turn-1'].childRuns[0]).toMatchObject({
      child_run_id: 'child-1',
      status: 'succeeded',
      budget_used: 1,
    });
    expect(state.turns['turn-1'].childRuns[0].result?.findings).toBe('冲突在时间线。');
  });

  it('keeps the last known children when a later page omits them', () => {
    let state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'running', child_runs: [childRun] }],
      events: [],
      last_sequence: 1,
    }, emptyProjection());
    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'succeeded', child_runs: [{ ...childRun, status: 'succeeded' }] }],
      events: [],
      last_sequence: 2,
    }, state);
    expect(state.turns['turn-1'].childRuns[0].status).toBe('succeeded');

    // 一份**没有**子任务字段的旧页面不该把已知的子任务抹掉（它就是不知道，不是「没有了」）。
    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{ id: 'turn-1', status: 'succeeded' }],
      events: [],
      last_sequence: 3,
    }, state);
    expect(state.turns['turn-1'].childRuns).toHaveLength(1);
  });

  it('clears a sequence gap when the recovery snapshot advances past previousLastSequence (#19)', () => {
    const gapped = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(4, 'run_finished')]);
    expect(gapped.missingFrom).toBe(2);
    expect(gapped.missingTo).toBe(3);

    const recovered = reduceTimeline({
      turns: [],
      events: [],
      last_sequence: 5,
    }, gapped);
    expect(recovered.missingFrom).toBeNull();
    expect(recovered.missingTo).toBeNull();
    expect(recovered.lastSequence).toBe(5);
  });

  it('clears a sequence gap when history is truncated or earliest_replayable_sequence passes missingFrom (#19)', () => {
    const gapped = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(4, 'run_finished')]);
    const truncated = reduceTimeline({
      turns: [],
      events: [],
      last_sequence: 4,
      history_truncated: true,
    }, gapped);
    expect(truncated.missingFrom).toBeNull();
    expect(truncated.missingTo).toBeNull();

    const pruned = reduceTimeline({
      turns: [],
      events: [],
      last_sequence: 4,
      earliest_replayable_sequence: 3,
    }, gapped);
    expect(pruned.missingFrom).toBeNull();
    expect(pruned.missingTo).toBeNull();
  });

  it('keeps a newer gap when a lagging timeline page arrives (#19)', () => {
    const gapped = applyEvents(emptyProjection(), [event(1, 'run_queued'), event(6, 'run_finished')]);
    expect(gapped.missingFrom).toBe(2);
    expect(gapped.missingTo).toBe(5);

    const lagging = reduceTimeline({
      turns: [],
      events: [event(2, 'run_started')],
      last_sequence: 2,
    }, gapped);
    expect(lagging.missingFrom).toBe(3);
    expect(lagging.missingTo).toBe(5);
  });
});

describe('ephemeral child_progress events', () => {
  it('只投影专家类别，迟到的进度不能更改历史记录', () => {
    const progress = (id: string, expert?: string) => event(0, 'child_progress', {
      payload: { child_run_id: id, status: 'running', expert_kind: expert, custom_agent_id: 'private', role: '林老师' },
    });
    const live = applyEvents(emptyProjection(), [
      event(1, 'run_started'), progress('a', 'project'), progress('b'), progress('b', 'builtin'),
      progress('a'), progress('c', 'unsupported'),
    ]);
    expect(live.turns['turn-1'].childRuns.map(child => child.expert_kind)).toEqual(['project', 'builtin', undefined]);
    expect(JSON.stringify(live.turns['turn-1'].childRuns)).not.toContain('private');
    const complete = reduceTimeline({ turns: [{
      id: 'turn-1', status: 'succeeded',
      // 兼容未带身份字段的旧快照。
      child_runs: live.turns['turn-1'].childRuns.map(child => ({ ...child, expert_kind: undefined,
        status: 'succeeded' })),
    }] }, live);
    const late = applyEvents(complete, [progress('a', 'builtin')]);
    expect(late.turns['turn-1'].childRuns[0].expert_kind).toBe('project');
  });

  it('updates planned -> running, updates live budget and tool activity, and never corrupts lastSequence or events', () => {
    let state = applyEvents(emptyProjection(), [
      event(1, 'run_queued'),
      event(2, 'run_started'),
    ]);
    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{
        id: 'turn-1',
        status: 'running',
        child_runs: [{
          child_run_id: 'child-1',
          status: 'planned',
          profile: 'readonly-analysis',
          instruction: '核查规则冲突',
          tools: ['get_story_rules'],
          material_refs: [],
          budget_unit: 'model_requests',
          budget_reserved: 48,
          budget_used: 0,
          budget: {
            unit: 'model_requests',
            requested: 48,
            granted: 48,
            charged: 0,
            remaining: 48,
            limited_by_cap: true,
            finalization_used: false,
          },
          result: null,
        }],
      }],
      events: [],
      last_sequence: 2,
    }, state);

    state = applyEvents(state, [
      event(0, 'child_progress', {
        status: 'running',
        cursor: 'should-not-overwrite',
        payload: {
          child_run_id: 'child-1',
          tool_call_id: 'call-1',
          status: 'running',
          role: '设定校对',
          model_tier: 'fast',
          target_scope: '第1-3章',
          continued_from_child_run_id: 'child-0',
          charged: 2,
          granted: 48,
          current_tool: 'get_story_rules',
          activity: '正在调用工具 get_story_rules',
        },
      }),
    ]);

    expect(state.lastSequence).toBe(2);
    expect(state.eventCursor).toBeNull();
    expect(state.events.map((item) => item.sequence)).toEqual([1, 2]);
    expect(state.missingFrom).toBeNull();

    const updated = state.turns['turn-1'].childRuns[0];
    expect(updated.status).toBe('running');
    expect(updated.budget_used).toBe(2);
    expect(updated.budget).toEqual({
      unit: 'model_requests',
      requested: 48,
      granted: 48,
      charged: 2,
      remaining: 46,
      limited_by_cap: true,
      finalization_used: false,
    });
    expect(updated.role).toBe('设定校对');
    expect(updated.model_tier).toBe('fast');
    expect(updated.target_scope).toBe('第1-3章');
    expect(updated.continued_from_child_run_id).toBe('child-0');
    expect(updated.progress).toEqual({
      charged: 2,
      granted: 48,
      current_tool: 'get_story_rules',
      activity: '正在调用工具 get_story_rules',
    });

    // A second ephemeral frame with sequence 0 must still apply (not be deduped).
    state = applyEvents(state, [
      event(0, 'child_progress', {
        status: 'running',
        payload: {
          child_run_id: 'child-1',
          status: 'running',
          charged: 3,
          granted: 48,
          activity: '正在汇总结论',
        },
      }),
    ]);
    expect(state.turns['turn-1'].childRuns[0].budget_used).toBe(3);
    expect(state.turns['turn-1'].childRuns[0].progress).toEqual({
      charged: 3,
      granted: 48,
      activity: '正在汇总结论',
    });
  });

  it('appends an unknown child immediately up to the cap of 12', () => {
    let state = applyEvents(emptyProjection(), [event(1, 'run_started')]);
    for (let index = 0; index < 14; index += 1) {
      state = applyEvents(state, [
        event(0, 'child_progress', {
          status: 'running',
          payload: {
            child_run_id: `child-${index}`,
            profile: 'readonly-analysis',
            instruction: `任务 ${index}`,
            status: 'running',
            charged: 1,
            granted: 12,
            activity: '正在启动',
          },
        }),
      ]);
    }
    expect(state.lastSequence).toBe(1);
    expect(state.turns['turn-1'].childRuns).toHaveLength(12);
    expect(state.turns['turn-1'].childRuns[0]).toMatchObject({
      child_run_id: 'child-0',
      instruction: '任务 0',
      status: 'running',
      budget_used: 1,
    });
    expect(state.turns['turn-1'].firstSequence).toBe(1);
  });

  it.each([true, false])('超时帧先于持久快照到达也能显示审查超时，保留已有进度 %s', existing => {
    const child_run_id = 'child_plot_review_demo';
    let state = applyEvents(emptyProjection(), [
      event(1, 'run_started'),
      ...(existing ? [event(0, 'child_progress', { payload: { child_run_id, status: 'running' } })] : []),
      event(0, 'child_progress', { payload: { child_run_id, status: 'failed', error_code: 'child_deadline_exceeded' } }),
    ]);
    expect(state.turns['turn-1'].childRuns[0]).toMatchObject({ status: 'failed', error_code: 'child_deadline_exceeded' });
    state = reduceTimeline({
      session: { id: 's1' }, turns: [{ id: 'turn-1', status: 'succeeded', child_runs: [{
        child_run_id, status: 'running', profile: 'readonly-analysis', instruction: '审查剧情图',
        tools: [], material_refs: [], budget_unit: 'model_requests', budget_reserved: 1, budget_used: 1,
      }] }], events: [], last_sequence: 2,
    }, state);
    expect(state.turns['turn-1'].childRuns[0]).toMatchObject({ status: 'failed', error_code: 'child_deadline_exceeded' });
  });

  it('never overwrites a terminal child with a late child_progress frame', () => {
    const statuses = ['succeeded', 'failed', 'cancelled', 'outcome_unknown'];
    for (const status of statuses) {
      let state = reduceTimeline({
        session: { id: 's1' },
        turns: [{
          id: 'turn-1',
          status: 'running',
          child_runs: [{
            child_run_id: 'child-1',
            status,
            profile: 'readonly-analysis',
            instruction: '已结束任务',
            tools: [],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 0,
            budget_used: 4,
            result: { findings: '完成', sources: [], truncated: false },
          }],
        }],
        events: [],
        last_sequence: 5,
      }, emptyProjection());

      state = applyEvents(state, [
        event(0, 'child_progress', {
          status: 'running',
          payload: {
            child_run_id: 'child-1',
            status: 'running',
            charged: 2,
            granted: 12,
            current_tool: 'read_chapter',
            activity: '迟到的进度',
          },
        }),
      ]);

      const child = state.turns['turn-1'].childRuns[0];
      expect(child.status).toBe(status);
      expect(child.budget_used).toBe(4);
      expect(child.progress).toBeNull();
    }
  });

  it('preserves live progress on active snapshot merge and clears it on terminal snapshot or child_result', () => {
    let state = applyEvents(emptyProjection(), [
      event(1, 'run_started'),
      event(0, 'child_progress', {
        status: 'running',
        payload: {
          child_run_id: 'child-1',
          status: 'running',
          instruction: '核查第一章',
          charged: 2,
          granted: 16,
          current_tool: 'get_story_rules',
          activity: '正在调用工具 get_story_rules',
        },
      }),
    ]);

    // Active snapshot without progress field keeps live progress.
    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{
        id: 'turn-1',
        status: 'running',
        child_runs: [{
          child_run_id: 'child-1',
          status: 'running',
          profile: 'readonly-analysis',
          instruction: '核查第一章',
          tools: ['get_story_rules'],
          material_refs: [],
          budget_unit: 'model_requests',
          budget_reserved: 16,
          budget_used: 2,
          result: null,
        }],
      }],
      events: [],
      last_sequence: 2,
    }, state);
    expect(state.turns['turn-1'].childRuns[0].progress).toEqual({
      charged: 2,
      granted: 16,
      current_tool: 'get_story_rules',
      activity: '正在调用工具 get_story_rules',
    });

    // child_result clears live progress immediately.
    state = applyEvents(state, [
      event(3, 'child_result', {
        payload: { child_run_id: 'child-1', status: 'succeeded' },
      }),
    ]);
    expect(state.turns['turn-1'].childRuns[0].progress).toBeNull();

    // Re-seed live progress, then transition via terminal snapshot.
    state = applyEvents(state, [
      event(0, 'child_progress', {
        status: 'running',
        payload: {
          child_run_id: 'child-2',
          status: 'running',
          instruction: '核查第二章',
          charged: 1,
          granted: 8,
          current_tool: 'read_chapter',
        },
      }),
    ]);
    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{
        id: 'turn-1',
        status: 'succeeded',
        child_runs: [{
          child_run_id: 'child-2',
          status: 'succeeded',
          profile: 'readonly-analysis',
          instruction: '核查第二章',
          tools: ['read_chapter'],
          material_refs: [],
          budget_unit: 'model_requests',
          budget_reserved: 0,
          budget_used: 3,
          result: { findings: '完成', sources: [], truncated: false },
        }],
      }],
      events: [],
      last_sequence: 4,
    }, state);
    expect(state.turns['turn-1'].childRuns[0].status).toBe('succeeded');
    expect(state.turns['turn-1'].childRuns[0].progress).toBeNull();
  });
});

describe('mergeReplayEvents', () => {
  it('backfills historical events behind watermark without rewinding cursor or wiping authoritative turns', async () => {
    const { mergeReplayEvents } = await import('./agentStream');
    let state = reduceTimeline({
      session: { id: 's1' },
      turns: [
        { id: 't1', status: 'succeeded', prompt: '第一句', assistant_text: '完整回答' },
      ],
      events: [],
      last_sequence: 5,
      event_epoch: 'epoch-1',
      event_cursor: 'cursor-5',
    });
    // A live SSE event arrives before backfill completes.
    state = applyEvents(state, [event(6, 'model_started', { turn_id: 't2', cursor: 'cursor-6' })]);

    const merged = mergeReplayEvents(state, [
      event(1, 'run_queued', { turn_id: 't1', cursor: 'cursor-1' }),
      event(2, 'run_started', { turn_id: 't1', cursor: 'cursor-2' }),
      event(3, 'assistant_message_delta', { turn_id: 't1', payload: { text_delta: '局部' } }),
      event(5, 'run_finished', { turn_id: 't1', cursor: 'cursor-5' }),
      event(6, 'model_started', { turn_id: 't2', cursor: 'cursor-6' }),
    ]);

    expect(merged.events.map((item) => item.sequence)).toEqual([1, 2, 3, 5, 6]);
    expect(merged.lastSequence).toBe(6);
    expect(merged.eventCursor).toBe('cursor-6');
    expect(merged.missingFrom).toBeNull();
    expect(merged.turns.t1.outcome).toBe('succeeded');
    expect(merged.turns.t1.assistantText).toBe('完整回答');
    expect(merged.turns.t1.answerFinal).toBe(true);
    expect(merged.turns.t1.firstSequence).toBe(1);
  });
});

describe('Step B subagent lifecycle projections', () => {
  it('propagates execution_mode from child_progress and preserves it across snapshots', () => {
    let state = applyEvents(emptyProjection(), [
      event(1, 'run_started'),
      event(0, 'child_progress', {
        status: 'running',
        payload: {
          child_run_id: 'child-bg-1',
          status: 'running',
          execution_mode: 'background',
          instruction: '后台核查伏笔',
          charged: 1,
          granted: 8,
        },
      }),
    ]);

    expect(state.turns['turn-1'].childRuns[0].execution_mode).toBe('background');

    state = reduceTimeline({
      session: { id: 's1' },
      turns: [{
        id: 'turn-1',
        status: 'running',
        child_runs: [{
          child_run_id: 'child-bg-1',
          status: 'running',
          profile: 'readonly-analysis',
          instruction: '后台核查伏笔',
          tools: [],
          material_refs: [],
          budget_unit: 'model_requests',
          budget_reserved: 8,
          budget_used: 1,
          result: null,
        }],
      }],
      events: [],
      last_sequence: 2,
    }, state);

    expect(state.turns['turn-1'].childRuns[0].execution_mode).toBe('background');

    state = applyEvents(state, [
      event(0, 'child_progress', {
        status: 'running',
        payload: {
          child_run_id: 'child-bg-1',
          status: 'running',
          execution_mode: 'sync',
          charged: 2,
          granted: 8,
        },
      }),
    ]);
    expect(state.turns['turn-1'].childRuns[0].execution_mode).toBe('sync');
  });

  it('projects turn.context for subagent_wakeup turns from timeline rows and run_queued events', () => {
    const fromTimeline = reduceTimeline({
      session: { id: 's1' },
      turns: [{
        id: 'turn-wake',
        status: 'succeeded',
        prompt: '[子代理完成通知]\n结论已整理完毕。',
        assistant_text: '已收到回报。',
        context: {
          trigger: 'subagent_wakeup',
          child_run_id: 'child-bg-1',
          child_role: '伏笔核查员',
          child_status: 'succeeded',
        },
      }],
      events: [],
      last_sequence: 3,
    });

    expect(fromTimeline.turns['turn-wake'].context).toEqual({
      trigger: 'subagent_wakeup',
      child_run_id: 'child-bg-1',
      child_role: '伏笔核查员',
      child_status: 'succeeded',
    });

    const fromEvent = applyEvents(emptyProjection(), [
      event(1, 'run_queued', {
        turn_id: 'turn-wake-2',
        payload: {
          prompt: '[子代理完成通知]',
          context: {
            trigger: 'subagent_wakeup',
            child_run_id: 'child-bg-2',
            child_role: '连续性审校',
            child_status: 'failed',
          },
        },
      }),
    ]);

    expect(fromEvent.turns['turn-wake-2'].context).toEqual({
      trigger: 'subagent_wakeup',
      child_run_id: 'child-bg-2',
      child_role: '连续性审校',
      child_status: 'failed',
    });
  });

  it('merges coalesced multi-child subagent_wakeup metadata from flat run_queued payloads and timeline rows', () => {
    const summaries = [
      { child_run_id: 'child-a', role: '伏笔核查员', status: 'succeeded', completion: 'complete' },
      { child_run_id: 'child-b', role: '时间线审校', status: 'failed', completion: 'blocked' },
    ];
    const fromEvent = applyEvents(emptyProjection(), [
      event(1, 'run_queued', {
        turn_id: 'turn-wake-multi',
        payload: {
          prompt: '[子代理批量完成通知]',
          trigger: 'subagent_wakeup',
          child_run_id: 'child-a',
          child_run_ids: ['child-a', 'child-b'],
          child_count: 2,
          child_summaries: summaries,
        },
      }),
    ]);
    expect(fromEvent.turns['turn-wake-multi'].context).toEqual({
      trigger: 'subagent_wakeup',
      child_run_id: 'child-a',
      child_run_ids: ['child-a', 'child-b'],
      child_count: 2,
      child_summaries: summaries,
    });

    const fromTimeline = reduceTimeline({
      session: { id: 's1' },
      turns: [{
        id: 'turn-wake-multi-row',
        status: 'succeeded',
        prompt: '[子代理批量完成通知]',
        assistant_text: '已汇总两项子代理结论。',
        context: {
          trigger: 'subagent_wakeup',
          child_run_ids: ['child-a', 'child-b'],
          child_count: 2,
          child_summaries: summaries,
        },
      }],
      events: [],
      last_sequence: 4,
    });
    expect(fromTimeline.turns['turn-wake-multi-row'].context).toEqual({
      trigger: 'subagent_wakeup',
      child_run_ids: ['child-a', 'child-b'],
      child_count: 2,
      child_summaries: summaries,
    });
  });
});
