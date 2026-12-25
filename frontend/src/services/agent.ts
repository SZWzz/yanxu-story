/**
 * Typed client for the Agent session surface (T14).
 *
 * Two rules: field names come back exactly as the backend writes them (only the
 * store renames), and every state the author can act on is its own result kind —
 * `unauthorized`, `not-found`, `running`, `request-conflict` are different sentences
 * in the UI and must not collapse into one generic failure.
 */

import type {
  AgentAttemptView,
  AgentAnswerFeedbackRating,
  AgentCapabilityStatusV1,
  AgentChildRunView,
  AgentEventPayload,
  AgentUsageSummary,
  TimelineBody,
} from '../domain/agentStream';

export type Unauthorized = { kind: 'unauthorized' };
export type Failure = { kind: 'failed'; detail: string };

export interface AgentSessionRow {
  id: string;
  project_id: string;
  agent_id: string;
  chapter_id: string | null;
  title: string;
  context: Record<string, unknown>;
  authorization_mode: 'ask' | 'auto' | 'full';
  created_at: string;
  updated_at: string;
  archived: boolean;
  attention?: SessionAttention | null;
}

export interface AgentTurnRow {
  id: string;
  session_id: string;
  status: string;
  prompt?: string;
  assistant_text?: string;
  error_code?: string | null;
  error_message?: string | null;
  attempt_count?: number;
  attempts?: AgentAttemptView[];
  capability_statuses?: AgentCapabilityStatusV1[];
  usage?: AgentUsageSummary | null;
  child_runs?: AgentChildRunView[];
  pending_interaction?: Record<string, unknown> | null;
  can_regenerate?: boolean;
}

export interface AgentMessageSubmission {
  submission_id: string;
  session_id: string;
  request_id: string;
  status: 'waiting_predecessor' | 'preparing' | 'compacting' | 'queued' | 'failed' | 'canceled' | 'outcome_unknown' | string;
  turn_id: string | null;
  preparation_attempt: number;
  error_code: string;
  error_message: string;
  created_at: string;
  updated_at: string;
}

export interface AgentMessageSubmissionSnapshot extends AgentMessageSubmission {
  turn: AgentTurnRow | null;
}

export interface AgentContextPreview {
  status?: 'ready';
  project_id: string;
  session_id: string;
  chapter_id: string;
  scene: string;
  scope: string;
  context_version?: number;
  work_scope?: 'project' | 'chapter' | 'selection' | string;
  requested_knowledge_mode?: 'author' | 'character' | 'inherit' | string;
  knowledge_mode?: 'author' | 'character' | 'inherit' | string;
  viewer_entity_id?: string;
  viewer_entity_source?: string;
  narration?: string;
  requires_context?: boolean;
  policy_fingerprint?: string;
  fingerprint: string;
  preparation_id: string;
  viewer_filter_applied: boolean;
  purpose_applied: string;
  manifest: Array<{
    source_id: string;
    type: string;
    label: string;
    path?: string;
    excerpt?: string;
    selected: boolean;
    omitted_reason: string;
    [key: string]: unknown;
  }>;
  coverage_gaps: Array<{ kind: string; detail: string; source_id?: string }>;
  budget: { selected_count: number; used_chars: number; max_chars: number } & Record<string, unknown>;
  budget_breakdown?: {
    estimated: boolean;
    estimate_method: string;
    mode: 'provider_metadata' | 'conservative_default';
    context_window_source: string;
    provider_context_window: number | null;
    effective_input_tokens: number;
    history_tokens: number;
    summary_tokens: number;
    active_memory_tokens: number;
    system_tools_reserve_tokens: number;
    retrieval_tokens: number;
    retrieval_budget_tokens: number;
    user_prompt_tokens: number;
    output_reserve_tokens: number;
  };
  pins: { resolved: string[]; refused: Array<{ source_id: string; reason: string }> };
}

export type AgentContextPreviewResult =
  | { kind: 'ok'; preview: AgentContextPreview }
  | { kind: 'not-found' }
  | { kind: 'refused'; message: string }
  | Unauthorized
  | Failure;

export type AgentContextSuggestionKind =
  | 'document'
  | 'chapter'
  | 'character'
  | 'world'
  | 'world_rule'
  | 'place'
  | 'entity'
  | 'blueprint';

export interface AgentContextSuggestion {
  sourceId: string;
  kind: AgentContextSuggestionKind;
  label: string;
  detail: string;
  selectable: boolean;
  alignment?: string;
  requiresConfirmation?: boolean;
}

export interface AgentSkillDescriptor {
  name: string;
  description: string;
  fingerprint: string;
}

export interface AgentSkillReference {
  name: string;
  fingerprint: string;
}

export interface AgentSkillArchiveAttachment {
  archiveId: string;
  filename: string;
  sizeBytes: number;
  sha256: string;
}

export type AgentSkillArchiveUploadResult =
  | { kind: 'ok'; attachment: AgentSkillArchiveAttachment }
  | Unauthorized
  | Failure;

export type AgentContextCompressionStatus =
  | 'running'
  | 'preview_ready'
  | 'failed'
  | 'canceled'
  | 'outcome_unknown'
  | 'confirmed';

