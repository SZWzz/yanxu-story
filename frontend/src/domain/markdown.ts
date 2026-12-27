/**
 * Pure Markdown editing helpers for the CodeMirror surface (T11).
 *
 * Kept free of CodeMirror and DOM types so the behaviour the acceptance list
 * names — 列表续行 and 字数 — is testable without an editor instance.
 */

/**
 * What Enter should do inside a list.
 *
 * `insert` is the text dropped at the caret, already carrying the line break.
 * `trim` is how many code units to delete backwards from the caret first.
 * An empty `insert` is the "leave the list" case: the empty marker disappears
 * and the caret stays put, which is how an author ends a list.
 */
export type ListContinuation = { insert: string; trim: number };

// prefix = indent + optional blockquote markers; marker = bullet or ordered number
// with its delimiter; then the run of spaces, then an optional task checkbox.
const LIST_ITEM =
  /^([ \t]*(?:>[ \t]*)*)([-*+]|[0-9]+[.)])([ \t]+)(?:\[([ xX])\][ \t]*)?([\s\S]*)$/;

export function nextListLine(lineText: string): ListContinuation | null {
  const match = LIST_ITEM.exec(lineText);
  if (!match) return null;

  const [, prefix, marker, gap, checkbox, body] = match;
  // A tab after the marker is kept as-is; a space run is normalised to one space.
  const spacer = gap.includes('\t') ? gap : ' ';

  if (body.trim() === '') {
    // Nothing written after the marker: Enter ends the item instead of nesting an empty bullet.
    return { insert: '', trim: lineText.length - prefix.length };
  }

  if (checkbox !== undefined) return { insert: `\n${prefix}${marker}${spacer}[ ] `, trim: 0 };

  if (/^[0-9]/.test(marker)) {
    const delimiter = marker.slice(-1);
    const next = Number(marker.slice(0, -1)) + 1;
    return { insert: `\n${prefix}${next}${delimiter}${spacer}`, trim: 0 };
  }

  return { insert: `\n${prefix}${marker}${spacer}`, trim: 0 };
}

const WORD = /[\p{Script=Han}]|[\p{L}\p{N}_]+/gu;
const FRONTMATTER = /^---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/;
const SYNC_COMMENT = /<!--\s*storyide:[\s\S]*?-->/gi;
const MARKDOWN_LINK = /!?\[([^\]]*)\]\([^)]*\)/g;
const MARKDOWN_MARKERS = /[#*_>`~]/g;

/**
 * Strip non-prose markup (YAML frontmatter, `<!-- storyide:... -->` sync comments,
 * Markdown link URLs, and inline formatting markers) before counting prose words.
 */
export function stripMarkdownForWordCount(text: string): string {
  return text
    .replace(FRONTMATTER, '')
    .replace(SYNC_COMMENT, '')
    .replace(MARKDOWN_LINK, '$1')
    .replace(MARKDOWN_MARKERS, '');
}

/**
 * `characters` counts prose code points the author typed, ignoring whitespace
 * and Markdown syntax; `words` counts Han characters individually and every other
 * letter/digit run once, which is the 字数 an author expects from a Chinese writing tool.
 */
export function textStats(text: string): { characters: number; words: number } {
  const prose = stripMarkdownForWordCount(text);
  let characters = 0;
  for (const point of prose) if (!/\s/u.test(point)) characters += 1;
  let words = 0;
  // `matchAll` on a /g regex; the loop is the whole document scan.
  for (const _match of prose.matchAll(WORD)) words += 1;
  return { characters, words };
}
