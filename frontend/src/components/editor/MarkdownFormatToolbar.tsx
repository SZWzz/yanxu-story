import type { MarkdownFormatAction } from './markdownFormatting';

export interface MarkdownFormatToolbarProps {
  disabled?: boolean;
  onFormat: (action: MarkdownFormatAction) => void;
}

const ITEMS: Array<{ action: MarkdownFormatAction; label: string; short: string; title: string }> = [
  { action: 'bold', label: '加粗', short: 'B', title: '加粗（⌘/Ctrl+B）' },
  { action: 'italic', label: '斜体', short: 'I', title: '斜体（⌘/Ctrl+I）' },
  { action: 'heading', label: '标题', short: 'H', title: '切换标题层级（⌘/Ctrl+Shift+H）' },
  { action: 'quote', label: '引用', short: '>', title: '引用（⌘/Ctrl+Shift+Q）' },
  { action: 'list', label: '列表', short: '•', title: '无序列表' },
];

export function MarkdownFormatToolbar({ disabled = false, onFormat }: MarkdownFormatToolbarProps) {
  return (
    <div
      role="toolbar"
      aria-label="Markdown 格式工具栏"
      data-testid="markdown-format-toolbar"
      className="flex shrink-0 flex-wrap items-center gap-1 border-b border-line-soft bg-surface px-4 py-1"
    >
      {ITEMS.map((item) => (
        <button
          key={item.action}
          type="button"
          disabled={disabled}
          aria-label={item.label}
          title={item.title}
          onMouseDown={(event) => {
            // Keep focus and text selection inside CodeMirror when clicking toolbar buttons.
            event.preventDefault();
          }}
          onClick={() => onFormat(item.action)}
          className="inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-control px-2 text-meta font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-40 disabled:hover:bg-transparent"
        >
          <span
            aria-hidden="true"
            className={
              item.action === 'bold'
                ? 'font-bold'
                : item.action === 'italic'
                  ? 'italic'
                  : 'font-mono'
            }
          >
            {item.short}
          </span>
          <span>{item.label}</span>
        </button>
      ))}
    </div>
  );
}
