/**
 * The line diff behind "看看这份成果会把目标改成什么" (T16).
 *
 * It runs in the browser on the two texts the author is already looking at, so no
 * second copy of the candidate is ever derived server-side. Common prefix/suffix runs
 * are trimmed first (an edit in the middle of a chapter stays cheap), untouched bodies
 * collapse into one row, and a genuinely unbounded comparison is reported as `coarse`
 * instead of being silently truncated — a UI that shows half a diff and looks like a
 * full one is worse than one that admits it did not check.
 */

export type DiffKind = 'same' | 'add' | 'del';

export interface DiffRow {
  kind: DiffKind;
  text: string;
  /** Consecutive `same` lines collapse into one row with a count. */
  count?: number;
}

export interface DiffResult {
  rows: DiffRow[];
  stats: { added: number; removed: number };
  coarse: boolean;
}

/** Beyond this many cell comparisons the LCS table is not worth building. */
const MAX_CELLS = 4_000_000;

const split = (text: string): string[] => (text === '' ? [] : text.split('\n'));

export function lineDiff(before: string, after: string): DiffResult {
  const a = split(before);
  const b = split(after);
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head += 1;
  let tail = 0;
  while (
    tail + head < a.length &&
    tail + head < b.length &&
    a[a.length - 1 - tail] === b[b.length - 1 - tail]
  ) {
    tail += 1;
  }
  const middleA = a.slice(head, a.length - tail);
  const middleB = b.slice(head, b.length - tail);
  if ((middleA.length + 1) * (middleB.length + 1) > MAX_CELLS) {
    return { rows: [], stats: { added: 0, removed: 0 }, coarse: true };
  }

  const rows: DiffRow[] = [];
  if (head > 0) rows.push({ kind: 'same', text: a[0], count: head });

  const edits = lcsEdits(middleA, middleB);
  let added = 0;
  let removed = 0;
  for (const edit of edits) {
    if (edit.kind === 'add') added += 1;
    if (edit.kind === 'del') removed += 1;
    rows.push(edit);
  }

  if (tail > 0) rows.push({ kind: 'same', text: a[a.length - tail], count: tail });
  return { rows, stats: { added, removed }, coarse: false };
}

function lcsEdits(a: string[], b: string[]): DiffRow[] {
  const rows: DiffRow[] = [];
  let indexA = 0;
  let indexB = 0;
  while (indexA < a.length && indexB < b.length) {
    // Longest common prefix of the rest: the ordinary case for an untouched stretch.
    let run = 0;
    while (
      indexA + run < a.length &&
      indexB + run < b.length &&
      a[indexA + run] === b[indexB + run]
    ) {
      run += 1;
    }
    if (run > 0) {
      for (let offset = 0; offset < run; offset += 1) {
        rows.push({ kind: 'same', text: a[indexA + offset] });
      }
      indexA += run;
      indexB += run;
      continue;
    }
    // Otherwise take the next line that still appears in the other side, and call
    // everything before it a replacement pair.
    const next = nearestMatch(a, b, indexA, indexB);
    if (next === null) {
      while (indexA < a.length) rows.push({ kind: 'del', text: a[indexA++] });
      while (indexB < b.length) rows.push({ kind: 'add', text: b[indexB++] });
      return rows;
    }
    for (; indexA < next.a; indexA += 1) rows.push({ kind: 'del', text: a[indexA] });
    for (; indexB < next.b; indexB += 1) rows.push({ kind: 'add', text: b[indexB] });
  }
  while (indexA < a.length) rows.push({ kind: 'del', text: a[indexA++] });
  while (indexB < b.length) rows.push({ kind: 'add', text: b[indexB++] });
  return rows;
}

/** The next line of `a` (from `fromA`) that still survives in `b`: everything before
 * it is genuinely gone, so it is reported as removed/added rather than guessed at. */
