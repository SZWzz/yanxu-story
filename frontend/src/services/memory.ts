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
export type Refused = { kind: 'refused'; message: string; code: string; detail?: Record<string, unknown> };
export type NotFound = { kind: 'not-found' };

export interface LayerEntry {
  id: string;
  text: string;
  created_at: string;
  updated_at: string;
}

/**
 * One always-on layer: the account's voice/preference list, or this book's working notes.
 *
 * These are not retrieved and not ranked — they are injected whole on every turn, so the
 * panel's job is to keep them short enough to stay useful. `used_chars`/`max_chars` is the
 * only budget the author has to watch.
 */
export interface MemoryLayerAudit {
  stale: string[];
  duplicates: string[][];
  stale_after_days: number;
}

export interface MemoryLayer {
  layer: string;
  revision: number;
  used_chars: number;
  max_chars: number;
  entries: LayerEntry[];
  audit: MemoryLayerAudit;
}

export type LayerName = 'author' | 'project';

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
  layers: { author: MemoryLayer; project: MemoryLayer };
}

export type FaceResult = { kind: 'ok'; face: MemoryFace } | Unauthorized | Failure;
export type RowResult = { kind: 'ok'; row: MemoryRow } | Refused | NotFound | Unauthorized | Failure;
export type LayerResult = { kind: 'ok'; layer: MemoryLayer } | Refused | NotFound | Unauthorized | Failure;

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
  // Only the capacity refusal carries a payload the panel renders (the current list and
  // its usage).  Keeping every other refusal to `{code, message}` keeps that shape stable.
  const payload =
    code === 'over_capacity' && typeof detail === 'object' && detail !== null
      ? { detail: detail as Record<string, unknown> }
      : {};
  return { kind: 'refused', code, message, ...payload };
}

function layerOf(value: unknown): MemoryLayer {
  const body = value as Record<string, unknown> | null;
  const raw = Array.isArray(body?.entries) ? (body?.entries as unknown[]) : [];
  return {
    layer: typeof body?.layer === 'string' ? body.layer : '',
    revision: typeof body?.revision === 'number' ? body.revision : 0,
    used_chars: typeof body?.used_chars === 'number' ? body.used_chars : 0,
    max_chars: typeof body?.max_chars === 'number' ? body.max_chars : 0,
    entries: raw
      .map((item) => {
        const row = item as Record<string, unknown> | null;
        if (!row || typeof row.id !== 'string') return null;
        return {
          id: row.id,
          text: typeof row.text === 'string' ? row.text : '',
          created_at: typeof row.created_at === 'string' ? row.created_at : '',
          updated_at: typeof row.updated_at === 'string' ? row.updated_at : '',
        };
      })
      .filter((row): row is LayerEntry => row !== null),
    audit: auditOf(body?.audit),
  };
}

function auditOf(value: unknown): MemoryLayerAudit {
  const body = value as Record<string, unknown> | null;
  const stale = Array.isArray(body?.stale) ? (body?.stale as unknown[]) : [];
  const duplicates = Array.isArray(body?.duplicates) ? (body?.duplicates as unknown[]) : [];
  return {
    stale: stale.filter((item): item is string => typeof item === 'string'),
    duplicates: duplicates
      .filter((group): group is unknown[] => Array.isArray(group))
      .map((group) => group.filter((item): item is string => typeof item === 'string'))
      .filter((group) => group.length > 1),
    stale_after_days: typeof body?.stale_after_days === 'number' ? body.stale_after_days : 90,
  };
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
      layers: {
        author: layerOf((body.layers as Record<string, unknown> | undefined)?.author),
        project: layerOf((body.layers as Record<string, unknown> | undefined)?.project),
      },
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

/**
 * The two always-on layers.
 *
 * A write here takes effect on the next turn — there is no candidate step, because these
 * lists are the author's own voice and working conventions, not plot. Over capacity is a
 * refusal that hands back the current list: the panel shows "先合并" instead of silently
 * dropping the oldest entry.
 */

function layerResult(result: { response: Response; payload: unknown }): LayerResult {
  if (result.response.status >= 400) return refusal(result);
  const layer = layerOf((result.payload as { memory?: unknown } | null)?.memory);
  if (!layer.layer) return { kind: 'failed', detail: 'memory 响应缺少 layer' };
  return { kind: 'ok', layer };
}

export async function addLayerEntry(
  projectId: string,
  layer: LayerName,
  text: string,
  expectedRevision: number | null,
): Promise<LayerResult> {
  const result = await send(
    'POST',
    `${BASE}/layers/${layer}?project_id=${encodeURIComponent(projectId)}`,
    { text, ...(expectedRevision === null ? {} : { expected_revision: expectedRevision }) },
  );
  if (isTransport(result)) return result;
  return layerResult(result);
}

export async function updateLayerEntry(
  projectId: string,
  layer: LayerName,
  entryId: string,
  text: string,
  expectedRevision: number,
): Promise<LayerResult> {
  const result = await send(
    'PATCH',
    `${BASE}/layers/${layer}/${encodeURIComponent(entryId)}?project_id=${encodeURIComponent(projectId)}`,
    { text, expected_revision: expectedRevision },
  );
  if (isTransport(result)) return result;
  return layerResult(result);
}

export async function removeLayerEntry(
  projectId: string,
  layer: LayerName,
  entryId: string,
  expectedRevision: number,
): Promise<LayerResult> {
  const result = await send(
    'DELETE',
    `${BASE}/layers/${layer}/${encodeURIComponent(entryId)}?project_id=${encodeURIComponent(projectId)}`,
    { expected_revision: expectedRevision },
  );
  if (isTransport(result)) return result;
  return layerResult(result);
}
