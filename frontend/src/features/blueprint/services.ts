import type { CharacterVoice } from '../../services/storyTypes';
import { authorErrorDetail } from '../../lib/authorLabels';
/**
 * 蓝图 HTTP 客户端（B06 起用；写侧在 B07 接入）。
 *
 * 这一层只做三件事：带上显式 `project_id`、把 HTTP 语义翻译成调用方读得懂的状态、把
 * 409 `blueprint_cursor_stale` 如实报成 `stale` 而不是「没有更多」。业务判断（采用、
 * 冲突、版本）都在服务端，前端不复制一份。
 */

import type {
  BlueprintAdoptionReceipt,
  BlueprintAnalysisImportResult,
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
  BlueprintStylePreviewResult,
  BlueprintStyleProfile,
  BlueprintWriteResult,
  BranchAdoptResponse,
  BranchContextManifest,
  BranchSandboxResponse,
  BatchSettlementResponse,
  ChapterCognitionGapsResponse,
  ChapterSeamReviewResult,
  ChapterSettlementPayload,
  ChapterSettlementRecord,
  ChapterSettlementSnapshot,
} from './types';

import { isTransportFailure, sendJson as send, type HttpTransportResult as Transport } from '../../services/httpClient';

const BASE = '/api/story/blueprints';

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
  const value = result.payload as BlueprintCurrent;
  if (value?.project_id !== projectId) return { kind:'failed', detail:'无法核对蓝图所属作品。' };
  return { kind: 'ok', value: scopeKey === 'book'
    ? { ...value, book_settings_available: value.scope?.kind === 'book' && value.book_settings_available === true }
    : value };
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
  // EditDraftBody is intentionally smaller than the body for a new draft.
  const { content, expected_draft_revision, operation_id, draft_id } = request;
  const result = draft_id
    ? await sendWrite<BlueprintDraftWriteReceipt>('PATCH', '/drafts/' + encodeURIComponent(draft_id), projectId,
      { content, expected_draft_revision, operation_id })
    : await sendWrite<BlueprintDraftWriteReceipt>('POST', '/drafts', projectId, request);
  if (result.kind !== 'ok') return result;
  const receipt = result.value;
  if (receipt.project_id !== projectId || receipt.scope_key !== request.scope_key || receipt.operation_id !== operation_id
    || !receipt.draft_id || (draft_id && receipt.draft_id !== draft_id) || receipt.status !== 'editing'
    || receipt.revision !== (expected_draft_revision ?? 0) + 1 || !receipt.content_hash
    || (request.base_content_hash && receipt.base_content_hash !== request.base_content_hash)) {
    return { kind: 'unknown', detail: 'malformed receipt' };
  }
  return result;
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
  const result = await sendWrite<BlueprintAdoptionReceipt>('POST', '/adopt', projectId, request);
  if (result.kind !== 'ok') return result;
  const receipt = result.value;
  if (receipt.project_id !== projectId || receipt.operation_id !== request.operation_id || !receipt.scope_key
    || receipt.adopted_from_draft_id !== request.draft_id || !receipt.revision_id || !receipt.content_hash) {
    return { kind: 'unknown', detail: 'malformed receipt' };
  }
  return result;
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

export interface CharacterVoicePage {
  project_id: string;
  items: Array<CharacterVoice & { entity_id: string; name: string }>;
  total: number;
}

