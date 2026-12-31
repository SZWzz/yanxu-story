import type { Failure, Unauthorized } from '../httpClient';
import { AGENT_REQUEST_TIMEOUT_MS, codes, isFailure, isUnauthorized, query, send, type AgentSendResult } from './transport';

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
  | { kind: 'ok'; items: AgentSkillDescriptor[]; hasMore: boolean; proseReviewers?: string[] }
  | Unauthorized
  | Failure
  | { kind: 'not-found' };

export type AgentContextSuggestionsResult =
  | { kind: 'ok'; items: AgentContextSuggestion[]; hasMore: boolean }
  | Unauthorized
  | Failure;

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
    prose_reviewers?: unknown;
  } | null;
  const reviewers = payload?.prose_reviewers;
  if (
    !payload || payload.project_id !== projectId || payload.session_id !== sessionId ||
    !Array.isArray(payload.items) || typeof payload.has_more !== 'boolean' || payload.items.length > 50 ||
    (reviewers !== undefined && (!Array.isArray(reviewers) || reviewers.length > 50 ||
      !reviewers.every(id => typeof id === 'string' && id.length <= 80)))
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
  return { kind: 'ok', items, hasMore: payload.has_more, ...(reviewers && { proseReviewers: reviewers }) };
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
