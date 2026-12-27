/**
 * 安全解析全文检索摘要：彻底杜绝 `<mark>` 标签源码与 HTML 实体泄漏，
 * 同时不向 DOM 注入任何原始 HTML（杜绝 XSS）。
 */

export interface SearchSnippetSegment {
  text: string;
  highlighted: boolean;
}

const NAMED_ENTITIES: Record<string, string> = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  nbsp: ' ',
};

export function decodeHtmlEntities(input: string): string {
  return input.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|[a-zA-Z]+);/g, (match, entity: string) => {
    const lower = entity.toLowerCase();
    if (lower in NAMED_ENTITIES) return NAMED_ENTITIES[lower];
    if (lower.startsWith('#x')) {
      const code = Number.parseInt(lower.slice(2), 16);
      return Number.isFinite(code) && code >= 0 && code <= 0x10ffff ? String.fromCodePoint(code) : match;
    }
    if (lower.startsWith('#')) {
      const code = Number.parseInt(lower.slice(1), 10);
      return Number.isFinite(code) && code >= 0 && code <= 0x10ffff ? String.fromCodePoint(code) : match;
    }
    return match;
  });
}

export function parseSearchSnippet(
  context: string,
  plainSnippet?: string,
  highlights?: Array<[number, number]>,
): SearchSnippetSegment[] {
  if (typeof plainSnippet === 'string') {
    if (!Array.isArray(highlights) || highlights.length === 0) {
      return plainSnippet ? [{ text: plainSnippet, highlighted: false }] : [];
    }
    const segments: SearchSnippetSegment[] = [];
    let cursor = 0;
    const sorted = highlights
      .filter((pair): pair is [number, number] => Array.isArray(pair) && pair.length === 2 && pair[0] >= 0 && pair[1] > pair[0])
      .sort((a, b) => a[0] - b[0]);
    for (const [rawStart, rawEnd] of sorted) {
      const start = Math.max(cursor, Math.min(rawStart, plainSnippet.length));
      const end = Math.max(start, Math.min(rawEnd, plainSnippet.length));
      if (start > cursor) segments.push({ text: plainSnippet.slice(cursor, start), highlighted: false });
      if (end > start) segments.push({ text: plainSnippet.slice(start, end), highlighted: true });
      cursor = end;
    }
    if (cursor < plainSnippet.length) segments.push({ text: plainSnippet.slice(cursor), highlighted: false });
    return segments;
  }

  const segments: SearchSnippetSegment[] = [];
  const pattern = /<mark\b[^>]*>([\s\S]*?)<\/mark>/gi;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(context)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ text: decodeHtmlEntities(context.slice(lastIndex, match.index)), highlighted: false });
    }
    if (match[1]) {
      segments.push({ text: decodeHtmlEntities(match[1]), highlighted: true });
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < context.length) {
    segments.push({ text: decodeHtmlEntities(context.slice(lastIndex)), highlighted: false });
  }
  return segments;
}

export function plainSearchSnippet(
  context: string,
  plainSnippet?: string,
  highlights?: Array<[number, number]>,
): string {
  if (typeof plainSnippet === 'string') return plainSnippet;
  return parseSearchSnippet(context, undefined, highlights).map((segment) => segment.text).join('');
}
