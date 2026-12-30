import type { QuotedPassage } from '../../state/quotedPassages';

function passageLabel(passage: QuotedPassage): string {
  const file = passage.path.split('/').pop()?.replace(/\.md$/i, '') || passage.path;
  return `${file} 第 ${passage.start + 1}–${passage.end} 字`;
}

function passageSnippet(text: string): string {
  const normalized = text.replace(/\s+/g, ' ').trim();
  if (normalized.length <= 36) return normalized;
  return `${normalized.slice(0, 36)}…`;
}

export function QuotedPassagesBar({
  passages,
  disabled = false,
  onRemove,
  onClear,
}: {
  passages: readonly QuotedPassage[];
  disabled?: boolean;
  onRemove: (id: string) => void;
  onClear: () => void;
}) {
  if (passages.length === 0) return null;

  return (
    <div
      data-testid="composer-quoted-passages"
      role="list"
      aria-label="已引用文稿段落"
      className="flex flex-wrap items-center gap-1"
    >
      {passages.map((passage) => {
        const label = passageLabel(passage);
        const snippet = passageSnippet(passage.text);
        return (
          <div
            key={passage.id}
            role="listitem"
            data-testid="composer-quoted-passage"
            title={`${passage.path} 第 ${passage.start + 1}–${passage.end} 字：${passage.text}`}
            className="inline-flex max-w-full items-center gap-1 rounded-chip border border-line bg-inset py-1 pr-1 pl-2 text-meta text-ink-2"
          >
            <span className="shrink-0 font-medium text-ink">{label}</span>
            <span className="min-w-0 max-w-[28ch] truncate text-ink-3">“{snippet}”</span>
            {passage.dirty ? <span className="shrink-0 text-orange">未保存</span> : null}
            <button
              type="button"
              disabled={disabled}
              aria-label={`移除引用 ${label}`}
              onClick={() => onRemove(passage.id)}
              className="inline-flex size-4 shrink-0 items-center justify-center rounded-full text-ink-3 transition-colors hover:bg-hover-2 hover:text-ink disabled:opacity-50 pointer-coarse:min-h-11 pointer-coarse:min-w-11"
            >
              ×
            </button>
          </div>
        );
      })}
      {passages.length > 1 ? (
        <button
          type="button"
          disabled={disabled}
          aria-label="清空全部引用"
          onClick={onClear}
          className="rounded-full px-2 py-1 text-meta text-ink-3 transition-colors hover:bg-hover hover:text-ink disabled:opacity-50"
        >
          清空
        </button>
      ) : null}
    </div>
  );
}
