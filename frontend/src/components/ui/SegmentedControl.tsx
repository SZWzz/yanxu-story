import { useRef } from 'react';
import { cn } from '../../lib/utils';

/**
 * Ported from beautiful-ui `components/atoms/SegmentedControl.tsx` @ ff0f74d.
 * ADAPTATION: upstream renders `role="tablist"` with plain buttons, so arrow-key
 * navigation and `aria-selected` are missing. Both are added here — this control
 * will carry the ask/auto/full authorization switch, which must be keyboard-reachable.
 */
export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  labels,
  className,
  ariaLabel,
  idPrefix,
  disabled = false,
  disabledOptions,
}: {
  options: readonly T[];
  value: T;
  onChange: (value: T) => void;
  /** Optional display text per option; defaults to the option id itself. */
  labels?: Partial<Record<T, string>>;
  className?: string;
  ariaLabel: string;
  /** Associates tabs with panels named `${idPrefix}-panel-${option}`. */
  idPrefix?: string;
  /** Renders as inert: a mode the author cannot yet switch to must not look settable. */
  disabled?: boolean;
  /**
   * Options that are currently unavailable. They stay visible (the author can see the
   * whole set) but cannot be clicked, focused, or reached with the arrow keys — an option
   * that only *looks* selectable would be a lie about what the server can do with it.
   */
  disabledOptions?: readonly T[];
}) {
  const index = options.indexOf(value);
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const inert = (option: T) => Boolean(disabled) || Boolean(disabledOptions?.includes(option));

  function move(delta: number, from: number) {
    // Skip over unavailable options; if nothing is reachable, stay where we are.
    for (let offset = 1; offset <= options.length; offset += 1) {
      const candidate = (from + delta * offset + options.length * 2) % options.length;
      if (!inert(options[candidate])) {
        onChange(options[candidate]);
        refs.current[options[candidate]]?.focus();
        return;
      }
    }
  }

  return (
    <div
      className={cn(
        'project-segmented-control relative inline-grid h-8 select-none rounded-full bg-line/60 p-0.5',
        disabled ? 'opacity-50' : '',
        className,
      )}
      style={{ gridTemplateColumns: `repeat(${options.length}, 1fr)` }}
      role="tablist"
      aria-label={ariaLabel}
      aria-disabled={disabled ? true : undefined}
    >
      <span
        aria-hidden
        className="absolute inset-y-0.5 rounded-full bg-surface shadow-hairline
          transition-transform duration-200"
        style={{
          width: `calc((100% - 4px) / ${options.length})`,
          left: 2,
          transform: `translateX(${index * 100}%)`,
          transitionTimingFunction: 'cubic-bezier(0.23, 1, 0.32, 1)',
        }}
      />
      {options.map((option, optionIndex) => {
        const blocked = inert(option);
        const selected = optionIndex === index && !blocked;
        return (
          <button
            key={option}
            ref={(node) => {
              refs.current[option] = node;
            }}
            type="button"
            role="tab"
            id={idPrefix ? `${idPrefix}-tab-${option}` : undefined}
            aria-controls={idPrefix ? `${idPrefix}-panel-${option}` : undefined}
            aria-selected={optionIndex === index && !blocked}
            aria-disabled={blocked ? true : undefined}
            // Out of the tab order when inert, but still readable: the author needs to
            // see which mode the session is in even before a session exists.
            tabIndex={!blocked && selected ? 0 : -1}
            onClick={() => {
              if (blocked) return;
              onChange(option);
              refs.current[option]?.focus();
            }}
            onKeyDown={(event) => {
              if (blocked) return;
              if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
                event.preventDefault();
                move(1, optionIndex);
              } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
                event.preventDefault();
                move(-1, optionIndex);
              } else if (event.key === 'Home') {
                event.preventDefault();
                move(-optionIndex, optionIndex);
              } else if (event.key === 'End') {
                event.preventDefault();
                move(options.length - 1 - optionIndex, optionIndex);
              }
            }}
            className={cn(
              // nowrap: a squeezed cell must clip, never stack CJK characters one per line —
              // the same rule the collapsed rail (T05) and the tree toolbar (T10) learned.
              'relative z-10 rounded-full px-3 text-ui leading-none whitespace-nowrap transition-colors',
              selected ? 'text-ink' : 'text-ink-2 hover:text-ink',
              blocked && !disabled ? 'opacity-55 hover:text-ink-2' : '',
            )}
          >
            {labels?.[option] ?? option}
          </button>
        );
      })}
    </div>
  );
}
