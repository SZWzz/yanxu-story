import { Children, useCallback, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { ToggleButton } from '@heroui/react';
import { ArrowLeft, ArrowRight, ArrowUpRight, Pin, Plus, Expand, LayoutLeft, LayoutRight, NavArrowLeft, NavArrowRight, Xmark } from 'iconoir-react';

import { cn } from '../lib/utils';
import { DockTabMenu, tabIcon, type MenuAnchor } from './DockTabMenu';
import type { DockTabs } from './useDockTabs';
import type { TabKey } from './dockMemory';
import type { DockSection, DockView } from './DockedSectionPanel';

export const toolbarIconClass = 'inline-flex! size-11! sm:size-8! min-w-0! shrink-0 items-center! justify-center! rounded-control! p-0! text-ink-2! shadow-none! hover:bg-hover';

// Move focus without switching away from a draft. Enter / Space activate the focused tab.
function moveTabFocus(event: KeyboardEvent<HTMLDivElement>) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (!['Home', 'End', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return;
  const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
  const index = tabs.findIndex(tab => tab === event.target);
  if (index < 0) return;
  event.preventDefault();
  const step = event.key === 'ArrowLeft' ? -1 : 1;
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + step + tabs.length) % tabs.length;
  tabs[next].focus();
}

const scrollButtonClass = 'grid w-7 shrink-0 place-items-center text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent disabled:text-ink-3 disabled:opacity-40 disabled:hover:bg-transparent';

function DockTabStrip({ children, active, menuOpen }: { children: ReactNode; active: string | null; menuOpen: boolean }) {
  const strip = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ left: false, right: false });
  const count = Children.toArray(children).length;
  useLayoutEffect(() => {
    const list = strip.current;
    const area = list?.parentElement;
    if (!list || !area) return;
    const measure = () => {
      // Compare with the full space, so the arrows never keep themselves visible.
      const overflow = list.scrollWidth > area.clientWidth + 1;
      const left = overflow && list.scrollLeft > 1;
      const right = overflow && list.scrollLeft + list.clientWidth < list.scrollWidth - 1;
      setEdges(current => current.left === left && current.right === right ? current : { left, right });
    };
    const reveal = () => {
      // Scroll the entire tab, including its close control. Preserve the author's keyboard focus.
      const tab = list.querySelector('[role="tab"][aria-selected="true"]');
      tab?.parentElement?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
      measure();
    };
    if (!menuOpen) reveal();
    list.addEventListener('scroll', measure);
    const observer = new ResizeObserver(reveal);
    observer.observe(list);
    for (const item of list.children) observer.observe(item);
    return () => {
      observer.disconnect();
      list.removeEventListener('scroll', measure);
    };
  }, [active, count, menuOpen]);

  const scroll = (direction: number) => {
    const list = strip.current;
    if (list) list.scrollBy({ left: direction * list.clientWidth * 0.8 });
  };
  const overflow = edges.left || edges.right;
  return (
    <div className="flex min-w-0 flex-initial">
      {overflow && (
        <button type="button" aria-label="向左滚动标签栏" className={scrollButtonClass} disabled={!edges.left} onClick={() => scroll(-1)}>
          <NavArrowLeft className="size-4" aria-hidden />
        </button>
      )}
      <div
        ref={strip}
        role="tablist"
        aria-label="已打开文档"
        className="flex min-w-0 flex-auto items-stretch overflow-x-auto overscroll-x-contain [scrollbar-width:none]"
        onKeyDown={moveTabFocus}
      >
        {children}
      </div>
      {overflow && (
        <button type="button" aria-label="向右滚动标签栏" className={scrollButtonClass} disabled={!edges.right} onClick={() => scroll(1)}>
          <NavArrowRight className="size-4" aria-hidden />
        </button>
      )}
    </div>
  );
}

const toolClass = 'grid size-8 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-40';

