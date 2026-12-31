/**
 * 版本管理页的读侧：章节修订与蓝图版本。
 *
 * 正典检查点走 `services/history.ts`（提交、差异、恢复、标记都在那里）；
 * 这里只补两件它没有的：一章的修订链、以及单条修订的正文。
 */

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type Refused = { kind: 'refused'; message: string; code: string };
export type NotFound = { kind: 'not-found' };

export interface ChapterRevisionRow {
  id: string;
  chapter_id: string;
  content_hash: string;
  content_length: number;
  author: string;
  created_at: string;
}

export interface ChapterRevisionDetail extends ChapterRevisionRow {
  project_id?: string;
  base_revision_id?: string | null;
  content: string;
}

export type RevisionsResult =
  | { kind: 'ok'; revisions: ChapterRevisionRow[] }
  | Unauthorized
  | Failure;

export type RevisionResult =
  | { kind: 'ok'; revision: ChapterRevisionDetail }
  | NotFound
  | Unauthorized
  | Failure;

import { sendJson as send } from './httpClient';

const BASE = '/api/story/chapters';

function revisionOf(value: unknown): ChapterRevisionRow | null {
  const body = value as Record<string, unknown> | null;
  if (!body || typeof body.id !== 'string' || typeof body.chapter_id !== 'string') return null;
  return {
    id: body.id,
    chapter_id: body.chapter_id,
    content_hash: typeof body.content_hash === 'string' ? body.content_hash : '',
    content_length: typeof body.content_length === 'number' ? body.content_length : 0,
    author: typeof body.author === 'string' ? body.author : '',
    created_at: typeof body.created_at === 'string' ? body.created_at : '',
  };
}

