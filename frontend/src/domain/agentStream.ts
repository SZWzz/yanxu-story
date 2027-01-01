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

/** Only an explicit null disowns the streamed text. Older events can omit partial_text. */
export function rejectsStreamedAnswer(event: AgentEventPayload): boolean {
  return event.type === 'run_failed'
    && event.payload?.code === 'provider_invalid_output'
    && event.payload.partial_text === null;
}

export interface AgentContextState {
  schema_version: 1;
  revision: number;
  checkpoint_version: number;
  model_request_id: string | null;
  provider: string | null;
  model: string | null;
  context_window: number | null;
  used_input_tokens: number | null;
  measurement_source: string;
  measurement_algorithm: string;
  state: 'dispatched' | 'projected' | 'unknown';
  before_compression_tokens: number | null;
  after_compression_tokens: number | null;
  output_reserve_tokens: number | null;
  compression_threshold_tokens: number | null;
  updated_at: string;
}

export interface AgentAttemptUsage {
  requests: number | null;
  tool_calls: number | null;
  input_tokens: number | null;
  /** Provider-reported cached prompt tokens (subset of input_tokens). */
  cache_read_tokens?: number | null;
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

export type AgentAnswerFeedbackRating = 'up' | 'down' | null;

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
  feedback?: AgentAnswerFeedbackRating;
}

export interface AgentCapabilityStatusV1 {
  status_schema_version: 1;
  request_id: string;
  source_tool_call_id: string;
  capability: string;
  declaration_state: string;
  reason_code: string;
  approval_requirement: string;
  next_action: string;
  exposure_version: number | null;
  status_sequence: number;
  status?: string;
  resolution?: string;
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

export interface AgentChildRunProgress {
  charged?: number;
  granted?: number;
  current_tool?: string;
  activity?: string;
}

/**
 * 一次子代理任务给作者看的形状（服务端 `public_child_run` 的投影）。只带已经公开的工具调用关联键，
 * 用于把子代理放到发起它的工具下；spawn、父 run、model action 等内部身份仍不对作者公开。
 */
export interface AgentChildRunView {
  child_run_id: string;
  tool_call_id?: string;
  status: string;
  profile: 'readonly-analysis' | 'staged-collaboration' | string;
  instruction: string;
  role?: string;
  expert_kind?: 'project' | 'builtin';
  subagent_type?: string;
  model_tier?: 'inherit' | 'fast' | string;
  execution_mode?: 'sync' | 'background' | string;
  target_scope?: string;
  continued_from_child_run_id?: string;
  author_followup?: boolean;
  progress?: AgentChildRunProgress | null;
  tools: string[];
  material_refs: string[];
  budget_unit: string;
  budget_reserved: number;
  budget_used: number;
  /**
   * RB03：额度是四个分开的事实。终态之后 `budget_reserved` 会被释放成 0，所以界面上要显示
   * 「获批多少、用了几次、还剩几次」时读这一份。
   */
  budget?: {
    unit: string;
    requested: number;
    granted: number;
    charged: number;
    remaining: number;
    /** 申请超过了策略上限（申请 8、获批 4）。 */
    limited_by_cap: boolean;
    /** 最后一次（收尾）请求是否已经用掉。 */
    finalization_used: boolean;
  } | null;
  /** 完成度与执行终态**分开**：complete / partial / none / unknown（旧记录）。 */
  completion?: string;
  /** 交付状态：complete / partial_with_evidence / failed … */
  delivery_state?: string;
  /** 是否携带部分结论。 */
  partial?: boolean;
  /** 为什么停：child_request_budget_exhausted / parent_cancelled / provider_* … */
  stop_reason?: string;
  /** 未核部分（缺项）。 */
  unverified?: string[];
  /** 当子代理遇到需澄清歧义而暂停时，携带给主代理或作者的问题与可选选项。 */
  clarification?: {
    question: string;
    options?: string[];
  } | null;
  /** 实际读到了什么（工具 / 引用 / 区间 / 资料版本），不是请求清单的拷贝。 */
  checked?: Array<{
    kind?: string;
    ref?: string;
    name?: string;
    version?: string;
    tool?: string;
    call_id?: string;
    artifact_ref?: string;
    original_chars?: number;
  }>;
  completion_downgrades?: string[];
  result?: {
    findings: string;
    sources: string[];
    truncated: boolean;
    /** 长结论的全文引用（`sha256:…`）：行里只有有界预览。 */
    result_ref?: string;
    result_sha256?: string;
    result_chars?: number;
  } | null;
  result_version?: Record<string, string> | null;
  error_code?: string;
  created_at?: string;
  updated_at?: string;
}

export interface TurnView {
  turnId: string;
  outcome: TurnOutcome;
  /** A queued turn still owns the composer and can be canceled, but has no running activity. */
  queued?: boolean;
  prompt: string;
  /** Optional turn context metadata (e.g. `trigger: 'subagent_wakeup'`, `child_run_id`, `child_run_ids`, `child_count`, `child_summaries`, `child_role`, `child_status`). */
  context?: Record<string, unknown> | null;
  assistantText: string;
  /** True once a completed answer arrived; late deltas must not rewrite it. */
  answerFinal: boolean;
  /** A stale snapshot of this attempt must not restore rejected preview text. */
  answerRejected?: boolean;
  /**
   * The first durable sequence that mentioned this turn, or null while all we have is
   * its row. This is the transcript's sort key: a long session arrives as an *oldest*
   * event page plus a *newest* turn page, so first-seen order buries the author's
   * latest message in the middle of the list.
   */
  firstSequence: number | null;
  errorCode: string | null;
  errorMessage: string | null;
  retryable?: boolean;
  waiting: Record<string, unknown> | null;
  attemptCount: number;
  attempts: AgentAttemptView[];
  usage: AgentUsageSummary | null;
  canRegenerate: boolean;
  capabilityStatuses: Record<string, AgentCapabilityStatusV1>;
  /**
   * 这一回合名下的子代理任务（HA05）。空数组 = 没有子代理；服务端投影只给作者看的字段，
   * 内部身份（spawn/父 run/model action）不在里面。
   */
  childRuns: AgentChildRunView[];
}

export interface StreamProjection {
  lastSequence: number;
  eventCursor: string | null;
  eventEpoch: string | null;
  events: AgentEventPayload[];
  historyTruncated: boolean;
  contextState: AgentContextState | null;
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
  outcome_unknown: 'unknown',
  unknown: 'unknown',
};

export function emptyProjection(): StreamProjection {
  return {
    lastSequence: 0,
    eventCursor: null,
    eventEpoch: null,
    events: [],
    historyTruncated: false,
    contextState: null,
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
    canRegenerate: false,
    capabilityStatuses: {},
  };
}

function capabilityStatusV1(value: unknown, fallbackSequence?: number): AgentCapabilityStatusV1 | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const row = value as Record<string, unknown>;
  const requestId = row.request_id;
  const sourceToolCallId = row.source_tool_call_id;
  const capability = row.capability;
  const statusSequence = typeof row.status_sequence === 'number' ? row.status_sequence : fallbackSequence;
  if (
    row.status_schema_version !== 1
    || typeof requestId !== 'string' || !/^cap_[a-f0-9]{32}$/.test(requestId)
    || typeof sourceToolCallId !== 'string' || !sourceToolCallId.trim() || sourceToolCallId.length > 240
    || typeof capability !== 'string' || !/^[a-z][a-z0-9_.-]{0,79}$/.test(capability)
    || !Number.isInteger(statusSequence) || (statusSequence as number) < 0
    || typeof row.declaration_state !== 'string' || row.declaration_state.length > 64
    || typeof row.reason_code !== 'string' || row.reason_code.length > 80
    || typeof row.approval_requirement !== 'string' || row.approval_requirement.length > 64
    || typeof row.next_action !== 'string' || row.next_action.length > 64
  ) return null;

