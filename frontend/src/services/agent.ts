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
  AgentUsageSummary,
} from '../domain/agentStream';

import type { Failure, Unauthorized } from './httpClient';
import { AGENT_REQUEST_TIMEOUT_MS, codes, isFailure, isUnauthorized, query, send } from './agent/transport';
import type { AgentSkillArchiveAttachment, AgentSkillReference } from './agent/context';
import { artifactOf, type AgentArtifactRow } from './agent/artifacts';

// Preserve a single public import path for the workspace and its test doubles.
export type { Failure, Unauthorized };
export * from './agent/context';
export * from './agent/timeline';
export * from './agent/collaboration';
export {
  APPLY_STATUSES, applyArtifact, fetchArtifact, fetchArtifactPage, fetchProjectArtifact,
  fetchProjectArtifactPage, previewArtifactApply, reviseArtifact, stageArtifactDraft,
  type AgentArtifactRow, type ArtifactApplyResult, type ArtifactApplyStatus,
  type ArtifactPageResult, type ArtifactPlacement, type ArtifactPreviewResult,
  type ArtifactResult, type ArtifactReviseResult,
} from './agent/artifacts';

export interface AgentSessionRow {
  id: string;
  project_id: string;
  agent_id: string;
  chapter_id: string | null;
  title: string;
  context: Record<string, unknown>;
  authorization_mode: 'ask' | 'auto' | 'full';
  team_collaboration_enabled?: boolean;
  team_collaboration_source?: 'none' | 'author' | 'agent';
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

export type AuthorizationMode = 'ask' | 'auto' | 'full';

/**
 * G1（作者裁定：后端补字段）：这一格真正在等什么，来自会话里**最新那一笔**回合的耐久状态。
 * `null` / 缺失 = 不用再管。授权模式不是待办，所以它不在这里出现。
 */
export type SessionAttention = 'waiting' | 'queued' | 'running' | 'unknown' | 'failed';

/**
 * The task the author picked for this message. `''` means "no task type" — a plain answer,
 * whose artifact binds nothing and applies nowhere. Named workflows describe the next
 * task; some create reviewable artifacts while others guide proposal-only work.
 */
export type AgentWorkflow = '' | 'continue_chapter' | 'rewrite_selection' | 'continuity_check' | 'canon_completion';
export type ArchiveFilter = 'active' | 'archived' | 'all';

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
  if (!Array.isArray(rows)) return { kind: 'failed', detail: '保存记录不完整，请先核对结果' };
  if (rows.some((row) => typeof (row as AgentOperationRow | null)?.operation_id !== 'string')) {
    // A row with no id cannot be reconciled and cannot be named. Reading that as an
    // empty list would tell the author nothing was registered when something was.
    return { kind: 'failed', detail: '有一条修改记录无法核对' };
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
    return { kind: 'failed', detail: '操作结果不完整，请稍后再核对' };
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