export interface AgentContextCompressionOperation {
  project_id: string;
  session_id: string;
  operation_id: string;
  retry_of_operation_id?: string | null;
  status: AgentContextCompressionStatus;
  source_history_fingerprint: string;
  covered_history_fingerprint: string;
  scope_fingerprint: string;
  covered_message_count: number;
  expected_checkpoint_version: number;
  summary: string;
  error_code: string;
  error_message: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export type AgentContextCompressionResult =
  | { kind: 'ok'; operation: AgentContextCompressionOperation }
  | { kind: 'not-found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'unknown'; detail: string }
  | Unauthorized
  | Failure;

export type AgentSkillsResult =
  | { kind: 'ok'; items: AgentSkillDescriptor[]; hasMore: boolean }
  | Unauthorized
  | Failure
  | { kind: 'not-found' };

export type AgentContextSuggestionsResult =
  | { kind: 'ok'; items: AgentContextSuggestion[]; hasMore: boolean }
  | Unauthorized
  | Failure;

export type AuthorizationMode = 'ask' | 'auto' | 'full';

/**
 * G1（作者裁定：后端补字段）：这一格真正在等什么，来自会话里**最新那一笔**回合的耐久状态。
 * `null` / 缺失 = 不用再管。授权模式不是待办，所以它不在这里出现。
 */
export type SessionAttention = 'waiting' | 'running' | 'unknown' | 'failed';

/**
 * The task the author picked for this message. `''` means "no task type" — a plain answer,
 * whose artifact binds nothing and applies nowhere. Named workflows describe the next
 * task; some create reviewable artifacts while others guide proposal-only work.
 */
export type AgentWorkflow = '' | 'continue_chapter' | 'rewrite_selection' | 'continuity_check' | 'canon_completion';
export type ArchiveFilter = 'active' | 'archived' | 'all';

export interface AgentTaskItemRow {
  item_id: string;
  target_kind: 'chapter' | 'document';
  target_id: string;
  base_version: string;
  label: string;
  ordinal: number;
  status: string;
  version: number;
}

export interface AgentTaskSessionLinkRow {
  link_id: string;
  task_id: string;
  item_id: string | null;
  session_id: string;
  relation: 'continuation' | 'item_work' | 'review';
  created_at: string;
}

export interface AgentTaskRow {
  task_id: string;
  project_id: string;
  title: string;
  status: string;
  control_version: number;
  items: AgentTaskItemRow[];
  sessions: AgentTaskSessionLinkRow[];
  created_at: string;
  updated_at: string;
}

export interface AgentTaskBatchItemRow {
  batch_item_id: string;
  item_id: string;
  ordinal: number;
  status: string;
  turn_id: string | null;
  attempt_id: string | null;
  run_id: string | null;
  attempts?: AgentAttemptView[];
  usage?: AgentUsageSummary;
  created_at: string;
  updated_at: string;
}

export interface AgentTaskBatchRow {
  batch_id: string;
  project_id: string;
  task_id: string;
  request_id: string;
  status: string;
  control_version: number;
  items: AgentTaskBatchItemRow[];
  usage?: AgentUsageSummary;
  progress: { completed: number; total: number; counts: Record<string, number> };
  created_at: string;
  updated_at: string;
}

export interface AgentTaskBinding {
  taskId: string;
  batchId: string;
  itemId: string;
  label: string;
}

export interface AgentTaskSummaryRow {
  summary_id: string;
  task_id: string;
  item_id: string | null;
  revision: number;
  status: 'pending_review' | 'accepted' | 'stale' | 'superseded' | string;
  content_text: string;
  source_turn_id: string | null;
  source_artifact_id: string | null;
  source_version: string | null;
  stale_reason: string;
  version: number;
}

export interface AgentTaskDecisionRow {
  decision_id: string;
  task_id: string;
  item_id: string | null;
  revision: number;
  status: 'proposed' | 'accepted' | 'stale' | 'superseded' | string;
  content_text: string;
  source_summary_id: string | null;
  stale_reason: string;
  version: number;
}

type TaskResult<T> =
  | ({ kind: 'ok' } & T)
  | { kind: 'not-found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'unknown'; detail: string }
  | Unauthorized
  | Failure;

export type SessionPageResult =
  | { kind: 'ok'; sessions: AgentSessionRow[]; nextCursor: string | null; hasMore: boolean }
  | Unauthorized
  | Failure;

export type SessionResult =
  | { kind: 'ok'; session: AgentSessionRow }
  | { kind: 'running' }
  | { kind: 'conflict'; message: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type AutoTitleResult =
  | { kind: 'ok'; session: AgentSessionRow; generated: boolean }
  | { kind: 'unknown'; detail: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type DeleteSessionResult =
  | { kind: 'ok' }
  | { kind: 'running' }
  | { kind: 'not-archived' }
  | { kind: 'conflict'; message: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type TurnResult = { kind: 'ok'; turn: AgentTurnRow } | { kind: 'not-found' } | Unauthorized | Failure;

export type AnswerFeedbackResult =
  | { kind: 'ok'; rating: AgentAnswerFeedbackRating }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type SendResult =
  | { kind: 'accepted'; created: boolean; session: AgentSessionRow; turn: AgentTurnRow; artifact?: AgentArtifactRow }
  | { kind: 'preparing'; created: boolean; session: AgentSessionRow; submission: AgentMessageSubmission }
  | { kind: 'submission-terminal'; session: AgentSessionRow; submission: AgentMessageSubmission }
  | { kind: 'unknown'; detail: string }
  | { kind: 'request-conflict'; message: string }
  | { kind: 'context-stale'; message: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type TimelineResult =
  | { kind: 'ok'; timeline: TimelineBody & { last_sequence: number; has_more: boolean } }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

type Code = { code?: unknown; message?: unknown };

function codes(body: unknown): { code: string; detail: string } {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return { code: detail, detail };
  const typed = (detail ?? {}) as Code;
  return {
    code: typeof typed.code === 'string' ? typed.code : 'unknown_code',
    detail: typeof typed.message === 'string' ? typed.message : 'http error',
  };
}

function query(projectId: string, extra: Record<string, string | number | undefined> = {}) {
  const parts = [`project_id=${encodeURIComponent(projectId)}`];
  for (const [key, value] of Object.entries(extra)) {
    if (value === undefined || value === '') continue;
    parts.push(`${key}=${encodeURIComponent(String(value))}`);
  }
  return parts.join('&');
}

async function send(
  method: string,
  url: string,
  init: { body?: unknown; signal?: AbortSignal; timeoutMs?: number } = {},
): Promise<{ response: Response; body: unknown } | Failure | Unauthorized> {
  const timeoutController =
    Number.isFinite(init.timeoutMs) && Number(init.timeoutMs) > 0 ? new AbortController() : null;
  let timedOut = false;
  let timeoutId: ReturnType<typeof setTimeout> | undefined;
  let removeCallerAbort: (() => void) | undefined;
  if (timeoutController && init.signal) {
    const forwardAbort = () => timeoutController.abort(init.signal?.reason);
    if (init.signal.aborted) forwardAbort();
    else {
      init.signal.addEventListener('abort', forwardAbort, { once: true });
      removeCallerAbort = () => init.signal?.removeEventListener('abort', forwardAbort);
    }
  }
  if (timeoutController) {
    timeoutId = setTimeout(() => {
      timedOut = true;
      timeoutController.abort();
    }, Number(init.timeoutMs));
  }
  try {
    const response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: init.body === undefined ? undefined : { 'content-type': 'application/json' },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: timeoutController?.signal ?? init.signal,
    });
    if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
    const body: unknown = await response.json().catch(() => null);
    return { response, body };
  } catch (error) {
    if (timedOut) return { kind: 'failed', detail: 'network' };
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  } finally {
    if (timeoutId !== undefined) clearTimeout(timeoutId);
    removeCallerAbort?.();
  }
}

const AGENT_REQUEST_TIMEOUT_MS = 30_000;

function isFailure(value: unknown): value is Failure {
  return typeof value === 'object' && value !== null && (value as Failure).kind === 'failed';
}
function isUnauthorized(value: unknown): value is Unauthorized {
  return typeof value === 'object' && value !== null && (value as Unauthorized).kind === 'unauthorized';
}

type AgentSendResult = Awaited<ReturnType<typeof send>>;

function taskResponse<T extends Record<string, unknown>>(
  result: AgentSendResult,
  requiredFields: readonly string[],
  mutation = false,
): TaskResult<T> {
  if (isUnauthorized(result)) return result;
  if (isFailure(result)) {
    return mutation && result.detail === 'network'
      ? { kind: 'unknown', detail: 'network' }
      : result;
  }
  if (!result.response.ok) {
    const { detail } = codes(result.body);
    if (result.response.status === 404) return { kind: 'not-found' };
    if (result.response.status === 409) return { kind: 'conflict', message: detail };
    if (mutation && result.response.status >= 500) return { kind: 'unknown', detail: `http-${result.response.status}` };
    return { kind: 'failed', detail };
  }
  const body = result.body;
  if (
    !body ||
    typeof body !== 'object' ||
    requiredFields.some((field) => !Object.hasOwn(body, field))
  ) {
    return { kind: 'failed', detail: 'malformed task response' };
  }
  return { kind: 'ok', ...(body as T) };
}

function sessionOf(body: unknown): AgentSessionRow | null {
  if (!body || typeof body !== 'object') return null;
  const row = body as Partial<AgentSessionRow>;
  return typeof row.id === 'string' && typeof row.updated_at === 'string' ? (row as AgentSessionRow) : null;
}

function submissionOf(value: unknown): AgentMessageSubmission | null {
  if (!value || typeof value !== 'object') return null;
  const row = value as Partial<AgentMessageSubmission>;
  return typeof row.submission_id === 'string' && typeof row.session_id === 'string' &&
    typeof row.request_id === 'string' && typeof row.status === 'string'
    ? row as AgentMessageSubmission
    : null;
}

function messageSubmissionResult(
  body: unknown,
):
  | { kind: 'preparing'; created: boolean; session: AgentSessionRow; submission: AgentMessageSubmission }
  | { kind: 'submission-terminal'; session: AgentSessionRow; submission: AgentMessageSubmission }
  | { kind: 'accepted'; created: boolean; session: AgentSessionRow; turn: AgentTurnRow }
  | { kind: 'unknown'; detail: string } {
  const payload = (body ?? {}) as {
    created?: unknown;
    session?: unknown;
    turn?: unknown;
    submission?: unknown;
  };
  const session = sessionOf(payload.session);
  if (!session) return { kind: 'unknown', detail: 'malformed submission payload' };
  const turn = payload.turn as AgentTurnRow | null | undefined;
  if (turn && typeof turn.id === 'string' && turn.id) {
    return { kind: 'accepted', created: payload.created === true, session, turn };
  }
  const submission = submissionOf(payload.submission);
  if (!submission) return { kind: 'unknown', detail: 'malformed submission payload' };
  if (['waiting_predecessor', 'preparing', 'compacting'].includes(submission.status)) {
    return { kind: 'preparing', created: payload.created === true, session, submission };
  }
  return { kind: 'submission-terminal', session, submission };
}

export type AgentMessageSubmissionResult =
  | { kind: 'ok'; submission: AgentMessageSubmissionSnapshot }
  | { kind: 'not-found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'unknown'; detail: string }
  | Unauthorized
  | Failure;

export async function fetchSessionPage(
  projectId: string,
  page: { limit?: number; cursor?: string | null; search?: string; archive?: ArchiveFilter } = {},
  signal?: AbortSignal,
): Promise<SessionPageResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions?${query(projectId, {
      limit: page.limit,
      cursor: page.cursor ?? undefined,
      search: page.search?.trim() || undefined,
      archive: page.archive,
    })}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = (result.body ?? {}) as {
    sessions?: unknown;
    next_cursor?: unknown;
    has_more?: unknown;
  };
  if (!Array.isArray(body.sessions)) return { kind: 'failed', detail: 'malformed session page' };
  return {
    kind: 'ok',
    sessions: body.sessions as AgentSessionRow[],
    nextCursor: typeof body.next_cursor === 'string' ? body.next_cursor : null,
    hasMore: body.has_more === true,
  };
}

export async function fetchAgentTasks(
  projectId: string,
  limit = 50,
): Promise<TaskResult<{ tasks: AgentTaskRow[] }>> {
  const result = await send('GET', `/api/agent/tasks?${query(projectId, { limit })}`);
  const mapped = taskResponse<{ tasks?: unknown }>(result, ['tasks']);
  if (mapped.kind !== 'ok') return mapped;
  return Array.isArray(mapped.tasks)
    ? { kind: 'ok', tasks: mapped.tasks as AgentTaskRow[] }
    : { kind: 'failed', detail: 'malformed task list' };
}

export async function fetchAgentTaskBatches(
  projectId: string,
  taskId: string,
  limit = 50,
): Promise<TaskResult<{ batches: AgentTaskBatchRow[] }>> {
  const result = await send(
    'GET',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/batches?${query(projectId, { limit })}`,
  );
  const mapped = taskResponse<{ batches?: unknown }>(result, ['batches']);
  if (mapped.kind !== 'ok') return mapped;
  return Array.isArray(mapped.batches)
    ? { kind: 'ok', batches: mapped.batches as AgentTaskBatchRow[] }
    : { kind: 'failed', detail: 'malformed task batch list' };
}

export async function createAgentTaskBatch(
  projectId: string,
  taskId: string,
  args: { requestId: string; itemIds: string[] },
): Promise<TaskResult<{ batch: AgentTaskBatchRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/batches?${query(projectId)}`,
    { body: { request_id: args.requestId, item_ids: args.itemIds } },
  );
  return taskResponse<{ batch: AgentTaskBatchRow }>(result, ['batch'], true);
}

export async function pauseAgentTaskBatch(
  projectId: string,
  taskId: string,
  batchId: string,
  args: { requestId: string; expectedControlVersion: number },
): Promise<TaskResult<{ batch: AgentTaskBatchRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/batches/${encodeURIComponent(batchId)}/pause?${query(projectId)}`,
    { body: { request_id: args.requestId, expected_control_version: args.expectedControlVersion } },
  );
  return taskResponse<{ batch: AgentTaskBatchRow }>(result, ['batch'], true);
}

export async function resumeAgentTaskBatch(
  projectId: string,
  taskId: string,
  batchId: string,
  args: { requestId: string; expectedControlVersion: number },
): Promise<TaskResult<{ batch: AgentTaskBatchRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/batches/${encodeURIComponent(batchId)}/resume?${query(projectId)}`,
    { body: { request_id: args.requestId, expected_control_version: args.expectedControlVersion } },
  );
  return taskResponse<{ batch: AgentTaskBatchRow }>(result, ['batch'], true);
}

export async function createAgentTask(
  projectId: string,
  args: {
    requestId: string;
    title: string;
    items: Array<{ targetKind: 'chapter' | 'document'; targetId: string; baseVersion: string; label?: string }>;
  },
): Promise<TaskResult<{ task: AgentTaskRow }>> {
  const result = await send('POST', `/api/agent/tasks?${query(projectId)}`, {
    body: {
      request_id: args.requestId,
      title: args.title,
      items: args.items.map((item) => ({
        target_kind: item.targetKind,
        target_id: item.targetId,
        base_version: item.baseVersion,
        label: item.label ?? '',
      })),
    },
  });
  return taskResponse<{ task: AgentTaskRow }>(result, ['task'], true);
}

export async function linkAgentTaskSession(
  projectId: string,
  taskId: string,
  args: {
    requestId: string;
    sessionId: string;
    itemId?: string | null;
    relation: AgentTaskSessionLinkRow['relation'];
  },
): Promise<TaskResult<{ link: AgentTaskSessionLinkRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/sessions?${query(projectId)}`,
    {
      body: {
        request_id: args.requestId,
        session_id: args.sessionId,
        ...(args.itemId ? { item_id: args.itemId } : {}),
        relation: args.relation,
      },
    },
  );
  return taskResponse<{ link: AgentTaskSessionLinkRow }>(result, ['link'], true);
}

export async function fetchAgentTaskSummaries(
  projectId: string,
  taskId: string,
  limit = 50,
): Promise<TaskResult<{ summaries: AgentTaskSummaryRow[] }>> {
  const result = await send(
    'GET',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/summaries?${query(projectId, { limit })}`,
  );
  const mapped = taskResponse<{ summaries?: unknown }>(result, ['summaries']);
  if (mapped.kind !== 'ok') return mapped;
  return Array.isArray(mapped.summaries)
    ? { kind: 'ok', summaries: mapped.summaries as AgentTaskSummaryRow[] }
    : { kind: 'failed', detail: 'malformed task summaries' };
}

export async function fetchAgentTaskDecisions(
  projectId: string,
  taskId: string,
  limit = 50,
): Promise<TaskResult<{ decisions: AgentTaskDecisionRow[] }>> {
  const result = await send(
    'GET',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/decisions?${query(projectId, { limit })}`,
  );
  const mapped = taskResponse<{ decisions?: unknown }>(result, ['decisions']);
  if (mapped.kind !== 'ok') return mapped;
  return Array.isArray(mapped.decisions)
    ? { kind: 'ok', decisions: mapped.decisions as AgentTaskDecisionRow[] }
    : { kind: 'failed', detail: 'malformed task decisions' };
}

export async function createAgentTaskSummary(
  projectId: string,
  taskId: string,
  args: { requestId: string; contentText: string; itemId?: string | null },
): Promise<TaskResult<{ summary: AgentTaskSummaryRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/summaries?${query(projectId)}`,
    {
      body: {
        request_id: args.requestId,
        content_text: args.contentText,
        ...(args.itemId ? { item_id: args.itemId } : {}),
      },
    },
  );
  return taskResponse<{ summary: AgentTaskSummaryRow }>(result, ['summary'], true);
}

export async function reviseAgentTaskSummary(
  projectId: string,
  taskId: string,
  summaryId: string,
  args: { requestId: string; expectedVersion: number; contentText: string },
): Promise<TaskResult<{ summary: AgentTaskSummaryRow }>> {
  const result = await send(
    'PATCH',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/summaries/${encodeURIComponent(summaryId)}?${query(projectId)}`,
    {
      body: {
        request_id: args.requestId,
        expected_version: args.expectedVersion,
        content_text: args.contentText,
      },
    },
  );
  return taskResponse<{ summary: AgentTaskSummaryRow }>(result, ['summary'], true);
}

export async function acceptAgentTaskSummary(
  projectId: string,
  taskId: string,
  summaryId: string,
  args: { requestId: string; expectedVersion: number },
): Promise<TaskResult<{ summary: AgentTaskSummaryRow; decision: AgentTaskDecisionRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/summaries/${encodeURIComponent(summaryId)}/accept?${query(projectId)}`,
    { body: { request_id: args.requestId, expected_version: args.expectedVersion } },
  );
  return taskResponse<{ summary: AgentTaskSummaryRow; decision: AgentTaskDecisionRow }>(
    result,
    ['summary', 'decision'],
    true,
  );
}

export async function reviseAgentTaskDecision(
  projectId: string,
  taskId: string,
  decisionId: string,
  args: { requestId: string; expectedVersion: number; contentText: string },
): Promise<TaskResult<{ decision: AgentTaskDecisionRow }>> {
  const result = await send(
    'PATCH',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/decisions/${encodeURIComponent(decisionId)}?${query(projectId)}`,
    {
      body: {
        request_id: args.requestId,
        expected_version: args.expectedVersion,
        content_text: args.contentText,
      },
    },
  );
  return taskResponse<{ decision: AgentTaskDecisionRow }>(result, ['decision'], true);
}

export async function acceptAgentTaskDecision(
  projectId: string,
  taskId: string,
  decisionId: string,
  args: { requestId: string; expectedVersion: number },
): Promise<TaskResult<{ decision: AgentTaskDecisionRow }>> {
  const result = await send(
    'POST',
    `/api/agent/tasks/${encodeURIComponent(taskId)}/decisions/${encodeURIComponent(decisionId)}/accept?${query(projectId)}`,
    { body: { request_id: args.requestId, expected_version: args.expectedVersion } },
  );
  return taskResponse<{ decision: AgentTaskDecisionRow }>(result, ['decision'], true);
}

export async function createSession(
  projectId: string,
  args: {
    title?: string;
    chapterId?: string | null;
    authorizationMode?: AuthorizationMode;
    context?: Record<string, unknown>;
  },
): Promise<SessionResult> {
  const result = await send('POST', `/api/agent/sessions?${query(projectId)}`, {
    body: {
      title: args.title ?? '',
      ...(args.chapterId ? { chapter_id: args.chapterId } : {}),
      ...(args.context && Object.keys(args.context).length ? { context: args.context } : {}),
      authorization_mode: args.authorizationMode ?? 'auto',
    },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const session = sessionOf(result.body);
  return session ? { kind: 'ok', session } : { kind: 'failed', detail: 'malformed session payload' };
}

export async function generateAgentSessionTitle(
  projectId: string,
  sessionId: string,
): Promise<AutoTitleResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/auto-title?${query(projectId)}`,
  );
  if (isUnauthorized(result)) return result;
  if (isFailure(result)) return result.detail === 'network' ? { kind: 'unknown', detail: 'network' } : result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) {
    const { detail } = codes(result.body);
    return result.response.status >= 500
      ? { kind: 'unknown', detail: `http-${result.response.status}` }
      : { kind: 'failed', detail };
  }
  const body = result.body as { session?: unknown; generated?: unknown } | null;
  const session = sessionOf(body?.session);
  if (!session || typeof body?.generated !== 'boolean') {
    return { kind: 'failed', detail: 'malformed automatic title response' };
  }
  return { kind: 'ok', session, generated: body.generated };
}

export async function patchSession(
  projectId: string,
  sessionId: string,
  patch: { title?: string; archived?: boolean; expectedUpdatedAt: string },
): Promise<SessionResult> {
  const body: Record<string, unknown> = { expected_updated_at: patch.expectedUpdatedAt };
  if (patch.title !== undefined) body.title = patch.title;
  if (patch.archived !== undefined) body.archived = patch.archived;
  const result = await send(
    'PATCH',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}?${query(projectId)}`,
    { body },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok) {
    const session = sessionOf(result.body);
    return session ? { kind: 'ok', session } : { kind: 'failed', detail: 'malformed session payload' };
  }
  const { code, detail } = codes(result.body);
  if (result.response.status === 404) return { kind: 'not-found' };
  if (code === 'session_running') return { kind: 'running' };
  if (result.response.status === 409) return { kind: 'conflict', message: detail };
  return { kind: 'failed', detail };
}

export async function deleteSession(
  projectId: string,
  sessionId: string,
  expectedUpdatedAt: string,
): Promise<DeleteSessionResult> {
  const result = await send(
    'DELETE',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}?${query(projectId)}`,
    { body: { expected_updated_at: expectedUpdatedAt } },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok) return { kind: 'ok' };
  if (result.response.status === 404) return { kind: 'not-found' };
  const { code, detail } = codes(result.body);
  if (code === 'session_running') return { kind: 'running' };
  if (code === 'session_not_archived') return { kind: 'not-archived' };
  if (result.response.status === 409) return { kind: 'conflict', message: detail };
  return { kind: 'failed', detail };
}

export async function setAuthorizationMode(
  projectId: string,
  sessionId: string,
  mode: AuthorizationMode,
): Promise<SessionResult> {
  const result = await send(
    'PATCH',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/authorization?${query(projectId)}`,
    { body: { authorization_mode: mode } },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const session = sessionOf(result.body);
  return session ? { kind: 'ok', session } : { kind: 'failed', detail: 'malformed session payload' };
}

export async function sendMessage(
  projectId: string,
  args: {
    sessionId: string;
    requestId: string;
    content: string;
    chapterId?: string | null;
    targetSelection?: { kind: 'chapter' | 'document'; id: string };
    context?: Record<string, unknown>;
    /** Selected task shape; omitted for a plain answer. */
    workflow?: AgentWorkflow;
    taskBinding?: AgentTaskBinding | null;
    reasoningEffort?: string;
    skills?: AgentSkillReference[];
    skillArchives?: AgentSkillArchiveAttachment[];
    signal?: AbortSignal;
  },
): Promise<SendResult> {
  const body: Record<string, unknown> = { request_id: args.requestId, content: args.content };
  if (args.chapterId) body.chapter_id = args.chapterId;
  if (args.targetSelection) body.target_selection = args.targetSelection;
  if (args.context && Object.keys(args.context).length) body.context = args.context;
  // Only the three real task names go on the wire; the empty choice stays absent so the
  // server's own default is what applies.
  if (args.workflow) body.workflow = args.workflow;
  if (args.reasoningEffort) body.reasoning_effort = args.reasoningEffort;
  if (args.skills?.length) body.skills = args.skills;
  if (args.skillArchives?.length) {
    body.skill_archives = args.skillArchives.map((archive) => ({
      archive_id: archive.archiveId,
      filename: archive.filename,
      sha256: archive.sha256,
    }));
  }
  if (args.taskBinding) {
    body.task_id = args.taskBinding.taskId;
    body.batch_id = args.taskBinding.batchId;
    body.item_id = args.taskBinding.itemId;
  }
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(args.sessionId)}/messages?${query(projectId)}`,
    { body, signal: args.signal, timeoutMs: AGENT_REQUEST_TIMEOUT_MS },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok || result.response.status === 202) {
    return messageSubmissionResult(result.body);
  }
  const { detail } = codes(result.body);
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) {
    const code = codes(result.body).code;
    return code === 'context_preview_stale' || code === 'context_preview_required'
      ? { kind: 'context-stale', message: detail }
      : { kind: 'request-conflict', message: detail };
  }
  // Turn creation commits before event publication and worker scheduling. A 5xx (or
  // explicit request timeout) can therefore arrive after the durable request exists;
  // keep the caller's idempotency key so retry reconciles that same submission.
  if (result.response.status >= 500 || result.response.status === 408) {
    return { kind: 'unknown', detail: `http-${result.response.status}` };
  }
  return { kind: 'failed', detail };
}

