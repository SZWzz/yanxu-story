export type AgentAnswerFeedbackRating = 'up' | 'down' | null;

/**
 * The Agent session projection (T14). A stream is a sequence of durable rows, so
 * the client treats `sequence` as the only ordering truth: replayed frames are
 * dropped, holes are reported instead of papered over, and the five terminal
 * outcomes stay distinguishable (`run_unknown` is not the same claim as no events).
 *
 * Pure by design — the store owns fetches and timers, this owns what a set of
 * events means.
 */

export interface AgentEventPayload {
  sequence: number;
  /** Opaque, session-bound durable cursor carried in the SSE `id:` field. */
  cursor?: string;
  type: string;
  status?: string;
  turn_id?: string;
  run_id?: string;
  attempt_id?: string;
  created_at?: string;
  payload?: Record<string, unknown>;
}

export interface AgentAttemptUsage {
  requests: number | null;
  tool_calls: number | null;
  input_tokens: number | null;
  /** Largest single provider request in this attempt, for context-window usage. */
  max_input_tokens?: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  cost: string | null;
  price_version: string | null;
  duration_ms?: number | null;
}

export interface AgentUsageSummary extends AgentAttemptUsage {
  state: 'complete' | 'partial' | 'unknown';
  attempts: number;
  reported_attempts: number;
}

export interface AgentAttemptView {
  id: string;
  turn_id: string;
  run_id: string;
  attempt_no: number;
  trigger: string;
  status: string;
  retry_of_attempt_id: string | null;
  error_code?: string | null;
  created_at?: string;
  started_at?: string | null;
  completed_at?: string | null;
  usage: AgentAttemptUsage | null;
}

export type TurnOutcome =
  | 'none'
  | 'running'
  | 'waiting'
  | 'succeeded'
  | 'failed'
  | 'canceled'
  | 'expired'
  | 'unknown';

export interface AgentChildRunView {
  child_run_id: string;
  status: string;
  profile: string;
  instruction: string;
  tools: string[];
  material_refs: string[];
  budget_unit: string;
  budget_reserved: number;
  budget_used: number;
  result?: { findings: string; sources: string[]; truncated: boolean } | null;
  result_source?: Record<string, unknown> | null;
  result_version?: Record<string, string> | null;
  error_code?: string;
  created_at?: string;
  updated_at?: string;
}

export interface TurnView {
  turnId: string;
  outcome: TurnOutcome;
  prompt: string;
  assistantText: string;
  /** True once a completed answer arrived; late deltas must not rewrite it. */
  answerFinal: boolean;
  /**
   * The first durable sequence that mentioned this turn, or null while all we have is
   * its row. This is the transcript's sort key: a long session arrives as an *oldest*
   * event page plus a *newest* turn page, so first-seen order buries the author's
   * latest message in the middle of the list.
   */
  firstSequence: number | null;
  errorCode: string | null;
  errorMessage: string | null;
  waiting: Record<string, unknown> | null;
  attemptCount: number;
  childRuns?: AgentChildRunView[];
  attempts: AgentAttemptView[];
  usage: AgentUsageSummary | null;
}

export interface StreamProjection {
  lastSequence: number;
  eventCursor: string | null;
  eventEpoch: string | null;
  events: AgentEventPayload[];
  turns: Record<string, TurnView>;
  /** Turn ids ordered by first durable sequence, with row-only turns trailing. */
  order: string[];
  missingFrom: number | null;
  missingTo: number | null;
}

export type SessionStatus = 'idle' | 'running' | 'waiting';

const TERMINAL_BY_TYPE: Record<string, TurnOutcome> = {
  run_finished: 'succeeded',
  run_failed: 'failed',
  run_canceled: 'canceled',
  run_expired: 'expired',
  run_unknown: 'unknown',
};

const TURN_STATUS_BY_NAME: Record<string, TurnOutcome> = {
  queued: 'running',
  running: 'running',
  waiting_user: 'waiting',
  succeeded: 'succeeded',
  failed: 'failed',
  canceled: 'canceled',
  cancelled: 'canceled',
  expired: 'expired',
  unknown: 'unknown',
};

export function emptyProjection(): StreamProjection {
  return {
    lastSequence: 0,
    eventCursor: null,
    eventEpoch: null,
    events: [],
    turns: {},
    order: [],
    missingFrom: null,
    missingTo: null,
  };
}