  const exposureVersion = row.exposure_version;
  return {
    status_schema_version: 1,
    request_id: requestId,
    source_tool_call_id: sourceToolCallId,
    capability,
    declaration_state: row.declaration_state,
    reason_code: row.reason_code,
    approval_requirement: row.approval_requirement,
    next_action: row.next_action,
    exposure_version: typeof exposureVersion === 'number' && Number.isInteger(exposureVersion) && exposureVersion >= 0
      ? exposureVersion
      : null,
    status_sequence: statusSequence as number,
    ...(typeof row.status === 'string' && row.status.length <= 48 ? { status: row.status } : {}),
    ...(typeof row.resolution === 'string' && row.resolution.length <= 48 ? { resolution: row.resolution } : {}),
  };
}

function mergeCapabilityStatus(
  current: Record<string, AgentCapabilityStatusV1>,
  incoming: AgentCapabilityStatusV1 | null,
): Record<string, AgentCapabilityStatusV1> {
  if (!incoming) return current;
  const previous = current[incoming.request_id];
  if (previous && previous.status_sequence > incoming.status_sequence) return current;
  return { ...current, [incoming.request_id]: incoming };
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

const TERMINAL_CHILD_STATUSES = new Set(['succeeded', 'failed', 'cancelled', 'outcome_unknown']);

function isTerminalChildStatus(status: string): boolean {
  return TERMINAL_CHILD_STATUSES.has(status);
}

function finiteNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function nonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function plainRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function extractTurnContext(payload: Record<string, unknown> | undefined): Record<string, unknown> | null {
  if (!payload) return null;
  const nested = plainRecord(payload.context);
  if (nested) return { ...nested };
  if (payload.trigger === 'subagent_wakeup') {
    const childRunId = nonEmptyString(payload.child_run_id);
    const childRole = nonEmptyString(payload.child_role);
    const childStatus = nonEmptyString(payload.child_status);
    const childRunIds = Array.isArray(payload.child_run_ids)
      ? payload.child_run_ids
        .map((item) => nonEmptyString(item))
        .filter((item): item is string => Boolean(item))
      : [];
    const childCount = finiteNumber(payload.child_count);
    const childSummaries = Array.isArray(payload.child_summaries)
      ? payload.child_summaries
        .map((entry) => {
          const row = plainRecord(entry);
          const id = nonEmptyString(row?.child_run_id);
          if (!id) return null;
          const role = nonEmptyString(row?.role);
          const status = nonEmptyString(row?.status);
          const completion = nonEmptyString(row?.completion);
          return {
            child_run_id: id,
            ...(role ? { role } : {}),
            ...(status ? { status } : {}),
            ...(completion ? { completion } : {}),
          };
        })
        .filter((item): item is NonNullable<typeof item> => item !== null)
      : [];
    return {
      trigger: 'subagent_wakeup',
      ...(childRunId ? { child_run_id: childRunId } : {}),
      ...(childRunIds.length > 0 ? { child_run_ids: childRunIds } : {}),
      ...(childCount !== undefined ? { child_count: childCount } : {}),
      ...(childRole ? { child_role: childRole } : {}),
      ...(childStatus ? { child_status: childStatus } : {}),
      ...(childSummaries.length > 0 ? { child_summaries: childSummaries } : {}),
    };
  }
  return null;
}

function applyChildProgress(state: StreamProjection, event: AgentEventPayload): StreamProjection {
  const turnId = String(event.turn_id ?? '');
  const payload = event.payload && typeof event.payload === 'object' ? event.payload : {};
  const childRunId = nonEmptyString(payload.child_run_id);
  if (!turnId || !childRunId) return state;

  const known = turnOf(state, turnId);
  const existingIndex = known.childRuns.findIndex((item) => item.child_run_id === childRunId);
  const existing = existingIndex >= 0 ? known.childRuns[existingIndex] : undefined;
  if (existing && isTerminalChildStatus(existing.status)) return state;

  const charged = finiteNumber(payload.charged);
  const granted = finiteNumber(payload.granted);
  const currentTool = nonEmptyString(payload.current_tool);
  const activity = nonEmptyString(payload.activity);
  const role = nonEmptyString(payload.role);
  const expertKind = payload.expert_kind === 'project' || payload.expert_kind === 'builtin'
    ? payload.expert_kind : undefined;
  const subagentType = nonEmptyString(payload.subagent_type);
  const modelTier = nonEmptyString(payload.model_tier);
  const executionMode = nonEmptyString(payload.execution_mode);
  const targetScope = nonEmptyString(payload.target_scope);
  const continuedFrom = nonEmptyString(payload.continued_from_child_run_id);
  const toolCallId = nonEmptyString(payload.tool_call_id);
  const incomingStatus = nonEmptyString(payload.status) ?? nonEmptyString(event.status) ?? 'running';

  const errorCode = isTerminalChildStatus(incomingStatus) ? nonEmptyString(payload.error_code) : undefined;
  const hasToolField = 'current_tool' in payload;
  const hasActivityField = 'activity' in payload;
  const keepPreviousTool = !hasToolField && activity === undefined && Boolean(existing?.progress?.current_tool);
  const keepPreviousActivity = !hasActivityField && currentTool === undefined && Boolean(existing?.progress?.activity);
  const nextProgress: AgentChildRunProgress = {
    ...(charged !== undefined
      ? { charged }
      : existing?.progress?.charged !== undefined
        ? { charged: existing.progress.charged }
        : {}),
    ...(granted !== undefined
      ? { granted }
      : existing?.progress?.granted !== undefined
        ? { granted: existing.progress.granted }
        : {}),
    ...(currentTool !== undefined
      ? { current_tool: currentTool }
      : keepPreviousTool
        ? { current_tool: existing!.progress!.current_tool }
        : {}),
    ...(activity !== undefined
      ? { activity }
      : keepPreviousActivity
        ? { activity: existing!.progress!.activity }
        : {}),
  };

  if (existing) {
    const nextStatus = existing.status === 'running' && incomingStatus === 'planned' ? 'running' : incomingStatus;
    const nextBudgetUsed = charged ?? existing.budget_used;
    const nextBudget = charged !== undefined || granted !== undefined
      ? (() => {
          const nextCharged = charged ?? existing.budget?.charged ?? existing.budget_used ?? 0;
          const nextGranted = granted ?? existing.budget?.granted ?? Math.max(nextCharged, existing.budget_reserved ?? 0);
          return {
            unit: existing.budget?.unit ?? existing.budget_unit ?? 'model_requests',
            requested: existing.budget?.requested ?? nextGranted,
            granted: nextGranted,
            charged: nextCharged,
            remaining: Math.max(0, nextGranted - nextCharged),
            limited_by_cap: existing.budget?.limited_by_cap ?? false,
            finalization_used: existing.budget?.finalization_used ?? false,
          };
        })()
      : existing.budget;
    const updated: AgentChildRunView = {
      ...existing,
      status: nextStatus,
      ...(errorCode ? { error_code: errorCode } : {}),
      budget_used: nextBudgetUsed,
      ...(nextBudget !== undefined ? { budget: nextBudget } : {}),
      ...(toolCallId && !existing.tool_call_id ? { tool_call_id: toolCallId } : {}),
      ...(role ? { role } : {}),
      ...(expertKind ? { expert_kind: expertKind } : {}),
      ...(subagentType ? { subagent_type: subagentType } : {}),
      ...(modelTier ? { model_tier: modelTier } : {}),
      ...(executionMode ? { execution_mode: executionMode } : {}),
      ...(targetScope ? { target_scope: targetScope } : {}),
      ...(continuedFrom ? { continued_from_child_run_id: continuedFrom } : {}),
      ...(!existing.instruction && typeof payload.instruction === 'string' && payload.instruction
        ? { instruction: payload.instruction }
        : {}),
      progress: nextProgress,
    };
    const nextChildRuns = [...known.childRuns];
    nextChildRuns[existingIndex] = updated;
    return withTurn(state, turnId, { childRuns: nextChildRuns });
  }

  if (known.childRuns.length >= 12) return state;
  const createdBudget = charged !== undefined || granted !== undefined
    ? (() => {
        const nextCharged = charged ?? 0;
        const nextGranted = granted ?? nextCharged;
        return {
          unit: 'model_requests',
          requested: nextGranted,
          granted: nextGranted,
          charged: nextCharged,
          remaining: Math.max(0, nextGranted - nextCharged),
          limited_by_cap: false,
          finalization_used: false,
        };
      })()
    : null;
  const created: AgentChildRunView = {
    child_run_id: childRunId,
    ...(toolCallId ? { tool_call_id: toolCallId } : {}),
    status: incomingStatus,
    ...(errorCode ? { error_code: errorCode } : {}),
    profile: nonEmptyString(payload.profile) ?? 'readonly-analysis',
    instruction: typeof payload.instruction === 'string' ? payload.instruction : '',
    ...(role ? { role } : {}),
    ...(expertKind ? { expert_kind: expertKind } : {}),
    ...(subagentType ? { subagent_type: subagentType } : {}),
    ...(modelTier ? { model_tier: modelTier } : {}),
    ...(executionMode ? { execution_mode: executionMode } : {}),
    ...(targetScope ? { target_scope: targetScope } : {}),
    ...(continuedFrom ? { continued_from_child_run_id: continuedFrom } : {}),
    progress: nextProgress,
    tools: [],
    material_refs: [],
    budget_unit: 'model_requests',
    budget_reserved: granted ?? 0,
    budget_used: charged ?? 0,
    budget: createdBudget,
    result: null,
  };
  return withTurn(state, turnId, { childRuns: [...known.childRuns, created] });
}

function mergeChildRuns(
  existing: AgentChildRunView[],
  incoming: AgentChildRunView[],
): AgentChildRunView[] {
  const existingById = new Map(existing.map((item) => [item.child_run_id, item]));
  return incoming.slice(0, 12).map((row) => {
    const previous = existingById.get(row.child_run_id);
    // A progress event may know the identity before an older snapshot does.
    const current = previous ? {
      ...row,
      ...(!row.execution_mode && previous.execution_mode ? { execution_mode: previous.execution_mode } : {}),
      ...(!row.expert_kind && previous.expert_kind ? { expert_kind: previous.expert_kind } : {}),
      ...(!row.subagent_type && previous.subagent_type ? { subagent_type: previous.subagent_type } : {}),
      ...(!row.role && previous.role ? { role: previous.role } : {}),
    } : row;
    if (isTerminalChildStatus(current.status)) {
      return { ...current, progress: null };
    }
    // A snapshot requested before a timeout may arrive after its final progress frame.
    if (previous && isTerminalChildStatus(previous.status)) return previous;
    if (current.progress) return current;
    if (previous && !isTerminalChildStatus(previous.status) && previous.progress) {
      return { ...current, progress: previous.progress };
    }
    return current;
  });
}

export function applyEvent(state: StreamProjection, event: AgentEventPayload): StreamProjection {
  // Control frames repeat a durable watermark. Reserving that sequence here
  // would discard the real event when its historical replay page arrives.
  if (event.type === 'heartbeat' || event.type === 'recovery_required') return state;
  // Ephemeral progress frames carry sequence=0 and must never advance lastSequence,
  // touch eventCursor, enter durable events, or trigger gap markers.
  if (event.type === 'child_progress') {
    return applyChildProgress(state, event);
  }
  const sequence = Number(event.sequence);
  if (!Number.isFinite(sequence)) return state;
  if (state.events.some((item) => item.sequence === sequence)) {
    // A replay (reconnect from an older cursor or duplicate notification).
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

  const carriesContextState =
    (event.type === 'request_budget' && event.status === 'accepted') ||
    (event.type === 'context_dispatched' && event.status === 'dispatched') ||
    (event.type === 'context_usage' && event.status === 'corrected');
  const eventContextState = carriesContextState ? contextStateOf(event.payload?.context_state) : null;
  if (
    eventContextState &&
    (!next.contextState || eventContextState.revision >= next.contextState.revision)
  ) {
    next = { ...next, contextState: eventContextState };
  }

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

  const turnId = String(event.turn_id ?? '');
  if (!turnId) return next;

  // A truncated stream can lack run_started but still prove execution began.
  if (next.turns[turnId]?.queued && ['model_started', 'tool_requested', 'tool_finished',
    'assistant_thinking_delta', 'assistant_message_delta', 'assistant_message_completed'].includes(event.type)) {
    next = withTurn(next, turnId, { queued: false }, sequence);
  }

  if (event.type === 'creative_team_settled') {
    const known = turnOf(next, turnId);
    return withTurn(next, turnId, {
      context: { ...known.context, creative_team_result: event.payload?.creative_team_result },
    }, sequence);
  }

  if (event.type === 'child_result') {
    const childRunId = nonEmptyString(event.payload?.child_run_id);
    if (!childRunId) return next;
    const known = turnOf(next, turnId);
    const index = known.childRuns.findIndex((item) => item.child_run_id === childRunId);
    if (index === -1) return next;
    const existing = known.childRuns[index];
    const incomingStatus = nonEmptyString(event.payload?.status);
    const nextChildRuns = [...known.childRuns];
    nextChildRuns[index] = {
      ...existing,
      ...(incomingStatus && isTerminalChildStatus(incomingStatus) ? { status: incomingStatus } : {}),
      progress: null,
    };
    return withTurn(next, turnId, { childRuns: nextChildRuns }, sequence);
  }

  if (event.type === 'capability_status_changed') {
    const known = turnOf(next, turnId);
    const capabilityStatus = capabilityStatusV1(event.payload, sequence);
    return withTurn(next, turnId, {
      capabilityStatuses: mergeCapabilityStatus(known.capabilityStatuses, capabilityStatus),
    }, sequence);
  }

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
      ...failureAnswerState(event, known),
      outcome: terminal,
      waiting: null,
      attempts,
      usage: null,
      errorCode: String((event.payload ?? {}).code ?? '') || known.errorCode || terminal,
      errorMessage: String((event.payload ?? {}).message ?? '') || known.errorMessage || null,
    }, sequence);
  }

  if (event.type === 'run_waiting') {
    const known = turnOf(next, turnId);
    const incoming = event.payload && typeof event.payload === 'object' ? event.payload : {};
    const waiting: Record<string, unknown> = { ...(known.waiting ?? {}), ...incoming };
    if (!Array.isArray(incoming.items) || incoming.items.length === 0) {
      const existingItems = known.waiting?.items;
      if (Array.isArray(existingItems)) waiting.items = existingItems;
    }
    return withTurn(next, turnId, {
      outcome: 'waiting',
      waiting,
    }, sequence);
  }

  if (event.type === 'child_wait_registered') {
    const known = turnOf(next, turnId);
    const calls = Array.isArray(event.payload?.calls) ? event.payload.calls : [];
    const existingItems = Array.isArray(known.waiting?.items)
      ? known.waiting.items.filter(
          (item): item is Record<string, unknown> => typeof item === 'object' && item !== null,
        )
      : [];
    const items = [...existingItems];
    for (const value of calls) {
      if (typeof value !== 'object' || value === null || Array.isArray(value)) continue;
      const call = value as Record<string, unknown>;
      if (typeof call.tool_call_id !== 'string' || !call.tool_call_id) continue;
      const args = typeof call.args === 'object' && call.args !== null && !Array.isArray(call.args)
        ? call.args as Record<string, unknown>
        : {};
      const metadata = typeof call.metadata === 'object' && call.metadata !== null && !Array.isArray(call.metadata)
        ? call.metadata as Record<string, unknown>
        : {};
      const item: Record<string, unknown> = {
        kind: 'child_wait',
        tool_name: typeof call.tool_name === 'string' ? call.tool_name : 'delegate_readonly_analysis',
        tool_call_id: call.tool_call_id,
        args,
      };
      if (typeof metadata.child_run_id === 'string') item.child_run_id = metadata.child_run_id;
      if (typeof call.interaction_id === 'string') item.interaction_id = call.interaction_id;
      if (typeof call.version === 'number') item.version = call.version;
      const existingIndex = items.findIndex((candidate) => candidate.tool_call_id === call.tool_call_id);
      if (existingIndex === -1) items.push(item);
      else items[existingIndex] = item;
    }
    return withTurn(next, turnId, {
      outcome: 'waiting',
      waiting: { ...(known.waiting ?? {}), kind: 'child_wait', items },
    }, sequence);
  }

  if (event.type === 'user_question_required') {
    const known = turnOf(next, turnId);
    const calls = Array.isArray(event.payload?.calls) ? event.payload.calls : [];
    const existingItems = Array.isArray(known.waiting?.items)
      ? known.waiting.items.filter(
          (item): item is Record<string, unknown> => typeof item === 'object' && item !== null,
        )
      : [];
    const items = [...existingItems];
    for (const value of calls) {
      if (typeof value !== 'object' || value === null || Array.isArray(value)) continue;
      const call = value as Record<string, unknown>;
      if (typeof call.tool_call_id !== 'string' || !call.tool_call_id) continue;
      const args = typeof call.args === 'object' && call.args !== null && !Array.isArray(call.args)
        ? call.args as Record<string, unknown>
        : {};
      const item: Record<string, unknown> = {
        kind: 'question',
        tool_name: typeof call.tool_name === 'string' ? call.tool_name : 'ask_user_question',
        tool_call_id: call.tool_call_id,
        args,
      };
      if (typeof call.interaction_id === 'string') item.interaction_id = call.interaction_id;
      if (typeof call.version === 'number') item.version = call.version;
      const existingIndex = items.findIndex((candidate) => candidate.tool_call_id === call.tool_call_id);
      if (existingIndex === -1) items.push(item);
      else items[existingIndex] = item;
    }
    return withTurn(next, turnId, {
      outcome: 'waiting',
      waiting: { ...(known.waiting ?? {}), kind: 'question', items },
    }, sequence);
  }

  if (event.type === 'assistant_message_completed') {
    return withTurn(next, turnId, {
      assistantText: textOf(event.payload),
      answerFinal: true,
      answerRejected: false,
    }, sequence);
  }

  if (event.type === 'assistant_message_delta') {
    const turn = turnOf(next, turnId);
    if (turn.answerFinal || turn.answerRejected) return next;
    // 契约的键是 text_delta（后端 `agent_runtime/event_projection.py`，pre-P10 的
    // `agent_service` 同一格）；读默认的 'text' 会把每一帧都当成空串 —— 界面照常「跑完」，
    // 作者一个字的增量都看不见。
    return withTurn(next, turnId, { assistantText: turn.assistantText + textOf(event.payload, 'text_delta') }, sequence);
  }

  if (event.type === 'run_queued' || event.type === 'run_started' || event.type === 'run_retry') {
    const patch: Partial<TurnView> = {
      outcome: 'running',
      queued: event.type !== 'run_started' && event.status !== 'running',
      assistantText: '',
      answerFinal: false,
      answerRejected: false,
      retryable: undefined,
    };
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
        trigger:
          (typeof payload.trigger === 'string' ? payload.trigger : null)
          ?? existingAttempt?.trigger
          ?? (event.type === 'run_retry' ? 'retry' : 'submit'),
        status: event.status ?? (event.type === 'run_started' ? 'running' : 'queued'),
        retry_of_attempt_id:
          typeof payload.retry_of_attempt_id === 'string'
            ? payload.retry_of_attempt_id
            : existingAttempt?.retry_of_attempt_id ?? null,
        usage: existingAttempt?.usage ?? null,
        feedback: existingAttempt?.feedback ?? null,
      };
      patch.attempts = [...known.attempts.filter((row) => row.id !== attemptId), attempt];
      patch.usage = null;
    }
    const prompt = String((event.payload ?? {}).prompt ?? '');
    if (prompt) patch.prompt = prompt;
    const eventContext = extractTurnContext(event.payload);
    if (eventContext) {
      const known = turnOf(next, turnId);
      patch.context = { ...(known.context ?? {}), ...eventContext };
    }
    return withTurn(next, turnId, patch, sequence);
  }

  return next;
}