/** Read the durable state after a 202, timeout, or lost browser connection. */
export async function fetchMessageSubmission(
  projectId: string,
  sessionId: string,
  requestId: string,
  signal?: AbortSignal,
): Promise<AgentMessageSubmissionResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/submissions/${encodeURIComponent(requestId)}?${query(projectId)}`,
    { signal, timeoutMs: AGENT_REQUEST_TIMEOUT_MS },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) return { kind: 'conflict', message: codes(result.body).detail };
  if (result.response.status >= 500 || result.response.status === 408) {
    return { kind: 'unknown', detail: `http-${result.response.status}` };
  }
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const submission = result.body && typeof result.body === 'object'
    ? result.body as AgentMessageSubmissionSnapshot
    : null;
  if (!submission || !submissionOf(submission) || !('turn' in submission)) {
    return { kind: 'failed', detail: 'malformed submission status' };
  }
  return { kind: 'ok', submission };
}

/** Cancel preparation; if it already queued, the server delegates to turn cancellation. */
export async function cancelMessageSubmission(
  projectId: string,
  sessionId: string,
  requestId: string,
): Promise<AgentMessageSubmissionResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/submissions/${encodeURIComponent(requestId)}/cancel?${query(projectId)}`,
  );
  if (isFailure(result)) return result.detail === 'network' ? { kind: 'unknown', detail: 'network' } : result;
  if (isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) return { kind: 'conflict', message: codes(result.body).detail };
  if (result.response.status >= 500 || result.response.status === 408) {
    return { kind: 'unknown', detail: `http-${result.response.status}` };
  }
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const payload = result.body as { submission?: unknown; turn?: AgentTurnRow | null } | null;
  const submission = submissionOf(payload?.submission);
  if (!submission) return { kind: 'failed', detail: 'malformed submission status' };
  return { kind: 'ok', submission: { ...submission, turn: payload?.turn ?? null } };
}

