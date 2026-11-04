import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Book, Cube, Filter, Globe, MapPin, Page, Shield, TextSquare, User } from 'iconoir-react';

export type ComposerAutocompleteIcon =
  | 'document'
  | 'chapter'
  | 'character'
  | 'world'
  | 'world_rule'
  | 'place'
  | 'entity'
  | 'blueprint'
  | 'reference';

const AUTOCOMPLETE_ICONS: Record<ComposerAutocompleteIcon, typeof User> = {
  document: TextSquare,
  chapter: Book,
  character: User,
  world: Globe,
  world_rule: Shield,
  place: MapPin,
  entity: Cube,
  blueprint: Page,
  reference: Filter,
};

export interface ComposerAutocompleteItem {
  id: string;
  label: string;
  /** A visible token inserted into the authored message when this option is selected. */
  displayToken?: string;
  description?: string;
  group?: string;
  disabled?: boolean;
  icon?: ComposerAutocompleteIcon;
}

export interface ComposerTriggerMatch {
  trigger: '/' | '@';
  start: number;
  end: number;
  query: string;
}

/** Only recognize commands and references at token boundaries, never in paths or email addresses. */
export function matchComposerTrigger(
  value: string,
  cursor: number,
  isComposing = false,
  slashItems?: readonly ComposerAutocompleteItem[],
): ComposerTriggerMatch | null {
  if (isComposing) return null;
  const beforeCursor = value.slice(0, Math.max(0, Math.min(cursor, value.length)));
  const match = /(?:^|[\s([{])([/@])([^\s]*)$/u.exec(beforeCursor);
  if (!match || match.index === undefined) return null;
  const trigger = match[1] as '/' | '@';
  const query = match[2];
  // A slash command is one token. Once a slash or backslash appears in its
  // query, treat the input as a literal path such as `/tmp/draft.md`.
  if (trigger === '/' && /[\\/]/u.test(query)) return null;
  if (
    trigger === '/' && query && slashItems &&
    !slashItems.some((item) => `${item.label} ${item.description ?? ''} ${item.group ?? ''}`
      .toLocaleLowerCase().includes(query.toLocaleLowerCase())) &&
    !(
      slashItems.some((item) => item.group === '叙事视角') &&
      /^(?:本次)?(?:视角|pov).+/iu.test(query)
    )
  ) return null;
  const start = cursor - match[1].length - match[2].length;
  return {
    trigger,
    start,
    end: cursor,
    query,
  };
}

export function filterComposerAutocompleteItems(
  items: readonly ComposerAutocompleteItem[],
  query: string,
  trigger?: '/' | '@',
): ComposerAutocompleteItem[] {
  const trimmed = query.trim();
  const povSearch = trigger === '/' ? trimmed.replace(/^(?:本次)?(?:视角|pov)\s*/iu, '').trim() : '';
  const needle = (povSearch || trimmed).toLocaleLowerCase();
  const persistent = items.filter((item) => item.group === '高级参考范围');
  const searchable = items.filter((item) => item.group !== '高级参考范围');
  if (!needle) return [...searchable, ...persistent];
  return [
    ...searchable.filter((item) =>
    `${item.label} ${item.description ?? ''} ${item.group ?? ''}`.toLocaleLowerCase().includes(needle),
    ),
    ...persistent,
  ];
}

function ComposerAutocompleteLeadingIcon({ icon }: { icon?: ComposerAutocompleteIcon }) {
  if (!icon) return null;
  const Icon = AUTOCOMPLETE_ICONS[icon];
  return <Icon aria-hidden="true" className="size-4 shrink-0 text-ink-2" />;
}

export function ComposerAutocomplete({
  id,
  trigger,
  query,
  items,
  activeIndex,
  onActiveIndexChange,
  onSelect,
  loading = false,
  error,
}: {
  id: string;
  trigger: '/' | '@';
  query: string;
  items: readonly ComposerAutocompleteItem[];
  activeIndex: number;
  onActiveIndexChange: (index: number) => void;
  onSelect: (item: ComposerAutocompleteItem) => void;
  loading?: boolean;
  error?: string;
}) {
  const filteredItems = useMemo(() => filterComposerAutocompleteItems(items, query, trigger), [items, query, trigger]);
  const label = trigger === '/' ? '命令建议' : '项目资料建议';
  const listboxRef = useRef<HTMLDivElement>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [highlight, setHighlight] = useState<{ top: number; height: number } | null>(null);
  const groups = useMemo(() => {
    const ordered: Array<{ name: string; rows: Array<{ item: ComposerAutocompleteItem; index: number }> }> = [];
    filteredItems.forEach((item, index) => {
      const name = item.group ?? '';
      let group = ordered.find((candidate) => candidate.name === name);
      if (!group) {
        group = { name, rows: [] };
        ordered.push(group);
      }
      group.rows.push({ item, index });
    });
    return ordered;
  }, [filteredItems]);

  useLayoutEffect(() => {
    const listbox = listboxRef.current;
    const option = optionRefs.current[activeIndex];
    if (!listbox || !option || option.disabled) {
      setHighlight(null);
      return;
    }
    const listboxRect = listbox.getBoundingClientRect();
    const optionRect = option.getBoundingClientRect();
    setHighlight({
      top: optionRect.top - listboxRect.top + listbox.scrollTop,
      height: optionRect.height,
    });
  }, [activeIndex, filteredItems, loading, error]);

  return (
    <div
      className="composer-autocomplete-enter w-full overflow-hidden rounded-card bg-surface p-1 shadow-raised"
      data-testid="composer-autocomplete"
    >
      <div
        ref={listboxRef}
        id={`${id}-listbox`}
        role="listbox"
        aria-label={label}
        className="relative max-h-72 overflow-y-auto overscroll-contain"
      >
        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-1 z-0 rounded-control bg-hover transition-[top,height,opacity] duration-200 ease-out"
          style={{
            top: highlight?.top ?? 0,
            height: highlight?.height ?? 0,
            opacity: highlight ? 1 : 0,
          }}
        />
        {loading ? <p role="status" className="relative z-10 px-3 py-2 text-ui text-ink-3">搜索中…</p> : null}
        {error ? <p role="alert" className="relative z-10 px-3 py-2 text-ui text-red">{error}</p> : null}
        {!loading && !error && filteredItems.length === 0 ? (
          <p role="status" className="relative z-10 px-3 py-2 text-ui text-ink-3">
            {trigger === '@' ? '没有匹配的项目资料' : '没有匹配的命令'}
          </p>
        ) : null}
        {groups
          .filter((group) => (!loading && !error) || group.name === '高级参考范围')
          .map((group) => (
            <section key={group.name || 'ungrouped'} aria-label={group.name || undefined}>
              {group.name ? (
                <h3 className="relative z-10 px-2 pt-2 pb-1 text-meta font-medium tracking-wide text-ink-3">
                  {group.name}
                </h3>
              ) : null}
              {group.rows.map(({ item, index }) => (
                <button
                  key={item.id}
                  id={`${id}-option-${index}`}
                  ref={(element) => { optionRefs.current[index] = element; }}
                  type="button"
                  role="option"
                  aria-selected={activeIndex === index && !item.disabled}
                  aria-disabled={item.disabled || undefined}
                  disabled={item.disabled}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => onActiveIndexChange(index)}
                  onClick={() => onSelect(item)}
                  className="relative z-10 flex min-h-9 w-full items-center gap-3 rounded-control px-2 text-left text-ui outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {trigger === '@' ? <ComposerAutocompleteLeadingIcon icon={item.icon} /> : null}
                  <span className="shrink-0 font-medium text-ink">{item.label}</span>
                  {item.description ? (
                    <span className="min-w-0 flex-1 truncate text-meta text-ink-3" title={item.description}>
                      {item.description}
                    </span>
                  ) : null}
                  {item.disabled ? (
                    <span className="shrink-0 text-meta text-ink-3">暂不可用</span>
                  ) : null}
                </button>
              ))}
            </section>
          ))}
      </div>
    </div>
  );
}
