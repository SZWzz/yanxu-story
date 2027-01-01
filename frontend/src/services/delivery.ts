/**
 * Typed client for the delivery face (T18 第 4 步).
 *
 * A delivery is a read of finished chapters rendered into one file inside
 * `<vault>/.storyide/deliveries/<project>/`, never a write into the author's notes tree.
 * The server decides whether it is allowed at all via preflight: `ready` or `blocked`
 * with a list of issues. The UI never creates a delivery the server would refuse, and it
 * never claims one exists until the row comes back.
 */

import { isTransportFailure as isTransport, sendJson as send, type Failure, type Unauthorized } from './httpClient';

export type { Failure, Unauthorized };
export type Refused = { kind: 'refused'; message: string };
export type NotFound = { kind: 'not-found' };

export interface DeliveryIssue {
  code: string;
  count?: number;
  chapter_id?: string;
  chapter_ids?: string[];
  chapter_title?: string;
  audit_id?: string;
  finding_id?: string;
  run_id?: string;
  candidate_id?: string;
  scope?: 'book' | 'chapter' | 'unknown';
  outside_selection?: boolean;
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
  /**
   * 服务器说这份交付的文件**确实在磁盘上**（P0-2）。
   *
   * 以前这一格按"`artifact_path` 非空"算，而 `artifact_path` 恰恰是那条失效的绝对路径 ——
   * 于是它永远为真，界面永远给一个死链。现在读服务器的 `has_file`。
   */
  hasFile: boolean;
  chapterCount: number;
  /** Frozen names from this delivery's manifest, never from the current project. */
  title?: string | null;
  chapterTitles?: string[] | null;
  /**
   * 文件里的章序与"按章号排"的目录不一致（2026-12-14）。
   *
   * 旧交付按作者点击顺序写入（实测 1→3→2）；界面需要说明"上方目录不是文件里的顺序"，
   * 否则会让人以为下载到的稿子已经排好。
   */
  chapterOrderAdjusted?: boolean;
  createdAt: string;
  /**
   * 服务器对"这份交付还是不是当前稿"的判断（2026-12-13 评审 P1）。
   *
   * 以前这个字段在 `artifactOf` 里被丢掉，界面于是把一份 `stale` 的历史交付
   * 画得和刚生成的一样。`null` 表示服务器没给，不猜。
   */
  freshness?: DeliveryFreshness | null;
  /** 作者看得懂的两格（Figma 205）：文件名与字节数；路径本身不出接口。 */
  fileName: string;
  byteSize: number | null;
}

export interface DeliveryFreshness {
  state: string;
  reason: string | null;
}

export type PreviewResult = { kind: 'ok'; preview: DeliveryPreview } | Refused | Unauthorized | Failure;
export type ListResult = { kind: 'ok'; artifacts: DeliveryArtifact[] } | Unauthorized | Failure;
export type CreateResult = { kind: 'ok'; artifact: DeliveryArtifact } | Refused | NotFound | Unauthorized | Failure;

const BASE = '/api/story/deliveries';
/**
 * 字数统计**不在**交付路由下（P0-1，2026-11-24 第二轮审计）。
 *
 * 后端注册的是 `/api/story/word-count`，而这里以前拼的是 `${BASE}/word-count` ——
 * 于是真实应用上每次打开交付面板都打一条 400，界面静默地少一格。
 */
const WORD_COUNT_BASE = '/api/story/word-count';

function reason(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? {}) as { message?: unknown };
  return typeof typed.message === 'string' ? typed.message : 'delivery request rejected';
}

const projectParam = (projectId: string, extra = '') =>
  `project_id=${encodeURIComponent(projectId)}${extra ? `&${extra}` : ''}`;

