/**
 * 蓝图 HTTP 客户端（B06 起用；写侧在 B07 接入）。
 *
 * 这一层只做三件事：带上显式 `project_id`、把 HTTP 语义翻译成调用方读得懂的状态、把
 * 409 `blueprint_cursor_stale` 如实报成 `stale` 而不是「没有更多」。业务判断（采用、
 * 冲突、版本）都在服务端，前端不复制一份。
 */

import type {
  BlueprintAdoptionReceipt,
  BlueprintChapterPage,
  BlueprintCurrent,
  BlueprintDraftDetail,
  BlueprintDraftPage,
  BlueprintDraftWriteReceipt,
  BlueprintHistoryPage,
  BlueprintOutlinePage,
  BlueprintProposalFromSourceReceipt,
  BlueprintResult,
  BlueprintRevisionDetail,
  BlueprintWriteResult,
} from './types';

const BASE = '/api/story/blueprints';

type Transport =
  | { response: Response; payload: unknown }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

async function send(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<Transport> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    // 取消不是失败：调用方自己知道迟到响应不该落地。
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  return { response, payload };
}

function isTransportFailure(
  value: Transport,
): value is { kind: 'unauthorized' } | { kind: 'failed'; detail: string } {
  return (
    typeof value === 'object'
    && value !== null
    && ((value as { kind?: string }).kind === 'unauthorized'
      || (value as { kind?: string }).kind === 'failed')
  );
}

function detailOf(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? {}) as { message?: unknown };
  return typeof typed.message === 'string' ? typed.message : 'http error';
}

function endpoint(path: string, projectId: string, extra: Record<string, string | number | undefined> = {}): string {
  const params = new URLSearchParams({ project_id: projectId });
  for (const [key, value] of Object.entries(extra)) {
    if (value !== undefined && value !== '') params.set(key, String(value));
  }
  return `${BASE}${path}?${params.toString()}`;
}

/** 读取一个作用域的当前蓝图。 */
export async function fetchBlueprintCurrent(
  projectId: string,
  scopeKey: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintCurrent>> {
  const result = await send('GET', endpoint('/current', projectId, { scope_key: scopeKey }), undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintCurrent };
}

/** 章节目录（既有稿件顺序），游标是服务端的版本化锚点。 */
export async function fetchBlueprintChapters(
  projectId: string,
  options: { limit?: number; cursor?: string | null } = {},
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintChapterPage>> {
  const url = endpoint('/chapters', projectId, { limit: options.limit, cursor: options.cursor ?? undefined });
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 409) return { kind: 'stale' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintChapterPage };
}

/** 全书大纲：按章节聚合的只读投影（复用章节蓝图，不另建大纲表）。 */
export async function fetchBlueprintOutline(
  projectId: string,
  options: { limit?: number; cursor?: string | null } = {},
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintOutlinePage>> {
  const url = endpoint('/outline', projectId, { limit: options.limit, cursor: options.cursor ?? undefined });
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 409) return { kind: 'stale' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintOutlinePage };
}

// --- 写侧（B07） -------------------------------------------------------------------

function errorCode(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === 'object' && typeof (detail as { code?: unknown }).code === 'string') {
    return (detail as { code: string }).code;
  }
  return typeof detail === 'string' ? detail : 'blueprint_error';
}

/**
 * 写请求的统一映射。关键一条：**连不上/5xx 是 `unknown`** —— 服务端可能已经提交，客户端
 * 只能去只读核对，不得当成失败重新提交。
 */