/** Retry a terminal preparation only after an explicit author action. */
export async function retryMessageSubmission(
  projectId: string,
  sessionId: string,
  requestId: string,
): Promise<SendResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/submissions/${encodeURIComponent(requestId)}/retry?${query(projectId)}`,
  );
  if (isFailure(result)) return result.detail === 'network' ? { kind: 'unknown', detail: 'network' } : result;
  if (isUnauthorized(result)) return result;
  if (result.response.ok || result.response.status === 202) return messageSubmissionResult(result.body);
  const { detail } = codes(result.body);
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) return { kind: 'request-conflict', message: detail };
  if (result.response.status >= 500 || result.response.status === 408) {
    return { kind: 'unknown', detail: `http-${result.response.status}` };
  }
  return { kind: 'failed', detail };
}

/** Continue one open recovery candidate through its server-bound idempotency key. */
export async function continueRecoveryCandidate(
  projectId: string,
  sessionId: string,
  artifactId: string,
): Promise<SendResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}/continue?${query(projectId)}`,
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok || result.response.status === 202) {
    const payload = (result.body ?? {}) as { created?: unknown; session?: unknown; turn?: unknown; artifact?: unknown };
    const session = sessionOf(payload.session);
    const turn = payload.turn as AgentTurnRow | undefined;
    if (!session || !turn?.id) return { kind: 'failed', detail: 'malformed submission payload' };
    const artifact = artifactOf(payload.artifact);
    return {
      kind: 'accepted', created: payload.created === true, session, turn,
      ...(artifact ? { artifact } : {}),
    };
  }
  const { code, detail } = codes(result.body);
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) {
    return code === 'recovery_source_stale' || code === 'recovery_source_unavailable'
      ? { kind: 'context-stale', message: detail }
      : { kind: 'request-conflict', message: detail };
  }
  return { kind: 'failed', detail };
}

