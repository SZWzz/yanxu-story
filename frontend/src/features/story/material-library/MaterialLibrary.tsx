import type { RefObject } from 'react';
import { NavArrowDown, NavArrowRight } from 'iconoir-react';

import { Button } from '../../../components/ui/Button';
import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import type { MaterialLibraryItem, MaterialType } from '../../../services/storyMaterials';

import type { MaterialDisplayEntry } from './materialDisplay';
import type { StoryEntityRow } from '../../../services/story';
import { STORY_RESULT_CARD_LIMIT, StoryResultPagination } from '../StoryResultPagination';
import { MATERIAL_GROUP_ORDER, materialDisplayGroupId, storyEntityKindLabel } from '../storyLabels';
import { MaterialHighlights } from './MaterialHighlights';
import { MaterialListRow } from './MaterialListRow';

const ALL_MATERIAL_TYPES = '__storyide_all_material_types__';

export interface MaterialGroup {
  /** 展示分组 ID：历史别名已并入规范类型（location→place、item→object）。 */
  id: string;
  label: string;
  rows: StoryEntityRow[];
}

/**
 * 把资料按**展示分组**归堆：`location` 归进「地点」、`item` 归进「物件」，
 * 但每一行仍保留自己的原 kind 与实体 ID。分组顺序取 `MATERIAL_GROUP_ORDER`，
 * 表里没有的 kind（自定义资料类型）按首次出现追加在后面。
 */
export function materialGroups(
  entities: readonly StoryEntityRow[],
  typeLabels: ReadonlyMap<string, string> = new Map(),
  entityTypes: ReadonlyMap<string, { typeId: string; label: string }> = new Map(),
): MaterialGroup[] {
  const byGroup = new Map<string, StoryEntityRow[]>();
  const customLabels = new Map<string, string>();
  const seen: string[] = [];
  for (const entity of entities) {
    const custom = entityTypes.get(entity.id);
    // 只有作者自定义类型（`mtype_*`）单独成组：预设条目仍按 kind 分组，
    // 组键与折叠状态因此不会被这次改动搬走（`kind:character` 还是那个键）。
    const groupId = custom && custom.typeId.startsWith('mtype_')
      ? custom.typeId
      : materialDisplayGroupId(entity.kind);
    if (custom && groupId === custom.typeId) customLabels.set(groupId, custom.label);
    let rows = byGroup.get(groupId);
    if (!rows) {
      rows = [];
      byGroup.set(groupId, rows);
      seen.push(groupId);
    }
    rows.push(entity);
  }
  const ordered = [
    ...MATERIAL_GROUP_ORDER.filter((id) => byGroup.has(id)),
    ...seen.filter((id) => !MATERIAL_GROUP_ORDER.includes(id)),
  ];
  return ordered.map((id) => ({
    id,
    label: customLabels.get(id) ?? storyEntityKindLabel(id, typeLabels.get(id)),
    rows: byGroup.get(id) ?? [],
  }));
}

/**
 * 资料库列表（AM02）：紧凑行 + 类型分组 + 现有分页。
 *
 * 状态仍由 `StoryPanel` 拥有（分页、折叠、焦点键），这里只渲染，AM06 再把投影换成
 * 服务端 `materials` 接口而不用改 StoryPanel 的分页接线。
 */
/** 稳定的空数组：`?? []` 每次渲染都是新引用，会让行组件的 `memo` 失效。 */
const NO_TAGS: never[] = [];
const NO_ENTRIES: never[] = [];