function recordOf(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

export async function fetchDeliveryAudit(projectId: string, auditId: string, findingId: string) {
  const response = await send('GET', '/api/story/audits/' + encodeURIComponent(auditId) + '?' + projectParam(projectId));
  const body = !isTransport(response) && response.response.ok ? recordOf(response.payload) : null;
  if (!body || body.project_id !== projectId || body.id !== auditId || !Array.isArray(body.findings)) {
    return { kind: 'failed' } as const;
  }
  const findings = body.findings.flatMap(item => {
    const row = recordOf(item);
    if (!row || typeof row.id !== 'string' || typeof row.message !== 'string') return [];
    const source = recordOf(row.source);
    return [{ id: row.id, message: row.message, suggestion: typeof source?.suggestion === 'string' ? source.suggestion : '' }];
  });
  if (!findings.some(item => item.id === findingId)) return { kind: 'failed' } as const;
  const manual = recordOf(recordOf(body.report)?.manual_report);
  return {
    kind: 'ok' as const, findings, fresh: recordOf(body.freshness)?.state === 'fresh',
    summary: typeof manual?.summary === 'string' ? manual.summary : '',
  };
}

const CHINESE_DIGITS: Record<string, number> = {
  零: 0,
  一: 1,
  二: 2,
  两: 2,
  三: 3,
  四: 4,
  五: 5,
  六: 6,
  七: 7,
  八: 8,
  九: 9,
};

/** `第十二章` → 12；`第 3 章` → 3。读不出来时返回 null，交给稳定排序。 */
function chapterNumberIn(title: string): number | null {
  const match = /第\s*([0-9零一二两三四五六七八九十百]+)\s*章/u.exec(title);
  if (!match) return null;
  const raw = match[1];
  if (/^\d+$/u.test(raw)) return Number(raw);
  let total = 0;
  let current = 0;
  for (const char of raw) {
    if (char === '百') {
      total += (current || 1) * 100;
      current = 0;
    } else if (char === '十') {
      total += (current || 1) * 10;
      current = 0;
    } else {
      const digit = CHINESE_DIGITS[char];
      if (digit === undefined) return null;
      current = current * 10 + digit;
    }
  }
  return total + current;
}

/**
 * 交付里的章节顺序（2026-12-13 评审 P1）。
 *
 * `chapter_order` 记的是作者勾选章节的先后，不是叙事顺序；实测一份交付里
 * 第一、第三、第二章按点击顺序排。目录顺序是稿子的一部分，这里按章号排，
 * 章号读不出来时退回中文数字感知的字符串比较。
 */
export function compareChapterTitle(left: string, right: string): number {
  const leftNumber = chapterNumberIn(left);
  const rightNumber = chapterNumberIn(right);
  if (leftNumber !== null && rightNumber !== null && leftNumber !== rightNumber) {
    return leftNumber - rightNumber;
  }
  return left.localeCompare(right, 'zh-Hans-CN', { numeric: true });
}

function artifactOf(value: unknown): DeliveryArtifact | null {
  const body = value as Record<string, unknown> | null;
  if (!body) return null;
  const id = typeof body.id === 'string' ? body.id : '';
  if (!id) return null;
  const manifest = recordOf(body.manifest) ?? {};
  const trusted = manifest.project_id === undefined || manifest.project_id === body.project_id;
  const ids = manifest.chapters;
  const order = manifest.chapter_order;
  const metadata = recordOf(manifest.chapter_metadata);
  const chapterTitles = trusted && Array.isArray(ids) && ids.length > 0
    && ids.every(id => typeof id === 'string' && !!id) && new Set(ids).size === ids.length
    && Array.isArray(order) && order.length === ids.length && order.every(path => typeof path === 'string') && metadata
    ? ids.map(id => {
      const chapter = Object.hasOwn(metadata, id) ? recordOf(metadata[id]) : null;
      return typeof chapter?.title === 'string' ? chapter.title.trim() : '';
    }) : null;
  const orderedTitles = chapterTitles?.every(Boolean)
    ? [...chapterTitles].sort(compareChapterTitle)
    : null;
  const chapterOrderAdjusted = Boolean(
    chapterTitles?.every(Boolean) &&
      orderedTitles &&
      chapterTitles.some((title, index) => title !== orderedTitles[index]),
  );
  const freshnessBody = recordOf(body.freshness);
  return {
    id,
    artifactId: typeof body.artifact_id === 'string' ? body.artifact_id : id,
    projectId: typeof body.project_id === 'string' ? body.project_id : '',
    format: typeof body.format === 'string' ? body.format : '',
    status: typeof body.status === 'string' ? body.status : '',
    // 服务器说文件在不在（P0-2）。没给这一格时按"在"处理 —— 宁可给一个可能失效的
    // 链接，也不要把能下载的链接藏起来（`sitewide-polish` 的布局夹具只有
    // file_name/byte_size，没有 artifact_path 也没有 has_file）。
    hasFile: typeof body.has_file === 'boolean' ? body.has_file : true,
    chapterCount: Array.isArray(manifest.chapter_order) ? manifest.chapter_order.length : 0,
    title: trusted && typeof manifest.title === 'string' ? manifest.title.trim() || null : null,
    chapterTitles: orderedTitles,
    chapterOrderAdjusted,
    createdAt: typeof body.created_at === 'string' ? body.created_at : '',
    freshness:
      freshnessBody && typeof freshnessBody.state === 'string' && freshnessBody.state
        ? {
            state: freshnessBody.state,
            reason: typeof freshnessBody.reason === 'string' ? freshnessBody.reason : null,
          }
        : null,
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

export async function previewDelivery(
  projectId: string,
  format = 'markdown',
  chapterIds?: string[],
  allowDrafts = false,
): Promise<PreviewResult> {
  const usePost = Boolean(chapterIds?.length) || allowDrafts;
  const result = usePost
    ? await send('POST', `${BASE}/preview?${projectParam(projectId)}`, {
        format,
        ...(chapterIds?.length ? { chapter_ids: chapterIds } : {}),
        ...(allowDrafts ? { allow_drafts: true } : {}),
      })
    : await send('GET', `${BASE}/preview?${projectParam(projectId, `format=${encodeURIComponent(format)}`)}`);
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return { kind: 'refused', message: reason(result.payload) };
  const body = (result.payload ?? {}) as Record<string, unknown>;
  if (body.project_id !== undefined && body.project_id !== projectId) {
    return { kind: 'failed', detail: '交付预检与当前作品不符' };
  }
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
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const rows = (result.payload as { deliveries?: unknown } | null)?.deliveries;
  if (!Array.isArray(rows)) return { kind: 'failed', detail: 'deliveries 不是一行列表' };
  const artifacts = rows.map(artifactOf).filter((row): row is DeliveryArtifact => row !== null);
  if (artifacts.length !== rows.length || artifacts.some(row => row.projectId !== projectId)) {
    return { kind: 'failed', detail: '交付记录不完整或与当前作品不符' };
  }
  return { kind: 'ok', artifacts };
}

/**
 * Create one delivery. The caller must have a `ready` preview: the server re-runs
 * preflight and answers 400 `delivery preflight blocked` otherwise, and that answer is
 * surfaced as a refusal rather than being swallowed by a client-side guess.
 */
export interface DeliveryPublicationMetadata {
  title?: string;
  author?: string;
  description?: string;
  language?: string;
  coverPath?: string;
}

export async function createDelivery(
  projectId: string,
  format = 'markdown',
  chapterIds?: string[],
  metadata?: DeliveryPublicationMetadata,
  allowDrafts = false,
): Promise<CreateResult> {
  const payload: Record<string, unknown> = {
    format,
    ...(chapterIds?.length ? { chapter_ids: chapterIds } : {}),
    ...(allowDrafts ? { allow_drafts: true } : {}),
  };
  if (metadata?.title?.trim()) payload.title = metadata.title.trim();
  if (metadata?.author?.trim()) payload.author = metadata.author.trim();
  if (metadata?.description?.trim()) payload.description = metadata.description.trim();
  if (metadata?.language?.trim()) payload.language = metadata.language.trim();
  if (metadata?.coverPath?.trim()) payload.cover_path = metadata.coverPath.trim();
  const result = await send('POST', `${BASE}?${projectParam(projectId)}`, payload);
  if (isTransport(result)) return result;
  if (result.response.status >= 500) return { kind: 'failed', detail: `http_${result.response.status}` };
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status >= 400) return { kind: 'refused', message: reason(result.payload) };
  const artifact = artifactOf(result.payload);
  if (!artifact) return { kind: 'failed', detail: 'delivery 响应缺少 id' };
  if (artifact.projectId !== projectId) return { kind: 'failed', detail: '交付回执与当前作品不符' };
  return { kind: 'ok', artifact };
}

/** The download route is the only way to reach the bytes; it re-checks containment server-side. */
export function deliveryDownloadHref(projectId: string, artifactId: string): string {
  return `${BASE}/${encodeURIComponent(artifactId)}/download?project_id=${encodeURIComponent(projectId)}`;
}

export type DownloadResult = { kind: 'ok' } | { kind: 'missing' } | Failure | Unauthorized;

/**
 * 下载一份交付产物，并把"文件没了"如实说出来（P0-2）。
 *
 * 以前这里是裸 `<a download>`：浏览器对 4xx 只会静默放弃 —— 没有下载、没有弹窗、
 * 没有文案，作者看到的是"点了没反应"。现在先问服务器，再自己造 blob。
 */
export async function downloadDelivery(
  projectId: string,
  artifact: DeliveryArtifact,
  suggestedName?: string,
): Promise<DownloadResult> {
  let response: Response;
  try {
    response = await fetch(deliveryDownloadHref(projectId, artifact.id), { credentials: 'same-origin' });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'missing' };
  if (!response.ok) return { kind: 'failed', detail: `http_${response.status}` };

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  // 下载名是给作者看的（2026-12-13 评审 P1）：磁盘上的 blob 叫什么由这里决定，
  // 不必沿用内部的 `delivery_<uuid>.md`。
  anchor.download = suggestedName || artifact.fileName || `${artifact.id}.${artifact.format}`;
  anchor.click();
  // 同步 revoke 会在部分引擎里取消下载；交给 GC。
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
  return { kind: 'ok' };
}

/**
 * 全书字数（2026-11-24 创作者缺失功能 2）。
 *
 * 口径由后端 `backend/word_count.py` 保证与编辑器里的 `textStats` 一致 ——
 * 同一个文档在编辑器显示 46 字、在统计里显示 52 字，作者会以为工具在骗他。
 */
export interface WordCountChapter {
  chapter_id: string;
  title: string;
  words: number;
  characters: number;
}

export interface WordCountTarget {
  words: number | null;
  characters: number | null;
}

export interface WordCountReport {
  chapters: WordCountChapter[];
  total: { words: number; characters: number };
  target: WordCountTarget | null;
}

export type WordCountResult = { kind: 'ok'; report: WordCountReport } | Failure | Unauthorized;

export async function fetchWordCount(projectId: string): Promise<WordCountResult> {
  const result = await send('GET', `${WORD_COUNT_BASE}?project_id=${encodeURIComponent(projectId)}`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as Partial<WordCountReport> | null;
  if (!body || !Array.isArray(body.chapters) || !body.total) {
    return { kind: 'failed', detail: '字数响应结构无效' };
  }
  return {
    kind: 'ok',
    report: {
      chapters: body.chapters,
      total: body.total,
      target: body.target ?? null,
    },
  };
}

export async function saveWordCountTarget(
  projectId: string,
  target: WordCountTarget | null,
): Promise<{ kind: 'ok'; target: WordCountTarget | null } | Failure | Unauthorized> {
  const result = await send(
    'PUT',
    `${WORD_COUNT_BASE}/target?project_id=${encodeURIComponent(projectId)}`,
    { words: target?.words ?? null, characters: target?.characters ?? null },
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as { target?: WordCountTarget | null } | null;
  return { kind: 'ok', target: body?.target ?? null };
}

export interface DeliveryCoverOption {
  path: string;
  name: string;
  sizeBytes: number;
  mediaType: string;
}

export async function listDeliveryCovers(
  projectId: string,
): Promise<{ kind: 'ok'; covers: DeliveryCoverOption[] } | Failure | Unauthorized> {
  const result = await send('GET', `/api/story/deliveries/covers?project_id=${encodeURIComponent(projectId)}`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as { covers?: unknown } | null;
  const rows = Array.isArray(body?.covers) ? body.covers : [];
  const covers: DeliveryCoverOption[] = rows
    .filter((row): row is Record<string, unknown> => Boolean(row) && typeof row === 'object' && typeof (row as Record<string, unknown>).path === 'string')
    .map((row) => ({
      path: String(row.path),
      name: typeof row.name === 'string' ? row.name : String(row.path),
      sizeBytes: typeof row.size_bytes === 'number' ? row.size_bytes : 0,
      mediaType: typeof row.media_type === 'string' ? row.media_type : 'image/png',
    }));
  return { kind: 'ok', covers };
}

export function deliveryCoverPreviewUrl(projectId: string, coverPath: string): string {
  return `/api/story/deliveries/cover-preview?project_id=${encodeURIComponent(projectId)}&path=${encodeURIComponent(coverPath)}`;
}

export async function uploadDeliveryCover(
  projectId: string,
  file: File,
): Promise<{ kind: 'ok'; cover: DeliveryCoverOption } | Refused | Unauthorized | Failure> {
  const formData = new FormData();
  formData.append('file', file);
  let response: Response;
  try {
    response = await fetch(`/api/story/deliveries/covers/upload?project_id=${encodeURIComponent(projectId)}`, {
      method: 'POST',
      credentials: 'same-origin',
      body: formData,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'refused', message: reason(payload) };
  const row = recordOf(payload);
  if (!row || typeof row.path !== 'string') return { kind: 'failed', detail: 'invalid upload response' };
  return {
    kind: 'ok',
    cover: {
      path: row.path,
      name: typeof row.name === 'string' ? row.name : row.path,
      sizeBytes: typeof row.size_bytes === 'number' ? row.size_bytes : 0,
      mediaType: typeof row.media_type === 'string' ? row.media_type : 'image/png',
    },
  };
}