export async function previewAgentContext(
  projectId: string,
  sessionId: string,
  context: Record<string, unknown>,
): Promise<AgentContextPreviewResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/context-preview?${query(projectId)}`,
    { body: { context }, timeoutMs: AGENT_REQUEST_TIMEOUT_MS },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: codes(result.body).detail };
  const preview = result.body as Partial<AgentContextPreview> | null;
  if (
    !preview ||
    typeof preview.fingerprint !== 'string' ||
    typeof preview.preparation_id !== 'string' ||
    !Array.isArray(preview.manifest) ||
    !Array.isArray(preview.coverage_gaps)
  ) {
    return { kind: 'failed', detail: 'Agent context preview 响应结构无效' };
  }
  return { kind: 'ok', preview: preview as AgentContextPreview };
}

const CONTEXT_SUGGESTION_KINDS: readonly AgentContextSuggestionKind[] = [
  'document', 'chapter', 'character', 'world', 'world_rule', 'place', 'entity', 'blueprint',
];

export async function fetchAgentContextSuggestions(
  projectId: string,
  q: string,
  options: { limit?: number; kinds?: readonly AgentContextSuggestionKind[]; signal?: AbortSignal } = {},
): Promise<AgentContextSuggestionsResult> {
  const limit = options.limit ?? 50;
  const result = await send(
    'GET',
    `/api/agent/context-suggestions?${query(projectId, {
      q,
      limit,
      kinds: options.kinds?.join(','),
    })}`,
    { signal: options.signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const payload = result.body as {
    project_id?: unknown;
    items?: unknown;
    has_more?: unknown;
  } | null;
  if (
    !payload || payload.project_id !== projectId || !Array.isArray(payload.items) ||
    typeof payload.has_more !== 'boolean' || payload.items.length > limit
  ) {
    return { kind: 'failed', detail: '项目资料搜索响应结构无效' };
  }
  const items: AgentContextSuggestion[] = [];
  for (const value of payload.items) {
    if (typeof value !== 'object' || value === null) {
      return { kind: 'failed', detail: '项目资料搜索响应结构无效' };
    }
    const row = value as Record<string, unknown>;
    if (
      typeof row.source_id !== 'string' || typeof row.kind !== 'string' ||
      !CONTEXT_SUGGESTION_KINDS.includes(row.kind as AgentContextSuggestionKind) ||
      typeof row.label !== 'string' || typeof row.detail !== 'string' ||
      typeof row.selectable !== 'boolean'
    ) {
      return { kind: 'failed', detail: '项目资料搜索响应结构无效' };
    }
    items.push({
      sourceId: row.source_id,
      kind: row.kind as AgentContextSuggestionKind,
      label: row.label,
      detail: row.detail,
      selectable: row.selectable,
      ...(typeof row.alignment === 'string' ? { alignment: row.alignment } : {}),
      ...(typeof row.requires_confirmation === 'boolean'
        ? { requiresConfirmation: row.requires_confirmation }
        : {}),
    });
  }
  return { kind: 'ok', items, hasMore: payload.has_more };
}

export async function fetchAgentSkills(
  projectId: string,
  sessionId: string | null,
  context: Record<string, unknown>,
  q = '',
  options: { signal?: AbortSignal } = {},
): Promise<AgentSkillsResult> {
  const result = await send(
    'POST',
    sessionId
      ? `/api/agent/sessions/${encodeURIComponent(sessionId)}/skills?${query(projectId, { q })}`
      : `/api/agent/skills?${query(projectId, { q })}`,
    { body: { context }, signal: options.signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const payload = result.body as {
    project_id?: unknown;
    session_id?: unknown;
    items?: unknown;
    has_more?: unknown;
  } | null;
  if (
    !payload || payload.project_id !== projectId || payload.session_id !== sessionId ||
    !Array.isArray(payload.items) || typeof payload.has_more !== 'boolean' || payload.items.length > 50
  ) {
    return { kind: 'failed', detail: 'Agent Skill 响应结构无效' };
  }
  const items: AgentSkillDescriptor[] = [];
  for (const value of payload.items) {
    if (typeof value !== 'object' || value === null) {
      return { kind: 'failed', detail: 'Agent Skill 响应结构无效' };
    }
    const row = value as Record<string, unknown>;
    if (
      typeof row.name !== 'string' || typeof row.description !== 'string' ||
      typeof row.fingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(row.fingerprint)
    ) {
      return { kind: 'failed', detail: 'Agent Skill 响应结构无效' };
    }
    items.push({ name: row.name, description: row.description, fingerprint: row.fingerprint });
  }
  return { kind: 'ok', items, hasMore: payload.has_more };
}

export async function uploadAgentSkillArchive(
  projectId: string,
  sessionId: string,
  file: File,
): Promise<AgentSkillArchiveUploadResult> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/skill-archives?${query(projectId)}`,
      { method: 'POST', credentials: 'same-origin', body: form },
    );
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload = (await response.json().catch(() => null)) as Record<string, unknown> | null;
  if (!response.ok) return { kind: 'failed', detail: codes(payload).detail };
  if (
    !payload || payload.project_id !== projectId || payload.session_id !== sessionId
    || typeof payload.archive_id !== 'string' || !/^[0-9a-f]{32}$/.test(payload.archive_id)
    || typeof payload.filename !== 'string' || payload.filename !== file.name
    || typeof payload.size_bytes !== 'number' || payload.size_bytes !== file.size
    || typeof payload.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(payload.sha256)
  ) {
    return { kind: 'failed', detail: 'Skill 压缩包上传响应无效' };
  }
  return {
    kind: 'ok',
    attachment: {
      archiveId: payload.archive_id,
      filename: payload.filename,
      sizeBytes: payload.size_bytes,
      sha256: payload.sha256,
    },
  };
}

const CONTEXT_COMPRESSION_STATUSES: readonly AgentContextCompressionStatus[] = [
  'running', 'preview_ready', 'failed', 'canceled', 'outcome_unknown', 'confirmed',
];

function contextCompressionResponse(
  result: AgentSendResult,
  projectId: string,
  sessionId: string,
  mutation = false,
): AgentContextCompressionResult {
  if (isUnauthorized(result)) return result;
  if (isFailure(result)) {
    return mutation && result.detail === 'network'
      ? { kind: 'unknown', detail: 'network' }
      : result;
  }
  if (!result.response.ok) {
    const { detail } = codes(result.body);
    if (result.response.status === 404) return { kind: 'not-found' };
    if (result.response.status === 409) return { kind: 'conflict', message: detail };
    if (mutation && result.response.status >= 500) {
      return { kind: 'unknown', detail: `http-${result.response.status}` };
    }
    return { kind: 'failed', detail };
  }
  const row = result.body as Record<string, unknown> | null;
  if (
    !row || row.project_id !== projectId || row.session_id !== sessionId ||
    typeof row.operation_id !== 'string' || !CONTEXT_COMPRESSION_STATUSES.includes(row.status as AgentContextCompressionStatus) ||
    typeof row.source_history_fingerprint !== 'string' ||
    typeof row.covered_history_fingerprint !== 'string' || typeof row.scope_fingerprint !== 'string' ||
    typeof row.covered_message_count !== 'number' || typeof row.expected_checkpoint_version !== 'number' ||
    typeof row.summary !== 'string' || typeof row.error_code !== 'string' || typeof row.error_message !== 'string' ||
    typeof row.version !== 'number' || typeof row.created_at !== 'string' || typeof row.updated_at !== 'string'
  ) {
    return { kind: 'failed', detail: '上下文压缩操作响应结构无效' };
  }
  return { kind: 'ok', operation: row as unknown as AgentContextCompressionOperation };
}

export async function createAgentContextCompression(
  projectId: string,
  sessionId: string,
  operationId: string,
  context: Record<string, unknown>,
  options: { signal?: AbortSignal; retryOfOperationId?: string } = {},
): Promise<AgentContextCompressionResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/context-compressions?${query(projectId)}`,
    {
      body: {
        operation_id: operationId,
        context,
        ...(options.retryOfOperationId ? { retry_of_operation_id: options.retryOfOperationId } : {}),
      },
      signal: options.signal,
    },
  );
  return contextCompressionResponse(result, projectId, sessionId, true);
}

export async function fetchAgentContextCompression(
  projectId: string,
  sessionId: string,
  operationId: string,
  options: { signal?: AbortSignal } = {},
): Promise<AgentContextCompressionResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/context-compressions/${encodeURIComponent(operationId)}?${query(projectId)}`,
    { signal: options.signal },
  );
  return contextCompressionResponse(result, projectId, sessionId);
}

export async function fetchLatestAgentContextCompression(
  projectId: string,
  sessionId: string,
  options: { signal?: AbortSignal } = {},
): Promise<AgentContextCompressionResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/context-compressions/latest?${query(projectId)}`,
    { signal: options.signal },
  );
  return contextCompressionResponse(result, projectId, sessionId);
}

export async function confirmAgentContextCompression(
  projectId: string,
  sessionId: string,
  operationId: string,
  expectedCheckpointVersion: number,
  context: Record<string, unknown>,
): Promise<AgentContextCompressionResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/context-compressions/${encodeURIComponent(operationId)}/confirm?${query(projectId)}`,
    { body: { expected_checkpoint_version: expectedCheckpointVersion, context } },
  );
  return contextCompressionResponse(result, projectId, sessionId, true);
}

export async function cancelAgentContextCompression(
  projectId: string,
  sessionId: string,
  operationId: string,
): Promise<AgentContextCompressionResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/context-compressions/${encodeURIComponent(operationId)}/cancel?${query(projectId)}`,
    { body: {} },
  );
  return contextCompressionResponse(result, projectId, sessionId, true);
}

/** 取消这一回合的只读子任务：孩子停、预留还回去，父任务带着「已取消」继续。 */
export async function cancelTurnChildRuns(
  projectId: string,
  sessionId: string,
  turnId: string,
): Promise<{ cancelled: number } | { kind: 'failed'; detail: string }> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/cancel?${query(projectId)}`,
    { body: {} },
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const cancelled = Number((result.body as { cancelled?: unknown } | null)?.cancelled ?? 0);
  return { cancelled: Number.isFinite(cancelled) ? cancelled : 0 };
}

