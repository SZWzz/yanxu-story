import type { Failure, Unauthorized } from '../httpClient';
import { codes, isFailure, isUnauthorized, query, send, type AgentSendResult } from './transport';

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

export function artifactOf(body: unknown): AgentArtifactRow | null {
  const row = body as Partial<AgentArtifactRow> | null;
  return row && typeof row.artifact_id === 'string' && typeof row.artifact_version === 'number'
    ? (row as AgentArtifactRow)
    : null;
}

function artifactPageResult(result: AgentSendResult): ArtifactPageResult {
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
  return artifactPageResult(result);
}

function artifactResult(result: AgentSendResult): ArtifactResult {
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const artifact = artifactOf(result.body);
  return artifact ? { kind: 'ok', artifact } : { kind: 'failed', detail: 'malformed artifact' };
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
  return artifactResult(result);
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
  return artifactPageResult(result);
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
  return artifactResult(result);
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
  args: { artifactVersion: number; requestId: string; targetVersion?: string | null; replacementHash?: string },
): Promise<ArtifactApplyResult> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}/apply?${query(projectId)}`,
    {
      body: {
        artifact_version: args.artifactVersion,
        request_id: args.requestId,
        target_version: args.targetVersion ?? null,
        ...(args.replacementHash ? { replacement_hash: args.replacementHash } : {}),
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

export async function stageArtifactDraft(
  projectId: string,
  sessionId: string,
  artifactId: string,
  artifactVersion: number,
): Promise<{ kind: 'ok'; candidateId: string } | Unauthorized | Failure> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}/stage-draft?${query(projectId)}`,
    { body: { artifact_version: artifactVersion } },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  const body = result.body as { id?: unknown; status?: unknown } | null;
  if (result.response.ok && typeof body?.id === 'string' && body.id && body.status === 'staged') {
    return { kind: 'ok', candidateId: body.id };
  }
  return { kind: 'failed', detail: codes(result.body).detail || '这份成果无法再存为候选，请核对当前版本。' };
}

export type ArtifactPlacement = 'splice' | 'append' | 'replace';

export type ArtifactPreviewResult =
  /** The server computed exactly what an apply would write. */
  | {
      kind: 'ok'; status: 'ready'; placement: ArtifactPlacement; writtenText: string; targetVersion: string;
      replacementHash?: string; reviewContent?: string;
    }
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
      ...(typeof body.replacement_hash === 'string' ? { replacementHash: body.replacement_hash } : {}),
      ...(typeof body.review_content === 'string' ? { reviewContent: body.review_content } : {}),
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