function nearestMatch(a: string[], b: string[], fromA: number, fromB: number) {
  for (let offset = 0; fromA + offset < a.length; offset += 1) {
    const index = b.indexOf(a[fromA + offset], fromB);
    if (index !== -1) return { a: fromA + offset, b: index };
  }
  return null;
}

export interface MergedRow {
  kind: DiffKind;
  texts: string[];
}

/** One `<li>` per visual block, so a 300-line body costs one DOM node. */
export function mergeRows(rows: readonly DiffRow[]): MergedRow[] {
  const merged: MergedRow[] = [];
  for (const row of rows) {
    const last = merged[merged.length - 1];
    const expand = row.count
      ? Array.from({ length: row.count }, () => row.text)
      : [row.text];
    if (last && last.kind === row.kind) {
      last.texts.push(...expand);
      continue;
    }
    merged.push({ kind: row.kind, texts: expand });
  }
  return merged;
}

export function applyUnavailable(diff: DiffResult): string | null {
  return diff.coarse ? '这份成果与目标差异过大，只显示摘要。' : null;
}

export type ParagraphChangeKind = 'replace' | 'split' | 'merge' | 'insert' | 'delete' | 'move';

export interface ParagraphReviewChange {
  id: string;
  kind: ParagraphChangeKind;
  originalText: string;
  draftText: string;
  originalCount: number;
  draftCount: number;
}

export interface ParagraphReviewSegment {
  kind: 'same' | 'change';
  originalText: string;
  draftText: string;
  changeId?: string;
}

export interface ParagraphReviewDiff {
  originalText: string;
  draftText: string;
  segments: ParagraphReviewSegment[];
  changes: ParagraphReviewChange[];
  coarse: boolean;
}

interface ParagraphToken {
  raw: string;
  identity: string;
}

type ParagraphEdit =
  | { kind: 'same'; original: ParagraphToken; draft: ParagraphToken }
  | { kind: 'delete'; original: ParagraphToken }
  | { kind: 'insert'; draft: ParagraphToken };

interface MutableParagraphChange extends ParagraphReviewChange {
  originalIdentities: string[];
  draftIdentities: string[];
  segmentIndexes: number[];
}

const MAX_PARAGRAPH_CELLS = 4_000_000;
const MAX_PARAGRAPH_REVIEW_JSON_BYTES = 512 * 1024;

/**
 * Compare Markdown paragraph blocks while carrying every source slice verbatim.
 * Blank-line separators belong to the following block, so taking or retaining a
 * paragraph never reconstructs line endings, indentation, or trailing spaces.
 */
