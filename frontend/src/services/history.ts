/**
 * Typed client for the story history face (T18「历史的工作面」，§10.1 链路的最后一步).
 *
 * A Story Commit is a snapshot of the **structured** canon — entities, relationships,
 * chapter metadata, facts, threads, adopted blueprints and narrative rows.
 * `restoreCommit` moves the structured state back and writes a
 * checkpoint of its own first; it does not rewrite any `.md` on disk. The UI has to say
 * that out loud, because "恢复上一版" otherwise reads like it undoes the text too.
 *
 * Rules shared with the other story services: every request carries `project_id`, a
 * response shape we do not recognise is a failure rather than an empty list, and a
 * refusal keeps the server's own reason.
 */

import { sendJson as send } from './httpClient';

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type Refused = { kind: 'refused'; message: string; code: string };
export type NotFound = { kind: 'not-found'; message: string; code: string };

export interface CommitRow {
  id: string;
  project_id: string;
  message: string;
  author: string;
  parent_id: string | null;
  created_at: string;
}

export interface DiffItem {
  id: string;
  before?: Record<string, unknown>;
  after?: Record<string, unknown>;
  [key: string]: unknown;
}

/** One collection in the server's diff. The list is fixed by `DIFF_COLLECTIONS` below. */
export interface CommitCollection {
  name: string;
  added: number;
  removed: number;
  changed: number;
  sample: string[];
  /** 具体条目：面板要能展开到字段级，而不是只给一个计数。 */
  items?: {
    added: DiffItem[];
    removed: DiffItem[];
    changed: DiffItem[];
  };
}

export interface CommitDiff {
  baseCommitId: string;
  targetCommitId: string | null;
  projectChanged: boolean;
  collections: CommitCollection[];
}

export type CommitsResult = { kind: 'ok'; commits: CommitRow[] } | Unauthorized | Failure;
export type DiffResult = { kind: 'ok'; diff: CommitDiff } | Refused | NotFound | Unauthorized | Failure;
type Unconfirmed = { kind: 'unknown'; detail: string };
export type RestoreResult = { kind: 'ok'; commit: CommitRow; checkpoint: CommitRow; skippedChapters: string[] } | Refused | NotFound | Unauthorized | Failure | Unconfirmed;
export type CreateResult = { kind: 'ok'; row: CommitRow } | Refused | NotFound | Unauthorized | Failure | Unconfirmed;

const BASE = '/api/story/commits';

/**
 * The collections `StoryStateStore.diff_commit` answers with. `tests/test_story_history_gates.py`
 * compares this list against the server's own return keys: the two sides drift otherwise,
 * and a dropped collection would read as "this commit changed nothing".
 */
export const DIFF_COLLECTIONS = [
  'entities',
  'relationships',
  'blueprint_heads',
  'entity_profiles',
  'material_preferences',
  'material_tags',
  'material_types',
  'material_bindings',
  'material_fields',
  'material_options',
  'material_field_bindings',
  'material_values',
  'material_templates',
  'story_entity_resources',
  'story_resource_deltas',
  'time_settings',
  'state_changes',
  'settlements',
  'chapters',
  'facts',
  'threads',
  'audits',
  'findings',
  'waivers',
  'proposal_meta',
  'jobs',
  'job_events',
  // K02 导航层级 / K03 位置与阶段 / K04 认知与披露：`StoryStateStore.diff_commit` 真会答的族
  'catalogs',
  'catalog_members',
  'positions',
  'position_edges',
  'relationship_episodes',
  'events',
  'thread_nodes',
  'cognitions',
  'disclosures',
  // DEC-007：作者点过的 POV 名单也是服务端会答的一族
  'visibility_grants',
  // V08：形象图的挂靠也是正典，恢复与差分都要看得见它。
  'assets',
  'card_sets',
  'story_cards',
  'narrative_runs',
  'draft_candidates',
  'setting_candidates',
  'delivery_artifacts',
] as const;

const withProject = (projectId: string, extra = '') =>
  `${BASE}?project_id=${encodeURIComponent(projectId)}${extra}`;

function rowOf(value: unknown): CommitRow | null {
  const body = value as Record<string, unknown> | null;
  if (!body || typeof body.id !== 'string' || !body.id.trim() || typeof body.project_id !== 'string') return null;
  return {
    id: body.id,
    project_id: body.project_id,
    message: typeof body.message === 'string' ? body.message : '',
    author: typeof body.author === 'string' ? body.author : '',
    parent_id: typeof body.parent_id === 'string' ? body.parent_id : null,
    created_at: typeof body.created_at === 'string' ? body.created_at : '',
  };
}

/**
 * `story_http_error` answers 400 with a bare string detail and the routes answer 404 the
 * same way. A missing row is a missing row whatever its wording is — reading it as a
 * refusal would let the panel say "the server won't allow this" about a commit that is gone.
 */