export async function fetchCharacterVoices(
  projectId: string,
  options: { query: string; limit: number; offset: number },
  signal?: AbortSignal,
): Promise<BlueprintResult<CharacterVoicePage>> {
  const result = await send('GET', endpoint('/character-voices', projectId, options), undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  const page = result.payload as CharacterVoicePage;
  if (page?.project_id !== projectId || !Number.isSafeInteger(page.total) || page.total < 0 ||
      !Array.isArray(page.items) || page.items.length > options.limit || page.items.some(row =>
        typeof row?.entity_id !== 'string' || !row.entity_id || typeof row.name !== 'string' || !row.name ||
        [row.speech_traits, row.dialogue_example].some(text => text !== undefined && typeof text !== 'string') ||
        [row.catchphrases, row.taboo_phrases].some(values => values !== undefined &&
          (!Array.isArray(values) || !values.every(item => typeof item === 'string'))))) {
    return { kind: 'failed', detail: '人物声音列表格式无效。' };
  }
  return { kind: 'ok', value: page };
}

export async function previewBlueprintStyle(
  projectId: string,
  payload: {
    style_profile?: BlueprintStyleProfile;
    style_requirements?: string;
    scene_type?: string;
    viewer_name?: string;
    temporary_override?: string;
    forbidden_proper_nouns?: string[];
    onstage_entity_ids?: string[];
  },
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintStylePreviewResult>> {
  const result = await send('POST', endpoint('/style-preview', projectId), payload, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintStylePreviewResult };
}

export async function importBlueprintAnalysis(
  projectId: string,
  payload: { sourcePath?: string; markdownText?: string },
  signal?: AbortSignal,
): Promise<BlueprintResult<BlueprintAnalysisImportResult>> {
  const result = await send(
    'POST',
    endpoint('/import-analysis', projectId),
    {
      source_path: payload.sourcePath ?? '',
      markdown_text: payload.markdownText ?? '',
    },
    signal,
  );
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BlueprintAnalysisImportResult };
}

export async function fetchChapterCognitionGaps(
  projectId: string,
  args: { chapterId?: string; entityIds?: string[]; positionId?: string } = {},
  signal?: AbortSignal,
): Promise<BlueprintResult<ChapterCognitionGapsResponse>> {
  const url = endpoint('/cognition-gaps', projectId, {
    chapter_id: args.chapterId,
    entity_ids: args.entityIds && args.entityIds.length > 0 ? args.entityIds.join(',') : undefined,
    position_id: args.positionId,
  });
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as ChapterCognitionGapsResponse };
}

export async function fetchChapterContextManifest(
  projectId: string,
  chapterId: string,
  promptHint = '',
  signal?: AbortSignal,
): Promise<BlueprintResult<BranchContextManifest>> {
  const url = endpoint(
    `/chapters/${encodeURIComponent(chapterId)}/context-manifest`,
    projectId,
    promptHint ? { prompt_hint: promptHint } : {},
  );
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BranchContextManifest };
}

