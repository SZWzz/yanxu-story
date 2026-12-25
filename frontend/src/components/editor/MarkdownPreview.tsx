import { useMemo } from 'react';

import { renderPreview, type PreviewContext } from '../../domain/preview';

/**
 * Read-only Markdown preview (main plan §5 预览: 安全渲染 Markdown；编辑/预览可切换).
 *
 * `renderPreview` is the sanitizer boundary: the markup below already carries no
 * script, no event handler, no unknown protocol and no remote asset, and internal
 * targets live in `data-preview-target` rather than in a navigable href. This
 * component only turns a click on one of those markers into an app action.
 */
export interface MarkdownPreviewProps extends PreviewContext {
  manuscript?: boolean;
  indentFirstLine?: boolean;
  paragraphGap?: 'none' | 'small' | 'large';
  source: string;
  onOpenDocument: (path: string) => void;
  onOpenAttachment: (path: string) => void;
  onBlocked: (reason: string) => void;
}

export function MarkdownPreview({
  source,
  manuscript = false,
  indentFirstLine = false,
  paragraphGap = 'none',
  currentPath,
  projectId,
  onOpenDocument,
  onOpenAttachment,
  onBlocked,
}: MarkdownPreviewProps) {
  const html = useMemo(() => {
    try {
      return renderPreview(source, { currentPath, projectId }, { frontmatter: true });
    } catch {
      return null;
    }
  }, [source, currentPath, projectId]);

  const surfaceClass = manuscript
    ? [
        'markdown-preview markdown-preview--manuscript min-h-full w-full px-[clamp(16px,3cqi,40px)] pt-6 pb-12 text-ink',
        indentFirstLine ? 'markdown-preview--indent-first-line' : '',
        paragraphGap === 'small' ? 'markdown-preview--gap-small' : '',
        paragraphGap === 'large' ? 'markdown-preview--gap-large' : '',
      ].filter(Boolean).join(' ')
    : 'markdown-preview min-h-0 flex-1 overflow-auto rounded-control bg-field px-4 py-3 text-body text-ink shadow-inset-field';

  const manuscriptStyle = manuscript
    ? { fontSize: 'var(--manuscript-size)', lineHeight: 'var(--manuscript-leading)', maxWidth: 'var(--reading-max)', width: '100%', marginInline: 'auto' }
    : undefined;

  if (html === null) {
    return (
      <div
        className={`${surfaceClass} whitespace-pre-wrap`}
        style={manuscriptStyle}
        role="document"
        aria-label="Markdown 预览"
        tabIndex={0}
      >
        {source}
      </div>
    );
  }

  return (
    <div
      className={surfaceClass}
      style={manuscriptStyle}
      role="document"
      aria-label="Markdown 预览"
      tabIndex={0}
      onClick={(event) => {
        // Blocked targets are spans, so the selector cannot be limited to <a>.
        const anchor = (event.target as HTMLElement).closest?.('[data-preview-link]') as HTMLElement | null;
        if (!anchor) return;
        const kind = anchor.getAttribute('data-preview-link');
        const target = anchor.getAttribute('data-preview-target') ?? '';
        // External links and same-document anchors do their own job in the browser.
        if (kind === 'internal' && anchor.tagName === 'A') {
          event.preventDefault();
          onOpenDocument(target);
        } else if (kind === 'attachment' && anchor.tagName === 'A') {
          event.preventDefault();
          onOpenAttachment(target);
        } else if (kind === 'blocked') {
          event.preventDefault();
          onBlocked(anchor.getAttribute('data-preview-reason') ?? 'blocked');
        }
      }}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