function refusal(payload: unknown, status: number): Refused | NotFound {
  const coded = (payload as { detail?: unknown } | null)?.detail as
    | { code?: string; message?: string }
    | string
    | undefined;
  const message =
    typeof coded === 'string'
      ? coded
      : typeof coded?.message === 'string'
        ? coded.message
        : `HTTP ${status}`;
  const code = typeof coded === 'object' && typeof coded?.code === 'string' ? coded.code : `http_${status}`;
  return { kind: status === 404 ? 'not-found' : 'refused', message, code };
}

export async function fetchCommits(projectId: string, limit = 50): Promise<CommitsResult> {
  const sent = await send('GET', withProject(projectId, `&limit=${limit}`));
  if ('kind' in sent) return sent;
  const body = sent.payload as { commits?: unknown } | null;
  if (!sent.response.ok) return { kind: 'failed', detail: refusalMessage(sent.payload, sent.response.status) };
  if (!Array.isArray(body?.commits)) return { kind: 'failed', detail: 'malformed commit list' };
  const rows = body.commits.map(rowOf);
  if (rows.some((row) => row?.project_id !== projectId)) return { kind: 'failed', detail: 'malformed commit row' };
  return { kind: 'ok', commits: rows as CommitRow[] };
}

function isDiffRecord(value: unknown, projectId: string): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && (!('project_id' in value) || value.project_id === projectId);
}

function isDiffItem(value: unknown, projectId: string): value is DiffItem {
  return isDiffRecord(value, projectId) && typeof value.id === 'string' && !!value.id.trim();
}

function isChangedItem(value: unknown, projectId: string): value is DiffItem {
  if (!isDiffItem(value, projectId)) return false;
  return [value.before, value.after].every(row =>
    isDiffRecord(row, projectId) && (row.id === undefined || row.id === value.id));
}

export async function fetchCommitDiff(
  projectId: string,
  commitId: string,
  targetCommitId?: string,
): Promise<DiffResult> {
  const target = targetCommitId
    ? `&target_commit_id=${encodeURIComponent(targetCommitId)}`
    : '';
  const sent = await send(
    'GET',
    `${BASE}/${encodeURIComponent(commitId)}/diff?project_id=${encodeURIComponent(projectId)}${target}`,
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return refusal(sent.payload, sent.response.status);
  const body = sent.payload as Record<string, unknown> | null;
  if (!body || body.project_id !== projectId || body.base_commit_id !== commitId
    || body.target_commit_id !== (targetCommitId ?? null) || typeof body.project_changed !== 'boolean') {
    return { kind: 'failed', detail: '返回的版本差异与所选作品或版本不一致。' };
  }
  const collections: CommitCollection[] = [];
  for (const name of DIFF_COLLECTIONS) {
    const entry = body[name] as Record<string, unknown> | undefined;
    if (!entry || !Array.isArray(entry.added) || !Array.isArray(entry.removed) || !Array.isArray(entry.changed)) {
      // A collection the server stopped answering with is a shape change, not an empty diff.
      return { kind: 'failed', detail: `diff 里认不出 ${name} 这一组` };
    }
    const { added, removed, changed } = entry;
    if (!added.every(item => isDiffItem(item, projectId)) || !removed.every(item => isDiffItem(item, projectId))
      || !changed.every(item => isChangedItem(item, projectId))) {
      return { kind: 'failed', detail: '版本差异中的资料无法核对。' };
    }
    const ids = [...added, ...removed, ...changed].map(item => item.id);
    if (new Set(ids).size !== ids.length) return { kind: 'failed', detail: '同一条资料出现了多次，请重新比较。' };
    collections.push({
      name,
      added: added.length,
      removed: removed.length,
      changed: changed.length,
      sample: ids.slice(0, 3),
      items: { added, removed, changed },
    });
  }
  return {
    kind: 'ok',
    diff: {
      baseCommitId: body.base_commit_id,
      targetCommitId: typeof body.target_commit_id === 'string' ? body.target_commit_id : null,
      projectChanged: body.project_changed === true,
      collections,
    },
  };
}

/**
 * Snapshot the structured canon as it stands. Commits are otherwise made by the server on
 * an approved canon write; this is the author's own "存一版", and the row that comes back is
 * the server's — the panel does not guess an id.
 */
export async function createCommit(projectId: string, message: string): Promise<CreateResult> {
  const sent = await writeVersion(withProject(projectId), { message });
  if ('kind' in sent) return sent;
  const row = rowOf(sent.payload);
  if (row?.project_id !== projectId || row.message !== message.trim()) {
    return { kind: 'unknown', detail: '未收到匹配的设定版本。' };
  }
  return { kind: 'ok', row };
}

async function writeVersion(url: string, body: Record<string, string> | null) {
  const sent = body === null ? await send('DELETE', url) : await send('POST', url, body);
  if ('kind' in sent) return sent.kind === 'failed' ? { kind: 'unknown' as const, detail: sent.detail } : sent;
  if (sent.response.ok) return sent;
  const status = sent.response.status;
  if (status >= 500 || status === 408) return { kind: 'unknown' as const, detail: refusalMessage(sent.payload, status) };
  return refusal(sent.payload, status);
}

function refusalMessage(payload: unknown, status: number): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const coded = detail as { message?: string } | null;
  return typeof coded?.message === 'string' ? coded.message : `HTTP ${status}`;
}