export function DocumentDockTabs({
  model, dockView, onPopOutDockPanel, dockSectionLabelOf, maximized, onCloseWorkspace, onToggleMaximize,
  dockSide, onToggleDockSide, dockSideHint, dockSideLockedReason,
}: {
  model: DockTabs;
  dockView: DockView;
  onPopOutDockPanel?: (section: DockSection) => void;
  dockSectionLabelOf?: (section: DockSection) => string;
  maximized: boolean;
  onCloseWorkspace: () => void;
  onToggleMaximize: () => void;
  dockSide: 'right' | 'left';
  onToggleDockSide?: () => void;
  dockSideHint: string;
  dockSideLockedReason: string | null;
}) {
  const menuId = useId();
  const [menu, setMenu] = useState<MenuAnchor | null>(null);
  const dismiss = useCallback(() => setMenu(null), []);
  const dragging = useRef<TabKey | null>(null);
  const [over, setOver] = useState<TabKey | null>(null);
  const activeSectionLabel = dockView === 'documents' ? null : (dockSectionLabelOf?.(dockView) ?? dockView);
  const openMenu = (opener: HTMLElement, key?: TabKey, x?: number, y?: number) => {
    const box = opener.getBoundingClientRect();
    setMenu({ opener, key, x: x || box.left, y: y || box.bottom + 4 });
  };
  return (
    <header className="flex h-10 shrink-0 items-stretch border-b border-line-soft bg-surface" data-testid="document-dock-chrome">
      {(model.back || model.forward) && (
        <div className="hidden shrink-0 items-center border-r border-line-soft bg-page @lg:flex">
          <button type="button" className={toolClass} aria-label="后退" title="后退" disabled={!model.back} onClick={model.back}><ArrowLeft className="size-4" aria-hidden /></button>
          <button type="button" className={toolClass} aria-label="前进" title="前进" disabled={!model.forward} onClick={model.forward}><ArrowRight className="size-4" aria-hidden /></button>
        </div>
      )}
      <DockTabStrip active={model.selected} menuOpen={!!menu}>
        {model.tabs.map(tab => {
          const { key, label, selected, dirty, path } = tab;
          const Icon = tab.pinned ? Pin : tabIcon(key);
          const closeLabel = path ? `关闭 ${path}` : `关闭${label}`;
          return (
            <div key={key} draggable onDragStart={event => {
              dragging.current = key;
              event.dataTransfer.effectAllowed = 'move';
              event.dataTransfer.setData('application/x-yanxu-tab', 'move');
            }} onDragEnd={() => { dragging.current = null; setOver(null); }}
              onDragOver={event => {
                const source = model.tabs.find(item => item.key === dragging.current);
                if (!source || source.pinned !== tab.pinned) return;
                event.preventDefault();
                setOver(key);
              }}
              onDrop={event => {
                if (!dragging.current) return;
                event.preventDefault();
                model.move(dragging.current, key);
                dragging.current = null;
                setOver(null);
              }}
              className={cn('group flex max-w-full shrink-0 items-stretch border-r border-line-soft transition-colors',
                selected ? 'bg-page text-ink shadow-[inset_0_-2px_0_var(--accent)]' : 'text-ink-2 hover:bg-hover hover:text-ink',
                over === key && 'bg-accent-tint')}
              onAuxClick={event => {
                if (!path || event.button !== 1) return;
                event.preventDefault();
                tab.close?.();
              }}
              onContextMenu={event => {
                event.preventDefault();
                const opener = event.currentTarget.querySelector<HTMLButtonElement>('[role=tab]');
                if (opener) openMenu(opener, key, event.clientX, event.clientY);
              }}
            >
              <button type="button" role="tab" aria-selected={selected}
                aria-label={path ? `${label}（${path}）` : label}
                aria-description={[tab.pinned && '已固定', dirty && '有未保存修改'].filter(Boolean).join('，') || undefined}
                aria-haspopup="menu"
                aria-controls={menu?.key === key ? menuId : undefined}
                aria-expanded={menu?.key === key}
                title={path ?? label} onClick={tab.select}
                onKeyDown={event => {
                  if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) {
                    event.preventDefault();
                    openMenu(event.currentTarget, key);
                  }
                }}
                className={cn('flex min-w-0 max-w-[240px] items-center gap-1 px-2 @2xs:px-3 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
                  tab.close && 'pr-1 @2xs:pr-1', selected && 'font-medium')}
              >
                <Icon className={cn('size-4 shrink-0', !tab.pinned && '@max-2xs:hidden', tab.pinned && 'text-accent-ink')} aria-hidden />
                <span className="truncate">{label}</span>
                {dirty && <span aria-label="有未保存修改" title="未保存" className="size-1.5 shrink-0 rounded-full bg-orange" />}
              </button>
              {tab.close && (
                <button type="button" aria-label={closeLabel} title={closeLabel} onClick={tab.close}
                  className={cn('my-auto mr-1 grid size-6 shrink-0 place-items-center rounded-control text-ink-3 transition-[opacity,background-color,color] hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    path && !selected && 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 pointer-coarse:opacity-100')}
                ><Xmark className="size-3" aria-hidden /></button>
              )}
            </div>
          );
        })}
      </DockTabStrip>
      <button type="button" aria-label="打开新标签" title="打开新标签" aria-haspopup="menu"
        aria-controls={menu && !menu.key ? menuId : undefined} aria-expanded={!!menu && !menu.key} onClick={event => menu ? dismiss() : openMenu(event.currentTarget)}
        className={cn(toolClass, 'my-auto mx-1 aria-expanded:bg-accent-tint aria-expanded:text-accent-ink')}><Plus className="size-4" aria-hidden /></button>
      {menu && <DockTabMenu id={menuId} anchor={menu} model={model} dismiss={dismiss} />}
      <div className="ml-auto flex shrink-0 items-center gap-1 border-l border-line-soft px-1">
        {activeSectionLabel && onPopOutDockPanel && dockView !== 'documents' ? (
          <button
            type="button"
            aria-label={`在中栏全屏打开${activeSectionLabel}`}
            title="在中栏全屏打开"
            onClick={() => onPopOutDockPanel(dockView)}
            className={toolClass}
          >
            <ArrowUpRight className="size-4" aria-hidden />
          </button>
        ) : null}
        <span className="inline-flex" title={dockSideHint}>
          <ToggleButton
            variant="ghost"
            size="sm"
            aria-label="文稿栏停靠方向"
            aria-description={dockSideHint}
            isSelected={dockSide === 'left'}
            isDisabled={dockSideLockedReason !== null || onToggleDockSide === undefined}
            onChange={() => onToggleDockSide?.()}
            className={cn(toolbarIconClass, 'hidden! sm:inline-flex!')}
          >
            {dockSide === 'left' ? <LayoutLeft className="size-4" aria-hidden /> : <LayoutRight className="size-4" aria-hidden />}
          </ToggleButton>
        </span>
        <button
          type="button"
          aria-label={maximized ? '返回任务' : '放大'}
          title={maximized ? '返回任务，保留当前文稿' : '放大文稿'}
          onClick={onToggleMaximize}
          className={toolClass}
        >
          {maximized ? <ArrowLeft className="size-4" aria-hidden /> : <Expand className="size-4" aria-hidden />}
        </button>
        <button
          type="button"
          aria-label="收起文稿工作区"
          title="收起文稿，保留草稿"
          onClick={onCloseWorkspace}
          className={toolClass}
        >
          <Xmark className="size-4" aria-hidden />
        </button>
      </div>
    </header>
  );
}
