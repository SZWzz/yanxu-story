/**
 * 服务端 marker 回执 → 本地 ChangeSet（Plan B §1.4 / §3 Task 5 的纯逻辑）。
 *
 * 这一层只回答一个问题：**这份回执能不能安全地套到这份正文本地上**。它不问网络、不碰 store，
 * 因此可以脱离编辑器单测。它做四件事，顺序就是计划 §1.4 的前四步：
 *
 * 1. 校验回执形状与公开预算（超限整体拒绝，**不截断**插入清单）；
 * 2. 按 `promotionId` 去重（重发只确认同一笔 promotion，绝不重复插入）；
 * 3. 确认本地正文就是服务端算计划时的那一份（`source_fingerprint` 不符 ⇒ `source_mismatch`）；
 * 4. 把"行号 + 要插/要替换的整行"换算成**一次构建、全部相对原正文**的 ChangeSet。
 *
 * 行契约是这里最容易出错的一处：服务端用 Python 的 `splitlines` 数行，而 JS 只认 `\n`。
 * 凡是两者会给出不同行数的字符（孤立 `\r`、`\v`、`\f`、`\x1c`-`\x1e`、`\x85`、`\u2028`、`\u2029`）
 * 一律**整体拒绝**并报 `line_contract_violation` —— 绝不猜一份行号。
 * CRLF 本身是安全的（两种算法都算一个换行），只是插入的行尾要跟着正文走，免得正文里混两种行尾。
 */

export interface ServerEdit {
  /** source 正文的 1 基行号。 */
  line: number;
  /** 只允许完整机器 marker 行：复制块把借来的 marker 换成自己的那一笔。 */
  removeText?: string;
  /** 新 marker 行，含换行。 */
  text: string;
}

export interface PromotionReceipt {
  documentId: string;
  authorOperationId: string;
  promotionId: string;
  sourceFingerprint: string;
  fingerprint: string;
  edits: ServerEdit[];
}

export interface EditProblem {
  code: string;
  detail: string;
}

export interface ChangeSpec {
  from: number;
  to: number;
  insert: string;
}

export type EditPlan =
  | { kind: 'apply'; changes: ChangeSpec[]; text: string; fingerprint: string }
  | { kind: 'duplicate'; promotionId: string }
  | { kind: 'empty' }
  | { kind: 'rejected'; problems: EditProblem[] };

export interface PlanOptions {
  /** 本地这一版正文的指纹（来自作者那次保存的回执）；与回执不符即拒绝。 */
  expectedSourceFingerprint?: string;
  /** 已经套过的 promotion ID；重发只确认，不重复插入。 */
  appliedPromotionIds?: readonly string[];
  /** 公开 story_sync 的预算，默认 64 KiB UTF-8。 */
  budgetBytes?: number;
}

const DEFAULT_BUDGET_BYTES = 64 * 1024;
const MARKER_RE = /^<!-- storyide:(entity|relationship|fact|thread):[^\s<>]+ -->$/;
// Python 的 str.splitlines 会在这里断开，而 JS 只认 \n ⇒ 行号必然对不上。
const PYTHON_ONLY_BREAK_RE = /[\v\f\u001c\u001d\u001e\u0085\u2028\u2029]|\r(?!\n)/;

function reject(...problems: EditProblem[]): EditPlan {
  return { kind: 'rejected', problems };
}

function utf8Length(value: string): number {
  return new TextEncoder().encode(value).length;
}

/** 每行的起始 offset（UTF-16 码元），只以 `\n` 断行。 */
function lineStarts(text: string): number[] {
  const starts = [0];
  for (let index = 0; index < text.length; index += 1) {
    if (text[index] === '\n') starts.push(index + 1);
  }
  return starts;
}

function lineText(text: string, starts: number[], line: number): string {
  const from = starts[line - 1];
  const nextStart = starts[line] ?? text.length;
  return text.slice(from, nextStart).replace(/\r?\n$/, '');
}

/** 正文用哪种行尾；插入的 marker 行跟着它，正文里不混两种。 */
function terminatorOf(text: string): string {
  return text.includes('\r\n') ? '\r\n' : '\n';
}

function normalizeTerminator(value: string, terminator: string): string {
  return terminator === '\n' ? value : value.replace(/\n/g, terminator);
}

