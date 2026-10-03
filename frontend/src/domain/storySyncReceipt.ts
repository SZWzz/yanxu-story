/**
 * §1.2 公开回执的 **camelCase 形态**（Plan B Task 5 Step 1）。
 *
 * 后端那半是 snake_case 白名单投影；前端只在这里做一次映射，且只有一处类型。
 * 这样若 Task 4 实际落地的字段名与草稿有出入，改动面就只是这一个文件 —— 消费方
 * （service / store / 合并逻辑 / 通知界面）全部只认这里的名字。
 *
 * 三条不能让步的规则：
 *
 * 1. **整份拒绝，不做部分接受**：任何一份 document 条目坏掉（缺 promotion_id、edits
 *    不是数组……）都让整份回执变 `malformed`。半个插入计划比没有计划更危险 ——
 *    客户端会以为自己已经知道了服务端做过什么。
 * 2. **相位由稳定 code 推出，不由 HTTP 成败推出**：`unknown` 永远优先（不知道就别写），
 *    其次是 `held`（服务端拒绝了，或在等作者裁决），再是 `pending`。保存成功与同步成功
 *    是两件独立的事（§1.2）。
 * 3. **不猜**：`legacy_receipt_unavailable` 与"没有回执"都归到 `none`，客户端据此重新读盘
 *    走既有差异处理，绝不合成一份历史 promotion。
 */

import type { PromotionReceipt, ServerEdit } from './markerInsertions';

/**
 * 客户端下一步能做什么。名字描述的是**客户端动作**，不是后端的字段值：
 * - `none`：没有回执（普通文稿，或这份 operation 早于新协议）⇒ 重新读盘 + 既有差异处理。
 * - `synced`：promotion 已落盘（或本来就无 marker 可补）⇒ 可以放心以 promotedSent 为基准。
 * - `pending`：服务端还在做 ⇒ 冻结排队写入，稍后只读重查。
 * - `held`：服务端明确拒绝或在等作者裁决（needs_decision / blocked_dependency /
 *   cas_conflict / invalid_plan / receipt_too_large）⇒ 冻结排队写入并把状态显示出来。
 * - `unknown`：结果未知 ⇒ 不允许盲目覆盖。
 * - `malformed`：回执形状不认识 ⇒ 当没有回执处理，但要说出来。
 */
export type ReceiptPhase = 'none' | 'synced' | 'pending' | 'held' | 'unknown' | 'malformed';

/** 一份被 promotion 的文档：正好是合并层要吃的 `PromotionReceipt`，外加路径与状态。 */
export interface StorySyncDocument extends PromotionReceipt {
  /** 项目相对路径，也是 `promotion.documents` 的键。 */
  path: string;
  /** 服务端给的稳定状态码（applied / pending / cas_conflict / ...），原样保留。 */
  status: string;
}

export interface StorySyncState {
  status: string;
  receiptId: string;
  authorOperationId: string;
  triggerModule: string | null;
  needsDecision: string[];
  warnings: string[];
  blockedDependency: string | null;
  skipped: string[];
  documents: Record<string, StorySyncDocument>;
}

export interface NormalizedReceipt {
  /** 能安全消费的回执；`malformed` 与 `none` 时为 null。 */
  state: StorySyncState | null;
  phase: ReceiptPhase;
}

/** 只有这些状态码允许客户端继续；其余一律整份拒绝。 */
const HELD_STATUSES = new Set([
  'cas_conflict',
  'invalid_plan',
  'receipt_too_large',
  'source_mismatch',
  'blocked',
  'needs_decision',
  'skipped',
  'refused',
]);
const PENDING_STATUSES = new Set(['pending', 'running', 'in_progress']);
const UNKNOWN_STATUSES = new Set(['outcome_unknown', 'unknown']);
const SYNCED_STATUSES = new Set(['applied', 'synced', 'unchanged', 'noop']);

/** 服务端在 GET 上回给我们的 `phase`。认得出来的照用，认不出来就按回执内容推。 */
const SERVER_PHASE: Record<string, ReceiptPhase> = {
  applied: 'synced',
  synced: 'synced',
  pending: 'pending',
  running: 'pending',
  outcome_unknown: 'unknown',
  unknown: 'unknown',
  legacy_receipt_unavailable: 'none',
  not_found: 'none',
  skipped: 'held',
  cas_conflict: 'held',
  invalid_plan: 'held',
  receipt_too_large: 'held',
  source_mismatch: 'held',
};

export function normalizeReceiptPhase(raw: unknown): ReceiptPhase | null {
  if (typeof raw !== 'string') return null;
  return SERVER_PHASE[raw] ?? null;
}

function obj(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function stringList(value: unknown): string[] | null {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value)) return null;
  return value.every((item) => typeof item === 'string') ? (value as string[]) : null;
}

/** `blocked_dependency` 可能是裸 code、`{code}` 或 `{code, message}`；只留 code。 */
function dependencyCode(value: unknown): string | null {
  if (value === undefined || value === null) return null;
  if (typeof value === 'string') return value;
  const record = obj(value);
  if (record && typeof record.code === 'string') return record.code;
  return null;
}

