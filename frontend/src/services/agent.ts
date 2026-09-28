/**
 * Typed client for the Agent session surface (T14).
 *
 * Two rules: field names come back exactly as the backend writes them (only the
 * store renames), and every state the author can act on is its own result kind —
 * `unauthorized`, `not-found`, `running`, `request-conflict` are different sentences
 * in the UI and must not collapse into one generic failure.
 */

import type { AgentEventPayload, TimelineBody } from '../domain/agentStream';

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
  pending_interaction?: Record<string, unknown> | null;
}

export interface AgentContextPreview {
  project_id: string;
  session_id: string;
  chapter_id: string;
  scene: string;
  scope: string;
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
  pins: { resolved: string[]; refused: Array<{ source_id: string; reason: string }> };
}

export type AgentContextPreviewResult =
  | { kind: 'ok'; preview: AgentContextPreview }
  | { kind: 'not-found' }
  | { kind: 'refused'; message: string }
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
 * whose artifact binds nothing and applies nowhere. The three named tasks produce three
 * different reviewable objects, so this is not a cosmetic label.
 */
export type AgentWorkflow = '' | 'continue_chapter' | 'rewrite_selection' | 'continuity_check';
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

export type TurnResult = { kind: 'ok'; turn: AgentTurnRow } | { kind: 'not-found' } | Unauthorized | Failure;

export type SendResult =
  | { kind: 'accepted'; created: boolean; session: AgentSessionRow; turn: AgentTurnRow }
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
  init: { body?: unknown; signal?: AbortSignal } = {},
): Promise<{ response: Response; body: unknown } | Failure | Unauthorized> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: init.body === undefined ? undefined : { 'content-type': 'application/json' },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: init.signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const body: unknown = await response.json().catch(() => null);
  return { response, body };
}

function isFailure(value: unknown): value is Failure {
  return typeof value === 'object' && value !== null && (value as Failure).kind === 'failed';
}
function isUnauthorized(value: unknown): value is Unauthorized {
  return typeof value === 'object' && value !== null && (value as Unauthorized).kind === 'unauthorized';
}

function sessionOf(body: unknown): AgentSessionRow | null {
  if (!body || typeof body !== 'object') return null;
  const row = body as Partial<AgentSessionRow>;
  return typeof row.id === 'string' && typeof row.updated_at === 'string' ? (row as AgentSessionRow) : null;
}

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
  args: { title?: string; chapterId?: string | null; authorizationMode?: AuthorizationMode },
): Promise<SessionResult> {
  const result = await send('POST', `/api/agent/sessions?${query(projectId)}`, {
    body: {
      title: args.title ?? '',
      ...(args.chapterId ? { chapter_id: args.chapterId } : {}),
      ...(args.authorizationMode ? { authorization_mode: args.authorizationMode } : {}),
    },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const session = sessionOf(result.body);
  return session ? { kind: 'ok', session } : { kind: 'failed', detail: 'malformed session payload' };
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
    context?: Record<string, unknown>;
    /** One of the three delivered novel tasks; omitted for a plain answer. */
    workflow?: AgentWorkflow;
    signal?: AbortSignal;
  },
): Promise<SendResult> {
  const body: Record<string, unknown> = { request_id: args.requestId, content: args.content };
  if (args.chapterId) body.chapter_id = args.chapterId;
  if (args.context && Object.keys(args.context).length) body.context = args.context;
  // Only the three real task names go on the wire; the empty choice stays absent so the
  // server's own default is what applies.
  if (args.workflow) body.workflow = args.workflow;
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(args.sessionId)}/messages?${query(projectId)}`,
    { body, signal: args.signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok || result.response.status === 202) {
    const payload = (result.body ?? {}) as { created?: unknown; session?: unknown; turn?: unknown };
    const session = sessionOf(payload.session);
    const turn = payload.turn as AgentTurnRow | undefined;
    if (!session || !turn?.id) return { kind: 'failed', detail: 'malformed submission payload' };
    return { kind: 'accepted', created: payload.created === true, session, turn };
  }
  const { detail } = codes(result.body);
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) {
    const code = codes(result.body).code;
    return code === 'context_preview_stale' || code === 'context_preview_required'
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
    { body: { context } },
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

async function turnAction(
  method: 'cancel' | 'retry',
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
    { body: method === 'retry' ? {} : undefined },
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

/**
 * One step the model asked the host to take on a turn — the durable ledger row behind
 * `outcome_unknown`. `status` stays the server's own word: `outcome_unknown` is the only
 * state a reconcile may start from, and folding it into `failed` would let a write that
 * may have landed read as a harmless no-op.
 */
export interface AgentOperationPreview {
  operation?: string;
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
  args: { sessionId: string; turnId: string; operationId: string; decision: ReconcileDecision },
): Promise<ReconcileResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(args.sessionId)}/turns/${encodeURIComponent(args.turnId)}/operations/${encodeURIComponent(args.operationId)}/reconcile?${query(projectId)}`,
    // Only the verdict the author picked. Target, bytes and hashes all live server-side;
    // sending them would let the browser assert its own evidence.
    { body: { decision: args.decision } },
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
  args: { sessionId: string; turnId: string; decision: 'approve' | 'reject'; answer?: string },
): Promise<TurnResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(args.sessionId)}/turns/${encodeURIComponent(args.turnId)}/interaction?${query(projectId)}`,
    {
      body: {
        approved: args.decision === 'approve',
        decision: args.decision,
        ...(args.answer !== undefined ? { answer: args.answer } : {}),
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
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}?${query(projectId, {
      after: after === undefined ? undefined : after,
    })}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as TimelineBody | null;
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
  kind: string;
  title: string;
  artifact_version: number;
  target_document_id: string | null;
  target_chapter_id: string | null;
  base_fingerprint: string | null;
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

export type StreamStatus = 'open' | 'closed' | 'retry' | 'unauthorized' | 'failed';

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
    onEvent: (event: AgentEventPayload) => void;
    onStatus: (status: StreamStatus, detail?: string) => void;
    signal?: AbortSignal;
  },
): Promise<void> {
  const url = `/api/agent/sessions/${encodeURIComponent(sessionId)}/events/stream?${query(projectId, {
    after: handlers.after,
  })}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      headers: { accept: 'text/event-stream' },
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
  for (const line of frame.split('\n')) {
    if (line === '' || line.startsWith(':')) continue;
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
  onEvent(event);
}
