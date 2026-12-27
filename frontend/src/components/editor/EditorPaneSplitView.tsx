import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { EditPencil, Eye, ViewColumns2 } from 'iconoir-react';

import { cn } from '../../lib/utils';

export type EditorViewMode = 'edit' | 'split' | 'preview';

export interface EditorViewModeToggleProps {
  mode: EditorViewMode;
  disabled?: boolean;
  narrow?: boolean;
  onChange: (mode: EditorViewMode) => void;
}

/**
 * Edit / Split / Preview segmented control.
 * On narrow containers split falls back to edit so both panes never squash.
 */
export function EditorViewModeToggle({
  mode,
  disabled = false,
  narrow = false,
  onChange,
}: EditorViewModeToggleProps) {
  const effectiveMode: EditorViewMode = mode === 'split' && narrow ? 'edit' : mode;
  const options: Array<{ id: EditorViewMode; label: string; icon: ReactNode; title: string; hideWhenNarrow?: boolean }> = [
    { id: 'edit', label: '编辑', icon: <EditPencil className="size-3.5 shrink-0" aria-hidden />, title: '编辑正文' },
    { id: 'split', label: '分屏', icon: <ViewColumns2 className="size-3.5 shrink-0" aria-hidden />, title: '编辑与预览分屏', hideWhenNarrow: true },
    { id: 'preview', label: '预览', icon: <Eye className="size-3.5 shrink-0" aria-hidden />, title: '只读 Markdown 预览' },
  ];

  return (
    <div
      role="group"
      aria-label="视图模式"
      className="inline-flex h-11 sm:h-8 items-center rounded-control bg-field ring-1 ring-inset ring-line"
    >
      {options.map((option) => {
        if (option.hideWhenNarrow && narrow) return null;
        const selected = effectiveMode === option.id;
        return (
          <button
            key={option.id}
            type="button"
            disabled={disabled}
            aria-pressed={selected}
            title={option.title}
            onClick={() => onChange(option.id)}
            className={cn(
              'inline-flex h-11 min-w-11 sm:h-8 sm:min-w-0 items-center justify-center gap-1 rounded-control px-2 text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-40',
              selected ? 'bg-surface text-ink shadow-card ring-1 ring-inset ring-line' : 'text-ink-2 hover:bg-hover hover:text-ink',
            )}
          >
            {option.icon}
            <span>{option.label}</span>
          </button>
        );
      })}
    </div>
  );
}

export interface EditorPaneSplitViewProps {
  mode: EditorViewMode;
  onNarrowChange?: (narrow: boolean) => void;
  editorSlot: ReactNode;
  previewSlot: ReactNode;
}

const SPLIT_MIN_WIDTH_PX = 768;

/**
 * Keeps the CodeMirror editor slot mounted across edit / split / preview transitions
 * so switching modes never destroys cursor, selection, or undo history.
 * In split mode, scrolling `.cm-scroller` proportionally syncs the preview pane.
 */
export function EditorPaneSplitView({
  mode,
  onNarrowChange,
  editorSlot,
  previewSlot,
}: EditorPaneSplitViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const editorPaneRef = useRef<HTMLDivElement>(null);
  const previewPaneRef = useRef<HTMLDivElement>(null);
  const [isNarrow, setIsNarrow] = useState(false);

  useLayoutEffect(() => {
    const element = containerRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const apply = (width: number) => {
      if (width <= 0) return;
      const next = width < SPLIT_MIN_WIDTH_PX;
      setIsNarrow(next);
      onNarrowChange?.(next);
    };
    apply(element.getBoundingClientRect().width);
    const observer = new ResizeObserver((entries) => {
      apply(entries[0]?.contentRect.width ?? element.clientWidth);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [onNarrowChange]);

  const effectiveMode: EditorViewMode = mode === 'split' && isNarrow ? 'edit' : mode;

  useEffect(() => {
    if (effectiveMode !== 'split') return;
    const editorRoot = editorPaneRef.current;
    const previewPane = previewPaneRef.current;
    if (!editorRoot || !previewPane) return;

    const scroller = editorRoot.querySelector<HTMLElement>('.cm-scroller');
    if (!scroller) return;

    const syncScroll = () => {
      const sourceMax = scroller.scrollHeight - scroller.clientHeight;
      const targetMax = previewPane.scrollHeight - previewPane.clientHeight;
      if (sourceMax <= 0 || targetMax <= 0) return;
      const ratio = Math.max(0, Math.min(1, scroller.scrollTop / sourceMax));
      previewPane.scrollTop = ratio * targetMax;
    };

    scroller.addEventListener('scroll', syncScroll, { passive: true });
    return () => scroller.removeEventListener('scroll', syncScroll);
  }, [effectiveMode]);

  return (
    <div
      ref={containerRef}
      data-editor-view-mode={effectiveMode}
      className={cn(
        'flex min-h-0 flex-1 overflow-hidden',
        effectiveMode === 'split' && 'divide-x divide-line-soft',
      )}
    >
      <div
        ref={editorPaneRef}
        className={cn(
          effectiveMode === 'preview'
            ? 'hidden'
            : 'flex min-h-0 min-w-0 flex-1 flex-col',
        )}
      >
        {editorSlot}
      </div>
      {effectiveMode === 'preview' || effectiveMode === 'split' ? (
        <div
          ref={previewPaneRef}
          data-testid="editor-preview-pane"
          className="min-h-0 min-w-0 flex-1 overflow-auto"
        >
          {previewSlot}
        </div>
      ) : null}
    </div>
  );
}
