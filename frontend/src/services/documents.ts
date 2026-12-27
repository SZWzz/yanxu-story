/**
 * Typed client for the document workspace APIs.
 *
 * Every call here answers one of the plan's §5 actions (list, open, rename, move,
 * trash, restore, import, export, search). The tree is assembled from two listings —
 * see `domain/tree.ts` for why neither is enough on its own — and every write keeps
 * the precondition the backend demands: an `operation_id` on the mutating calls, and
 * a fingerprint on the ones that replace text.
 */

import type { DocumentRecord, NotesListing } from '../domain/tree';
import {
  deriveReceiptPhase,
  normalizeReceiptPhase,
  normalizeStoryReceipt,
  promotedFingerprint,
  type ReceiptPhase,
  type StorySyncState,
} from '../domain/storySyncReceipt';

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };

export type TreeResult =
  | { kind: 'ok'; notes: NotesListing; documents: DocumentRecord[] }
  | Unauthorized
  | Failure;

export interface TrashEntry {
  trash_id: string;
  kind: 'document' | 'folder';
  path: string;
  trashed_documents: number;
  document_ids: string[];
  available: boolean;
  trashed_at: string | null;
}

export type TrashResult =
  | { kind: 'ok'; entries: TrashEntry[] }
  | Unauthorized
  | Failure;

/** What a delete covers. The dialog renders these numbers; it never computes its own. */
export interface DeleteImpact {
  path: string;
  kind: string;
  documents: number;
  chapters: number;
  chapter_ids: string[];
  entries: number;
}

export type TrashAction =
  | { kind: 'applied'; trashId: string; trashedDocuments: number; affectedChapters: string[] }
  /** The target holds content, so the backend refused and reported what it covers. */
  | { kind: 'needs-confirmation'; impact: DeleteImpact | null }
  /** The same operation id is still marked running: the outcome is genuinely unknown. */
  | { kind: 'unknown'; detail: string }
  | Unauthorized
  | Failure;

export type RestoreAction =
  | { kind: 'applied'; restoredDocuments: number }
  | { kind: 'target-exists'; detail: string }
  | { kind: 'unknown'; detail: string }
  | Unauthorized
  | Failure;

export type RenameAction =
  | { kind: 'applied'; documentId: string | null; path: string; movedChapters: number }
  | { kind: 'target-exists'; detail: string }
  | { kind: 'unknown'; detail: string }
  | Unauthorized
  | Failure;

export interface ImportItemResult {
  path: string;
  status: 'imported' | 'skipped' | 'conflict' | 'rejected';
  error_code?: string;
  document_id?: string | null;
  replayed?: boolean;
  message?: string;
}

export type ImportResult =
  | { kind: 'ok'; imported: number; skipped: number; conflicts: number; rejected: number; items: ImportItemResult[] }
  | Unauthorized
  | Failure;

export interface ExportItem {
  path: string | null;
  document_id?: string | null;
  status: 'exported' | 'not_found' | 'too_large';
  content?: string;
  trashed?: boolean;
}

export type ExportResult = { kind: 'ok'; items: ExportItem[]; totalBytes: number; truncated: boolean } | Unauthorized | Failure;

/** One hit from `GET /api/search`. `context` is server-marked text, so it is rendered
 * as a string and never as HTML. `plain_snippet` + `highlights` avoid HTML entirely. */
export interface SearchHitPayload {
  name: string;
  path: string;
  folder: string;
  matches: Array<{
    line_number: number;
    context: string;
    plain_snippet?: string;
    highlights?: Array<[number, number]>;
  }>;
}

export type SearchResults = { kind: 'ok'; hits: SearchHitPayload[]; hasMore: boolean } | Unauthorized | Failure;

type Code = { code?: unknown; message?: unknown; impact?: unknown };

function codes(body: unknown): { code: string; detail: string; impact: unknown } {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return { code: detail, detail, impact: null };
  const typed = (detail ?? {}) as Code;
  return {
    code: typeof typed.code === 'string' ? typed.code : 'unknown_code',
    detail: typeof typed.message === 'string' ? typed.message : 'http error',
    impact: typed.impact ?? null,
  };
}

