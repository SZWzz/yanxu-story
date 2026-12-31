/** Read-only offsets into the author's book.structure. No IDs or formatting are written on view changes. */
export type OutlineKind = 'volume' | 'chapter' | 'scene' | 'idea' | 'note';
export interface OutlineBlock {
  kind: OutlineKind;
  start: number;
  end: number;
  raw: string;
  tags: string[];
  /** Exclusive block index, including any subordinate scenes or chapters. */
  until: number;
  parent: number;
  previous: number;
}

const depth = { volume: 1, chapter: 2, scene: 3, note: 4, idea: 0 };
// Remove the marker and just its separator. Extra spaces belong to the author.
const marker = /^([^\S\r\n]*)(?:#{1,3}|>)[^\S\r\n]/u;
const lineBreak = (text: string) => text.match(/\r\n?|\n/)?.[0] ?? '\n';
const blankLine = /(?:\r\n|\n)[ \t]*\r?\n/;

export function unmark(text: string) {
  return text.replace(marker, '$1');
}

export function markOutline(text: string, start: number, end: number, mark: string) {
  if (mark === '#') {
    // A tag starts at the end of the line so it cannot turn ## into ###.
    const rest = text.slice(end).search(/[\r\n]/);
    const at = rest === -1 ? text.length : end + rest;
    const prefix = at > 0 && !/\s/.test(text[at - 1]) ? ' #' : '#';
    const cursor = at + prefix.length;
    return { text: text.slice(0, at) + prefix + text.slice(at), start: cursor, end: cursor };
  }
  const at = start ? Math.max(text.lastIndexOf('\n', start - 1), text.lastIndexOf('\r', start - 1)) + 1 : 0;
  const rest = text.slice(at);
  const indent = /^[^\S\r\n]*/u.exec(rest)![0];
  const before = at + indent.length;
  const after = at + (marker.exec(rest)?.[0].length ?? indent.length);
  const shift = (pos: number) => before + mark.length + Math.max(0, pos - after);
  return { text: text.slice(0, before) + mark + text.slice(after), start: shift(start), end: shift(end) };
}
function heading(line: string): OutlineKind | null {
  if (/^#\s/.test(line)) return 'volume';
  if (/^##\s/.test(line)) return 'chapter';
  if (/^###\s/.test(line)) return 'scene';
  if (/^>\s/.test(line)) return 'idea';
  const ordinal = /^第[0-9０-９一二三四五六七八九十百千万零〇两]+([卷部章回场])(?:$|[\s：:·、.])/u.exec(line);
  if (!ordinal) return null;
  if ('卷部'.includes(ordinal[1])) return 'volume';
  return ordinal[1] === '场' ? 'scene' : 'chapter';
}

export function outlineBlocks(text: string): OutlineBlock[] {
  const blocks: OutlineBlock[] = [];
  let start = 0;
  let end = 0;
  let kind: OutlineKind = 'note';
  const finish = () => {
    if (start >= end) return;
    const raw = text.slice(start, end);
    const tags = [...new Set(Array.from(raw.matchAll(/(?:^|\s)[#＃]([\p{L}\p{N}_-]+)/gu), m => m[1]))];
    blocks.push({ kind, start, end, raw, tags, until: blocks.length + 1, parent: -1, previous: -1 });
    start = end;
  };
  for (const match of text.matchAll(/[^\n]+|\n/g)) {
    if (match[0] === '\n') continue;
    const line = match[0].replace(/\r$/, '');
    const offset = match.index!;
    if (!line.trim()) { finish(); continue; }
    const next = heading(line.trimStart());
    if (next || (start < end && blankLine.test(text.slice(end, offset)))) finish();
    if (start === end) {
      start = offset;
      kind = next ?? 'note';
    }
    end = offset + line.length;
  }
  finish();
  // Ideas between scenes do not cut a chapter in half. Trailing ideas stay
  // independent, so only extend the parent when a real child follows.
  const ancestors: number[] = [];
  for (let i = 0; i < blocks.length; i++) {
    const b = blocks[i];
    if (b.kind === 'idea') continue;
    while (ancestors.length && depth[blocks[ancestors.at(-1)!].kind] >= depth[b.kind]) ancestors.pop();
    for (const index of ancestors) blocks[index].until = i + 1;
    if (b.kind !== 'note') ancestors.push(i);
  }
  ancestors.length = 0;
  const previous = new Map<number, number>();
  for (const [i, block] of blocks.entries()) {
    while (ancestors.length && blocks[ancestors.at(-1)!].until <= i) ancestors.pop();
    block.parent = ancestors.at(-1) ?? -1;
    block.previous = previous.get(block.parent) ?? -1;
    previous.set(block.parent, i);
    if (block.until > i + 1) ancestors.push(i);
  }
  return blocks;
}

export function outlinePassage(text: string, blocks: OutlineBlock[], index: number): string {
  const block = blocks[index];
  return text.slice(block.start, blocks[block.until - 1].end);
}

export function groupByThread(blocks: OutlineBlock[]): Map<string, OutlineBlock[]> {
  const groups = new Map<string, OutlineBlock[]>();
  for (const block of blocks) {
    for (const tag of block.tags) {
      if (!groups.has(tag)) groups.set(tag, []);
      groups.get(tag)!.push(block);
    }
  }
  return groups;
}

export function canMoveOutline(blocks: OutlineBlock[], from: number, to: number): boolean {
  const source = blocks[from];
  const target = blocks[to];
  if (!source || !target || from === to || source.parent !== target.parent) return false;
  if (source.kind === 'idea') return true;
  for (let i = Math.min(from, to); i <= Math.max(from, to); i = blocks[i].until) {
    if (blocks[i].kind !== source.kind && blocks[i].kind !== 'idea') return false;
  }
  return true;
}

export function moveOutline(text: string, from: number, to: number): string {
  const blocks = outlineBlocks(text);
  if (!canMoveOutline(blocks, from, to)) return text;
  const source = blocks[from];
  const target = to < from ? to : blocks[to].until;
  const a = Math.min(from, target);
  const mid = from < to ? source.until : from;
  const last = from < to ? target : source.until;
  const start = blocks[a].start;
  const end = blocks[last - 1].end;
  let seam = text.slice(blocks[mid - 1].end, blocks[mid].start);
  if (blocks[a].kind === 'note' && !blankLine.test(seam)) seam += lineBreak(text);
  // A paragraph needs a blank line when it moves behind a heading.
  const prefix = text.slice(0, start);
  const pad = a && blocks[mid].kind === 'note' && !/\n\s*\n\s*$/.test(prefix) ? lineBreak(text) : '';
  return prefix + pad + text.slice(blocks[mid].start, end) + seam +
    text.slice(start, blocks[mid - 1].end) + text.slice(end);
}

export function splitOutline(text: string, pos: number, blocks = outlineBlocks(text)): string {
  const block = blocks.find(b => pos > b.start && pos < b.end);
  if (!block || /[\uD800-\uDBFF\r]/.test(text[pos - 1])) return text;
  const prefix = marker.exec(block.raw)?.[0].length ?? 0;
  if (!text.slice(block.start + prefix, pos).trim() || !text.slice(pos, block.end).trim()) return text;
  const newline = lineBreak(text);
  const gap = text[pos - 1] === '\n' || /[\r\n]/.test(text[pos]) ? newline : newline.repeat(2);
  return text.slice(0, pos) + gap + text.slice(pos);
}

export function mergeOutline(text: string, index: number): string {
  const blocks = outlineBlocks(text);
  const block = blocks[index];
  const prev = blocks[index - 1];
  if (!block || !prev) return text;
  const body = unmark(block.raw).replace(/^[ \t]*\r?\n/, '');
  // A natural Chinese chapter heading would immediately split again on a new line.
  const join = !body.trim() ? '' : heading(body.split('\n')[0].trimStart()) ? '　' : lineBreak(text);
  return text.slice(0, prev.end) + join + body + text.slice(block.end);
}