async function turnAction(
  method: 'cancel' | 'retry' | 'regenerate',
  projectId: string,
  sessionId: string,
  turnId: string,
): Promise<TurnResult> {
  const result = await send(
    // 服务端这两个动作都挂 POST。以前这里写的是 `method.toUpperCase()`，于是取消发的是
    // HTTP `CANCEL` —— uvicorn 直接在协议层回 400「Invalid HTTP request received」，
    // 作者的「取消」从来没有到达过端点。
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/${method}?${query(projectId)}`,
    { body: method === 'cancel' ? undefined : {} },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) {
    if (result.response.status === 404) return { kind: 'not-found' };
    return { kind: 'failed', detail: codes(result.body).detail };
  }
  const turn = result.body as AgentTurnRow | null;
  return turn && typeof turn.id === 'string' ? { kind: 'ok', turn } : { kind: 'failed', detail: 'malformed turn' };
}

export function cancelTurn(projectId: string, sessionId: string, turnId: string) {
  return turnAction('cancel', projectId, sessionId, turnId);
}

export function retryTurn(projectId: string, sessionId: string, turnId: string) {
  return turnAction('retry', projectId, sessionId, turnId);
}

export function regenerateTurn(projectId: string, sessionId: string, turnId: string) {
  return turnAction('regenerate', projectId, sessionId, turnId);
}

export async function saveAnswerFeedback(
  projectId: string,
  sessionId: string,
  turnId: string,
  attemptId: string,
  rating: AgentAnswerFeedbackRating,
): Promise<AnswerFeedbackResult> {
  const result = await send(
    'PUT',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/attempts/${encodeURIComponent(attemptId)}/feedback?${query(projectId)}`,
    { body: { rating } },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = (result.body ?? {}) as { rating?: unknown };
  if (body.rating !== null && body.rating !== 'up' && body.rating !== 'down') {
    return { kind: 'failed', detail: 'malformed feedback response' };
  }
  return { kind: 'ok', rating: body.rating };
}

/**
 * One step the model asked the host to take on a turn — the durable ledger row behind
 * `outcome_unknown`. `status` stays the server's own word: `outcome_unknown` is the only
 * state a reconcile may start from, and folding it into `failed` would let a write that
 * may have landed read as a harmless no-op.
 */
export interface AgentOperationPreview {
  operation?: string;
  /** 外部（MCP）操作：冻结绑定与（可选的）核对配方，都不含凭据。 */
  mcp_binding?: {
    kind?: string;
    server_id?: string;
    remote_tool?: string;
    verification?: { remote_name?: string; field?: string };
  };
  host_preview?: { operation?: string; reversible?: boolean };
  summary?: string;
  target?: string;
  risk?: string;
  reversible?: boolean;
  before_hash?: string;
  after_hash?: string;
  diff?: string;
  cwd?: string;
  timeout_seconds?: number;
}

export interface AgentOperationRow {
  operation_id: string;
  turn_id: string;
  tool_call_id?: string;
  tool_name: string;
  status: string;
  preview?: AgentOperationPreview;
  result?: unknown;
  error?: unknown;
  created_at?: string;
  updated_at?: string;
}

/** `AgentOperationReconcileRequest.decision`: the server accepts exactly these two. */
export const RECONCILE_DECISIONS = ['applied', 'not_applied'] as const;
export type ReconcileDecision = (typeof RECONCILE_DECISIONS)[number];

export type OperationsResult =
  | { kind: 'ok'; operations: AgentOperationRow[] }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type ReconcileResult =
  | { kind: 'ok'; operation: AgentOperationRow; turn: AgentTurnRow }
  /**
   * The verdict did not hold and the ledger was not touched: the route recomputes the
   * target's own evidence (file hash / chapter revision) and refuses before writing.
   * Distinct from `failed`, because a failed call leaves the author not knowing whether
   * the verdict was recorded.
   */
  | { kind: 'refused'; detail: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export async function fetchTurnOperations(
  projectId: string,
  sessionId: string,
  turnId: string,
): Promise<OperationsResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/operations?${query(projectId)}`,
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const rows = (result.body as { operations?: unknown } | null)?.operations;
  if (!Array.isArray(rows)) return { kind: 'failed', detail: '落盘记录返回得不完整' };
  if (rows.some((row) => typeof (row as AgentOperationRow | null)?.operation_id !== 'string')) {
    // A row with no id cannot be reconciled and cannot be named. Reading that as an
    // empty list would tell the author nothing was registered when something was.
    return { kind: 'failed', detail: '有一笔落盘记录没有 operation id' };
  }
  return { kind: 'ok', operations: rows as AgentOperationRow[] };
}

export async function reconcileOperation(
  projectId: string,
  args: {
    sessionId: string;
    turnId: string;
    operationId: string;
    /**
     * 本地工具：作者给出的判定。外部（MCP）操作传 `null`——点的是「去核对」，
     * 结论由服务端用批准的只读工具取到的证据决定。
     */
    decision?: ReconcileDecision | null;
  },
): Promise<ReconcileResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(args.sessionId)}/turns/${encodeURIComponent(args.turnId)}/operations/${encodeURIComponent(args.operationId)}/reconcile?${query(projectId)}`,
    // Only the verdict the author picked. Target, bytes and hashes all live server-side;
    // sending them would let the browser assert its own evidence.
    { body: { decision: args.decision ?? null } },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) return { kind: 'refused', detail: codes(result.body).detail };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = (result.body ?? {}) as { operation?: AgentOperationRow; turn?: AgentTurnRow };
  if (typeof body.operation?.operation_id !== 'string' || typeof body.turn?.id !== 'string') {
    return { kind: 'failed', detail: '对账应答不完整' };
  }
  return { kind: 'ok', operation: body.operation, turn: body.turn };
}

export async function resolveInteraction(
  projectId: string,
  args: {
    sessionId: string;
    turnId: string;
    decision?: 'approve' | 'reject';
    answer?: string;
    interactionId?: string;
    toolCallId?: string;
    version?: number;
  },
): Promise<TurnResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(args.sessionId)}/turns/${encodeURIComponent(args.turnId)}/interaction?${query(projectId)}`,
    {
      body: {
        ...(args.decision ? { approved: args.decision === 'approve', decision: args.decision } : {}),
        ...(args.answer !== undefined ? { answer: args.answer } : {}),
        ...(args.interactionId !== undefined ? { interaction_id: args.interactionId } : {}),
        ...(args.toolCallId !== undefined ? { tool_call_id: args.toolCallId } : {}),
        ...(args.version !== undefined ? { version: args.version } : {}),
      },
    },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) {
    if (result.response.status === 404) return { kind: 'not-found' };
    return { kind: 'failed', detail: codes(result.body).detail };
  }
  const body = (result.body ?? {}) as { turn?: AgentTurnRow; interaction?: unknown };
  const turn = (body.turn ?? body) as AgentTurnRow;
  return turn && typeof turn.id === 'string' ? { kind: 'ok', turn } : { kind: 'failed', detail: 'malformed turn' };
}

export async function fetchTimeline(
  projectId: string,
  sessionId: string,
  after?: number,
  signal?: AbortSignal,
): Promise<TimelineResult> {
  const recoveryEventPageSize = 500;
  const maxRecoveryEventBytes = 32 * 1024 * 1024;
  const recoveryMode = after === undefined;
  const result = await send(
    'GET',
    recoveryMode
      ? `/api/agent/sessions/${encodeURIComponent(sessionId)}/events/recovery?${query(projectId)}`
      : `/api/agent/sessions/${encodeURIComponent(sessionId)}?${query(projectId, { after })}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  let body = result.body as TimelineBody | null;
  if (recoveryMode) {
    const recovery = result.body as {
      project_id?: unknown;
      session_id?: unknown;
      protocol_version?: unknown;
      epoch?: unknown;
      watermark?: unknown;
      earliest_replayable_sequence?: unknown;
      cursor?: unknown;
      timeline?: TimelineBody;
    } | null;
    if (
      !recovery ||
      recovery.project_id !== projectId ||
      recovery.session_id !== sessionId ||
      recovery.protocol_version !== 1 ||
      typeof recovery.epoch !== 'string' ||
      typeof recovery.cursor !== 'string' ||
      typeof recovery.watermark !== 'number' ||
      typeof recovery.earliest_replayable_sequence !== 'number' ||
      !recovery.timeline ||
      recovery.timeline.last_sequence !== recovery.watermark
    ) {
      return { kind: 'failed', detail: 'malformed event recovery snapshot' };
    }
    const watermark = Number(recovery.watermark);
    const replayEvents: AgentEventPayload[] = [];
    const earliestSequence = Math.max(1, recovery.earliest_replayable_sequence);
    const firstAvailableAfter = earliestSequence - 1;
    const replayFromSequence = firstAvailableAfter;
    let replayAfter = replayFromSequence;
    let replayEventBytes = 0;
    let historyTruncated = false;
    while (replayAfter < watermark) {
      const limit = recoveryEventPageSize;
      const pageResult = await send(
        'GET',
        `/api/agent/sessions/${encodeURIComponent(sessionId)}?${query(projectId, { after: replayAfter, limit })}`,
        { signal },
      );
      if (isFailure(pageResult) || isUnauthorized(pageResult)) {
        historyTruncated = true;
        break;
      }
      if (pageResult.response.status === 404) return { kind: 'not-found' };
      if (!pageResult.response.ok) {
        historyTruncated = true;
        break;
      }
      const page = pageResult.body as TimelineBody | null;
      if (!page || !Array.isArray(page.events)) {
        historyTruncated = true;
        break;
      }
      const pageEvents = page.events.filter((event) => (
        Number.isSafeInteger(event.sequence)
        && event.sequence > replayAfter
        && event.sequence <= watermark
      ));
      if (pageEvents.length === 0) {
        historyTruncated = true;
        break;
      }
      const pageBytes = new TextEncoder().encode(JSON.stringify(pageEvents)).byteLength;
      if (replayEventBytes + pageBytes > maxRecoveryEventBytes) {
        historyTruncated = true;
        break;
      }
      replayEvents.push(...pageEvents);
      replayEventBytes += pageBytes;
      const nextSequence = pageEvents[pageEvents.length - 1].sequence;
      if (nextSequence <= replayAfter) {
        historyTruncated = true;
        break;
      }
      replayAfter = nextSequence;
      if (page.events.length < limit && replayAfter < watermark) {
        historyTruncated = true;
        break;
      }
    }
    if (replayAfter < watermark) historyTruncated = true;
    body = {
      ...recovery.timeline,
      events: replayEvents,
      replay_from_sequence: replayFromSequence,
      history_truncated: historyTruncated,
      event_protocol_version: 1,
      event_epoch: recovery.epoch,
      event_cursor: recovery.cursor,
      event_watermark: recovery.watermark,
      earliest_replayable_sequence: recovery.earliest_replayable_sequence,
    };
  }
  if (!body || typeof body.last_sequence !== 'number') {
    return { kind: 'failed', detail: 'malformed timeline' };
  }
  return {
    kind: 'ok',
    timeline: { ...body, last_sequence: body.last_sequence, has_more: body.has_more === true },
  };
}