async function send(
  method: string,
  url: string,
  init: { body?: unknown; signal?: AbortSignal } = {},
): Promise<{ response: Response; body: unknown } | Failure | { kind: 'unauthorized' }> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: init.body === undefined ? undefined : { 'content-type': 'application/json' },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: init.signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const body: unknown = await response.json().catch(() => null);
  return { response, body };
}

function isFailure(value: unknown): value is Failure {
  return typeof value === 'object' && value !== null && (value as Failure).kind === 'failed';
}

function isUnauthorized(value: unknown): value is Unauthorized {
  return typeof value === 'object' && value !== null && (value as Unauthorized).kind === 'unauthorized';
}

const query = (projectId: string, extra = '') =>
  `project_id=${encodeURIComponent(projectId)}${extra ? `&${extra}` : ''}`;

/**
 * Loads the tree. The scan runs first and is additive by contract (`POST
 * /api/documents/scan` never moves or rewrites a file), so a markdown file created in
 * another editor gets an identity instead of being invisible to the workspace.
 */
export async function fetchDocumentTree(projectId: string, signal?: AbortSignal): Promise<TreeResult> {
  const scan = await send('POST', `/api/documents/scan?${query(projectId)}`, { signal });
  if (isFailure(scan) || isUnauthorized(scan)) return scan;

  const notes = await send('GET', `/api/notes?${query(projectId)}`, { signal });
  if (isFailure(notes) || isUnauthorized(notes)) return notes;
  if (!notes.response.ok) return { kind: 'failed', detail: codes(notes.body).detail };

  const documents = await send('GET', `/api/documents?${query(projectId, 'limit=2000')}`, { signal });
  if (isFailure(documents) || isUnauthorized(documents)) return documents;
  if (!documents.response.ok) return { kind: 'failed', detail: codes(documents.body).detail };

  const notesBody = notes.body as Partial<NotesListing> | null;
  const documentsBody = documents.body as { documents?: DocumentRecord[]; has_more?: boolean } | null;
  if (!notesBody || !Array.isArray(notesBody.notes) || !Array.isArray(notesBody.folders)) {
    return { kind: 'failed', detail: 'malformed notes listing' };
  }
  if (!documentsBody || !Array.isArray(documentsBody.documents)) {
    return { kind: 'failed', detail: 'malformed document registry' };
  }
  if (documentsBody.has_more) {
    // Silently drawing the first 2000 identities would make files look unregistered.
    return { kind: 'failed', detail: 'too many documents for one page' };
  }
  return {
    kind: 'ok',
    notes: { notes: notesBody.notes, folders: notesBody.folders },
    documents: documentsBody.documents,
  };
}