export function paragraphDiff(originalText: string, draftText: string): ParagraphReviewDiff {
  const coarse = (): ParagraphReviewDiff => ({
    originalText,
    draftText,
    segments: [],
    changes: [],
    coarse: true,
  });

  const requestBytes = new TextEncoder().encode(JSON.stringify({ originalText, draftText })).byteLength;
  if (requestBytes > MAX_PARAGRAPH_REVIEW_JSON_BYTES) return coarse();

  const original = splitMarkdownParagraphs(originalText);
  const draft = splitMarkdownParagraphs(draftText);
  const columns = draft.length + 1;
  const cells = (original.length + 1) * columns;
  if (cells > MAX_PARAGRAPH_CELLS) return coarse();

  const edits = paragraphLcsEdits(original, draft, columns, new Uint32Array(cells));
  const segments: ParagraphReviewSegment[] = [];
  const changes: MutableParagraphChange[] = [];
  let pendingOriginal: ParagraphToken[] = [];
  let pendingDraft: ParagraphToken[] = [];

  const addChange = (before: ParagraphToken[], after: ParagraphToken[]) => {
    if (!before.length && !after.length) return;
    const pairs = before.length === after.length && before.length > 1
      ? before.map((token, index) => ({ before: [token], after: [after[index]] }))
      : [{ before, after }];
    for (const pair of pairs) {
      const kind: ParagraphChangeKind = pair.before.length === 0
        ? 'insert'
        : pair.after.length === 0
          ? 'delete'
          : pair.before.length === 1 && pair.after.length > 1
            ? 'split'
            : pair.before.length > 1 && pair.after.length === 1
              ? 'merge'
              : 'replace';
      const id = `paragraph-change-${changes.length + 1}`;
      const segmentIndexes = [segments.length];
      segments.push({
        kind: 'change',
        originalText: pair.before.map((token) => token.raw).join(''),
        draftText: pair.after.map((token) => token.raw).join(''),
        changeId: id,
      });
      changes.push({
        id,
        kind,
        originalText: pair.before.map((token) => token.raw).join(''),
        draftText: pair.after.map((token) => token.raw).join(''),
        originalCount: pair.before.length,
        draftCount: pair.after.length,
        originalIdentities: pair.before.map((token) => token.identity),
        draftIdentities: pair.after.map((token) => token.identity),
        segmentIndexes,
      });
    }
  };

  const flush = () => {
    addChange(pendingOriginal, pendingDraft);
    pendingOriginal = [];
    pendingDraft = [];
  };

  for (const edit of edits) {
    if (edit.kind === 'same') {
      flush();
      if (edit.original.raw === edit.draft.raw) {
        segments.push({ kind: 'same', originalText: edit.original.raw, draftText: edit.draft.raw });
      } else {
        addChange([edit.original], [edit.draft]);
      }
    } else if (edit.kind === 'delete') {
      pendingOriginal.push(edit.original);
    } else {
      pendingDraft.push(edit.draft);
    }
  }
  flush();

  pairUniqueParagraphMoves(original, draft, changes, segments);
  return {
    originalText,
    draftText,
    segments,
    changes: changes.map(({ originalIdentities: _original, draftIdentities: _draft, segmentIndexes: _indexes, ...change }) => change),
    coarse: false,
  };
}

/** Unaccepted changes retain the source paragraphs; accepted ids use exact draft slices. */
export function composeParagraphSelection(
  diff: ParagraphReviewDiff,
  acceptedChangeIds: ReadonlySet<string>,
): string {
  if (diff.coarse) return diff.originalText;
  return diff.segments.map((segment) => (
    segment.kind === 'same' || !acceptedChangeIds.has(segment.changeId ?? '')
      ? segment.originalText
      : segment.draftText
  )).join('');
}

function paragraphLcsEdits(
  original: ParagraphToken[],
  draft: ParagraphToken[],
  columns: number,
  lcs: Uint32Array,
): ParagraphEdit[] {
  const width = columns;
  for (let row = original.length - 1; row >= 0; row -= 1) {
    for (let column = draft.length - 1; column >= 0; column -= 1) {
      const current = row * width + column;
      lcs[current] = original[row].identity === draft[column].identity
        ? 1 + lcs[(row + 1) * width + column + 1]
        : Math.max(lcs[(row + 1) * width + column], lcs[row * width + column + 1]);
    }
  }

  const edits: ParagraphEdit[] = [];
  let row = 0;
  let column = 0;
  while (row < original.length && column < draft.length) {
    if (original[row].identity === draft[column].identity) {
      edits.push({ kind: 'same', original: original[row], draft: draft[column] });
      row += 1;
      column += 1;
    } else if (lcs[(row + 1) * width + column] >= lcs[row * width + column + 1]) {
      edits.push({ kind: 'delete', original: original[row++] });
    } else {
      edits.push({ kind: 'insert', draft: draft[column++] });
    }
  }
  while (row < original.length) edits.push({ kind: 'delete', original: original[row++] });
  while (column < draft.length) edits.push({ kind: 'insert', draft: draft[column++] });
  return edits;
}

