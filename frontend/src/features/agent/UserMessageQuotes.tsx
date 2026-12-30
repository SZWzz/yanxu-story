import { useId, useState } from 'react';
import type { QuotedPassage } from '../../state/quotedPassages';
import { useDocumentsStore } from '../../state/documents';

export interface TurnQuoteItem {
  key: string;
  path: string;
  start: number | null;
  end: number | null;
  text: string;
}

const DEFAULT_VISIBLE_QUOTES = 2;

function toOffset(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? Math.trunc(value)
    : null;
}

function normalizeContextEntry(entry: unknown, key: string): TurnQuoteItem | null {
  if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
  const row = entry as Record<string, unknown>;
  const text = typeof row.text === 'string' ? row.text : '';
  if (!text.trim()) return null;
  const path = typeof row.path === 'string' ? row.path : '';
  const start = toOffset(row.start);
  const end = toOffset(row.end);
  return { key, path, start, end, text };
}

export function extractTurnQuotedPassages(
  context: Record<string, unknown> | null | undefined,
  optimisticPassages?: readonly QuotedPassage[],
): TurnQuoteItem[] {
  if (optimisticPassages && optimisticPassages.length > 0) {
    return optimisticPassages
      .filter((item) => item.text.trim().length > 0)
      .map((item, index) => ({
        key: item.id || `opt-${index}`,
        path: item.path,
        start: toOffset(item.start),
        end: toOffset(item.end),
        text: item.text,
      }));
  }
  if (!context) return [];
  const rawList = context.quoted_passages;
  if (Array.isArray(rawList) && rawList.length > 0) {
    const items: TurnQuoteItem[] = [];
    for (let index = 0; index < rawList.length; index += 1) {
      const normalized = normalizeContextEntry(rawList[index], `ctx-${index}`);
      if (normalized) items.push(normalized);
    }
    if (items.length > 0) return items;
  }
  const selection = normalizeContextEntry(context.selection, 'selection-0');
  return selection ? [selection] : [];
}

function quoteLocationLabel(quote: TurnQuoteItem): string {
  const base = quote.path ? quote.path.split('/').pop()?.replace(/\.md$/i, '') || quote.path : '';
  if (quote.start !== null && quote.end !== null) {
    const range = `${quote.start + 1}–${quote.end}`;
    return base ? `${base} ${range}` : range;
  }
  return base;
}

function singleLineQuotePreview(text: string): string {
  return text.replace(/\s+/g, ' ').trim();
}

function QuoteRow({
  quote,
  onOpenDocument,
}: {
  quote: TurnQuoteItem;
  onOpenDocument?: (path: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const bodyId = `user-quote-${useId().replace(/:/g, '')}`;
  const location = quoteLocationLabel(quote);
  const preview = singleLineQuotePreview(quote.text);

  function handleJump() {
    if (!quote.path) return;
    if (quote.start !== null && quote.end !== null) {
      useDocumentsStore.getState().requestOpenPath(quote.path, {
        start: quote.start,
        end: quote.end,
        quote: quote.text,
      });
      return;
    }
    if (onOpenDocument) {
      onOpenDocument(quote.path);
      return;
    }
    useDocumentsStore.getState().requestOpenPath(quote.path);
  }

  return (
    <div
      data-testid="user-message-quote"
      className="flex min-w-0 max-w-full flex-col rounded-control border border-line-soft border-l-2 bg-inset/60 text-meta text-ink-2"
      style={{ borderLeftColor: 'color-mix(in oklch, var(--accent) 50%, transparent)' }}
    >
      <div className="flex min-w-0 items-center gap-1 px-2.5 py-1">
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls={bodyId}
          onClick={() => setExpanded((current) => !current)}
          className="flex min-w-0 flex-1 items-center gap-1 text-left transition-colors hover:text-ink"
        >
          {location ? (
            <span className="shrink-0 text-ink-3" title={quote.path || undefined}>
              {location}
            </span>
          ) : null}
          {location ? <span aria-hidden="true" className="shrink-0 text-ink-3">·</span> : null}
          <span className="min-w-0 flex-1 truncate text-ink-2">“{preview}”</span>
        </button>
        {quote.path ? (
          <button
            type="button"
            aria-label="定位原文"
            title={quote.path}
            onClick={handleJump}
            className="shrink-0 rounded-chip px-1 text-ink-3 transition-colors hover:bg-hover hover:text-accent-ink"
          >
            ↗
          </button>
        ) : null}
      </div>
      {expanded ? (
        <p
          id={bodyId}
          data-testid="user-message-quote-full"
          className="border-t border-line-soft px-2.5 py-2 whitespace-pre-wrap break-words text-meta text-ink-2"
        >
          {quote.text}
        </p>
      ) : null}
    </div>
  );
}

export function UserMessageQuotes({
  quotes,
  onOpenDocument,
}: {
  quotes: readonly TurnQuoteItem[];
  onOpenDocument?: (path: string) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const overflowId = `user-quotes-more-${useId().replace(/:/g, '')}`;
  if (quotes.length === 0) return null;

  const visibleQuotes = quotes.slice(0, DEFAULT_VISIBLE_QUOTES);
  const extraQuotes = quotes.slice(DEFAULT_VISIBLE_QUOTES);

  return (
    <div
      data-testid="user-message-quotes"
      aria-label="引用上下文"
      className="flex max-w-[min(var(--answer-max),78%)] flex-col items-end gap-1 self-end"
    >
      {visibleQuotes.map((quote) => (
        <QuoteRow key={quote.key} quote={quote} onOpenDocument={onOpenDocument} />
      ))}
      {extraQuotes.length > 0 && showAll ? (
        <div id={overflowId} className="flex max-w-full flex-col items-end gap-1">
          {extraQuotes.map((quote) => (
            <QuoteRow key={quote.key} quote={quote} onOpenDocument={onOpenDocument} />
          ))}
        </div>
      ) : null}
      {extraQuotes.length > 0 ? (
        <button
          type="button"
          aria-expanded={showAll}
          aria-controls={overflowId}
          onClick={() => setShowAll((current) => !current)}
          className="self-end rounded-full border border-line-soft bg-inset/60 px-2.5 py-1 text-meta text-ink-3 transition-colors hover:bg-hover hover:text-ink"
        >
          {showAll ? '收起额外引用' : `还有 ${extraQuotes.length} 段引用`}
        </button>
      ) : null}
    </div>
  );
}