function serverEdits(value: unknown): ServerEdit[] | null {
  if (!Array.isArray(value)) return null;
  const edits: ServerEdit[] = [];
  for (const item of value) {
    const record = obj(item);
    if (!record) return null;
    if (typeof record.line !== 'number' || typeof record.text !== 'string') return null;
    if (record.removeText !== undefined && typeof record.removeText !== 'string') return null;
    edits.push({
      line: record.line,
      text: record.text,
      ...(record.removeText === undefined ? {} : { removeText: record.removeText }),
    });
  }
  return edits;
}

/**
 * 按稳定 code 推相位。优先级是刻意的：`unknown` > `held` > `pending` > `synced`。
 * 一份回执里只要有一份文档结果未知，整份都不能当已知处理。
 */
export function deriveReceiptPhase(
  status: string,
  documents: Record<string, StorySyncDocument>,
  extras: { needsDecision?: readonly string[]; blockedDependency?: string | null } = {},
): ReceiptPhase {
  const codes = [status, ...Object.values(documents).map((document) => document.status)];
  if (codes.some((code) => UNKNOWN_STATUSES.has(code))) return 'unknown';
  if ((extras.needsDecision?.length ?? 0) > 0 || (extras.blockedDependency ?? null) !== null) return 'held';
  if (codes.some((code) => HELD_STATUSES.has(code))) return 'held';
  if (codes.some((code) => PENDING_STATUSES.has(code))) return 'pending';
  if (codes.every((code) => SYNCED_STATUSES.has(code))) return 'synced';
  // An unrecognised stable code is not "fine": the client has nothing to act on, so it
  // must not treat the write as settled either.
  return 'held';
}

/**
 * snake_case → camelCase，外加整份校验。`documentId` 只是给缺失的 author_operation_id
 * 兜底用的上下文，不参与身份判断。
 */
export function normalizeStoryReceipt(raw: unknown): NormalizedReceipt {
  const receipt = obj(raw);
  if (!receipt) return { state: null, phase: 'none' };

  if (
    typeof receipt.status !== 'string'
    || receipt.status === ''
    || typeof receipt.receipt_id !== 'string'
    || typeof receipt.author_operation_id !== 'string'
  ) {
    return { state: null, phase: 'malformed' };
  }

  const needsDecision = stringList(receipt.needs_decision);
  const warnings = stringList(receipt.warnings);
  if (needsDecision === null || warnings === null) return { state: null, phase: 'malformed' };

  const promotion = obj(receipt.promotion);
  if (!promotion) return { state: null, phase: 'malformed' };
  const rawDocuments = obj(promotion.documents);
  if (!rawDocuments) return { state: null, phase: 'malformed' };
  const skipped = stringList(promotion.skipped);
  if (skipped === null) return { state: null, phase: 'malformed' };

  const documents: Record<string, StorySyncDocument> = {};
  for (const [path, entry] of Object.entries(rawDocuments)) {
    const record = obj(entry);
    if (!record) return { state: null, phase: 'malformed' };
    const edits = serverEdits(record.edits);
    if (edits === null) return { state: null, phase: 'malformed' };
    if (
      typeof record.document_id !== 'string'
      || typeof record.promotion_id !== 'string'
      || typeof record.status !== 'string'
      || typeof record.source_fingerprint !== 'string'
      || typeof record.content_fingerprint !== 'string'
    ) {
      return { state: null, phase: 'malformed' };
    }
    documents[path] = {
      path,
      documentId: record.document_id,
      authorOperationId: receipt.author_operation_id,
      promotionId: record.promotion_id,
      status: record.status,
      sourceFingerprint: record.source_fingerprint,
      fingerprint: record.content_fingerprint,
      edits,
    };
  }

  const blockedDependency = dependencyCode(receipt.blocked_dependency);
  const state: StorySyncState = {
    status: receipt.status,
    receiptId: receipt.receipt_id,
    authorOperationId: receipt.author_operation_id,
    triggerModule: typeof receipt.trigger_module === 'string' ? receipt.trigger_module : null,
    needsDecision,
    warnings,
    blockedDependency,
    skipped,
    documents,
  };
  return {
    state,
    phase: deriveReceiptPhase(state.status, documents, {
      needsDecision,
      blockedDependency,
    }),
  };
}

/**
 * promotion 之后这份文档的最终指纹。回执里没有这份文档（例如只 promotion 了别的文件）
 * 时返回 null：那时**不能**拿作者自己的指纹假装基准已经确定（§1.2）。
 */
export function promotedFingerprint(
  state: StorySyncState | null,
  documentId: string,
): string | null {
  if (!state) return null;
  for (const document of Object.values(state.documents)) {
    if (document.documentId === documentId) return document.fingerprint;
  }
  return null;
}

/** 回执里属于这一份文档的那笔 promotion；没有就是没有。 */
export function promotionFor(
  state: StorySyncState | null,
  documentId: string,
): StorySyncDocument | null {
  if (!state) return null;
  for (const document of Object.values(state.documents)) {
    if (document.documentId === documentId) return document;
  }
  return null;
}
