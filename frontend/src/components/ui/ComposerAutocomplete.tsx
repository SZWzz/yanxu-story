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
  /** Extra non-visible search terms (for example English command aliases). */
  keywords?: readonly string[];
  /** Subtle right-aligned command hint (e.g. `/compact`). Rendered aria-hidden. */
  commandHint?: string;
  /** True when the backend already matched this row for the active query (e.g. skill tags). */
  serverMatched?: boolean;
  /** Keep inline status/truncation/limit rows visible while filtering. */
  keepVisibleWhenFiltering?: boolean;
  disabled?: boolean;
  icon?: ComposerAutocompleteIcon;
}

export interface ComposerTriggerMatch {
  trigger: '/' | '@';
  start: number;
  end: number;
  query: string;
}

export type SlashNamespace = 'pov' | 'skill' | 'target';

const SLASH_NAMESPACE_PREFIX = /^(?:本次)?(视角|pov|技能|skills?|目标|target)(?:\s+(.*)|(.*))$/iu;

export function parseSlashNamespace(query: string): { namespace: SlashNamespace | null; arg: string } {
  const trimmed = query.trimStart();
  const match = SLASH_NAMESPACE_PREFIX.exec(trimmed);
  if (!match) return { namespace: null, arg: query.trim() };
  const rawPrefix = match[1].toLocaleLowerCase();
  const namespace: SlashNamespace = rawPrefix === '视角' || rawPrefix === 'pov'
    ? 'pov'
    : rawPrefix === '目标' || rawPrefix === 'target'
      ? 'target'
      : 'skill';
  const arg = (match[2] ?? match[3] ?? '').trim();
  return { namespace, arg };
}

function itemSearchText(item: ComposerAutocompleteItem): string {
  return `${item.label} ${item.displayToken ?? ''} ${item.description ?? ''} ${item.group ?? ''} ${item.commandHint ?? ''} ${(item.keywords ?? []).join(' ')}`
    .toLocaleLowerCase();
}

export function matchesComposerAutocompleteItem(
  item: ComposerAutocompleteItem,
  query: string,
  trigger?: '/' | '@',
): boolean {
  const trimmed = query.trim();
  if (!trimmed) return true;
  if (item.serverMatched) return true;
  if (trigger === '/') {
    const { namespace, arg } = parseSlashNamespace(trimmed);
    if (namespace) {
      const groupMatches = (namespace === 'pov' && item.group === '叙事视角')
        || (namespace === 'skill' && item.group === 'Agent 技能')
        || (namespace === 'target' && item.group === '目标');
      if (groupMatches) {
        if (!arg) return true;
        return itemSearchText(item).includes(arg.toLocaleLowerCase());
      }
      // Also allow exact prefix hits against keywords/labels if the user typed e.g. `/skills`.
      return itemSearchText(item).includes(trimmed.toLocaleLowerCase());
    }
  }
  return itemSearchText(item).includes(trimmed.toLocaleLowerCase());
}