function turnOf(state: StreamProjection, turnId: string): TurnView {
  const existing = state.turns[turnId];
  if (existing) return existing;
  return {
    turnId,
    outcome: 'none',
    prompt: '',
    assistantText: '',
    answerFinal: false,
    firstSequence: null,
    errorCode: null,
    errorMessage: null,
    waiting: null,
    attemptCount: 0,
    childRuns: [],
    attempts: [],
    usage: null,
  };
}

/** Rows whose place is settled by a sequence come first; the rest trail in page order. */
function firstUnplaced(state: StreamProjection): number {
  let index = state.order.length;
  while (index > 0 && state.turns[state.order[index - 1]]?.firstSequence === null) index -= 1;
  return index;
}

function withTurn(
  state: StreamProjection,
  turnId: string,
  patch: Partial<TurnView>,
  sequence: number | null = null,
): StreamProjection {
  const previous = state.turns[turnId];
  const merged: TurnView = { ...turnOf(state, turnId), ...patch };
  merged.firstSequence = previous?.firstSequence ?? sequence ?? null;
  const next: StreamProjection = {
    ...state,
    turns: { ...state.turns, [turnId]: merged },
  };
  if (!previous) {
    // A turn whose sequence we know belongs above the not-yet-placed tail, wherever
    // in the replay it arrives; a turn we only have a row for trails everything.
    const at = merged.firstSequence === null ? next.order.length : firstUnplaced(state);
    next.order = [...state.order.slice(0, at), turnId, ...state.order.slice(at)];
  }
  return next;
}

function textOf(payload: Record<string, unknown> | undefined, key = 'text'): string {
  const value = payload?.[key];
  return typeof value === 'string' ? value : '';
}

function insertOrdered(events: AgentEventPayload[], event: AgentEventPayload): AgentEventPayload[] {
  const next = [...events];
  let index = next.length;
  for (let candidate = 0; candidate < next.length; candidate += 1) {
    if (next[candidate].sequence > event.sequence) {
      index = candidate;
      break;
    }
  }
  next.splice(index, 0, event);
  return next;
}

function insideRecordedHole(state: StreamProjection, sequence: number): boolean {
  return state.missingFrom !== null && state.missingTo !== null && sequence >= state.missingFrom && sequence <= state.missingTo;
}