export async function readDocument(
  projectId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<{ kind: 'ok'; path: string; content: string; fingerprint: string; truncated: boolean } | Unauthorized | Failure> {
  const result = await send(
    'GET',
    `/api/documents/${encodeURIComponent(documentId)}?${query(projectId, 'include=content')}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const document = (result.body as { document?: Record<string, unknown> } | null)?.document;
  if (
    !document ||
    typeof document.path !== 'string' ||
    typeof document.content !== 'string' ||
    typeof document.content_fingerprint !== 'string'
  ) {
    return { kind: 'failed', detail: 'malformed document payload' };
  }
  return {
    kind: 'ok',
    path: document.path,
    content: document.content,
    fingerprint: document.content_fingerprint,
    truncated: document.content_truncated === true,
  };
}

export async function fetchTrash(projectId: string, signal?: AbortSignal): Promise<TrashResult> {
  const result = await send('GET', `/api/documents/trash?${query(projectId)}`, { signal });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const entries = (result.body as { entries?: unknown } | null)?.entries;
  if (!Array.isArray(entries)) return { kind: 'failed', detail: 'malformed trash listing' };
  return { kind: 'ok', entries: entries as TrashEntry[] };
}

/**
 * Deletes into the project trash. `confirmChildren` is only sent after the author has
 * seen the impact the backend reported, so the dialog cannot understate a folder.
 */
export async function trashPath(
  projectId: string,
  path: string,
  operationId: string,
  options: { confirmChildren?: boolean } = {},
): Promise<TrashAction> {
  const result = await send('POST', `/api/documents/trash?${query(projectId)}`, {
    body: { path, operation_id: operationId, confirm_children: options.confirmChildren === true },
  });
  if (isFailure(result)) return { kind: 'unknown', detail: result.detail };
  if (isUnauthorized(result)) return result;
  if (result.response.status === 408 || result.response.status >= 500) return { kind: 'unknown', detail: `HTTP ${result.response.status}` };
  if (result.response.ok) {
    const body = result.body as { trash_id?: string; trashed_documents?: number; affected_chapters?: string[] };
    if (!body || typeof body.trash_id !== 'string' || !body.trash_id || !Number.isInteger(body.trashed_documents) || Number(body.trashed_documents) < 0
      || (body.affected_chapters !== undefined && (!Array.isArray(body.affected_chapters) || body.affected_chapters.some((id) => typeof id !== 'string')))) {
      return { kind: 'unknown', detail: 'malformed trash receipt' };
    }
    return {
      kind: 'applied',
      trashId: String(body?.trash_id ?? operationId),
      trashedDocuments: Number(body?.trashed_documents ?? 0),
      affectedChapters: Array.isArray(body?.affected_chapters) ? body.affected_chapters : [],
    };
  }
  const { code, detail, impact } = codes(result.body);
  if (code === 'confirmation_required') {
    return { kind: 'needs-confirmation', impact: (impact as DeleteImpact) ?? null };
  }
  if (code === 'outcome_unknown') return { kind: 'unknown', detail };
  return { kind: 'failed', detail };
}

export async function restoreTrash(projectId: string, trashId: string, operationId: string): Promise<RestoreAction> {
  const result = await send('POST', `/api/documents/restore?${query(projectId)}`, {
    body: { trash_id: trashId, operation_id: operationId },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok) {
    const body = result.body as { restored_documents?: number };
    return { kind: 'applied', restoredDocuments: Number(body?.restored_documents ?? 0) };
  }
  const { code, detail } = codes(result.body);
  if (code === 'restore_target_exists') return { kind: 'target-exists', detail };
  if (code === 'outcome_unknown') return { kind: 'unknown', detail };
  return { kind: 'failed', detail };
}

export async function movePath(
  projectId: string,
  oldPath: string,
  newPath: string,
  operationId: string,
): Promise<RenameAction> {
  const result = await send('POST', `/api/notes/move?${query(projectId)}`, {
    body: { oldPath, newPath, operation_id: operationId },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok) {
    const body = result.body as { document_id?: string | null; moved_chapters?: number; newPath?: string };
    return {
      kind: 'applied',
      documentId: body?.document_id ?? null,
      path: String(body?.newPath ?? newPath),
      movedChapters: Number(body?.moved_chapters ?? 0),
    };
  }
  const { code, detail } = codes(result.body);
  if (code === 'already_exists') return { kind: 'target-exists', detail };
  if (code === 'outcome_unknown') return { kind: 'unknown', detail };
  return { kind: 'failed', detail };
}

export async function moveFolder(
  projectId: string,
  oldPath: string,
  newPath: string,
  operationId: string,
): Promise<RenameAction> {
  const result = await send('POST', `/api/folders/move?${query(projectId)}`, {
    body: { oldPath, newPath, operation_id: operationId },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.ok) {
    const body = result.body as { moved_documents?: number; moved_chapters?: number };
    return {
      kind: 'applied',
      documentId: null,
      path: newPath,
      movedChapters: Number(body?.moved_chapters ?? 0),
    };
  }
  const { code, detail } = codes(result.body);
  if (code === 'already_exists') return { kind: 'target-exists', detail };
  if (code === 'outcome_unknown') return { kind: 'unknown', detail };
  return { kind: 'failed', detail };
}

export async function createFolder(projectId: string, path: string): Promise<{ kind: 'ok' } | Unauthorized | Failure> {
  const result = await send('POST', `/api/folders?${query(projectId)}`, { body: { path } });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  return { kind: 'ok' };
}

/**
 * 建一份新文稿（Figma 附录 B · 016）。
 *
 * 走的是既有的一处写入端点（`POST /api/notes/{path}`，带 `if_absent`）——
 * 建一份空文稿与"保存一份文稿"在同一条路上，不需要第二个入口。
 */
export async function createNote(
  projectId: string,
  path: string,
  content: string,
  operationId: string,
): Promise<{ kind: 'ok' } | { kind: 'target-exists' } | Unauthorized | Failure> {
  const result = await send(
    'POST',
    `/api/notes/${path.split('/').map(encodeURIComponent).join('/')}?${query(projectId)}`,
    { body: { content, if_absent: true, operation_id: operationId } },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) {
    const { code, detail } = codes(result.body);
    if (code === 'already_exists') return { kind: 'target-exists' };
    return { kind: 'failed', detail };
  }
  return { kind: 'ok' };
}

export async function importBatch(
  projectId: string,
  batchId: string,
  items: Array<{ path: string; content: string }>,
  conflict: 'error' | 'skip' | 'rename' | 'overwrite' = 'error',
): Promise<ImportResult> {
  const result = await send('POST', `/api/documents/import?${query(projectId)}`, {
    body: { batch_id: batchId, items, conflict },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as Partial<Record<'imported' | 'skipped' | 'conflicts' | 'rejected', number>> & {
    items?: unknown;
  };
  if (!Array.isArray(body?.items)) return { kind: 'failed', detail: 'malformed import report' };
  return {
    kind: 'ok',
    imported: Number(body.imported ?? 0),
    skipped: Number(body.skipped ?? 0),
    conflicts: Number(body.conflicts ?? 0),
    rejected: Number(body.rejected ?? 0),
    items: body.items as ImportItemResult[],
  };
}

/** Limits enforced by DocumentService.import_batch. Keep picker preflight aligned. */
export const DOCUMENT_IMPORT_MAX_ITEMS = 500;
export const DOCUMENT_IMPORT_MAX_ITEM_BYTES = 2_000_000;

/** Asks the backend for the text and hands the bytes to the browser as downloads.
 * The app never builds file content out of what it thinks the document contains. */
export async function exportBatch(
  projectId: string,
  selector: { documentIds?: string[]; paths?: string[] },
): Promise<ExportResult> {
  const result = await send('POST', `/api/documents/export?${query(projectId)}`, {
    body: { document_ids: selector.documentIds ?? [], paths: selector.paths ?? [] },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as { items?: unknown; total_bytes?: number; truncated?: boolean };
  if (!Array.isArray(body?.items)) return { kind: 'failed', detail: 'malformed export payload' };
  return {
    kind: 'ok',
    items: body.items as ExportItem[],
    totalBytes: Number(body.total_bytes ?? 0),
    truncated: body.truncated === true,
  };
}

/**
 * 跨全书替换（2026-11-24 创作者缺失功能 3）。
 *
 * `dryRun=true` 只报命中与上下文，不写盘。真写时逐篇走 CAS 保存，
 * 任一篇失败就停并返回 `status: "partial"` —— 界面必须如实说「已替换 N 篇」。
 */
export interface ReplaceHit {
  offset: number;
  line: number;
  context: string;
}

export interface ReplaceFile {
  path: string;
  document_id: string;
  hits: ReplaceHit[];
  hit_count: number;
}

export interface ReplaceReport {
  dry_run: boolean;
  find: string;
  replace: string;
  total_hits: number;
  files: ReplaceFile[];
  replaced_files: number;
  failed_files: number;
  failure?: { path: string; detail: string } | null;
  status: 'preview' | 'ok' | 'partial';
}

export type ReplaceResult = { kind: 'ok'; report: ReplaceReport } | Failure | Unauthorized;

export async function replaceInDocuments(
  projectId: string,
  input: {
    find: string;
    replace: string;
    dryRun: boolean;
    paths?: string[];
    caseSensitive?: boolean;
    useRegex?: boolean;
    includePaths?: string[];
  },
): Promise<ReplaceResult> {
  const result = await send('POST', `/api/documents/replace?${query(projectId)}`, {
    body: {
      find: input.find,
      replace: input.replace,
      dry_run: input.dryRun,
      ...(input.paths ? { paths: input.paths } : {}),
      ...(input.caseSensitive !== undefined ? { case_sensitive: input.caseSensitive } : {}),
      ...(input.useRegex !== undefined ? { use_regex: input.useRegex } : {}),
      ...(input.includePaths !== undefined ? { include_paths: input.includePaths } : {}),
    },
  });
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as Partial<ReplaceReport> | null;
  if (!body || !Array.isArray(body.files)) return { kind: 'failed', detail: '替换响应结构无效' };
  return { kind: 'ok', report: body as ReplaceReport };
}

export function downloadText(path: string, content: string): void {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = path.split('/').pop() || 'document.md';
  anchor.click();
  // Revoking synchronously can cancel the download in some engines; leave it to GC.
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

export async function searchNotes(
  projectId: string,
  needle: string,
  signal?: AbortSignal,
): Promise<SearchResults> {
  const result = await send(
    'GET',
    `/api/search?${query(projectId, `q=${encodeURIComponent(needle)}&limit=50`)}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as { results?: unknown; pagination?: { has_more?: boolean } };
  if (!body || !Array.isArray(body.results)) return { kind: 'failed', detail: 'malformed search payload' };
  return {
    kind: 'ok',
    hits: body.results as SearchHitPayload[],
    hasMore: body.pagination?.has_more === true,
  };
}

/**
 * A fresh id per attempt. Reusing one turns a retry into a journal replay, which
 * is exactly what must not happen after a write whose outcome is unknown.
 */
import { newOperationId } from '../lib/operationId';

export { newOperationId };

export type SaveResult =
  | {
      kind: 'ok';
      /**
       * The final fingerprint on disk. It is the promotion 后的指纹 when this save
       * triggered one, and the author's own otherwise (§1.2).
       */
      fingerprint: string;
      /** This author operation's own fingerprint; never rewritten by a later promotion. */
      authorFingerprint: string;
      path: string;
      replayed: boolean;
      /** §1.2 白名单投影的 camelCase 形态；`null` 表示这份文稿没有回执。 */
      storySync: StorySyncState | null;
      receiptPhase: ReceiptPhase;
    }
  | { kind: 'conflict'; message: string }
  | { kind: 'outcome-unknown'; operationId: string; message: string }
  | Unauthorized
  | Failure;

/**
 * Conditional save of a plain document (§5.1: 保存携带 expected_fingerprint 和稳定
 * operation_id). Registered chapters are refused by the server and stay on the
 * chapter/revision API.
 *
 * The response may additionally carry `story_receipt` (§1.2). Two fingerprints come out
 * of it and they are deliberately not the same field: the author's own operation hash and
 * the hash after the promotion write. Collapsing them would let a promotion silently
 * rewrite the history of a save the author already made.
 */
export async function saveDocument(
  projectId: string,
  args: {
    documentId: string;
    content: string;
    expectedFingerprint: string;
    operationId: string;
    signal?: AbortSignal;
  },
): Promise<SaveResult> {
  const result = await send(
    'PUT',
    `/api/documents/${encodeURIComponent(args.documentId)}/content?${query(projectId)}`,
    {
      body: {
        content: args.content,
        expected_fingerprint: args.expectedFingerprint,
        operation_id: args.operationId,
      },
      signal: args.signal,
    },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;

  const { code, detail } = codes(result.body);
  if (result.response.ok) {
    const payload = (result.body ?? {}) as {
      content_fingerprint?: unknown;
      author_fingerprint?: unknown;
      path?: unknown;
      replayed?: unknown;
      story_receipt?: unknown;
    };
    if (typeof payload.content_fingerprint !== 'string' || typeof payload.path !== 'string') {
      return { kind: 'failed', detail: 'malformed save payload' };
    }
    const normalized = payload.story_receipt === undefined
      ? { state: null, phase: 'none' as ReceiptPhase }
      : normalizeStoryReceipt(payload.story_receipt);
    const authorFingerprint =
      typeof payload.author_fingerprint === 'string' ? payload.author_fingerprint : payload.content_fingerprint;
    // Only this document's own promotion may move its base. A receipt that promoted a
    // different file says nothing about the file we just wrote.
    const promoted = promotedFingerprint(normalized.state, args.documentId);
    return {
      kind: 'ok',
      fingerprint: promoted ?? payload.content_fingerprint,
      authorFingerprint,
      path: payload.path,
      replayed: payload.replayed === true,
      storySync: normalized.state,
      receiptPhase: normalized.phase,
    };
  }
  if (code === 'conflict_fingerprint' || (result.response.status === 409 && code === 'conflict_revision')) {
    return { kind: 'conflict', message: detail };
  }
  if (code === 'outcome_unknown') {
    return { kind: 'outcome-unknown', operationId: args.operationId, message: detail };
  }
  return { kind: 'failed', detail };
}

/**
 * §1.3 的**只读**回执查询：`GET /api/documents/{id}/story-sync-receipts/{operation_id}`。
 * 它不跑同步、不"顺便自愈"文件；没有回执时是同形 404，客户端据此重新读盘走既有
 * 差异处理。`legacy_receipt_unavailable` 也走到同一条路上 —— 不合成历史 promotion。
 */
export type ReceiptResult =
  | { kind: 'ok'; receipt: StorySyncState; phase: ReceiptPhase }
  | { kind: 'none' }
  | { kind: 'legacy' }
  | Unauthorized
  | Failure;

export async function fetchStoryReceipt(
  projectId: string,
  documentId: string,
  operationId: string,
  signal?: AbortSignal,
): Promise<ReceiptResult> {
  const result = await send(
    'GET',
    `/api/documents/${encodeURIComponent(documentId)}/story-sync-receipts/${encodeURIComponent(operationId)}?${query(projectId)}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) {
    const { code } = codes(result.body);
    return code === 'legacy_receipt_unavailable' ? { kind: 'legacy' } : { kind: 'none' };
  }
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };

  const body = (result.body ?? {}) as Record<string, unknown>;
  // The whitelist projection may be the body itself or nested under `receipt`; both are
  // the same shape, so unwrap once instead of maintaining two readers.
  const raw = typeof body.receipt === 'object' && body.receipt !== null ? body.receipt : body;
  const normalized = normalizeStoryReceipt(raw);
  if (!normalized.state) return { kind: 'failed', detail: 'malformed story receipt' };
  return {
    kind: 'ok',
    receipt: normalized.state,
    phase:
      normalizeReceiptPhase(body.phase)
      ?? normalized.phase
      ?? deriveReceiptPhase(normalized.state.status, normalized.state.documents),
  };
}

export type VersionResult =
  | {
      kind: 'ok';
      exists: boolean;
      trashed: boolean;
      escaped: boolean;
      fingerprint: string | null;
      size: number | null;
    }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

/**
 * The cheap "has this file changed under us" read (T12): one hash per document, no
 * text. Existence, being trashed and escaping the project are each their own answer,
 * because the author needs different words for each.
 */
export async function fetchDocumentVersion(
  projectId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<VersionResult> {
  const result = await send(
    'GET',
    `/api/documents/${encodeURIComponent(documentId)}/fingerprint?${query(projectId)}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = (result.body ?? {}) as Record<string, unknown>;
  if (
    typeof body.exists !== 'boolean' ||
    typeof body.trashed !== 'boolean' ||
    typeof body.escaped !== 'boolean' ||
    !(body.content_fingerprint === null || typeof body.content_fingerprint === 'string')
  ) {
    return { kind: 'failed', detail: 'malformed version payload' };
  }
  return {
    kind: 'ok',
    exists: body.exists,
    trashed: body.trashed,
    escaped: body.escaped,
    fingerprint: body.content_fingerprint as string | null,
    size: typeof body.size === 'number' ? body.size : null,
  };
}

export type OperationResult =
  | { kind: 'ok'; status: 'running' | 'applied' | 'failed' | 'outcome_unknown'; errorCode: string | null }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

/**
 * What the durable journal says about one write (§5.1 未知结果先查询 operation).
 * `applied` means the bytes are on disk even if the response never arrived, so the
 * caller must not send them again.
 */
export async function fetchDocumentOperation(
  projectId: string,
  operationId: string,
  signal?: AbortSignal,
): Promise<OperationResult> {
  const result = await send(
    'GET',
    `/api/documents/operations/${encodeURIComponent(operationId)}?${query(projectId)}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const operation = (result.body as { operation?: Record<string, unknown> } | null)?.operation;
  const status = operation?.status;
  if (
    status !== 'running' &&
    status !== 'applied' &&
    status !== 'failed' &&
    status !== 'outcome_unknown'
  ) {
    return { kind: 'failed', detail: 'malformed operation payload' };
  }
  return {
    kind: 'ok',
    status,
    errorCode: typeof operation?.error_code === 'string' ? operation.error_code : null,
  };
}