async function sendWrite<T>(
  method: string,
  path: string,
  projectId: string,
  body: unknown,
): Promise<BlueprintWriteResult<T>> {
  let result: Transport;
  try {
    result = await send(method, endpoint(path, projectId), body);
  } catch {
    // 写请求不带 AbortSignal；能在这里抛出的只有网络层。写可能已经提交 ⇒ unknown。
    return { kind: 'unknown', detail: 'network' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'unknown', detail: result.detail };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status === 409) {
    return { kind: 'conflict', code: errorCode(result.payload), message: detailOf(result.payload) };
  }
  if (result.response.status >= 500 || result.response.status === 408) {
    return { kind: 'unknown', detail: `http ${result.response.status}` };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  if (!result.payload || typeof result.payload !== 'object') {
    // 损坏的成功回执也算未知：宁可让作者去核对，也不要拿半个回执当成功。
    return { kind: 'unknown', detail: 'malformed receipt' };
  }
  return { kind: 'ok', value: result.payload as T };
}

export async function fetchBlueprintDrafts(
  projectId: string,
  scopeKey: string,
  options: { limit?: number; cursor?: string | null } = {},
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintDraftPage>> {
  const url = endpoint('/drafts', projectId, {
    scope_key: scopeKey,
    limit: options.limit,
    cursor: options.cursor ?? undefined,
  });
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 409) return { kind: 'stale' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintDraftPage };
}

export async function fetchBlueprintDraft(
  projectId: string,
  draftId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintDraftDetail>> {
  const result = await send('GET', endpoint(`/drafts/${encodeURIComponent(draftId)}`, projectId), undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintDraftDetail };
}

export interface SaveDraftRequest {
  scope_key: string;
  content: unknown;
  operation_id: string;
  base_content_hash?: string | null;
  base_adopted_revision_id?: string | null;
  base_book_revision_id?: string | null;
  draft_id?: string | null;
  expected_draft_revision?: number | null;
}

/** 保存工作副本（新建或编辑已有副本）。保存不是采用。 */
export async function saveBlueprintDraft(
  projectId: string,
  request: SaveDraftRequest,
): Promise<BlueprintWriteResult<BlueprintDraftWriteReceipt>> {
  const editing = Boolean(request.draft_id);
  return sendWrite<BlueprintDraftWriteReceipt>(
    'POST',
    editing ? `/drafts/${encodeURIComponent(String(request.draft_id))}` : '/drafts',
    projectId,
    request,
  );
}

export async function adoptBlueprintDraft(
  projectId: string,
  request: {
    draft_id: string;
    expected_draft_revision: number;
    expected_current_hash: string;
    expected_adopted_revision_id: string | null;
    operation_id: string;
  },
): Promise<BlueprintWriteResult<BlueprintAdoptionReceipt>> {
  return sendWrite<BlueprintAdoptionReceipt>('POST', '/adopt', projectId, request);
}

/** 把作者选定的一份服务端成果转成待审蓝图提案；不会直接采用。 */
export async function proposalFromSource(
  projectId: string,
  request: {
    target_ref: Record<string, unknown>;
    source_kind: string;
    source_id: string;
    source_hash: string;
    operation_id: string;
  },
): Promise<BlueprintWriteResult<BlueprintProposalFromSourceReceipt>> {
  return sendWrite<BlueprintProposalFromSourceReceipt>(
    'POST',
    '/proposals/from-source',
    projectId,
    request,
  );
}

export async function rejectBlueprintProposal(
  projectId: string,
  draftId: string,
  request: { expected_draft_revision: number; operation_id: string },
): Promise<BlueprintWriteResult<{ draft_id: string; status: string; revision: number }>> {
  return sendWrite('POST', `/drafts/${encodeURIComponent(draftId)}/reject`, projectId, request);
}

export async function fetchBlueprintHistory(
  projectId: string,
  scopeKey: string,
  options: { limit?: number; cursor?: string | null } = {},
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintHistoryPage>> {
  const url = endpoint('/history', projectId, {
    scope_key: scopeKey,
    limit: options.limit,
    cursor: options.cursor ?? undefined,
  });
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 409) return { kind: 'stale' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintHistoryPage };
}

export async function fetchBlueprintRevision(
  projectId: string,
  revisionId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintRevisionDetail>> {
  const result = await send(
    'GET',
    endpoint(`/history/${encodeURIComponent(revisionId)}`, projectId),
    undefined,
    signal,
  );
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintRevisionDetail };
}

export async function restoreBlueprintRevision(
  projectId: string,
  request: {
    revision_id: string;
    expected_current_hash: string;
    expected_adopted_revision_id: string | null;
    operation_id: string;
  },
): Promise<BlueprintWriteResult<BlueprintAdoptionReceipt>> {
  return sendWrite<BlueprintAdoptionReceipt>('POST', '/restore', projectId, request);
}

/** 只读核对一个操作号：absent 或已应用。恢复未知结果时只能走这条。 */
export async function fetchBlueprintOperation(
  projectId: string,
  operationId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<Record<string, unknown>>> {
  const result = await send(
    'GET',
    endpoint(`/operations/${encodeURIComponent(operationId)}`, projectId),
    undefined,
    signal,
  );
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: (result.payload ?? {}) as Record<string, unknown> };
}
