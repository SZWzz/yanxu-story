import { cn } from '../../lib/utils';
import type { StoryFace } from '../../state/story';

const QUICK_FACES: ReadonlyArray<{ id: StoryFace; label: string; group: 'primary' | 'advanced' }> = [
  { id: 'entities', label: '资料库', group: 'primary' },
  { id: 'threads', label: '故事线', group: 'primary' },
  { id: 'facts', label: '事实', group: 'advanced' },
];

/**
 * Compact horizontal face bar inside StoryPanel so authors can jump across
 * core canon surfaces (资料库 / 故事线 / 事实) in one click.
 */
export function StoryFaceBar({
  face,
  onChangeFace,
}: {
  face: StoryFace;
  onChangeFace: (next: StoryFace) => void;
}) {
  return (
    <nav
      aria-label="资料快速切换"
      data-testid="story-face-bar"
      className="inline-flex w-fit max-w-full shrink-0 items-center gap-1 overflow-x-auto rounded-control border border-line-soft bg-inset p-1 [scrollbar-width:none]"
    >
      {QUICK_FACES.map((item, index) => {
        const active = face === item.id;
        return (
          <span key={item.id} className="inline-flex shrink-0 items-center gap-1">
            {index === 2 ? <span aria-hidden className="mx-1 h-4 w-px bg-line" /> : null}
            <button
              type="button"
              aria-current={active ? 'page' : undefined}
              onClick={() => onChangeFace(item.id)}
              className={cn(
                'min-h-7 pointer-coarse:min-h-11 rounded-chip px-3 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                active
                  ? 'bg-surface font-medium text-ink shadow-hairline'
                  : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              {item.label}
            </button>
          </span>
        );
      })}
    </nav>
  );
}