export function applyEvents(state: StreamProjection, events: AgentEventPayload[]): StreamProjection {
  return events.reduce((current, event) => applyEvent(current, event), state);
}

function failureAnswerState(event: AgentEventPayload, turn: TurnView): Partial<TurnView> {
  return {
    retryable: typeof event.payload?.retryable === 'boolean' ? event.payload.retryable : undefined,
    ...(rejectsStreamedAnswer(event) && !turn.answerFinal ? { assistantText: '', answerRejected: true } : {}),
  };
}

/**
 * Merge backfilled historical events behind an already-hydrated authoritative
 * snapshot without rewinding cursors, locking the composer, or clobbering
 * authoritative turn fields (`outcome`, `assistantText`, `attempts`, etc.).
 */
export function mergeReplayEvents(state: StreamProjection, incoming: AgentEventPayload[]): StreamProjection {
  if (incoming.length === 0) return state;
  const seen = new Set(state.events.map((item) => item.sequence));
  const added: AgentEventPayload[] = [];
  for (const event of incoming) {
    const sequence = Number(event.sequence);
    if (!Number.isFinite(sequence) || seen.has(sequence)) continue;
    seen.add(sequence);
    added.push({ ...event, sequence });
  }
  if (added.length === 0) return state;

  const events = [...state.events, ...added].sort((left, right) => left.sequence - right.sequence);
  let lastSequence = state.lastSequence;
  let contextState = state.contextState;
  let turns = state.turns;
  let turnsChanged = false;
  let orderChanged = false;

  for (const event of added) {
    if (event.sequence > lastSequence) lastSequence = event.sequence;
    const carriesContextState =
      (event.type === 'request_budget' && event.status === 'accepted') ||
      (event.type === 'context_dispatched' && event.status === 'dispatched') ||
      (event.type === 'context_usage' && event.status === 'corrected');
    const eventContextState = carriesContextState ? contextStateOf(event.payload?.context_state) : null;
    if (
      eventContextState &&
      (!contextState || eventContextState.revision >= contextState.revision)
    ) {
      contextState = eventContextState;
    }

    const turnId = String(event.turn_id ?? '');
    if (!turnId || !turns[turnId]) continue;
    const known = turns[turnId];
    let nextTurn = known;

    if (event.type === 'run_failed' && event.payload?.code === 'provider_invalid_output' && known.outcome === 'failed') {
      const currentAttempt = known.attempts.at(-1);
      // Public replay can omit both IDs. Do not apply an older attempt's
      // rejection to a subsequent retry when the owner is ambiguous.
      const singleAttempt = Math.max(known.attemptCount, known.attempts.length, currentAttempt?.attempt_no ?? 0) <= 1;
      if (event.attempt_id && currentAttempt ? currentAttempt.id === event.attempt_id : singleAttempt) {
        nextTurn = { ...nextTurn, ...failureAnswerState(event, known) };
      }
    }
    if (known.firstSequence === null || event.sequence < known.firstSequence) {
      nextTurn = { ...nextTurn, firstSequence: event.sequence };
      orderChanged = true;
    }
    if (event.type === 'capability_status_changed') {
      const mergedCaps = mergeCapabilityStatus(
        nextTurn.capabilityStatuses,
        capabilityStatusV1(event.payload, event.sequence),
      );
      if (mergedCaps !== nextTurn.capabilityStatuses) {
        nextTurn = { ...nextTurn, capabilityStatuses: mergedCaps };
      }
    }
    if (
      event.type === 'run_queued' || event.type === 'run_started' || event.type === 'run_retry'
    ) {
      if (!nextTurn.prompt) {
        const prompt = String((event.payload ?? {}).prompt ?? '');
        if (prompt) nextTurn = { ...nextTurn, prompt };
      }
      const eventContext = extractTurnContext(event.payload);
      if (eventContext) {
        nextTurn = { ...nextTurn, context: { ...eventContext, ...(nextTurn.context ?? {}) } };
      }
    }
    if (nextTurn !== known) {
      if (!turnsChanged) {
        turns = { ...turns };
        turnsChanged = true;
      }
      turns[turnId] = nextTurn;
    }
  }

  let order = state.order;
  if (orderChanged && order.length > 1) {
    order = order
      .map((id, index) => ({ id, index, seq: turns[id]?.firstSequence ?? Number.POSITIVE_INFINITY }))
      .sort((left, right) => (left.seq === right.seq ? left.index - right.index : left.seq - right.seq))
      .map((entry) => entry.id);
  }

  return {
    ...state,
    lastSequence,
    events,
    contextState,
    turns,
    order,
  };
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
    queued: known.outcome === 'none' || known.queued,
  });
}