function splitMarkdownParagraphs(text: string): ParagraphToken[] {
  if (!text) return [];
  const lines: Array<{ start: number; end: number; content: string }> = [];
  let cursor = 0;
  while (cursor < text.length) {
    const newline = text.indexOf('\n', cursor);
    const end = newline < 0 ? text.length : newline + 1;
    const contentEnd = newline < 0 ? end : newline > cursor && text[newline - 1] === '\r' ? newline - 1 : newline;
    lines.push({ start: cursor, end, content: text.slice(cursor, contentEnd) });
    cursor = end;
  }

  const inFence: boolean[] = [];
  let fence: { character: string; length: number } | null = null;
  for (const line of lines) {
    const marker = /^ {0,3}(`{3,}|~{3,})/.exec(line.content)?.[1];
    if (fence) {
      inFence.push(true);
      const closingMarker = /^ {0,3}(`{3,}|~{3,})[ \t]*$/.exec(line.content)?.[1];
      if (closingMarker?.[0] === fence.character && closingMarker.length >= fence.length) fence = null;
    } else {
      inFence.push(false);
      if (marker) fence = { character: marker[0], length: marker.length };
    }
  }

  const tokens: ParagraphToken[] = [];
  let tokenStart = 0;
  let hasContent = false;
  let index = 0;
  while (index < lines.length) {
    const blankOutsideFence = !inFence[index] && lines[index].content.trim() === '' && lines[index].end > lines[index].start;
    if (!blankOutsideFence) {
      hasContent = true;
      index += 1;
      continue;
    }
    let afterBlanks = index + 1;
    while (
      afterBlanks < lines.length
      && !inFence[afterBlanks]
      && lines[afterBlanks].content.trim() === ''
      && lines[afterBlanks].end > lines[afterBlanks].start
    ) afterBlanks += 1;
    if (hasContent && afterBlanks < lines.length) {
      const previousLine = lines[index - 1];
      const previousEndingLength = text.slice(previousLine.start, previousLine.end).endsWith('\r\n') ? 2 : 1;
      const separatorStart = previousLine.end - previousEndingLength;
      tokens.push(makeParagraphToken(text.slice(tokenStart, separatorStart)));
      tokenStart = separatorStart;
      hasContent = false;
    }
    index = afterBlanks;
  }
  tokens.push(makeParagraphToken(text.slice(tokenStart)));
  return tokens;
}

function makeParagraphToken(raw: string): ParagraphToken {
  const identity = raw.replace(/^(?:[ \t]*\r?\n)+/u, '').replace(/\r?\n$/u, '');
  return { raw, identity };
}

function pairUniqueParagraphMoves(
  original: ParagraphToken[],
  draft: ParagraphToken[],
  changes: MutableParagraphChange[],
  segments: ParagraphReviewSegment[],
): void {
  const count = (tokens: ParagraphToken[]) => {
    const counts = new Map<string, number>();
    for (const token of tokens) counts.set(token.identity, (counts.get(token.identity) ?? 0) + 1);
    return counts;
  };
  const originalCounts = count(original);
  const draftCounts = count(draft);
  const removals = changes.filter((change) => change.kind === 'delete' && change.originalCount === 1);
  const additions = changes.filter((change) => change.kind === 'insert' && change.draftCount === 1);
  const paired = new Set<MutableParagraphChange>();

  for (const removal of removals) {
    const identity = removal.originalIdentities[0];
    if (originalCounts.get(identity) !== 1 || draftCounts.get(identity) !== 1) continue;
    const addition = additions.find((item) => !paired.has(item) && item.draftIdentities[0] === identity);
    if (!addition) continue;
    const move: MutableParagraphChange = {
      ...removal,
      kind: 'move',
      draftText: addition.draftText,
      draftCount: 1,
      draftIdentities: addition.draftIdentities,
      segmentIndexes: [...removal.segmentIndexes, ...addition.segmentIndexes],
    };
    for (const index of addition.segmentIndexes) segments[index].changeId = move.id;
    const position = changes.indexOf(removal);
    changes[position] = move;
    paired.add(removal);
    paired.add(addition);
  }

  if (paired.size) {
    for (let index = changes.length - 1; index >= 0; index -= 1) {
      if (paired.has(changes[index]) && changes[index].kind === 'insert') changes.splice(index, 1);
    }
  }
}