/**
 * Restore the structured canon to a commit. The server writes a checkpoint of its own
 * first, then publishes a `Restore …` commit, and answers
 * `{restored_from, checkpoint, commit}` — it does not touch any Markdown file.
 */
export async function restoreCommit(projectId: string, commitId: string): Promise<RestoreResult> {
  const sent = await writeVersion(
    `${BASE}/${encodeURIComponent(commitId)}/restore?project_id=${encodeURIComponent(projectId)}`,
    {},
  );
  if ('kind' in sent) return sent;
  const body = sent.payload as Record<string, unknown> | null;
  const commit = rowOf(body?.commit);
  const checkpoint = rowOf(body?.checkpoint);
  const skipped = body?.skipped_chapters ?? [];
  if (commit?.project_id !== projectId || checkpoint?.project_id !== projectId || body?.restored_from !== commitId
    || new Set([commit.id, checkpoint.id, commitId]).size !== 3
    || !Array.isArray(skipped) || !skipped.every(value => typeof value === 'string' && value.trim())) {
    return { kind: 'unknown', detail: '未收到匹配的恢复记录。' };
  }
  return { kind: 'ok', commit, checkpoint, skippedChapters: skipped };
}

export interface CommitPage {
  commits: CommitRow[];
  nextCursor: string | null;
  hasMore: boolean;
  tags: { name: string; commit_id: string; created_at: string }[];
}

export type CommitPageResult = { kind: 'ok'; page: CommitPage } | Unauthorized | Failure;

/** One page of commits with the project's tags. The timeline walks this with `nextCursor`. */
export async function fetchCommitPage(
  projectId: string,
  options: { limit?: number; cursor?: string | null } = {},
): Promise<CommitPageResult> {
  const limit = options.limit ?? 50;
  const cursor = options.cursor ? `&cursor=${encodeURIComponent(options.cursor)}` : '';
  const sent = await send('GET', withProject(projectId, `&limit=${limit}${cursor}`));
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return { kind: 'failed', detail: refusalMessage(sent.payload, sent.response.status) };
  const body = sent.payload as Record<string, unknown> | null;
  if (!Array.isArray(body?.commits)) return { kind: 'failed', detail: 'malformed commit list' };
  const rows = body.commits.map(rowOf);
  if (rows.some((row) => row?.project_id !== projectId)) return { kind: 'failed', detail: 'malformed commit row' };
  const tags: CommitPage['tags'] = [];
  const names = new Set<string>();
  const rawTags = body.tags === undefined ? [] : body.tags;
  if (!Array.isArray(rawTags)) return { kind: 'failed', detail: '无法核对版本标记。' };
  for (const tag of rawTags) {
    if (!tag || typeof tag.name !== 'string' || !tag.name.trim() || names.has(tag.name)
      || typeof tag.commit_id !== 'string' || !tag.commit_id.trim()
      || (tag.project_id !== undefined && tag.project_id !== projectId)) {
      return { kind: 'failed', detail: '无法核对版本标记。' };
    }
    names.add(tag.name);
    tags.push({ name: tag.name, commit_id: tag.commit_id, created_at: typeof tag.created_at === 'string' ? tag.created_at : '' });
  }
  return {
    kind: 'ok',
    page: {
      commits: rows as CommitRow[],
      nextCursor: typeof body?.next_cursor === 'string' ? body.next_cursor : null,
      hasMore: body?.has_more === true,
      tags,
    },
  };
}

export type TagResult =
  | { kind: 'ok'; tag: { name: string; commit_id: string } }
  | Unconfirmed
  | Refused
  | NotFound
  | Unauthorized
  | Failure;

export async function createCommitTag(
  projectId: string,
  commitId: string,
  name: string,
  expectedCommitId = '',
): Promise<TagResult> {
  const sent = await writeVersion(
    `${BASE}/${encodeURIComponent(commitId)}/tags?project_id=${encodeURIComponent(projectId)}`,
    { name, expected_commit_id: expectedCommitId },
  );
  if ('kind' in sent) return sent;
  const tag = (sent.payload as { tag?: unknown } | null)?.tag as Record<string, unknown> | undefined;
  if (!tag || tag.name !== name || tag.commit_id !== commitId
    || (tag.project_id !== undefined && tag.project_id !== projectId)) {
    return { kind: 'unknown', detail: '未收到匹配的版本标记。' };
  }
  return { kind: 'ok', tag: { name: tag.name, commit_id: tag.commit_id } };
}

export async function deleteCommitTag(projectId: string, name: string, commitId: string): Promise<TagResult> {
  const query = new URLSearchParams({ project_id: projectId, name, expected_commit_id: commitId });
  const sent = await writeVersion(`/api/story/commit-tags?${query}`, null);
  if ('kind' in sent) return sent;
  const receipt = sent.payload as Record<string, unknown> | null;
  if (receipt?.name !== name || receipt.deleted !== true
    || (receipt.project_id !== undefined && receipt.project_id !== projectId)) {
    return { kind: 'unknown', detail: '未收到匹配的标记删除记录。' };
  }
  return { kind: 'ok', tag: { name, commit_id: '' } };
}