const SLASH_TRIGGER_BOUNDARY = /(?:^|[\s([{"'“‘「『【（，。：；、！？])(\/)([^\s]*)$/u;
const MENTION_TRIGGER_BOUNDARY = /(?:^|[^A-Za-z0-9._%+-])(@)([^\s]*)$/u;
const NAMESPACE_TRIGGER_WITH_SPACE = /(?:^|[\s([{"'“‘「『【（，。：；、！？])(\/)((?:本次)?(?:视角|pov|技能|skills?|目标|target)\s+[^\s/\\]*)$/iu;

/** Only recognize commands and references at token boundaries, never in paths or email addresses. */
export function matchComposerTrigger(
  value: string,
  cursor: number,
  isComposing = false,
  slashItems?: readonly ComposerAutocompleteItem[],
  extraSlashMatch?: (query: string) => boolean,
): ComposerTriggerMatch | null {
  if (isComposing) return null;
  const clampedCursor = Math.max(0, Math.min(cursor, value.length));
  const beforeCursor = value.slice(0, clampedCursor);
  const spacedMatch = NAMESPACE_TRIGGER_WITH_SPACE.exec(beforeCursor);
  const slashMatch = spacedMatch ?? SLASH_TRIGGER_BOUNDARY.exec(beforeCursor);
  const mentionMatch = MENTION_TRIGGER_BOUNDARY.exec(beforeCursor);
  const match = slashMatch && mentionMatch
    ? (slashMatch.index + slashMatch[0].length - slashMatch[2].length - 1
      >= mentionMatch.index + mentionMatch[0].length - mentionMatch[2].length - 1
      ? slashMatch
      : mentionMatch)
    : slashMatch ?? mentionMatch;
  if (!match || match.index === undefined) return null;
  const trigger = match[1] as '/' | '@';
  const query = match[2];
  // A slash command is one token. Once a slash or backslash appears in its
  // query, treat the input as a literal path such as `/tmp/draft.md`.
  if (trigger === '/' && /[\\/]/u.test(query)) return null;
  // Explicit empty slashItems means this surface does not offer slash commands.
  if (trigger === '/' && slashItems && slashItems.length === 0 && !extraSlashMatch?.(query)) {
    return null;
  }
  if (trigger === '/' && query && slashItems) {
    const matchesKnownItem = slashItems.some((item) => matchesComposerAutocompleteItem(item, query, '/'));
    const { namespace } = parseSlashNamespace(query);
    const hasNamespaceGroup = (namespace === 'pov' && slashItems.some((item) => item.group === '叙事视角'))
      || (namespace === 'skill' && slashItems.some((item) => item.group === 'Agent 技能'))
      || (namespace === 'target' && slashItems.some((item) => item.group === '目标'));
    if (!matchesKnownItem && !hasNamespaceGroup && !extraSlashMatch?.(query)) {
      return null;
    }
  }
  const start = clampedCursor - match[1].length - match[2].length;
  return {
    trigger,
    start,
    end: clampedCursor,
    query,
  };
}

/**
 * Resolve the caret after a textarea input event. Some input paths (synthetic fill,
 * paste/IME commit) dispatch `input` before the textarea reports the post-edit
 * selection, so `selectionStart` can still be 0 for freshly inserted text. When the
 * reported caret is 0 but the value changed, derive the end of the edited range from
 * the old/new values instead of dropping the slash/mention trigger.
 */
export function cursorAfterComposerInput(
  previousValue: string,
  nextValue: string,
  reportedCursor: number,
): number {
  const max = nextValue.length;
  const reported = Number.isFinite(reportedCursor) ? Math.max(0, Math.min(max, reportedCursor)) : max;
  if (reported > 0 || previousValue === nextValue) return reported;
  let prefix = 0;
  while (prefix < previousValue.length && prefix < nextValue.length
    && previousValue[prefix] === nextValue[prefix]) prefix += 1;
  let suffix = 0;
  while (suffix < previousValue.length - prefix && suffix < nextValue.length - prefix
    && previousValue[previousValue.length - 1 - suffix] === nextValue[nextValue.length - 1 - suffix]) suffix += 1;
  return prefix + (nextValue.length - prefix - suffix);
}

export function filterComposerAutocompleteItems(
  items: readonly ComposerAutocompleteItem[],
  query: string,
  trigger?: '/' | '@',
): ComposerAutocompleteItem[] {
  const trimmed = query.trim();
  if (!trimmed) return [...items];
  return items.filter((item) =>
    item.keepVisibleWhenFiltering || matchesComposerAutocompleteItem(item, trimmed, trigger),
  );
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
    option.scrollIntoView?.({ block: 'nearest' });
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
          .filter(() => !loading && !error)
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
                  {item.commandHint ? (
                    <span aria-hidden="true" className="ml-auto shrink-0 font-mono text-meta text-ink-3">
                      {item.commandHint}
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