export async function generateBranchSandbox(
  projectId: string,
  chapterId: string,
  payload: { graphRef?: BranchSandboxResponse['graph_ref']; promptHint?: string; customScenarios?: string[]; mode?: 'auto' | 'model' | 'template' } = {},
): Promise<BlueprintWriteResult<BranchSandboxResponse>> {
  let result: Transport;
  try {
    result = await send(
      'POST',
      endpoint(`/chapters/${encodeURIComponent(chapterId)}/branch-sandbox`, projectId),
      {
        ...(payload.graphRef ? { graph_ref: payload.graphRef } : {}),
        prompt_hint: payload.promptHint ?? '',
        mode: payload.mode ?? 'auto',
        ...(payload.customScenarios ? { custom_scenarios: payload.customScenarios } : {}),
      },
    );
  } catch {
    return { kind: 'refused', message: '网络请求失败，请检查服务是否在线。' };
  }
  if ('kind' in result) {
    return result.kind === 'unauthorized'
      ? result
      : { kind: 'refused', message: result.detail || '网络请求失败，请检查服务是否在线。' };
  }
  if (result.response.ok) return { kind: 'ok', value: result.payload as BranchSandboxResponse };
  const detail = (result.payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === 'object') {
    const d = detail as { message?: unknown };
    return {
      kind: 'refused',
      message: typeof d.message === 'string' ? d.message : `请求失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
    };
  }
  return {
    kind: 'refused',
    message: typeof detail === 'string' && detail ? detail : `请求失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
  };
}

export interface BranchRound {
  sandbox_id: string;
  prompt_hint: string;
  titles: string[];
  kept_branch_ids: string[];
  created_at: string;
}

export async function branchHistory(projectId: string, chapterId: string, cursor?: string) {
  const url = endpoint('/chapters/' + encodeURIComponent(chapterId) + '/branch-sandbox', projectId, { cursor });
  const result = await send('GET', url);
  if (isTransportFailure(result) || !result.response.ok) return null;
  return result.payload as { items: BranchRound[]; next_cursor: string | null };
}

export async function fetchBranchRound(projectId: string, chapterId: string, id: string, signal?: AbortSignal) {
  const path = '/chapters/' + encodeURIComponent(chapterId) + '/branch-sandbox/' + encodeURIComponent(id);
  const result = await send('GET', endpoint(path, projectId), undefined, signal);
  if (isTransportFailure(result) || !result.response.ok) return null;
  const round = result.payload as BranchSandboxResponse;
  return round?.project_id === projectId && round.chapter_id === chapterId && round.sandbox_id === id ? round : null;
}

export function keepBranch(projectId: string, chapterId: string, id: string, branchId: string, keep: boolean) {
  return sendWrite<BranchSandboxResponse>('POST',
    '/chapters/' + encodeURIComponent(chapterId) + '/branch-sandbox/' + encodeURIComponent(id) + '/keep',
    projectId, { branch_id: branchId, keep });
}

export async function fetchLatestBranchSandbox(
  projectId: string,
  chapterId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<{ sandbox: BranchSandboxResponse | null }>> {
  const url = endpoint(
    `/chapters/${encodeURIComponent(chapterId)}/branch-sandbox/latest`,
    projectId,
  );
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: (result.payload ?? { sandbox: null }) as { sandbox: BranchSandboxResponse | null } };
}

export async function adoptBranchSandbox(
  projectId: string,
  chapterId: string,
  sandboxId: string,
  payload: { branchId: string; operationId: string; beatsMode?: 'append' | 'replace' },
): Promise<BlueprintWriteResult<BranchAdoptResponse>> {
  return sendWrite<BranchAdoptResponse>(
    'POST',
    `/chapters/${encodeURIComponent(chapterId)}/branch-sandbox/${encodeURIComponent(sandboxId)}/adopt`,
    projectId,
    {
      branch_id: payload.branchId,
      operation_id: payload.operationId,
      beats_mode: payload.beatsMode ?? 'append',
    },
  );
}

// --- 章节连续性结算（Phase 2） ----------------------------------------------------

function chapterEndpoint(
  path: string,
  projectId: string,
  extra: Record<string, string | number | undefined> = {},
): string {
  const params = new URLSearchParams({ project_id: projectId });
  for (const [key, value] of Object.entries(extra)) {
    if (value !== undefined && value !== '') params.set(key, String(value));
  }
  return `/api/story/chapters${path}?${params.toString()}`;
}

export async function fetchChapterSettlement(
  projectId: string,
  chapterId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<ChapterSettlementSnapshot>> {
  const url = chapterEndpoint(`/${encodeURIComponent(chapterId)}/settlement`, projectId);
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as ChapterSettlementSnapshot };
}

export async function runChapterSettlement(
  projectId: string,
  chapterId: string,
): Promise<
  | { kind: 'ok'; settlement: ChapterSettlementRecord }
  | { kind: 'failed'; code: string; message: string; settlement?: ChapterSettlementRecord }
  | { kind: 'unauthorized' }
> {
  let result: Transport;
  try {
    result = await send(
      'POST',
      chapterEndpoint(`/${encodeURIComponent(chapterId)}/settlement/run`, projectId),
      {},
    );
  } catch {
    return { kind: 'failed', code: 'network_error', message: '网络请求失败，请检查服务是否在线。' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized'
      ? { kind: 'unauthorized' }
      : { kind: 'failed', code: 'network_error', message: result.detail || '网络请求失败。' };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.ok) {
    const body = (result.payload ?? {}) as { settlement: ChapterSettlementRecord };
    return { kind: 'ok', settlement: body.settlement };
  }
  const detail = (result.payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === 'object') {
    const typed = detail as { code?: unknown; message?: unknown; settlement?: ChapterSettlementRecord };
    return {
      kind: 'failed',
      code: typeof typed.code === 'string' ? typed.code : 'settlement_failed',
      message: typeof typed.message === 'string' ? typed.message : `章末回顾生成失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
      settlement: typed.settlement,
    };
  }
  return {
    kind: 'failed',
    code: 'settlement_failed',
    message: typeof detail === 'string' && detail ? detail : `章末回顾生成失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
  };
}

export async function saveAuthorSettlement(
  projectId: string,
  chapterId: string,
  payload: ChapterSettlementPayload,
): Promise<
  | { kind: 'ok'; settlement: ChapterSettlementRecord }
  | { kind: 'failed'; code: string; message: string }
  | { kind: 'unauthorized' }
> {
  let result: Transport;
  try {
    result = await send(
      'PUT',
      chapterEndpoint(`/${encodeURIComponent(chapterId)}/settlement`, projectId),
      payload,
    );
  } catch {
    return { kind: 'failed', code: 'network_error', message: '网络请求失败，请检查服务是否在线。' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized'
      ? { kind: 'unauthorized' }
      : { kind: 'failed', code: 'network_error', message: result.detail || '网络请求失败。' };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.ok) {
    const body = (result.payload ?? {}) as { settlement: ChapterSettlementRecord };
    return { kind: 'ok', settlement: body.settlement };
  }
  return { kind: 'failed', code: errorCode(result.payload), message: detailOf(result.payload) };
}

export async function proposeCanonFromSettlement(
  projectId: string,
  chapterId: string,
  settlementId?: string,
): Promise<
  | { kind: 'ok'; proposal: { proposal_id: string; kind: string; status: string; message?: string } | null; unmatched_items: Array<{ kind: string; text: string; reason?: string; message?: string }>; message?: string; link?: string; settlement_id: string }
  | { kind: 'failed'; code: string; message: string }
  | { kind: 'unauthorized' }
> {
  let result: Transport;
  try {
    result = await send(
      'POST',
      chapterEndpoint(`/${encodeURIComponent(chapterId)}/settlement/propose-canon`, projectId),
      settlementId ? { settlement_id: settlementId } : {},
    );
  } catch {
    return { kind: 'failed', code: 'network_error', message: '网络请求失败，请检查服务是否在线。' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized'
      ? { kind: 'unauthorized' }
      : { kind: 'failed', code: 'network_error', message: result.detail || '网络请求失败。' };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.ok) {
    const body = (result.payload ?? {}) as {
      proposal: { proposal_id: string; kind: string; status: string } | null;
      unmatched_items?: Array<{ kind: string; text: string; reason?: string; message?: string }>;
      message?: string;
      link?: string;
      settlement_id: string;
    };
    return {
      kind: 'ok',
      proposal: body.proposal ?? null,
      unmatched_items: body.unmatched_items ?? [],
      message: body.message,
      link: body.link,
      settlement_id: body.settlement_id,
    };
  }
  const detail = (result.payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === 'object') {
    const typed = detail as { code?: unknown; message?: unknown };
    return {
      kind: 'failed',
      code: typeof typed.code === 'string' ? typed.code : 'proposal_failed',
      message: typeof typed.message === 'string' ? typed.message : `设定提案失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
    };
  }
  return {
    kind: 'failed',
    code: 'proposal_failed',
    message: typeof detail === 'string' && detail ? detail : `设定提案失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
  };
}

export async function runBatchSettlements(
  projectId: string,
  options: { chapterIds?: string[]; onlyMissing?: boolean; limit?: number } = {},
): Promise<BlueprintResult<BatchSettlementResponse>> {
  const result = await send(
    'POST',
    chapterEndpoint('/settlements/batch', projectId),
    {
      only_missing: options.onlyMissing ?? true,
      limit: options.limit ?? 6,
      ...(options.chapterIds?.length ? { chapter_ids: options.chapterIds } : {}),
    },
  );
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as BatchSettlementResponse };
}

// --- 章界接缝审稿（Phase 3） ------------------------------------------------------

export async function fetchLatestSeamReview(
  projectId: string,
  chapterId: string,
  signal?: AbortSignal,
  prevChapterId?: string,
): Promise<BlueprintResult<{ seam_review: ChapterSeamReviewResult | null }>> {
  const url = chapterEndpoint(`/${encodeURIComponent(chapterId)}/seam-review/latest`, projectId, {
    prev_chapter_id: prevChapterId,
  });
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  const payload = (result.payload ?? {}) as { seam_review?: ChapterSeamReviewResult | null };
  return { kind: 'ok', value: { seam_review: payload.seam_review ?? null } };
}

export async function runChapterSeamReview(
  projectId: string,
  chapterId: string,
  options: { prevChapterId?: string } = {},
): Promise<
  | { kind: 'ok'; seamReview: ChapterSeamReviewResult }
  | { kind: 'failed'; code: string; message: string }
  | { kind: 'unauthorized' }
> {
  let result: Transport;
  try {
    result = await send(
      'POST',
      chapterEndpoint(`/${encodeURIComponent(chapterId)}/seam-review`, projectId),
      options.prevChapterId ? { prev_chapter_id: options.prevChapterId } : {},
    );
  } catch {
    return { kind: 'failed', code: 'network_error', message: '网络请求失败，请检查服务是否在线。' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized'
      ? { kind: 'unauthorized' }
      : { kind: 'failed', code: 'network_error', message: result.detail || '网络请求失败。' };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.ok) {
    return { kind: 'ok', seamReview: result.payload as ChapterSeamReviewResult };
  }
  const detail = (result.payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === 'object') {
    const typed = detail as { code?: unknown; message?: unknown };
    return {
      kind: 'failed',
      code: typeof typed.code === 'string' ? typed.code : 'seam_review_failed',
      message: typeof typed.message === 'string' ? typed.message : `衔接检查失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
    };
  }
  return {
    kind: 'failed',
    code: 'seam_review_failed',
    message: typeof detail === 'string' && detail ? detail : `衔接检查失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
  };
}

export async function waiveSeamFinding(
  projectId: string,
  findingId: string,
  reason = '有意跳跃/悬念留白',
): Promise<
  | { kind: 'ok'; waiver: { id: string; finding_id: string; reason: string; scope: string } }
  | { kind: 'failed'; message: string }
  | { kind: 'unauthorized' }
> {
  const params = new URLSearchParams({ project_id: projectId });
  let result: Transport;
  try {
    result = await send(
      'POST',
      `/api/story/findings/${encodeURIComponent(findingId)}/waive?${params.toString()}`,
      { reason, scope: 'chapter' },
    );
  } catch {
    return { kind: 'failed', message: '网络请求失败，请检查服务是否在线。' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized'
      ? { kind: 'unauthorized' }
      : { kind: 'failed', message: result.detail || '网络请求失败。' };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.ok) {
    return {
      kind: 'ok',
      waiver: result.payload as { id: string; finding_id: string; reason: string; scope: string },
    };
  }
  return { kind: 'failed', message: detailOf(result.payload) };
}

// --- 五通道盲读审稿（reader-sim） -------------------------------------------------

export async function fetchLatestBlindReader(
  projectId: string,
  chapterId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<{ blind_reader: import('./types').ChapterBlindReaderResult | null }>> {
  const url = chapterEndpoint(`/${encodeURIComponent(chapterId)}/blind-reader/latest`, projectId);
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  const payload = (result.payload ?? {}) as { blind_reader?: import('./types').ChapterBlindReaderResult | null };
  return { kind: 'ok', value: { blind_reader: payload.blind_reader ?? null } };
}

export async function runChapterBlindReader(
  projectId: string,
  chapterId: string,
  options: { persona?: string; customPersonaNote?: string; windowChapters?: number } = {},
): Promise<
  | { kind: 'ok'; blindReader: import('./types').ChapterBlindReaderResult }
  | { kind: 'failed'; code: string; message: string }
  | { kind: 'unauthorized' }
> {
  let result: Transport;
  try {
    result = await send(
      'POST',
      chapterEndpoint(`/${encodeURIComponent(chapterId)}/blind-reader`, projectId),
      {
        persona: options.persona ?? 'general_first_reader',
        custom_persona_note: options.customPersonaNote ?? null,
        window_chapters: options.windowChapters ?? 3,
      },
    );
  } catch {
    return { kind: 'failed', code: 'network_error', message: '网络请求失败，请检查服务是否在线。' };
  }
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized'
      ? { kind: 'unauthorized' }
      : { kind: 'failed', code: 'network_error', message: result.detail || '网络请求失败。' };
  }
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.ok) {
    return { kind: 'ok', blindReader: result.payload as import('./types').ChapterBlindReaderResult };
  }
  const detail = (result.payload as { detail?: unknown } | null)?.detail;
  if (detail && typeof detail === 'object') {
    const typed = detail as { code?: unknown; message?: unknown };
    return {
      kind: 'failed',
      code: typeof typed.code === 'string' ? typed.code : 'blind_reader_failed',
      message: typeof typed.message === 'string' ? typed.message : `盲读审稿失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
    };
  }
  return {
    kind: 'failed',
    code: 'blind_reader_failed',
    message: typeof detail === 'string' && detail ? detail : `盲读审稿失败（${authorErrorDetail(`http_${result.response.status}`)}）`,
  };
}

// --- 连续草稿观察清单汇总（WP-10） ------------------------------------------------

export async function fetchObservationDigest(
  projectId: string,
  signal?: AbortSignal,
): Promise<BlueprintResult<import('./types').ObservationDigest>> {
  const url = `/api/story/workflows/observation-digest?project_id=${encodeURIComponent(projectId)}`;
  const result = await send('GET', url, undefined, signal);
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'refused', message: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as import('./types').ObservationDigest };
}

export async function runObservationDigestSettlements(
  projectId: string,
  options: { onlyMissing?: boolean; limit?: number } = {},
): Promise<
  | { kind: 'ok'; value: import('./types').BatchSettlementResponse }
  | { kind: 'failed'; detail: string }
  | { kind: 'unauthorized' }
> {
  const url = `/api/story/workflows/observation-digest/run-settlements?project_id=${encodeURIComponent(projectId)}`;
  const result = await send('POST', url, {
    only_missing: options.onlyMissing ?? true,
    limit: options.limit ?? 6,
  });
  if (isTransportFailure(result)) {
    return result.kind === 'unauthorized' ? { kind: 'unauthorized' } : { kind: 'failed', detail: result.detail };
  }
  if (!result.response.ok) return { kind: 'failed', detail: detailOf(result.payload) };
  return { kind: 'ok', value: result.payload as import('./types').BatchSettlementResponse };
}