/**
 * A staged artifact (C-AR-10). The body is absent from a list on purpose and the
 * review status never carries execution state — `applied` is written by the apply path
 * alone, and `applicable` is derived server-side from target + completeness.
 */
export interface AgentArtifactRow {
  artifact_id: string;
  project_id: string;
  session_id: string;
  turn_id: string;
  attempt_id: string;
  task_id?: string | null;
  item_id?: string | null;
  kind: string;
  title: string;
  artifact_version: number;
  target_document_id: string | null;
  target_chapter_id: string | null;
  base_fingerprint: string | null;
  parent_artifact_id?: string | null;
  applied_result?: {
    operation_id?: string;
    document_id?: string | null;
    path?: string;
    content_fingerprint?: string;
    chapter_id?: string | null;
    chapter_revision_id?: string | null;
    status?: string;
    replayed?: boolean;
  };
  revision_history?: Array<{
    sequence: number;
    type: 'artifact_staged' | 'artifact_revised' | 'artifact_applied' | string;
    artifact_version: number;
    status?: string | null;
    content_sha256?: string | null;
    content_chars?: number;
    parent_artifact_id?: string | null;
    created_at: string;
  }>;
  revision_history_truncated?: boolean;
  content_ref: string;
  content_sha256: string;
  content_chars: number;
  source_manifest: Record<string, unknown>;
  status: 'staged' | 'superseded' | 'applied' | 'discarded';
  incomplete: boolean;
  applicable: boolean;
  applied_operation_id: string | null;
  created_at: string;
  updated_at: string;
  content?: string;
}

export type ArtifactPageResult =
  | { kind: 'ok'; artifacts: AgentArtifactRow[]; nextCursor: string | null; hasMore: boolean }
  | Unauthorized
  | Failure;

export type ArtifactResult =
  | { kind: 'ok'; artifact: AgentArtifactRow }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export type ArtifactReviseResult =
  | { kind: 'ok'; artifact: AgentArtifactRow }
  /** Another editor (or another tab) got there first: re-read before retrying. */
  | { kind: 'conflict' }
  /** Discarded or applied work is history; it cannot be rewritten through a PATCH. */
  | { kind: 'not-editable' }
  | { kind: 'precondition-required' }
  | { kind: 'invalid'; code: string; message: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

function artifactOf(body: unknown): AgentArtifactRow | null {
  const row = body as Partial<AgentArtifactRow> | null;
  return row && typeof row.artifact_id === 'string' && typeof row.artifact_version === 'number'
    ? (row as AgentArtifactRow)
    : null;
}

export async function fetchArtifactPage(
  projectId: string,
  sessionId: string,
  page: { limit?: number; cursor?: string | null; kind?: string; status?: string } = {},
  signal?: AbortSignal,
): Promise<ArtifactPageResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts?${query(projectId, {
      limit: page.limit,
      cursor: page.cursor ?? undefined,
      kind: page.kind,
      status: page.status,
    })}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = (result.body ?? {}) as { artifacts?: unknown; next_cursor?: unknown; has_more?: unknown };
  if (!Array.isArray(body.artifacts)) return { kind: 'failed', detail: 'malformed artifact page' };
  return {
    kind: 'ok',
    artifacts: body.artifacts as AgentArtifactRow[],
    nextCursor: typeof body.next_cursor === 'string' ? body.next_cursor : null,
    hasMore: body.has_more === true,
  };
}

export async function fetchArtifact(
  projectId: string,
  sessionId: string,
  artifactId: string,
  signal?: AbortSignal,
): Promise<ArtifactResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}?${query(projectId)}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const artifact = artifactOf(result.body);
  return artifact ? { kind: 'ok', artifact } : { kind: 'failed', detail: 'malformed artifact' };
}