export async function fetchChapterRevisions(
  projectId: string,
  chapterId: string,
): Promise<RevisionsResult> {
  const sent = await send(
    'GET',
    `${BASE}/${encodeURIComponent(chapterId)}/revisions?project_id=${encodeURIComponent(projectId)}`,
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return { kind: 'failed', detail: `HTTP ${sent.response.status}` };
  const body = sent.payload as { revisions?: unknown } | null;
  if (!Array.isArray(body?.revisions)) return { kind: 'failed', detail: 'malformed revision list' };
  const rows = body.revisions.map(revisionOf);
  if (rows.some((row) => row === null)) return { kind: 'failed', detail: 'malformed revision row' };
  return { kind: 'ok', revisions: rows as ChapterRevisionRow[] };
}

export async function fetchChapterRevision(
  projectId: string,
  chapterId: string,
  revisionId: string,
  signal?: AbortSignal,
): Promise<RevisionResult> {
  const sent = await send(
    'GET',
    `${BASE}/${encodeURIComponent(chapterId)}/revisions/${encodeURIComponent(revisionId)}`
      + `?project_id=${encodeURIComponent(projectId)}`,
    undefined, signal,
  );
  if ('kind' in sent) return sent;
  if (sent.response.status === 404) return { kind: 'not-found' };
  if (!sent.response.ok) return { kind: 'failed', detail: `HTTP ${sent.response.status}` };
  const body = (sent.payload as { revision?: Record<string, unknown> } | null)?.revision;
  const row = revisionOf(body);
  if (!row || row.id !== revisionId || row.chapter_id !== chapterId || body?.project_id !== projectId
    || typeof body.content !== 'string') return { kind: 'failed', detail: 'malformed revision' };
  return {
    kind: 'ok',
    revision: {
      ...row, project_id: body.project_id, content: body.content,
      base_revision_id: typeof body.base_revision_id === 'string' ? body.base_revision_id : null,
    },
  };
}

/* ── 待确认提案（版本管理页的收件箱） ─────────────────────────────────── */

export interface PendingProposal {
  id: string;
  scope_key: string;
  scope_kind: 'book' | 'chapter';
  scope_label: string;
  chapter_id: string | null;
  revision: number;
  origin: string;
  status: string;
  content_hash: string;
  base_content_hash: string;
  base_adopted_revision_id: string | null;
  source: { kind?: string; id?: string; hash?: string; session_id?: string | null } | null;
  freshness: { state: string; reason?: string };
  created_at: string;
  updated_at: string;
}

export interface CanonProposal {
  id: string;
  actor?: string;
  kind: string;
  status: string;
  source_revision: string;
  operation_id?: string;
  commit_message?: string;
  created_at: string;
  updated_at: string;
  payload: Record<string, unknown>;
  before?: Record<string, unknown>;
  after?: Record<string, unknown>;
  affected?: Record<string, unknown>;
  risks?: Array<{ code?: string; message?: string }>;
}

export type PendingProposalsResult =
  | { kind: 'ok'; proposals: PendingProposal[] }
  | Unauthorized
  | Failure;

export type CanonProposalsResult =
  | { kind: 'ok'; proposals: CanonProposal[] }
  | Unauthorized
  | Failure;

function proposalOf(value: unknown): PendingProposal | null {
  const body = value as Record<string, unknown> | null;
  if (!body || typeof body.id !== 'string' || typeof body.scope_key !== 'string') return null;
  const source = body.source as Record<string, unknown> | null;
  const freshness = body.freshness as Record<string, unknown> | null;
  return {
    id: body.id,
    scope_key: body.scope_key,
    scope_kind: body.scope_kind === 'chapter' ? 'chapter' : 'book',
    scope_label: typeof body.scope_label === 'string' ? body.scope_label : body.scope_key,
    chapter_id: typeof body.chapter_id === 'string' ? body.chapter_id : null,
    revision: typeof body.revision === 'number' ? body.revision : 0,
    origin: typeof body.origin === 'string' ? body.origin : '',
    status: typeof body.status === 'string' ? body.status : '',
    content_hash: typeof body.content_hash === 'string' ? body.content_hash : '',
    base_content_hash: typeof body.base_content_hash === 'string' ? body.base_content_hash : '',
    base_adopted_revision_id:
      typeof body.base_adopted_revision_id === 'string' ? body.base_adopted_revision_id : null,
    source: source
      ? {
          kind: typeof source.kind === 'string' ? source.kind : undefined,
          id: typeof source.id === 'string' ? source.id : undefined,
          hash: typeof source.hash === 'string' ? source.hash : undefined,
          session_id: typeof source.session_id === 'string' ? source.session_id : null,
        }
      : null,
    freshness: {
      state: typeof freshness?.state === 'string' ? freshness.state : 'unverifiable',
      reason: typeof freshness?.reason === 'string' ? freshness.reason : undefined,
    },
    created_at: typeof body.created_at === 'string' ? body.created_at : '',
    updated_at: typeof body.updated_at === 'string' ? body.updated_at : '',
  };
}

/** 跨 scope 的待处理蓝图提案。 */
export async function fetchPendingProposals(
  projectId: string,
  options: {scopeKey?: string; draftId?: string} = {},
): Promise<PendingProposalsResult> {
  const params = new URLSearchParams({ project_id: projectId, limit: '50' });
  if (options.scopeKey) params.set('scope_key', options.scopeKey);
  if (options.draftId) params.set('draft_id', options.draftId);
  const sent = await send(
    'GET',
    `/api/story/blueprints/proposals?${params}`,
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return { kind: 'failed', detail: `HTTP ${sent.response.status}` };
  const body = sent.payload as { project_id?: string; items?: unknown } | null;
  if (body?.project_id !== projectId || !Array.isArray(body.items)) return { kind: 'failed', detail: 'malformed proposal list' };
  const rows = body.items.map(proposalOf);
  if (rows.some(row => !row || row.status !== 'proposed' || (options.scopeKey && options.scopeKey !== row.scope_key)
    || (options.draftId && options.draftId !== row.id))) return { kind: 'failed', detail: 'malformed proposal row' };
  return { kind: 'ok', proposals: rows as PendingProposal[] };
}

/** 待处理的正典提案。它们没有自己的界面，收件箱是唯一能看到它们的地方。 */
export async function fetchPendingCanonProposals(
  projectId: string,
): Promise<CanonProposalsResult> {
  const sent = await send(
    'GET',
    `/api/story/proposals?status=pending&project_id=${encodeURIComponent(projectId)}`,
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return { kind: 'failed', detail: `HTTP ${sent.response.status}` };
  const body = sent.payload as { proposals?: unknown } | null;
  if (!Array.isArray(body?.proposals)) return { kind: 'failed', detail: 'malformed proposal list' };
  const rows = body.proposals
    .map((item) => {
      const row = item as Record<string, unknown> | null;
      if (!row || typeof row.id !== 'string' || typeof row.kind !== 'string'
        || (row.project_id !== undefined && row.project_id !== projectId)) return null;
      const mapped: CanonProposal = {
        id: row.id,
        kind: row.kind,
        status: typeof row.status === 'string' ? row.status : '',
        source_revision: typeof row.source_revision === 'string' ? row.source_revision : '',
        created_at: typeof row.created_at === 'string' ? row.created_at : '',
        updated_at: typeof row.updated_at === 'string' ? row.updated_at : '',
        payload:
          row.payload && typeof row.payload === 'object' && !Array.isArray(row.payload)
            ? (row.payload as Record<string, unknown>)
            : {},
      };
      if (typeof row.operation_id === 'string') mapped.operation_id = row.operation_id;
      if (typeof row.actor === 'string') mapped.actor = row.actor;
      if (typeof row.commit_message === 'string' && row.commit_message.trim()) {
        mapped.commit_message = row.commit_message.trim();
      }
      if (row.before && typeof row.before === 'object' && !Array.isArray(row.before)) {
        mapped.before = row.before as Record<string, unknown>;
      }
      if (row.after && typeof row.after === 'object' && !Array.isArray(row.after)) {
        mapped.after = row.after as Record<string, unknown>;
      }
      if (row.affected && typeof row.affected === 'object' && !Array.isArray(row.affected)) {
        mapped.affected = row.affected as Record<string, unknown>;
      }
      if (Array.isArray(row.risks)) {
        mapped.risks = row.risks
          .filter((entry): entry is Record<string, unknown> => Boolean(entry && typeof entry === 'object' && !Array.isArray(entry)))
          .map((entry) => ({
            ...(typeof entry.code === 'string' ? { code: entry.code } : {}),
            ...(typeof entry.message === 'string' ? { message: entry.message } : {}),
          }));
      }
      return mapped;
    })
    .filter((row): row is CanonProposal => row !== null);
  return { kind: 'ok', proposals: rows };
}
