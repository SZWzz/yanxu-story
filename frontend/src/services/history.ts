/**
 * Typed client for the story history face (T18「历史的工作面」，§10.1 链路的最后一步).
 *
 * A Story Commit is a snapshot of the **structured** canon — entities, relationships,
 * chapters and their revisions, facts, threads, proposals, narrative rows — not of the
 * Markdown files. `restoreCommit` therefore moves the structured state back and writes a
 * checkpoint of its own first; it does not rewrite any `.md` on disk. The UI has to say
 * that out loud, because "恢复上一版" otherwise reads like it undoes the text too.
 *
 * Rules shared with the other story services: every request carries `project_id`, a
 * response shape we do not recognise is a failure rather than an empty list, and a
 * refusal keeps the server's own reason.
 */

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
export type RestoreResult = { kind: 'ok'; commit: CommitRow; checkpoint: CommitRow | null } | Refused | NotFound | Unauthorized | Failure;
export type CreateResult = { kind: 'ok'; row: CommitRow } | Refused | NotFound | Unauthorized | Failure;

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

async function send(method: string, url: string, body?: unknown): Promise<
  { response: Response; payload: unknown } | Failure | Unauthorized
> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  return { response, payload };
}

const withProject = (projectId: string, extra = '') =>
  `${BASE}?project_id=${encodeURIComponent(projectId)}${extra}`;

function rowOf(value: unknown): CommitRow | null {
  const body = value as Record<string, unknown> | null;
  if (!body || typeof body.id !== 'string' || typeof body.project_id !== 'string') return null;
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
  if (rows.some((row) => row === null)) return { kind: 'failed', detail: 'malformed commit row' };
  return { kind: 'ok', commits: rows as CommitRow[] };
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
  if (!body || typeof body.base_commit_id !== 'string') return { kind: 'failed', detail: 'malformed diff' };
  const collections: CommitCollection[] = [];
  for (const name of DIFF_COLLECTIONS) {
    const entry = body[name] as Record<string, unknown> | undefined;
    if (!entry || !Array.isArray(entry.added) || !Array.isArray(entry.removed) || !Array.isArray(entry.changed)) {
      // A collection the server stopped answering with is a shape change, not an empty diff.
      return { kind: 'failed', detail: `diff 里认不出 ${name} 这一组` };
    }
    const ids = (list: unknown[]) =>
      list.map((item) => String((item as Record<string, unknown>)?.id ?? '')).filter(Boolean);
    const record = (value: unknown): Record<string, unknown> =>
      value && typeof value === 'object' && !Array.isArray(value)
        ? value as Record<string, unknown>
        : {};
    const itemsOf = (list: unknown[]): DiffItem[] =>
      list.map((item) => {
        const row = record(item);
        return { id: String(row.id ?? ''), ...row } as DiffItem;
      }).filter((item) => item.id);
    const changedItems: DiffItem[] = entry.changed.map((item) => {
      const row = record(item);
      return {
        id: String(row.id ?? ''),
        before: record(row.before),
        after: record(row.after),
      };
    }).filter((item) => item.id);
    collections.push({
      name,
      added: entry.added.length,
      removed: entry.removed.length,
      changed: entry.changed.length,
      sample: [...ids(entry.added), ...ids(entry.removed), ...ids(entry.changed)].slice(0, 3),
      items: {
        added: itemsOf(entry.added),
        removed: itemsOf(entry.removed),
        changed: changedItems,
      },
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
  const sent = await send('POST', withProject(projectId), { message });
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return refusal(sent.payload, sent.response.status);
  const row = rowOf(sent.payload);
  if (!row) return { kind: 'failed', detail: 'malformed commit row' };
  return { kind: 'ok', row };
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
  const sent = await send(
    'POST',
    `${BASE}/${encodeURIComponent(commitId)}/restore?project_id=${encodeURIComponent(projectId)}`,
    {},
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return refusal(sent.payload, sent.response.status);
  const body = sent.payload as Record<string, unknown> | null;
  const commit = rowOf(body?.commit);
  if (!commit || body?.restored_from !== commitId) {
    return { kind: 'failed', detail: '恢复的答复对不上要恢复的那一条，按没成功处理' };
  }
  return { kind: 'ok', commit, checkpoint: rowOf(body?.checkpoint) };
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
  if (rows.some((row) => row === null)) return { kind: 'failed', detail: 'malformed commit row' };
  const tags = Array.isArray(body?.tags)
    ? (body.tags as unknown[])
        .map((item) => {
          const row = item as Record<string, unknown> | null;
          if (!row || typeof row.name !== 'string' || typeof row.commit_id !== 'string') return null;
          return {
            name: row.name,
            commit_id: row.commit_id,
            created_at: typeof row.created_at === 'string' ? row.created_at : '',
          };
        })
        .filter((item): item is { name: string; commit_id: string; created_at: string } => item !== null)
    : [];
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
  | Refused
  | NotFound
  | Unauthorized
  | Failure;

export async function createCommitTag(
  projectId: string,
  commitId: string,
  name: string,
): Promise<TagResult> {
  const sent = await send(
    'POST',
    `${BASE}/${encodeURIComponent(commitId)}/tags?project_id=${encodeURIComponent(projectId)}`,
    { name },
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return refusal(sent.payload, sent.response.status);
  const tag = (sent.payload as { tag?: unknown } | null)?.tag as Record<string, unknown> | undefined;
  if (!tag || typeof tag.name !== 'string' || typeof tag.commit_id !== 'string') {
    return { kind: 'failed', detail: 'malformed tag' };
  }
  return { kind: 'ok', tag: { name: tag.name, commit_id: tag.commit_id } };
}

export async function deleteCommitTag(projectId: string, name: string): Promise<TagResult> {
  const sent = await send(
    'DELETE',
    `/api/story/commit-tags/${encodeURIComponent(name)}?project_id=${encodeURIComponent(projectId)}`,
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) return refusal(sent.payload, sent.response.status);
  return { kind: 'ok', tag: { name, commit_id: '' } };
}