export async function fetchProjectArtifactPage(
  projectId: string,
  page: { limit?: number; cursor?: string | null } = {},
  signal?: AbortSignal,
): Promise<ArtifactPageResult> {
  const result = await send(
    'GET',
    `/api/agent/artifacts?${query(projectId, { limit: page.limit, cursor: page.cursor ?? undefined })}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = (result.body ?? {}) as { artifacts?: unknown; next_cursor?: unknown; has_more?: unknown };
  if (!Array.isArray(body.artifacts)) return { kind: 'failed', detail: 'malformed artifact page' };
  return {
    kind: 'ok',
    artifacts: body.artifacts as AgentArtifactRow[],
    nextCursor: typeof body.next_cursor === 'string' ? body.next_cursor : null,
    hasMore: body.has_more === true,
  };
}

export async function fetchProjectArtifact(
  projectId: string,
  artifactId: string,
  signal?: AbortSignal,
): Promise<ArtifactResult> {
  const result = await send(
    'GET',
    `/api/agent/artifacts/${encodeURIComponent(artifactId)}?${query(projectId)}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const artifact = artifactOf(result.body);
  return artifact ? { kind: 'ok', artifact } : { kind: 'failed', detail: 'malformed artifact' };
}

export async function reviseArtifact(
  projectId: string,
  sessionId: string,
  artifactId: string,
  patch: {
    expectedArtifactVersion: number;
    title?: string;
    content?: string;
    kind?: string;
    targetDocumentId?: string | null;
    targetChapterId?: string | null;
    baseFingerprint?: string | null;
    parentArtifactId?: string | null;
    status?: 'staged' | 'discarded';
  },
): Promise<ArtifactReviseResult> {
  const body: Record<string, unknown> = { expected_artifact_version: patch.expectedArtifactVersion };
  if (patch.title !== undefined) body.title = patch.title;
  if (patch.content !== undefined) body.content = patch.content;
  if (patch.kind !== undefined) body.kind = patch.kind;
  if (patch.targetDocumentId !== undefined) body.target_document_id = patch.targetDocumentId;
  if (patch.targetChapterId !== undefined) body.target_chapter_id = patch.targetChapterId;
  if (patch.baseFingerprint !== undefined) body.base_fingerprint = patch.baseFingerprint;
  if (patch.parentArtifactId !== undefined) body.parent_artifact_id = patch.parentArtifactId;
  if (patch.status !== undefined) body.status = patch.status;
  const result = await send(
    'PATCH',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}?${query(projectId)}`,
    { body },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok) {
    const artifact = artifactOf(result.body);
    return artifact ? { kind: 'ok', artifact } : { kind: 'failed', detail: 'malformed artifact' };
  }
  const { code, detail } = codes(result.body);
  if (result.response.status === 404) return { kind: 'not-found' };
  if (code === 'precondition_required') return { kind: 'precondition-required' };
  if (code === 'artifact_not_editable') return { kind: 'not-editable' };
  if (result.response.status === 409) return { kind: 'conflict' };
  if (result.response.status === 400) return { kind: 'invalid', code, message: detail };
  return { kind: 'failed', detail };
}

/**
 * What an apply attempt can come back as (C-AR-11). Every member is an answered
 * question, so none of them needs the transport-retry path.
 */
export type ArtifactApplyStatus =
  | 'applied'
  | 'already_applied'
  | 'not_staged'
  | 'stale_version'
  | 'incomplete'
  | 'awaiting_target'
  | 'integrity'
  | 'stale'
  | 'outcome_unknown'
  | 'target_missing'
  | 'bad_placement';

export type ArtifactApplyResult =
  /** The server answered — including a refusal. `kind: 'ok'` means "asked and told". */
  | {
      kind: 'ok';
      status: ArtifactApplyStatus;
      detail?: string;
      replayed?: boolean;
      operationId?: string | null;
      artifact?: AgentArtifactRow | null;
    }
  | { kind: 'precondition-required' }
  | { kind: 'invalid'; code: string; message: string }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

/** The documented answer set (C-AR-11 + C-AR-12). Anything else is not an answer. */
export const APPLY_STATUSES: readonly string[] = [
  'applied',
  'already_applied',
  'not_staged',
  'stale_version',
  'incomplete',
  'awaiting_target',
  'integrity',
  'stale',
  'outcome_unknown',
  'target_missing',
  'bad_placement',
];

/**
 * Ask the server to write this artifact's stored bytes to the document it is bound to.
 *
 * The request carries versions and one operation id — never the text. A caller that
 * sends the same `requestId` twice gets one write, so a lost answer is retried with the
 * id it was sent with, and only a fresh intent mints a new one.
 */
export async function applyArtifact(
  projectId: string,
  sessionId: string,
  artifactId: string,
  args: { artifactVersion: number; requestId: string; targetVersion?: string | null },
): Promise<ArtifactApplyResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}/apply?${query(projectId)}`,
    {
      body: {
        artifact_version: args.artifactVersion,
        request_id: args.requestId,
        target_version: args.targetVersion ?? null,
      },
    },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const { code, detail } = codes(result.body);
  if (code === 'precondition_required') return { kind: 'precondition-required' };
  const body = (result.body ?? {}) as Record<string, unknown>;
  if (typeof body.status === 'string') {
    if (APPLY_STATUSES.includes(body.status)) {
      return {
        kind: 'ok',
        status: body.status as ArtifactApplyStatus,
        detail: typeof body.detail === 'string' ? body.detail : '',
        replayed: body.replayed === true,
        operationId: typeof body.operation_id === 'string' ? body.operation_id : null,
        artifact: artifactOf(body.artifact),
      };
    }
    // A status the app does not know is not an answer: the caller must keep the
    // operation id, because the write behind it is unaccounted for.
    return { kind: 'failed', detail: `未认识的 apply 结果：${body.status}` };
  }
  if (result.response.status === 400) return { kind: 'invalid', code, message: detail };
  return { kind: 'failed', detail };
}

export type ArtifactPlacement = 'splice' | 'append' | 'replace';

export type ArtifactPreviewResult =
  /** The server computed exactly what an apply would write. */
  | { kind: 'ok'; status: 'ready'; placement: ArtifactPlacement; writtenText: string; targetVersion: string }
  /** The server answered that an apply would be refused, with its reason. */
  | { kind: 'ok'; status: ArtifactApplyStatus; detail: string }
  | { kind: 'precondition-required' }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

/**
 * Ask the server what an apply would write, without writing anything (C-AR-11).
 *
 * The placement rules live on the server because the same code has to honour them when it
 * writes: a client that re-implemented "splice the quoted passage" would eventually review
 * one thing and write another.
 */
export async function previewArtifactApply(
  projectId: string,
  sessionId: string,
  artifactId: string,
  args: { artifactVersion: number; targetVersion: string },
  signal?: AbortSignal,
): Promise<ArtifactPreviewResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}/apply-preview?${query(
      projectId,
      { artifact_version: args.artifactVersion, target_version: args.targetVersion },
    )}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const { code, detail } = codes(result.body);
  if (code === 'precondition_required') return { kind: 'precondition-required' };
  const body = (result.body ?? {}) as Record<string, unknown>;
  if (typeof body.status !== 'string') return { kind: 'failed', detail: detail || 'malformed apply preview' };
  if (body.status === 'ready') {
    const placement = body.placement;
    const written = body.written_text;
    if (placement !== 'splice' && placement !== 'append' && placement !== 'replace') {
      return { kind: 'failed', detail: `未认识的写入落点：${String(placement)}` };
    }
    if (typeof written !== 'string') return { kind: 'failed', detail: 'apply preview 缺少正文' };
    return {
      kind: 'ok',
      status: 'ready',
      placement,
      writtenText: written,
      targetVersion: typeof body.target_version === 'string' ? body.target_version : args.targetVersion,
    };
  }
  if (APPLY_STATUSES.includes(body.status)) {
    return {
      kind: 'ok',
      status: body.status as ArtifactApplyStatus,
      detail: typeof body.detail === 'string' ? body.detail : '',
    };
  }
  return { kind: 'failed', detail: `未认识的 apply 结果：${body.status}` };
}

export type StreamStatus = 'open' | 'closed' | 'retry' | 'unauthorized' | 'failed' | 'cursor-expired';

/**
 * One pass of the durable event stream.
 *
 * A fetch + manual parse, not `EventSource`: the backend labels every frame with
 * `event: <type>`, and an `EventSource` only delivers unnamed frames — a typed
 * listener list would silently drop any event type added later. Reconnects are the
 * store's job and always resume from the last sequence it saw.
 */
export async function streamAgentEvents(
  projectId: string,
  sessionId: string,
  handlers: {
    after: number;
    cursor?: string | null;
    onEvent: (event: AgentEventPayload) => void;
    onStatus: (status: StreamStatus, detail?: string) => void;
    signal?: AbortSignal;
  },
): Promise<void> {
  const url = `/api/agent/sessions/${encodeURIComponent(sessionId)}/events/stream?${query(projectId, {
    // Keep the numeric cursor for older diagnostics/instrumentation. The server
    // treats the opaque epoch-bound cursor as authoritative whenever it exists.
    after: handlers.after,
    cursor: handlers.cursor ?? undefined,
  })}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      headers: { accept: 'text/event-stream', 'x-agent-event-protocol': '1' },
      signal: handlers.signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') {
      handlers.onStatus('closed');
      return;
    }
    handlers.onStatus('retry', 'network');
    return;
  }
  if (response.status === 401 || response.status === 403) {
    handlers.onStatus('unauthorized');
    return;
  }
  if (response.status === 409) {
    const body = await response.json().catch(() => null);
    const { code, detail } = codes(body);
    if (code === 'event_cursor_expired') {
      handlers.onStatus('cursor-expired', detail);
      return;
    }
  }
  if (!response.ok || !response.body) {
    handlers.onStatus('failed', `http ${response.status}`);
    return;
  }

  handlers.onStatus('open');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        emit(frame, handlers.onEvent);
        boundary = buffer.indexOf('\n\n');
      }
    }
    // A server that closes without a trailing blank line still gets its last frame read.
    emit(buffer, handlers.onEvent);
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') {
      handlers.onStatus('closed');
      return;
    }
    handlers.onStatus('retry', 'stream dropped');
    return;
  }
  handlers.onStatus('closed');
}

function emit(frame: string, onEvent: (event: AgentEventPayload) => void) {
  const data: string[] = [];
  let cursor: string | undefined;
  for (const line of frame.split('\n')) {
    if (line === '' || line.startsWith(':')) continue;
    if (line.startsWith('id:')) cursor = line.slice(3).replace(/^ /, '');
    if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
  }
  if (!data.length) return;
  let parsed: unknown;
  try {
    parsed = JSON.parse(data.join('\n'));
  } catch {
    return;
  }
  const event = parsed as AgentEventPayload;
  if (typeof event?.sequence !== 'number' || typeof event?.type !== 'string') return;
  onEvent(cursor ? { ...event, cursor } : event);
}

export async function cancelChildRun(
  projectId: string,
  sessionId: string,
  turnId: string,
  childRunId: string,
): Promise<
  | { child: AgentChildRunView | null; changed: boolean }
  | { kind: 'failed'; detail: string }
> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/${encodeURIComponent(childRunId)}/cancel?${query(projectId)}`,
    { body: {} },
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as { child?: AgentChildRunView | null; changed?: unknown } | null;
  return { child: body?.child ?? null, changed: Boolean(body?.changed) };
}

export async function readChildResult(
  projectId: string,
  sessionId: string,
  turnId: string,
  childRunId: string,
  offset = 0,
  limit = 200_000,
): Promise<
  | {
      text: string;
      complete: boolean;
      next_offset: number | null;
      sha256: string;
      char_length: number;
    }
  | { kind: 'failed'; detail: string }
> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/${encodeURIComponent(childRunId)}/result?${query(projectId, { offset, limit })}`,
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as {
    text?: unknown;
    complete?: unknown;
    next_offset?: unknown;
    sha256?: unknown;
    char_length?: unknown;
  } | null;
  return {
    text: String(body?.text ?? ''),
    complete: Boolean(body?.complete),
    next_offset: typeof body?.next_offset === 'number' ? body.next_offset : null,
    sha256: String(body?.sha256 ?? ''),
    char_length: Number(body?.char_length ?? 0),
  };
}
