import { useLayoutEffect, useRef, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import {
  ArrowLeft, ArrowRight, BookStack, ChatBubble, Check, ClockRotateRight, Compass, Delivery, GitBranch,
  GraphUp, Group, JournalPage, MultiplePagesXmark, Page, Pin, PinSlash, User, ViewColumns2, Xmark,
} from 'iconoir-react';

import { isFile, restorableSections, type TabKey } from './dockMemory';
import { tabLabel, type DockTabs } from './useDockTabs';
import { cn } from '../lib/utils';

const icons: Partial<Record<TabKey, typeof Page>> = {
  start: Compass, documents: Page, context: JournalPage, story: BookStack, graph: GraphUp,
  blueprint: Compass, plot: GitBranch, delivery: Delivery, agents: User, stage: Group,
  version: ClockRotateRight, draft: ViewColumns2, child: ChatBubble,
};
export function tabIcon(key: TabKey) {
  return isFile(key) ? Page : icons[key] ?? Page;
}

export interface MenuAnchor {
  opener: HTMLElement;
  x: number;
  y: number;
  key?: TabKey;
}

type Option = { label: string; icon: typeof Page; run?: () => void; divider?: boolean; current?: boolean };

function moveFocus(event: KeyboardEvent<HTMLDivElement>) {
  const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')];
  const index = items.findIndex(item => item === event.target);
  const { key } = event;
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(key)) return;
  event.preventDefault();
  const next = key === 'Home' ? 0 : key === 'End' ? items.length - 1
    : (index + (key === 'ArrowUp' ? -1 : 1) + items.length) % items.length;
  items[next]?.focus();
}

export function DockTabMenu({ id, anchor, model, dismiss }: {
  id: string;
  anchor: MenuAnchor; model: DockTabs; dismiss: () => void;
}) {
  const menu = useRef<HTMLDivElement>(null);
  const tab = model.tabs.find(item => item.key === anchor.key);
  useLayoutEffect(() => {
    const node = menu.current;
    if (!node) return;
    node.style.left = Math.max(8, Math.min(anchor.x, innerWidth - node.offsetWidth - 8)) + 'px';
    node.style.top = Math.max(8, Math.min(anchor.y, innerHeight - node.offsetHeight - 8)) + 'px';
    node.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus();
    const outside = (event: Event) => {
      if (event.target instanceof Node && !node.contains(event.target) && !anchor.opener.contains(event.target)) dismiss();
    };
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('focusin', outside);
    window.addEventListener('resize', dismiss);
    return () => {
      document.removeEventListener('pointerdown', outside, true);
      document.removeEventListener('focusin', outside);
      window.removeEventListener('resize', dismiss);
    };
  }, [anchor, dismiss]);

  const options: Option[] = tab ? [
    ...(tab.togglePin ? [{ label: tab.pinned ? '取消固定' : '固定标签', icon: tab.pinned ? PinSlash : Pin, run: tab.togglePin }] : []),
    ...(tab.compare ? [{ label: '在旁对照', icon: ViewColumns2, run: tab.compare }] : []),
    { label: '向左移动', icon: ArrowLeft, run: tab.left },
    { label: '向右移动', icon: ArrowRight, run: tab.right },
    { label: '关闭标签', icon: Xmark, run: tab.close, divider: true },
    { label: '关闭其他标签', icon: MultiplePagesXmark, run: tab.closeOthers },
  ] : [
    { label: '开始', icon: Compass, current: model.selected === 'start', run: () => model.select('start') },
    { label: '文稿', icon: Page, current: model.selected === 'documents', run: () => model.select('documents') },
    ...restorableSections.map(key => ({ label: tabLabel(key), icon: tabIcon(key), divider: key === 'story', current: model.selected === key, run: () => model.select(key) })),
    { label: '后退', icon: ArrowLeft, run: model.back, divider: true },
    { label: '前进', icon: ArrowRight, run: model.forward },
  ];
  options.push({ label: '重新打开关闭的标签', icon: ClockRotateRight, run: model.reopen });

  return createPortal(
    <div
      id={id} ref={menu} role="menu" aria-label={tab ? '标签操作' : '打开新标签'}
      className="fixed z-50 max-h-[calc(100dvh-1rem)] w-52 overflow-y-auto overscroll-contain rounded-card border border-line-soft bg-surface p-1 text-ui text-ink shadow-overlay motion-safe:animate-[fade-in_100ms_ease-out]"
      onKeyDown={event => {
        if (event.key === 'Escape' || event.key === 'Tab') {
          event.preventDefault();
          event.stopPropagation();
          dismiss();
          anchor.opener.focus();
        } else moveFocus(event);
      }}
    >
      {options.map(({ label, icon: Icon, run, divider, current }) => (
        <button key={label} type="button" role="menuitem" tabIndex={-1} disabled={!run} aria-current={current || undefined}
          onClick={() => { dismiss(); anchor.opener.focus({ preventScroll: true }); run?.(); }}
          className={cn('flex min-h-9 w-full items-center gap-2 rounded-control px-3 text-left hover:bg-hover focus-visible:bg-accent-tint focus-visible:text-accent-ink focus-visible:outline-hidden disabled:opacity-50 pointer-coarse:min-h-11',
            divider && 'mt-1 border-t border-line-soft')}
        >
          <Icon aria-hidden className="size-4 shrink-0 text-ink-2" />{label}
          {current && <Check className="ml-auto size-4 text-accent-ink" aria-hidden />}
        </button>
      ))}
    </div>, document.body,
  );
}