export function MaterialLibrary({
  entities,
  typeLabels,
  selectedEntityId,
  collapsedGroups,
  onToggleGroup,
  treeRef,
  onTreeKeyDown,
  onTreeFocus,
  tabIndexFor,
  error,
  onRetry,
  emptyText,
  start,
  hasMore,
  loading,
  onPageStartChange,
  onLoadMore,
  onOpen,
  onEdit,
  onOpenSource,
  highlights,
  highlightsHasMore = false,
  highlightsLoading = false,
  highlightsError = null,
  highlightedIds,
  onToggleHighlight,
  onLoadMoreHighlights,
  tagsById,
  onEditTags,
  displayEntriesById,
  typeOptions,
  typeFilter,
  onTypeFilterChange,
  entityTypes,
  onCopyEntity,
  onDeleteEntity,
}: {
  entities: readonly StoryEntityRow[];
  typeLabels?: ReadonlyMap<string, string>;
  selectedEntityId: string | null;
  collapsedGroups: readonly string[];
  onToggleGroup: (groupId: string) => void;
  treeRef: RefObject<HTMLUListElement | null>;
  onTreeKeyDown: (event: React.KeyboardEvent<HTMLUListElement>) => void;
  onTreeFocus: (key: string) => void;
  tabIndexFor: (key: string) => number;
  error?: string | null;
  /** 读失败时的重试入口（2026-11-23 第三轮审计 P2-1）。 */
  onRetry?: () => void;
  emptyText: string;
  start: number;
  hasMore: boolean;
  loading: boolean;
  onPageStartChange: (start: number) => void;
  onLoadMore: () => Promise<number | null>;
  onOpen: (entityId: string) => void;
  onEdit: (entityId: string) => void;
  onOpenSource?: (entity: StoryEntityRow) => void;
  /** AM06 的重点卡片：读面由 useMaterialLibrary 拥有，这里只渲染。 */
  highlights?: readonly MaterialLibraryItem[];
  highlightsHasMore?: boolean;
  highlightsLoading?: boolean;
  highlightsError?: string | null;
  highlightedIds?: ReadonlySet<string>;
  onToggleHighlight?: (entityId: string) => void;
  onLoadMoreHighlights?: () => void;
  /** 行上的标签来自同一次列表投影；没有这一行的投影就不显示标签行。 */
  tagsById?: ReadonlyMap<string, readonly string[]>;
  onEditTags?: (entityId: string, tags: string[]) => void;
  /** 每一条的扩展属性显示值（顺序已在构造时按作者的 `display_fields` 排好）。 */
  displayEntriesById?: ReadonlyMap<string, readonly MaterialDisplayEntry[]>;
  /** 服务端类型目录（含自定义类型）；给了才摆筛选控件。 */
  typeOptions?: readonly MaterialType[];
  /** 当前筛选的类型 id（`builtin:*` 或 `mtype_*`）；null = 全部。 */
  typeFilter?: string | null;
  onTypeFilterChange?: (typeId: string | null) => void;
  /** 条目 id → 作者的资料类型（来自列表投影；预设条目也有）。 */
  entityTypes?: ReadonlyMap<
    string,
    { typeId: string; label: string; icon?: string | null; colorToken?: string | null }
  >;
  /** 作者点了「复制资料」：对话框由调用方（StoryPanel）渲染。 */
  onCopyEntity?: (entityId: string) => void;
  onDeleteEntity?: (entity: StoryEntityRow) => void;
}) {
  const labels = typeLabels ?? new Map<string, string>();
  const authorTypes =
    entityTypes ??
    new Map<string, { typeId: string; label: string; icon?: string | null; colorToken?: string | null }>();
  // 筛选用投影带回来的作者类型判定：预设映射与自定义绑定都认（没映射的条目在筛选中不算命中）。
  const shown = typeFilter
    ? entities.filter((entity) => authorTypes.get(entity.id)?.typeId === typeFilter)
    : entities;
  const groups = materialGroups(shown, labels, authorTypes);

  return (
    <>
      {highlights && highlights.length > 0 ? (
        <MaterialHighlights
          items={highlights}
          hasMore={highlightsHasMore}
          loading={highlightsLoading}
          error={highlightsError}
          onOpen={onOpen}
          onLoadMore={() => onLoadMoreHighlights?.()}
          onUnset={onToggleHighlight}
        />
      ) : highlightsError ? (
        <MaterialHighlights
          items={[]}
          hasMore={false}
          loading={false}
          error={highlightsError}
          onOpen={onOpen}
          onLoadMore={() => onLoadMoreHighlights?.()}
        />
      ) : null}
      {typeOptions ? (
        <div className="flex shrink-0 items-center gap-1 px-1 pb-1">
          <span className="text-meta text-ink-3">
            按类型
          </span>
          <ProjectSelect
            label="按类型筛选"
            ariaLabel="按类型筛选"
            value={typeFilter ?? ALL_MATERIAL_TYPES}
            options={[
              { id: ALL_MATERIAL_TYPES, label: '全部类型' },
              ...typeOptions.map((type) => ({
                id: type.id,
                label: type.active ? type.label : `${type.label}（已停用）`,
              })),
            ]}
            labelClassName="sr-only"
            className="min-w-0 flex-1"
            triggerClassName="h-8 rounded-control px-1 py-0.5"
            onChange={(next) => onTypeFilterChange?.(next === ALL_MATERIAL_TYPES ? null : next)}
          />
        </div>
      ) : null}
      <ul
        ref={treeRef}
        role="tree"
        aria-label="资料库列表"
        tabIndex={-1}
        onKeyDown={onTreeKeyDown}
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto text-ui [scrollbar-gutter:stable]"
      >
        {groups.map((group) => {
          const collapsed = collapsedGroups.includes(group.id);
          return (
            <li key={group.id} role="none" className="flex flex-col gap-0.5">
              <button
                type="button"
                role="treeitem"
                aria-level={1}
                aria-expanded={!collapsed}
                aria-selected={false}
                data-tree-key={`kind:${group.id}`}
                data-tree-kind={group.id}
                data-material-group-header={group.id}
                tabIndex={tabIndexFor(`kind:${group.id}`)}
                className="flex min-h-8 w-full items-center gap-2 rounded-chip bg-inset px-2 text-left font-medium text-ink-2 hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                onFocus={() => onTreeFocus(`kind:${group.id}`)}
                onClick={() => onToggleGroup(group.id)}
              >
                {collapsed ? <NavArrowRight className="size-3 shrink-0" aria-hidden /> : <NavArrowDown className="size-3 shrink-0" aria-hidden />}
                <span className="min-w-0 break-words">{group.label}</span>
                <span className="ml-auto font-mono text-meta text-ink-3">{group.rows.length}</span>
              </button>
              {!collapsed ? (
                <ul role="group" className="flex flex-col gap-0.5">
                  {group.rows.map((row) => (
                    <MaterialListRow
                      key={row.id}
                      entity={row}
                      // 绑定了作者类型的条目就用作者的类型名（设计 §18：分组与搜索显示「种族」）。
                      typeLabel={authorTypes.get(row.id)?.label
                        ?? storyEntityKindLabel(row.kind, labels.get(row.kind))}
                      groupLabel={group.label}
                      selected={selectedEntityId === row.id}
                      treeKey={`entity:${row.id}`}
                      groupId={group.id}
                      tabIndex={tabIndexFor(`entity:${row.id}`)}
                      // 内联箭头每次渲染都是新函数，同样会让 `memo` 失效。
                      // 行组件自己知道 `treeKey`，所以把"聚焦哪个 key"交给它拼。
                      onFocus={onTreeFocus}
                      onOpen={onOpen}
                      onEdit={onEdit}
                      onOpenSource={onOpenSource}
                      highlighted={highlightedIds?.has(row.id) ?? false}
                      onToggleHighlight={onToggleHighlight}
                      // `?? []` 每次渲染都是新数组，会让 `MaterialListRow` 的 `memo` 永远失效
                      // （2026-11-23 审计 P3-4）。用模块级常量。
                      tags={tagsById?.get(row.id) ?? NO_TAGS}
                      onEditTags={onEditTags}
                      displayEntries={displayEntriesById?.get(row.id) ?? NO_ENTRIES}
                      onCopy={onCopyEntity}
                      onDelete={onDeleteEntity}
                      typeIcon={authorTypes.get(row.id)?.icon ?? null}
                      typeColorToken={authorTypes.get(row.id)?.colorToken ?? null}
                    />
                  ))}
                </ul>
              ) : null}
            </li>
          );
        })}
        {entities.length === 0 && !error ? <li className="py-2 text-ink-3">{emptyText}</li> : null}
      </ul>
      {/*
        2026-11-23 第三轮审计 P2-1 / P2-2：原来只在 `entities.length > 0` 时显示错误，
        空列表 + 失败就只剩空态文案里那半句技术话，也没有重试入口。
        现在失败一律给 `role="alert"` + 重试按钮，与其他工作面一致。
      */}
      {error ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 py-1 text-ui text-red">
          {/* 技术细节放 `title`：作者看人话，排查的人悬停能看到原文。 */}
          <span className="min-w-0 flex-1" title={error}>读不到这一面，可以重新读取。</span>
          {onRetry ? (
            <Button size="xs" variant="quiet" onClick={onRetry}>重新读取这一面</Button>
          ) : null}
        </div>
      ) : null}
      <div className="border-t border-line pt-2">
        <StoryResultPagination
          label="设定"
          start={start}
          count={entities.length}
          pageSize={STORY_RESULT_CARD_LIMIT}
          hasMore={hasMore}
          loading={loading}
          onPageStartChange={onPageStartChange}
          onLoadMore={onLoadMore}
        />
      </div>
    </>
  );
}