export function applyChanges(text: string, changes: readonly ChangeSpec[]): string {
  let result = text;
  for (const change of [...changes].sort((left, right) => right.from - left.from)) {
    result = `${result.slice(0, change.from)}${change.insert}${result.slice(change.to)}`;
  }
  return result;
}

export function planServerEdits(
  receipt: PromotionReceipt,
  sourceText: string,
  options: PlanOptions = {},
): EditPlan {
  if (!receipt || typeof receipt !== 'object' || !Array.isArray(receipt.edits)) {
    return reject({ code: 'malformed_receipt', detail: 'receipt.edits must be an array' });
  }
  if (typeof receipt.promotionId !== 'string' || typeof receipt.fingerprint !== 'string') {
    return reject({
      code: 'malformed_receipt',
      detail: 'promotionId and fingerprint are required',
    });
  }

  const budget = options.budgetBytes ?? DEFAULT_BUDGET_BYTES;
  if (utf8Length(JSON.stringify(receipt)) > budget) {
    return reject({
      code: 'receipt_too_large',
      detail: `receipt exceeds ${budget} bytes; refusing to apply a truncated plan`,
    });
  }

  if (options.appliedPromotionIds?.includes(receipt.promotionId)) {
    return { kind: 'duplicate', promotionId: receipt.promotionId };
  }

  if (
    options.expectedSourceFingerprint !== undefined
    && options.expectedSourceFingerprint !== receipt.sourceFingerprint
  ) {
    return reject({
      code: 'source_mismatch',
      detail: 'the local text is not the snapshot this plan was computed from',
    });
  }

  if (PYTHON_ONLY_BREAK_RE.test(sourceText)) {
    return reject({
      code: 'line_contract_violation',
      detail: 'the text contains a break python splitlines counts and LF scanning does not',
    });
  }

  if (receipt.edits.length === 0) return { kind: 'empty' };

  const starts = lineStarts(sourceText);
  const terminator = terminatorOf(sourceText);
  const problems: EditProblem[] = [];
  const changes: ChangeSpec[] = [];
  const seenLines = new Set<number>();

  for (const edit of receipt.edits) {
    if (!edit || typeof edit !== 'object') {
      problems.push({ code: 'malformed_edit', detail: 'edit must be an object' });
      continue;
    }
    const { line } = edit;
    if (!Number.isInteger(line) || line < 1 || line > starts.length) {
      problems.push({ code: 'invalid_line', detail: `line ${String(line)} is out of range` });
      continue;
    }
    if (seenLines.has(line)) {
      problems.push({ code: 'duplicate_line', detail: `two edits target line ${line}` });
      continue;
    }
    seenLines.add(line);

    if (typeof edit.text !== 'string' || !edit.text.endsWith('\n')) {
      problems.push({ code: 'invalid_marker', detail: `line ${line}: text must end with a newline` });
      continue;
    }
    const text = edit.text;
    if (!MARKER_RE.test(text.replace(/\r?\n$/, ''))) {
      problems.push({ code: 'invalid_marker', detail: `line ${line}: text is not a marker line` });
      continue;
    }

    const from = starts[line - 1];
    if (edit.removeText === undefined) {
      changes.push({ from, to: from, insert: normalizeTerminator(text, terminator) });
      continue;
    }
    if (!MARKER_RE.test(edit.removeText)) {
      problems.push({
        code: 'invalid_marker',
        detail: `line ${line}: removeText must be a complete marker line`,
      });
      continue;
    }
    if (edit.removeText !== lineText(sourceText, starts, line)) {
      problems.push({
        code: 'remove_text_mismatch',
        detail: `line ${line}: removeText is not the line that is actually there`,
      });
      continue;
    }
    changes.push({
      // 整行替换：`to` 必须覆盖到**下一行行首**（连这一行的行尾一起换掉），
      // 否则旧行尾会留下一个空行。
      from,
      to: starts[line] ?? sourceText.length,
      insert: normalizeTerminator(text, terminator),
    });
  }

  if (problems.length > 0) return reject(...problems);
  return {
    kind: 'apply',
    changes,
    text: applyChanges(sourceText, changes),
    fingerprint: receipt.fingerprint,
  };
}