export function applyEvent(state: StreamProjection, event: AgentEventPayload): StreamProjection {
  const sequence = Number(event.sequence);
  if (!Number.isFinite(sequence)) return state;
  if (state.events.some((item) => item.sequence === sequence)) {
    // A replay (reconnect from an older cursor, duplicate notification, heartbeat).
    return state;
  }
  if (sequence < state.lastSequence && !insideRecordedHole(state, sequence)) {
    // Behind the cursor with no hole to fill: the author has already seen newer.
    return state;
  }

  let next: StreamProjection = {
    ...state,
    lastSequence: Math.max(state.lastSequence, sequence),
    eventCursor: event.cursor ?? state.eventCursor,
    events: insertOrdered(state.events, { ...event, sequence }),
  };

  if (sequence > state.lastSequence + 1) {
    next.missingFrom = next.missingFrom ?? state.lastSequence + 1;
    next.missingTo = Math.max(next.missingTo ?? 0, sequence - 1);
  } else if (next.missingFrom !== null && sequence >= next.missingFrom) {
    // Filling the hole from below: walk the marker forward until it is closed.
    const holes = next.events.map((item) => item.sequence).sort((a, b) => a - b);
    let first = -1;
    for (let index = 1; index < holes.length; index += 1) {
      if (holes[index] > holes[index - 1] + 1) {
        first = holes[index - 1] + 1;
        break;
      }
    }
    if (first === -1) {
      next.missingFrom = null;
      next.missingTo = null;
    } else {
      next.missingFrom = first;
      next.missingTo = next.events[next.events.length - 1].sequence - 1;
    }
  }

  if (event.type === 'heartbeat') return next;

  const turnId = String(event.turn_id ?? '');
  if (!turnId) return next;

  const terminal = TERMINAL_BY_TYPE[event.type];
  if (terminal) {
    const known = turnOf(next, turnId);
    const usage = event.payload?.usage;
    const attemptId = String(event.attempt_id ?? '');
    const existingAttempt = known.attempts.find((attempt) => attempt.id === attemptId);
    const attempts = attemptId
      ? [
          ...known.attempts.filter((attempt) => attempt.id !== attemptId),
          {
            id: attemptId,
            turn_id: turnId,
            run_id: String(event.run_id ?? existingAttempt?.run_id ?? ''),
            attempt_no: existingAttempt?.attempt_no ?? Math.max(1, known.attemptCount),
            trigger: existingAttempt?.trigger ?? (event.type === 'run_retry' ? 'retry' : 'submit'),
            status: event.status ?? terminal,
            retry_of_attempt_id: existingAttempt?.retry_of_attempt_id ?? null,
            error_code: String((event.payload ?? {}).code ?? '') || existingAttempt?.error_code || null,
            created_at: existingAttempt?.created_at ?? event.created_at,
            started_at: existingAttempt?.started_at ?? null,
            completed_at: event.created_at ?? existingAttempt?.completed_at ?? null,
            usage: usage && typeof usage === 'object' ? (usage as AgentAttemptUsage) : existingAttempt?.usage ?? null,
          },
        ]
      : known.attempts;
    // The backend's failure payloads are {code, message, retryable, partial_text}.
    return withTurn(next, turnId, {
      outcome: terminal,
      waiting: null,
      attempts,
      usage: null,
      errorCode: String((event.payload ?? {}).code ?? '') || known.errorCode || terminal,
      errorMessage: String((event.payload ?? {}).message ?? '') || known.errorMessage || null,
    }, sequence);
  }

  if (event.type === 'run_waiting') {
    return withTurn(next, turnId, {
      outcome: 'waiting',
      waiting: event.payload && typeof event.payload === 'object' ? { ...event.payload } : {},
    }, sequence);
  }

  if (event.type === 'assistant_message_completed') {
    return withTurn(next, turnId, {
      assistantText: textOf(event.payload),
      answerFinal: true,
    }, sequence);
  }

  if (event.type === 'assistant_message_delta') {
    const turn = turnOf(next, turnId);
    if (turn.answerFinal) return next;
    // 契约的键是 text_delta（后端 `agent_runtime/event_projection.py`，pre-P10 的
    // `agent_service` 同一格）；读默认的 'text' 会把每一帧都当成空串 —— 界面照常「跑完」，
    // 作者一个字的增量都看不见。
    return withTurn(next, turnId, { assistantText: turn.assistantText + textOf(event.payload, 'text_delta') }, sequence);
  }

  if (event.type === 'run_queued' || event.type === 'run_started' || event.type === 'run_retry') {
    const patch: Partial<TurnView> = { outcome: 'running' };
    if (event.type === 'run_retry') patch.attemptCount = (next.turns[turnId]?.attemptCount ?? 0) + 1;
    const attemptId = String(event.attempt_id ?? '');
    if (attemptId) {
      const known = turnOf(next, turnId);
      const payload = event.payload ?? {};
      const existingAttempt = known.attempts.find((row) => row.id === attemptId);
      const attemptNo = Number(
        payload.attempt_no ?? existingAttempt?.attempt_no ?? (event.type === 'run_retry' ? known.attemptCount + 1 : 1),
      );
      const attempt: AgentAttemptView = {
        id: attemptId,
        turn_id: turnId,
        run_id: String(event.run_id ?? existingAttempt?.run_id ?? ''),
        attempt_no: Number.isFinite(attemptNo) ? attemptNo : known.attemptCount + 1,
        trigger: existingAttempt?.trigger ?? (event.type === 'run_retry' ? 'retry' : 'submit'),
        status: event.status ?? 'queued',
        retry_of_attempt_id:
          typeof payload.retry_of_attempt_id === 'string'
            ? payload.retry_of_attempt_id
            : existingAttempt?.retry_of_attempt_id ?? null,
        usage: existingAttempt?.usage ?? null,
      };
      patch.attempts = [...known.attempts.filter((row) => row.id !== attemptId), attempt];
      patch.usage = null;
    }
    const prompt = String((event.payload ?? {}).prompt ?? '');
    if (prompt) patch.prompt = prompt;
    return withTurn(next, turnId, patch, sequence);
  }

  return next;
}

export function applyEvents(state: StreamProjection, events: AgentEventPayload[]): StreamProjection {
  return events.reduce((current, event) => applyEvent(current, event), state);
}

/**
 * The author's own message, written into the transcript the moment the server accepts
 * it. The durable `run_queued` row carries the request id, not the text, so without
 * this the transcript would show an Agent turn with nothing in front of it until the
 * next full timeline read — and the author would have no way to tell which of their
 * sentences the failure belongs to.
 *
 * It touches no sequence: this is not a frame from the server.
 */
export function noteAcceptedTurn(
  state: StreamProjection,
  turnId: string,
  prompt: string,
): StreamProjection {
  const known = turnOf(state, turnId);
  return withTurn(state, turnId, {
    prompt: prompt || known.prompt,
    outcome: known.outcome === 'none' ? 'running' : known.outcome,
  });
}

