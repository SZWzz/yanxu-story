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

import { ChangeSet, Text } from '@codemirror/state';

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

/**
 * 把"相对原正文"的一批 ChangeSpec 变成**一个** CodeMirror `ChangeSet`。
 *
 * 只在这里构建一次，是因为每一笔 offset 都相对 `sourceText`；若每插一行就重算后续行号，
 * 第二笔会落进第一笔的块里（Plan B Task 5 Step 2 明确禁止）。
 */
export function serverChangeSet(sourceText: string, changes: readonly ChangeSpec[]): ChangeSet {
  if (changes.length === 0) return ChangeSet.empty(sourceText.length);
  return ChangeSet.of([...changes], sourceText.length);
}

/** CodeMirror 的 `Text` 与本地字符串之间唯一的往返方式：只以 `\n` 断行。 */
export function textOf(sourceText: string): Text {
  return Text.of(sourceText.split('\n'));
}

/**
 * 本地链是否碰到过这几行（1 基、按原正文数）。
 *
 * "目标标题/marker 行没被动过"必须能证明，而不是靠文本相似度猜：一行的范围被本地编辑
 * 覆盖过，变换就有歧义，调用方必须退回 `conflict`。
 */
export function localChainTouchesLines(
  sourceText: string,
  local: ChangeSet,
  lines: readonly number[],
): boolean {
  const starts = lineStarts(sourceText);
  const ranges = lines
    .map((line) => [starts[line - 1], starts[line] ?? sourceText.length] as const)
    .filter(([from, to]) => from !== undefined && to !== undefined);
  let touched = false;
  local.iterChanges((fromA, toA) => {
    for (const [from, to] of ranges) {
      // A pure insertion at the line boundary (fromA === toA === start) does not modify
      // the line itself, so it does not count as touching it.
      if (fromA === toA) {
        if (fromA > (from as number) && fromA < (to as number)) touched = true;
        continue;
      }
      if (fromA < (to as number) && toA > (from as number)) touched = true;
    }
  });
  return touched;
}

export type MergeOutcome =
  | { kind: 'merged'; promotedContent: string; draft: string; editorChanges: ChangeSet }
  | { kind: 'conflict'; problems: EditProblem[] };

/**
 * Step 4：把服务端那笔最小变更变换到作者当前草稿上（Plan B Task 5 Step 4）。
 *
 * 只有在下面每一条都能证明时才返回 `merged`：
 * - 本地链存在（程序化整篇替换后它是 `null` ⇒ 没有映射，不许猜）；
 * - `local` 确实把发送快照变成当前草稿（before/after 自检）；
 * - 服务端 ChangeSet 确实把发送快照变成回执说的 promoted 正文；
 * - 两个方向变换的结果一致（`server.map(local)` 与 `local.map(server)`）；
 * - 服务端要碰的目标行没有被本地链改过。
 *
 * 任何一条不成立都返回 `conflict`：**绝不静默丢掉插入**。
 */
export function mergeMappedEdits(input: {
  /** 发送给服务端的那一份正文（回执的 source）。 */
  sentText: string;
  /** 由 `planServerEdits` 得到、且必须是 apply 的计划。 */
  plan: Extract<EditPlan, { kind: 'apply' }>;
  /** 发送快照 → 当前草稿；null 表示本地链不可验证。 */
  local: ChangeSet | null;
  /** 编辑器此刻真正的正文。 */
  currentDraft: string;
  /** 服务端这几笔要落到的原正文行（1 基），用来做目标行守卫。 */
  targetLines: readonly number[];
}): MergeOutcome {
  const { sentText, plan, local, currentDraft } = input;
  if (local === null) {
    return {
      kind: 'conflict',
      problems: [{ code: 'local_chain_unverified', detail: 'no verifiable local edit chain for this snapshot' }],
    };
  }

  const source = textOf(sentText);
  const server = serverChangeSet(sentText, plan.changes);
  const promoted = server.apply(source);
  if (promoted.toString() !== plan.text) {
    return {
      kind: 'conflict',
      problems: [{ code: 'server_plan_mismatch', detail: 'the plan does not reproduce its own text' }],
    };
  }

  const current = local.apply(source);
  if (current.toString() !== currentDraft) {
    return {
      kind: 'conflict',
      problems: [
        { code: 'local_chain_mismatch', detail: 'the local change chain does not reproduce this draft' },
      ],
    };
  }

  if (input.targetLines.some((line) => line < 1 || line > lineStarts(sentText).length)) {
    return {
      kind: 'conflict',
      problems: [{ code: 'invalid_line', detail: 'a target line is outside the sent snapshot' }],
    };
  }
  if (localChainTouchesLines(sentText, local, input.targetLines)) {
    return {
      kind: 'conflict',
      problems: [
        {
          code: 'target_line_changed',
          detail: 'the author edited a line the promotion has to place a marker on',
        },
      ],
    };
  }

  const editorChanges = server.map(local);
  const merged = editorChanges.apply(current);
  const alternate = local.map(server, true).apply(promoted);
  if (!merged.eq(alternate)) {
    return {
      kind: 'conflict',
      problems: [{ code: 'change_mapping_mismatch', detail: 'the two mapping orders disagree' }],
    };
  }

  return {
    kind: 'merged',
    promotedContent: plan.text,
    draft: merged.toString(),
    editorChanges,
  };
}

