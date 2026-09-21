/**
 * Typed client for the agent memory face (T18 第 3 步).
 *
 * The one thing this module must not blur: a long-term memory is a **candidate** until the
 * author activates it. `proposeLongTerm` returns a candidate row, `activateLongTerm` is the
 * only thing that makes it active, and both carry `expected_revision` so a stale view
 * cannot overwrite what the author changed in another window. `forget` is a soft forget —
 * the row stays addressable, the agent stops reading it.
 */

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type Refused = { kind: 'refused'; message: string; code: string };
export type NotFound = { kind: 'not-found' };

export interface MemoryRow {
  id: string;
  kind: string;
  title: string;
  summary: string;
  content: string;
  status: string;
  confidence: number | null;
  revision: number;
  updated_at: string;
  path?: string;
}

export interface MemoryFace {
  projectId: string;
  profile: { status?: string; path?: string; revision?: number; content?: string } | null;
  shortTerm: { content?: string; revision?: number; path?: string; status?: string } | null;
  active: MemoryRow[];
  candidates: MemoryRow[];
}

export type FaceResult = { kind: 'ok'; face: MemoryFace } | Unauthorized | Failure;
export type RowResult = { kind: 'ok'; row: MemoryRow } | Refused | NotFound | Unauthorized | Failure;

const BASE = '/api/agent/memory';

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

function isTransport(value: unknown): value is Failure | Unauthorized {
  return (
    typeof value === 'object' &&
    value !== null &&
    ((value as Failure).kind === 'failed' || (value as Unauthorized).kind === 'unauthorized')
  );
}

const withProject = (projectId: string, extra = '') =>
  `${BASE}?project_id=${encodeURIComponent(projectId)}${extra}`;

function rowOf(value: unknown): MemoryRow | null {
  const body = value as Record<string, unknown> | null;
  if (!body || typeof body.id !== 'string') return null;
  return {
    id: body.id,
    kind: typeof body.kind === 'string' ? body.kind : '',
    title: typeof body.title === 'string' ? body.title : '',
    summary: typeof body.summary === 'string' ? body.summary : '',
    content: typeof body.content === 'string' ? body.content : '',
    status: typeof body.status === 'string' ? body.status : 'candidate',
    confidence: typeof body.confidence === 'number' ? body.confidence : null,
    revision: typeof body.revision === 'number' ? body.revision : 0,
    updated_at: typeof body.updated_at === 'string' ? body.updated_at : '',
    path: typeof body.path === 'string' ? body.path : undefined,
  };
}

function refusal(result: { response: Response; payload: unknown }): Refused | NotFound {
  const body = result.payload as { detail?: { code?: unknown; message?: unknown } | string } | null;
  const detail = body?.detail;
  const code =
    typeof detail === 'object' && detail !== null && typeof detail.code === 'string'
      ? detail.code
      : 'memory_rejected';
  const message =
    typeof detail === 'string'
      ? detail
      : typeof detail === 'object' && detail !== null && typeof detail.message === 'string'
        ? detail.message
        : 'memory request rejected';
  // A missing row is its own answer regardless of how the backend phrased the detail:
  // the panel must be able to say "这条已经不在了" instead of "作者你说的不对".
  if (result.response.status === 404) return { kind: 'not-found' };
  return { kind: 'refused', code, message };
}

export async function fetchMemoryFace(projectId: string, query = ''): Promise<FaceResult> {
  const extra = query ? `&query=${encodeURIComponent(query)}&limit=50` : '&limit=50';
  const result = await send('GET', withProject(projectId, extra));
  if (isTransport(result)) return result;
  const body = (result.payload ?? {}) as Record<string, unknown>;
  if (!Array.isArray(body.memories) || !Array.isArray(body.candidates)) {
    return { kind: 'failed', detail: 'memory 响应形状不认识' };
  }
  const rowsOfList = (list: unknown[]) => list.map(rowOf).filter((row): row is MemoryRow => row !== null);
  return {
    kind: 'ok',
    face: {
      projectId: typeof body.project_id === 'string' ? body.project_id : projectId,
      profile: (body.agent as MemoryFace['profile']) ?? null,
      shortTerm: (body.short_term as MemoryFace['shortTerm']) ?? null,
      // `memories` is what the agent actually reads (active), `candidates` waits for the
      // author. The two lists are the server's own status split; the UI never merges them.
      active: rowsOfList(body.memories as unknown[]),
      candidates: rowsOfList(body.candidates as unknown[]),
    },
  };
}

export async function proposeLongTerm(
  projectId: string,
  args: { kind: string; content: string; title?: string; summary?: string; confidence?: number },
): Promise<RowResult> {
  const result = await send('POST', `${BASE}/long-term?project_id=${encodeURIComponent(projectId)}`, {
    kind: args.kind,
    content: args.content,
    title: args.title ?? '',
    summary: args.summary ?? '',
    ...(args.confidence === undefined ? {} : { confidence: args.confidence }),
  });
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return refusal(result);
  const row = rowOf((result.payload as { memory?: unknown } | null)?.memory);
  if (!row) return { kind: 'failed', detail: 'memory 响应缺少 id' };
  return { kind: 'ok', row };
}

export async function activateLongTerm(projectId: string, memoryId: string, expectedRevision: number): Promise<RowResult> {
  const result = await send('POST', `${BASE}/${encodeURIComponent(memoryId)}/activate?project_id=${encodeURIComponent(projectId)}`, {
    expected_revision: expectedRevision,
  });
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return refusal(result);
  const row = rowOf((result.payload as { memory?: unknown } | null)?.memory);
  if (!row) return { kind: 'failed', detail: 'memory 响应缺少 id' };
  return { kind: 'ok', row };
}

export async function forgetLongTerm(projectId: string, memoryId: string, expectedRevision: number): Promise<RowResult> {
  const result = await send('DELETE', `${BASE}/${encodeURIComponent(memoryId)}?project_id=${encodeURIComponent(projectId)}`, {
    expected_revision: expectedRevision,
  });
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return refusal(result);
  const row = rowOf((result.payload as { memory?: unknown } | null)?.memory);
  if (!row) return { kind: 'failed', detail: 'memory 响应缺少 id' };
  return { kind: 'ok', row };
}

export async function replaceShortTerm(
  projectId: string,
  content: string,
  expectedRevision: number | null,
): Promise<RowResult> {
  const result = await send('POST', `${BASE}/short-term?project_id=${encodeURIComponent(projectId)}`, {
    content,
    ...(expectedRevision === null ? {} : { expected_revision: expectedRevision }),
  });
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return refusal(result);
  const row = rowOf((result.payload as { memory?: unknown } | null)?.memory);
  if (!row) return { kind: 'failed', detail: 'memory 响应缺少 id' };
  return { kind: 'ok', row };
}
