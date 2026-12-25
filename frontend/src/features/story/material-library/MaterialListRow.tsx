import { memo, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { MoreHoriz, Star } from 'iconoir-react';

import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';
import { cn } from '../../../lib/utils';
import type { StoryEntityRow } from '../../../services/story';

import {
  materialTypeColorClass,
  materialTypeIcon,
} from '../material-types/materialTypeVisuals';
import type { MaterialDisplayEntry } from './materialDisplay';

/**
 * 资料库里的一行（AM02）。
 *
 * 一行只放作者认得出的三件事：名字、这一类的中文名、最多一行的简介；简介/别名没填
 * 就不占那一行。行本身仍是 `treeitem`（沿用现有树导航与 `aria-level`），可访问名仍是
 * **实体名**，与 `StoryPanel` 里既有的 53 处 `getByRole('treeitem', {name})` 保持一致；
 * 稳定身份走 `data-material-id`，不靠名字猜记录。
 *
 * 「更多」是一个真的按钮（键盘与触屏都能到），里面有编辑与打开来源文档；来源路径由
 * 调用方解析，行不猜文档位置。
 */
/**
 * `memo` 的理由（2026-11-23 审计 P3-4）：47 行时父组件任何一次重渲染都会重算全部行，
 * 而行的 props 大多没变。`StoryPanel` 的 `openEntityGuarded` / `editEntity` 已用
 * `useCallback` 稳定，所以这里能真的命中。
 */
export const MaterialListRow = memo(function MaterialListRow({
  entity,
  typeLabel,
  groupLabel,
  selected = false,
  treeKey,
  groupId,
  tabIndex,
  onOpen,
  onEdit,
  onOpenSource,
  onFocus,
  highlighted = false,
  onToggleHighlight,
  onEditTags,
  onCopy,
  onDelete,
  tags = [],
  displayEntries = [],
  typeIcon = null,
  typeColorToken = null,
}: {
  entity: StoryEntityRow;
  /** 这一类的作者可读名；缺省时调用方应先用 `storyEntityKindLabel` 兜底。 */
  typeLabel: string;
  /** 这一行所在分组的中文名；与 `typeLabel` 相同时不再重复（2026-12-14）。 */
  groupLabel?: string;
  selected?: boolean;
  /** 树里这一行的 key（沿用 `entity:<id>` 约定）。 */
  treeKey: string;
  /** 这一行所属的**展示分组** ID（历史别名已并入规范组）。 */
  groupId: string;
  tabIndex: number;
  onOpen: (entityId: string) => void;
  onEdit: (entityId: string) => void;
  onOpenSource?: (entity: StoryEntityRow) => void;
  /** 收到这一行的树 key（`entity:<id>`）；由行自己拼，避免父组件传内联箭头。 */
  onFocus?: (treeKey: string) => void;
  /** 这一条现在是重点（列表里只留一个标记，卡片另外渲染，不重复计数）。 */
  highlighted?: boolean;
  /** 作者要设/取消重点；具体 CAS 与刷新由调用方负责。 */
  onToggleHighlight?: (entityId: string) => void;
  /** 作者要改标签（逗号/顿号分隔的草稿交出去）；CAS 与提示由调用方负责。 */
  onEditTags?: (entityId: string, tags: string[]) => void;
  /** 作者要复制这一条（只复制明确勾选的内容；对话框由调用方渲染）。 */
  onCopy?: (entityId: string) => void;
  onDelete?: (entity: StoryEntityRow) => void;
  /** 这一行当前已知的标签（来自列表投影；没有就不显示标签行）。 */
  tags?: readonly string[];
  /** 作者勾成列表显示字段的扩展属性值（顺序由调用方按 `display_fields` 给）。 */
  displayEntries?: readonly MaterialDisplayEntry[];
  /** 作者给这一条的资料类型挑的图标/颜色（来自列表投影；未知值不画）。 */
  typeIcon?: string | null;
  typeColorToken?: string | null;
}) {
  // 渲染计数（2026-11-23 审计 P3-4）：`memo` 是否真的挡住重算，只有行组件自己知道。
  // 只在测试里读它；生产环境多一次 dataset 写入，代价可忽略。
  if (typeof document !== 'undefined') {
    document.body.dataset.rowRenders = String(Number(document.body.dataset.rowRenders ?? '0') + 1);
  }
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuPosition, setMenuPosition] = useState({ top: 0, left: 0 });
  const [tagDraft, setTagDraft] = useState<string | null>(null);
  const rowRef = useRef<HTMLLIElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const menuLabel = `${entity.name}（${typeLabel}）的更多操作`;
  // 分组头已经写着「人物」，行里再写一遍是噪声；作者自定义类型（如「种族」）与分组
  // 不同时才保留，设计 §18 要求那一格仍然可辨。
  const showTypeLabel = !groupLabel || groupLabel !== typeLabel;
  const TypeIcon = materialTypeIcon(typeIcon);
  const typeColorClass = materialTypeColorClass(typeColorToken);

  useLayoutEffect(() => {
    if (!menuOpen || !triggerRef.current || !menuRef.current) return;
    const placeMenu = () => {
      if (!triggerRef.current || !menuRef.current) return;
      const anchor = triggerRef.current.getBoundingClientRect();
      const menu = menuRef.current.getBoundingClientRect();
      const left = Math.max(8, Math.min(anchor.right - menu.width, window.innerWidth - menu.width - 8));
      const top = Math.max(8, anchor.bottom + menu.height + 4 <= window.innerHeight - 8
        ? anchor.bottom + 4 : anchor.top - menu.height - 4);
      setMenuPosition((current) => current.top === top && current.left === left ? current : { top, left });
    };
    placeMenu();
    window.addEventListener('scroll', placeMenu, true);
    window.addEventListener('resize', placeMenu);
    return () => {
      window.removeEventListener('scroll', placeMenu, true);
      window.removeEventListener('resize', placeMenu);
    };
  }, [menuOpen]);

  useEffect(() => {
    if (!menuOpen) return;
    menuRef.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus({ preventScroll: true });
    const dismissOutside = (event: PointerEvent) => {
      if (!rowRef.current?.contains(event.target as Node) && !menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    document.addEventListener('pointerdown', dismissOutside);
    return () => document.removeEventListener('pointerdown', dismissOutside);
  }, [menuOpen]);

  return (
    <li
      ref={rowRef}
      role="none"
      className={cn(
        'material-list-row group/row flex min-h-16 flex-wrap items-center gap-x-2 rounded-control border px-2 transition-colors',
        selected ? 'border-accent-ring bg-accent-tint' : 'border-transparent hover:border-line-soft hover:bg-hover',
      )}
      data-testid="story-entity-row"
      data-story-result-card
      data-material-row
      data-material-id={entity.id}
      data-material-kind={entity.kind}
      data-material-group={groupId}
    >
      {TypeIcon ? (
        <span
          aria-hidden
          className={cn(
            'grid size-7 shrink-0 place-items-center rounded-chip transition-colors',
            selected ? 'bg-surface/80' : 'bg-inset group-hover/row:bg-surface',
          )}
        >
          <TypeIcon
            className={`size-4 shrink-0 ${typeColorClass ?? 'text-ink-3'}`}
            aria-hidden
            data-material-icon={typeIcon ?? ''}
            data-material-color={typeColorToken ?? ''}
          />
        </span>
      ) : null}
      <button
        type="button"
        role="treeitem"
        aria-label={entity.name}
        aria-level={2}
        aria-selected={selected}
        title={entity.name}
        data-tree-key={treeKey}
        data-tree-group={groupId}
        data-story-entity-button
        tabIndex={tabIndex}
        className={cn(
          'flex min-w-0 flex-1 flex-col gap-0.5 whitespace-normal break-words rounded-control py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
          'text-ink',
        )}
        onFocus={() => onFocus?.(treeKey)}
        onClick={() => onOpen(entity.id)}
      >
        <span className="block w-full truncate text-ui font-medium">{entity.name}</span>
        {(showTypeLabel || entity.summary || highlighted) ? (
        <span className="flex w-full min-w-0 items-center gap-1 text-ui text-ink-2" data-testid="material-row-meta">
          {highlighted ? (
            <span
              data-testid="material-row-highlight"
              className="shrink-0 rounded-chip bg-accent-tint px-1.5 text-meta text-accent-ink"
            >
              重点
            </span>
          ) : null}
          <span className="truncate">
            {showTypeLabel ? typeLabel : null}
            {showTypeLabel && entity.summary ? ' · ' : ''}
            {entity.summary ?? ''}
          </span>
        </span>
        ) : null}
        {tags.length ? (
          <span className="mt-1 flex flex-wrap items-center gap-1 text-meta text-ink-3" data-testid="material-row-tags">
            {tags.slice(0, 3).map((tag, idx) => (
              <span key={tag} className="inline-flex max-w-full items-center gap-1">
                {idx > 0 ? <span aria-hidden className="text-line-strong">{' · '}</span> : null}
                <span className="max-w-full truncate rounded-chip bg-inset px-1.5 py-0.5 text-ink-2">
                  {tag}
                </span>
              </span>
            ))}
            {tags.length > 3 ? <span className="numeric text-ink-3">{` +${tags.length - 3}`}</span> : null}
          </span>
        ) : null}
        {entity.aliases.length ? (
          <span className="mt-1 block truncate text-meta text-ink-3" data-testid="material-row-aliases">
            别名：{entity.aliases.join('、')}
          </span>
        ) : null}
        {displayEntries.length ? (
          <span className="mt-1 block truncate text-meta text-ink-3" data-testid="material-row-display">
            {displayEntries.map((entry) => `${entry.label}：${entry.value}`).join(' · ')}
          </span>
        ) : null}
      </button>
      {onToggleHighlight ? (
        <button
          type="button"
          aria-label={highlighted ? `取消${entity.name}的重点` : `将${entity.name}设为重点`}
          aria-pressed={highlighted}
          title={highlighted ? '取消重点' : '设为重点'}
          onClick={() => onToggleHighlight(entity.id)}
          className={cn('material-row-star grid size-7 shrink-0 place-items-center rounded-control hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent', highlighted ? 'text-accent-ink' : 'text-ink-2')}
        ><Star className="size-4" fill={highlighted ? 'currentColor' : 'none'} aria-hidden /></button>
      ) : null}
      <div className="relative shrink-0">
        <button
          ref={triggerRef}
          type="button"
          aria-label={menuLabel}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((open) => !open)}
          className="material-row-more grid size-7 place-items-center rounded-control text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <MoreHoriz className="size-4" aria-hidden />
        </button>
        {menuOpen ? createPortal(
          <div
            ref={menuRef}
            role="menu"
            aria-label={menuLabel}
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                setMenuOpen(false);
                triggerRef.current?.focus();
              } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
                event.preventDefault();
                event.stopPropagation();
                const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')];
                const index = items.indexOf(document.activeElement as HTMLButtonElement);
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
                  : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
                items[next]?.focus();
              } else if (event.key === 'Tab') {
                setMenuOpen(false);
              }
            }}
            style={menuPosition}
            className="fixed z-50 max-h-[calc(100dvh-16px)] w-40 max-w-[calc(100vw-16px)] overflow-auto rounded-card border border-line bg-surface p-1 text-ink shadow-overlay animate-[fade-up_150ms_var(--ease-out-strong)]"
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenuOpen(false);
                onEdit(entity.id);
              }}
              className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
            >
              编辑资料
            </button>
            {onCopy ? (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  onCopy(entity.id);
                }}
                className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
              >
                复制资料
              </button>
            ) : null}
            {onEditTags ? (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  setTagDraft(tags.join('、'));
                }}
                className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
              >
                编辑标签
              </button>
            ) : null}
            {onToggleHighlight ? (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  onToggleHighlight(entity.id);
                }}
                className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
              >
                {highlighted ? '取消重点' : '设为重点'}
              </button>
            ) : null}
            {onOpenSource ? (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  onOpenSource(entity);
                }}
                className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
              >
                打开来源文档
              </button>
            ) : null}
            {onDelete ? <>
              <div role="separator" className="my-1 border-t border-line" />
              <button type="button" role="menuitem"
                className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-red hover:bg-red-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                onClick={() => { setMenuOpen(false); onDelete(entity); }}>删除资料</button>
            </> : null}
          </div>,
          document.body,
        ) : null}
      </div>
      {tagDraft !== null ? (
        <div className="w-full border-t border-line py-2" data-testid="material-tag-editor">
          <ProjectTextField
            label={`${entity.name}的标签（顿号或逗号分隔）`}
            ariaLabel={`${entity.name}的标签`}
            autoFocus
            className="block text-meta text-ink-3"
            inputClassName="mt-1 h-7 rounded-chip border border-line bg-inset px-1.5 text-ui text-ink"
            value={tagDraft}
            onChange={setTagDraft}
          />
          <div className="mt-1 flex items-center gap-1">
            <Button
              size="xs"
              onClick={() => {
                const next = tagDraft.split(/[、,，]/).map((item) => item.trim()).filter(Boolean);
                setTagDraft(null);
                onEditTags?.(entity.id, next);
              }}
            >
              保存标签
            </Button>
            <Button size="xs" variant="quiet" onClick={() => setTagDraft(null)}>取消标签</Button>
          </div>
        </div>
      ) : null}
    </li>
  );
});
