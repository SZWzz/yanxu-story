/**
 * Typed client for the delivery face (T18 第 4 步).
 *
 * A delivery is a read of finished chapters rendered into one file inside
 * `<vault>/.storyide/deliveries/<project>/`, never a write into the author's notes tree.
 * The server decides whether it is allowed at all via preflight: `ready` or `blocked`
 * with a list of issues. The UI never creates a delivery the server would refuse, and it
 * never claims one exists until the row comes back.
 */

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type Refused = { kind: 'refused'; message: string };
export type NotFound = { kind: 'not-found' };

export interface DeliveryIssue {
  code: string;
  count?: number;
  chapter_id?: string;
  note_path?: string;
  status?: string;
  message?: string;
}

export interface DeliveryChapterReference {
  id: string;
  title: string;
  note_path: string;
  status: string;
}

export interface DeliveryPreview {
  status: 'ready' | 'blocked';
  format: string;
  chapterCount: number;
  chapterOrder: string[];
  chapters: DeliveryChapterReference[];
  issues: DeliveryIssue[];
  warnings?: DeliveryIssue[];
}

export interface DeliveryArtifact {
  id: string;
  artifactId: string;
  projectId: string;
  format: string;
  status: string;
  /** Server-internal path. The UI only ever uses the download route. */
  hasFile: boolean;
  chapterCount: number;
  createdAt: string;
  /** 作者看得懂的两格（Figma 205）：文件名与字节数；路径本身不出接口。 */
  fileName: string;
  byteSize: number | null;
}

export type PreviewResult = { kind: 'ok'; preview: DeliveryPreview } | Refused | Unauthorized | Failure;
export type ListResult = { kind: 'ok'; artifacts: DeliveryArtifact[] } | Unauthorized | Failure;
export type CreateResult = { kind: 'ok'; artifact: DeliveryArtifact } | Refused | NotFound | Unauthorized | Failure;

const BASE = '/api/story/deliveries';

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

function reason(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? {}) as { message?: unknown };
  return typeof typed.message === 'string' ? typed.message : 'delivery request rejected';
}

const projectParam = (projectId: string, extra = '') =>
  `project_id=${encodeURIComponent(projectId)}${extra ? `&${extra}` : ''}`;

function artifactOf(value: unknown): DeliveryArtifact | null {
  const body = value as Record<string, unknown> | null;
  if (!body) return null;
  const id = typeof body.id === 'string' ? body.id : '';
  if (!id) return null;
  const manifest = (body.manifest ?? {}) as { chapter_order?: unknown };
  return {
    id,
    artifactId: typeof body.artifact_id === 'string' ? body.artifact_id : id,
    projectId: typeof body.project_id === 'string' ? body.project_id : '',
    format: typeof body.format === 'string' ? body.format : '',
    status: typeof body.status === 'string' ? body.status : '',
    hasFile: typeof body.artifact_path === 'string' && body.artifact_path.length > 0,
    chapterCount: Array.isArray(manifest.chapter_order) ? manifest.chapter_order.length : 0,
    createdAt: typeof body.created_at === 'string' ? body.created_at : '',
    fileName: typeof body.file_name === 'string' ? body.file_name : '',
    byteSize: typeof body.byte_size === 'number' ? body.byte_size : null,
  };
}

function chapterReferenceOf(value: unknown): DeliveryChapterReference | null {
  if (!value || typeof value !== 'object') return null;
  const body = value as Record<string, unknown>;
  if (typeof body.id !== 'string' || typeof body.note_path !== 'string') return null;
  return {
    id: body.id,
    title: typeof body.title === 'string' ? body.title : body.note_path,
    note_path: body.note_path,
    status: typeof body.status === 'string' ? body.status : '',
  };
}

export async function previewDelivery(projectId: string, format = 'markdown'): Promise<PreviewResult> {
  const result = await send('GET', `${BASE}/preview?${projectParam(projectId, `format=${encodeURIComponent(format)}`)}`);
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return { kind: 'refused', message: reason(result.payload) };
  const body = (result.payload ?? {}) as Record<string, unknown>;
  if (body.status !== 'ready' && body.status !== 'blocked') {
    return { kind: 'failed', detail: 'delivery preview 形状不认识' };
  }
  const chapters = Array.isArray(body.chapters) ? body.chapters : null;
  if (chapters === null) return { kind: 'failed', detail: 'delivery preview 缺少章节列表' };
  const preflight = body.preflight && typeof body.preflight === 'object'
    ? body.preflight as Record<string, unknown>
    : {};
  return {
    kind: 'ok',
    preview: {
      status: body.status,
      format: typeof body.format === 'string' ? body.format : format,
      chapterCount: typeof body.chapter_count === 'number' ? body.chapter_count : chapters.length,
      chapterOrder: Array.isArray(body.chapter_order) ? (body.chapter_order as string[]) : [],
      chapters: chapters.map(chapterReferenceOf).filter((row): row is DeliveryChapterReference => row !== null),
      issues: Array.isArray(body.issues) ? (body.issues as DeliveryIssue[]) : [],
      warnings: Array.isArray(preflight.warnings) ? (preflight.warnings as DeliveryIssue[]) : [],
    },
  };
}

export async function listDeliveries(projectId: string): Promise<ListResult> {
  const result = await send('GET', `${BASE}?${projectParam(projectId, 'limit=50')}`);
  if (isTransport(result)) return result;
  const rows = (result.payload as { deliveries?: unknown } | null)?.deliveries;
  if (!Array.isArray(rows)) return { kind: 'failed', detail: 'deliveries 不是一行列表' };
  return { kind: 'ok', artifacts: rows.map(artifactOf).filter((row): row is DeliveryArtifact => row !== null) };
}

/**
 * Create one delivery. The caller must have a `ready` preview: the server re-runs
 * preflight and answers 400 `delivery preflight blocked` otherwise, and that answer is
 * surfaced as a refusal rather than being swallowed by a client-side guess.
 */
export async function createDelivery(projectId: string, format = 'markdown'): Promise<CreateResult> {
  const result = await send('POST', `${BASE}?${projectParam(projectId)}`, { format });
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status >= 400) return { kind: 'refused', message: reason(result.payload) };
  const artifact = artifactOf(result.payload);
  if (!artifact) return { kind: 'failed', detail: 'delivery 响应缺少 id' };
  return { kind: 'ok', artifact };
}

/** The download route is the only way to reach the bytes; it re-checks containment server-side. */
export function deliveryDownloadHref(projectId: string, artifactId: string): string {
  return `${BASE}/${encodeURIComponent(artifactId)}/download?project_id=${encodeURIComponent(projectId)}`;
}