/** 每份回执里所有编辑的目标行（1 基、按原正文数），用于目标行守卫。 */
export function targetLinesOf(edits: readonly ServerEdit[]): number[] {
  return [...new Set(edits.map((edit) => edit.line))].sort((left, right) => left - right);
}

export type PromotionSettlement =
  | {
      kind: 'settled';
      promotionId: string;
      /** 服务端已保存的 promotedSent：下一次保存的基准，不是最新草稿。 */
      promotedContent: string;
      /** 结算后缓冲区应当持有的正文。 */
      draft: string;
      /** promotion 之后的最终指纹。 */
      fingerprint: string;
      /** 发送快照 → promoted 的最小变更，交给编辑器；没有本地编辑时为 null。 */
      editorChanges: ChangeSet | null;
      /** 结算后草稿是否仍然领先于服务端已保存的那一版。 */
      dirty: boolean;
    }
  | { kind: 'noop'; promotionId: string; reason: 'duplicate' | 'empty' }
  | { kind: 'hold'; promotionId: string; problems: EditProblem[] };

/**
 * Step 4/5 的结算决策（纯逻辑）：这份回执落到"发送快照 = sentContent、缓冲区 = currentDraft"
 * 的这份文稿上，应该发生什么。它只做决定，不碰 store —— 原子写入是调用方的一次 `set`。
 */
export function planPromotionSettlement(input: {
  receipt: PromotionReceipt;
  sentContent: string;
  currentDraft: string;
  /** 发送快照 → currentDraft；null 表示本地链不可验证。 */
  localChanges: ChangeSet | null;
  expectedSourceFingerprint?: string;
  appliedPromotionIds?: readonly string[];
  budgetBytes?: number;
}): PromotionSettlement {
  const plan = planServerEdits(input.receipt, input.sentContent, {
    expectedSourceFingerprint: input.expectedSourceFingerprint,
    appliedPromotionIds: input.appliedPromotionIds,
    budgetBytes: input.budgetBytes,
  });
  const promotionId = input.receipt.promotionId;

  if (plan.kind === 'duplicate') return { kind: 'noop', promotionId, reason: 'duplicate' };
  if (plan.kind === 'rejected') return { kind: 'hold', promotionId, problems: plan.problems };

  if (plan.kind === 'empty') {
    // Nothing was inserted: the file is exactly what the author saved, so the promoted
    // base is the sent text itself.
    return { kind: 'noop', promotionId, reason: 'empty' };
  }

  if (input.currentDraft === input.sentContent) {
    return {
      kind: 'settled',
      promotionId,
      promotedContent: plan.text,
      draft: plan.text,
      fingerprint: input.receipt.fingerprint,
      editorChanges: serverChangeSet(input.sentContent, plan.changes),
      dirty: false,
    };
  }

  const merged = mergeMappedEdits({
    sentText: input.sentContent,
    plan,
    local: input.localChanges,
    currentDraft: input.currentDraft,
    targetLines: targetLinesOf(input.receipt.edits),
  });
  if (merged.kind === 'conflict') return { kind: 'hold', promotionId, problems: merged.problems };

  return {
    kind: 'settled',
    promotionId,
    promotedContent: merged.promotedContent,
    draft: merged.draft,
    fingerprint: input.receipt.fingerprint,
    editorChanges: merged.editorChanges,
    dirty: merged.draft !== merged.promotedContent,
  };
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