/** Background delegation shares the wait protocol, but the server supplies its answer. */
export function isChildWaitOnly(waiting: TurnView['waiting']): boolean {
  if (!waiting) return false;
  if (!Array.isArray(waiting.items) || !waiting.items.length) return waiting.kind === 'child_wait';
  const pending = waiting.items.filter(item => item?.status !== 'resolved');
  return pending.length > 0 && pending.every(item => (item?.kind ?? waiting.kind) === 'child_wait');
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
      return 'queued' in turn && turn.queued ? '排队中' : '正在执行';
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
  context_state?: unknown;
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
  replay_from_sequence?: number;
  history_truncated?: boolean;
}

/**
 * Hydrate a projection from a durable timeline. Anything the client already saw
 * wins over an older page, so a reconnect cannot rewind the author's session.
 */
export function reduceTimeline(body: TimelineBody, existing: StreamProjection = emptyProjection()): StreamProjection {
  let startingState = existing;
  const previousLastSequence = startingState.lastSequence;
  const replayFrom = Number(body.replay_from_sequence ?? 0);
  if (startingState.lastSequence === 0 && Number.isFinite(replayFrom) && replayFrom > 0) {
    startingState = { ...startingState, lastSequence: replayFrom };
  }
  let state = applyEvents(startingState, body.events ?? []);
  const recoveredContextState = contextStateOf(body.context_state);
  if (
    recoveredContextState &&
    (!state.contextState || recoveredContextState.revision >= state.contextState.revision)
  ) {
    state = { ...state, contextState: recoveredContextState };
  }
  if (body.history_truncated === true) state = { ...state, historyTruncated: true };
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
    const known = turnOf(state, turnId);
    // Incomplete live rows may omit status while durable events already know this turn
    // is waiting. Preserve that state instead of reverting to the default "queued" label.
    const outcome = TURN_STATUS_BY_NAME[String(turn.status ?? '')] ?? known.outcome;
    const assistantText = String(turn.assistant_text ?? '');
    const interaction = turn.pending_interaction;
    // Read the values that are already there through `turnOf`: a turn can arrive in
    // the timeline before any of its events do, and indexing `state.turns` directly
    // then reads properties off `undefined`.
    const attempts = Array.isArray(turn.attempts)
      ? (turn.attempts as AgentAttemptView[])
      : known.attempts;
    const capabilityStatuses = Array.isArray(turn.capability_statuses)
      ? turn.capability_statuses
        .slice(0, 9)
        .reduce(
          (current, status) => mergeCapabilityStatus(current, capabilityStatusV1(status)),
          known.capabilityStatuses,
        )
      : known.capabilityStatuses;
    const knownAttemptRows = [...known.attempts].sort((left, right) => left.attempt_no - right.attempt_no);
    const incomingAttemptRows = [...attempts].sort((left, right) => left.attempt_no - right.attempt_no);
    const latestKnownAttemptId = knownAttemptRows[knownAttemptRows.length - 1]?.id;
    const latestIncomingAttemptId = incomingAttemptRows[incomingAttemptRows.length - 1]?.id;
    const attemptChanged = Boolean(
      latestIncomingAttemptId && latestKnownAttemptId && latestIncomingAttemptId !== latestKnownAttemptId,
    );
    const answerRejected = !attemptChanged && known.answerRejected && outcome !== 'succeeded';
    const incomingContext = plainRecord(turn.context);
    const mergedContext = incomingContext
      ? { ...(known.context ?? {}), ...incomingContext }
      : known.context ?? null;
    // The snapshot arrives before the failure event, sometimes without any replay.
    // A confirmed draft that returned no usable output is back in plot review.
    const needsConfirmation = outcome === 'failed' && turn.error_code === 'provider_invalid_output'
      && Boolean(mergedContext?._plot_confirmation_id);
    state = withTurn(state, turnId, {
      outcome,
      queued: turn.status ? turn.status === 'queued' : known.queued,
      prompt: String(turn.prompt ?? '') || known.prompt,
      ...(mergedContext ? { context: mergedContext } : {}),
      answerRejected,
      retryable: needsConfirmation ? false : attemptChanged ? undefined : known.retryable,
      assistantText: answerRejected ? '' : attemptChanged ? assistantText : assistantText || known.assistantText,
      answerFinal: attemptChanged ? outcome === 'succeeded' : outcome === 'succeeded' ? true : known.answerFinal,
      errorCode: (turn.error_code as string | null) ?? known.errorCode,
      errorMessage: (turn.error_message as string | null) ?? known.errorMessage,
      waiting:
        outcome === 'waiting' && interaction && typeof interaction === 'object'
          ? (interaction as Record<string, unknown>)
          : known.waiting,
      childRuns: Array.isArray(turn.child_runs)
        ? mergeChildRuns(known.childRuns, turn.child_runs as AgentChildRunView[])
        : known.childRuns,
      attemptCount: Number(turn.attempt_count ?? known.attemptCount ?? 0),
      attempts,
      capabilityStatuses,
      usage:
        turn.usage && typeof turn.usage === 'object'
          ? (turn.usage as AgentUsageSummary)
          : known.usage,
      canRegenerate: turn.can_regenerate === true,
    });
  }
  // A timeline page that is behind the live cursor carries no gap information;
  // clear the gap only when the authoritative snapshot advances past the old cursor,
  // truncates/prunes the missing range, or covers through missingTo.
  const earliestReplayable = Number(body.earliest_replayable_sequence);
  if (
    state.missingFrom !== null &&
    (
      cursor > previousLastSequence ||
      body.history_truncated === true ||
      (Number.isFinite(earliestReplayable) && earliestReplayable > state.missingFrom) ||
      (state.missingTo !== null && cursor >= state.missingTo && cursor >= previousLastSequence)
    )
  ) {
    state = { ...state, missingFrom: null, missingTo: null };
  }
  return state;
}

function contextStateOf(value: unknown): AgentContextState | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const row = value as Partial<AgentContextState>;
  if (
    row.schema_version !== 1 ||
    typeof row.revision !== 'number' || !Number.isInteger(row.revision) || row.revision < 1 ||
    typeof row.checkpoint_version !== 'number' || !Number.isInteger(row.checkpoint_version) ||
    !['dispatched', 'projected', 'unknown'].includes(String(row.state))
  ) return null;
  return row as AgentContextState;
}
