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
  source: string;
  onOpenDocument: (path: string) => void;
  onOpenAttachment: (path: string) => void;
  onBlocked: (reason: string) => void;
}

export function MarkdownPreview({
  source,
  manuscript = false,
  currentPath,
  projectId,
  onOpenDocument,
  onOpenAttachment,
  onBlocked,
}: MarkdownPreviewProps) {
  const html = useMemo(
    () => renderPreview(source, { currentPath, projectId }, { frontmatter: true }),
    [source, currentPath, projectId],
  );

  return (
    <div
      className="markdown-preview min-h-0 flex-1 overflow-auto rounded-control bg-field px-4 py-3 text-body text-ink shadow-inset-field"
      style={manuscript ? { fontSize: 'var(--manuscript-size)', lineHeight: 'var(--manuscript-leading)', maxWidth: 'var(--reading-max)', width: '100%', marginInline: 'auto' } : undefined}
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
        if (kind === 'internal') {
          event.preventDefault();
          onOpenDocument(target);
        } else if (kind === 'attachment') {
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
