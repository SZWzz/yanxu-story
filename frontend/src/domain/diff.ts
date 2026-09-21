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
