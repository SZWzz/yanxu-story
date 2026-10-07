import { useMemo } from 'react';

export interface ComposerAutocompleteItem {
  id: string;
  label: string;
  description?: string;
  group?: string;
  disabled?: boolean;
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

  return (
    <div
      className="w-full max-w-[28rem] overflow-hidden rounded-control border border-line bg-surface shadow-overlay"
      data-testid="composer-autocomplete"
    >
      <div id={`${id}-listbox`} role="listbox" aria-label={label} className="max-h-64 overflow-y-auto p-1">
        {loading ? <p role="status" className="px-3 py-2 text-ui text-ink-3">搜索中…</p> : null}
        {error ? <p role="alert" className="px-3 py-2 text-ui text-red">{error}</p> : null}
        {!loading && !error && filteredItems.length === 0 ? (
          <p role="status" className="px-3 py-2 text-ui text-ink-3">
            {trigger === '@' ? '没有匹配的项目资料' : '没有匹配的命令'}
          </p>
        ) : null}
        {groups
          .filter((group) => (!loading && !error) || group.name === '高级参考范围')
          .map((group) => (
            <section key={group.name || 'ungrouped'} aria-label={group.name || undefined}>
              {group.name ? (
                <h3 className="px-3 pt-2 pb-1 text-meta font-medium uppercase tracking-wide text-ink-3">
                  {group.name}
                </h3>
              ) : null}
              {group.rows.map(({ item, index }) => (
                <button
                  key={item.id}
                  id={`${id}-option-${index}`}
                  type="button"
                  role="option"
                  aria-selected={activeIndex === index}
                  aria-disabled={item.disabled || undefined}
                  disabled={item.disabled}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => onActiveIndexChange(index)}
                  onClick={() => onSelect(item)}
                  className={`flex min-h-9 w-full items-start gap-3 rounded-control px-3 py-1.5 text-left text-ui outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    activeIndex === index ? 'bg-hover text-ink' : 'text-ink-2 hover:bg-hover'
                  } disabled:cursor-not-allowed disabled:opacity-50`}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{item.label}</span>
                    {item.description ? <span className="mt-1 block truncate text-meta text-ink-3">{item.description}</span> : null}
                  </span>
                  {item.disabled ? <span className="shrink-0 text-meta text-ink-3">暂不可用</span> : null}
                </button>
              ))}
            </section>
          ))}
      </div>
    </div>
  );
}