/** What the central column may do right now: only `idle` unlocks the composer. */
export function streamStatus(state: StreamProjection): SessionStatus {
  if (state.missingFrom !== null) return 'running';
  const newest = state.order[state.order.length - 1];
  if (!newest) return 'idle';
  const turn = state.turns[newest];
  if (turn.outcome === 'waiting') return 'waiting';
  if (turn.outcome === 'running' || turn.outcome === 'none') {
    const terminalSeen = state.events.some(
      (event) => event.turn_id === newest && TERMINAL_BY_TYPE[event.type],
    );
    return terminalSeen ? 'idle' : 'running';
  }
  return 'idle';
}

export function eventLabels(turn: TurnView | { outcome: TurnOutcome }): string {
  switch (turn.outcome) {
    case 'running':
      return '正在执行';
    case 'waiting':
      return '等待你的确认';
    case 'succeeded':
      return '已完成';
    case 'failed':
      return '失败';
    case 'canceled':
      return '已取消';
    case 'expired':
      return '确认已过期';
    case 'unknown':
      return '结果未确认';
    default:
      return '等待中';
  }
}

/** The session metadata a timeline response echoes back; a full session row satisfies it. */
export interface TimelineSession {
  id: string;
  title?: string;
  authorization_mode?: 'ask' | 'auto' | 'full';
  archived?: boolean;
  updated_at?: string;
  created_at?: string;
  project_id?: string;
  agent_id?: string;
  chapter_id?: string | null;
  context?: Record<string, unknown>;
}

export interface TimelineBody {
  session?: TimelineSession;
  turns?: Array<Record<string, unknown>>;
  events?: AgentEventPayload[];
  last_sequence?: number;
  has_more?: boolean;
  next_cursor?: number;
  event_protocol_version?: number;
  event_epoch?: string;
  event_cursor?: string;
  event_watermark?: number;
  earliest_replayable_sequence?: number;
}

/**
 * Hydrate a projection from a durable timeline. Anything the client already saw
 * wins over an older page, so a reconnect cannot rewind the author's session.
 */
export function reduceTimeline(body: TimelineBody, existing: StreamProjection = emptyProjection()): StreamProjection {
  let state = applyEvents(existing, body.events ?? []);
  // The page's own cursor may be ahead of every row it carried (older events are
  // trimmed), and a reconnect must not restart from zero because of that.
  const cursor = Number(body.last_sequence ?? 0);
  if (Number.isFinite(cursor) && cursor > state.lastSequence) {
    state = { ...state, lastSequence: cursor };
  }
  if (typeof body.event_epoch === 'string') state = { ...state, eventEpoch: body.event_epoch };
  if (typeof body.event_cursor === 'string') state = { ...state, eventCursor: body.event_cursor };
  for (const turn of body.turns ?? []) {
    const turnId = String(turn.id ?? '');
    if (!turnId) continue;
    const outcome = TURN_STATUS_BY_NAME[String(turn.status ?? '')] ?? 'none';
    const assistantText = String(turn.assistant_text ?? '');
    const interaction = turn.pending_interaction;
    // Read the values that are already there through `turnOf`: a turn can arrive in
    // the timeline before any of its events do, and indexing `state.turns` directly
    // then reads properties off `undefined`.
    const known = turnOf(state, turnId);
    state = withTurn(state, turnId, {
      outcome,
      prompt: String(turn.prompt ?? '') || known.prompt,
      assistantText: assistantText || known.assistantText,
      answerFinal: outcome === 'succeeded' ? true : known.answerFinal,
      errorCode: (turn.error_code as string | null) ?? known.errorCode,
      errorMessage: (turn.error_message as string | null) ?? known.errorMessage,
      waiting:
        outcome === 'waiting' && interaction && typeof interaction === 'object'
          ? (interaction as Record<string, unknown>)
          : known.waiting,
      childRuns: Array.isArray(turn.child_runs)
        ? (turn.child_runs as AgentChildRunView[]).slice(0, 8)
        : known.childRuns,
      attemptCount: Number(turn.attempt_count ?? known.attemptCount ?? 0),
      attempts: Array.isArray(turn.attempts) ? (turn.attempts as AgentAttemptView[]) : known.attempts,
      usage:
        turn.usage && typeof turn.usage === 'object'
          ? (turn.usage as AgentUsageSummary)
          : known.usage,
    });
  }
  // A timeline page that is behind the live cursor carries no gap information.
  if (state.missingFrom !== null && Number(body.last_sequence ?? 0) > state.lastSequence) {
    state = { ...state, missingFrom: null, missingTo: null };
  }
  return state;
}
