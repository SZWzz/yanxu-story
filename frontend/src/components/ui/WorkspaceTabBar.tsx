import { Plus, Xmark } from 'iconoir-react';
import type { ReactNode } from 'react';
import { cn } from '../../lib/utils';

export interface WorkspaceTab {
  id: string;
  title: string;
}

export interface WorkspaceTabBarProps {
  tabs: readonly WorkspaceTab[];
  activeTabId: string | null;
  onSelectTab: (tabId: string) => void;
  onCloseTab: (tabId: string) => void;
  onShowHome?: () => void;
  onNewTab?: () => void;
  newTabDisabled?: boolean;
  actions?: ReactNode;
}

/**
 * Top multi-tab strip for the conversation surface: supports multiple open
 * conversation tabs side-by-side, individual close buttons, a `+` new-tab
 * button, and a `主页` fallback whenever all conversation tabs are closed.
 */
export function WorkspaceTabBar({
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
  onShowHome,
  onNewTab,
  newTabDisabled = false,
  actions,
}: WorkspaceTabBarProps) {
  const showingHome = activeTabId === null;
  return (
    <header className="relative flex h-10 shrink-0 items-center border-b border-line-soft bg-surface pr-2">
      <div
        role="tablist"
        aria-label="已打开的对话标签"
        className="flex h-full min-w-0 flex-1 items-center overflow-x-auto"
      >
        {tabs.length === 0 || showingHome ? (
          onShowHome ? (
            <button
              type="button"
              role="tab"
              aria-selected={showingHome}
              onClick={onShowHome}
              className={cn(
                'flex h-full shrink-0 items-center border-r border-line-soft px-3 text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
                showingHome
                  ? 'bg-page font-medium text-ink shadow-[inset_0_-2px_0_var(--accent)]'
                  : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              {showingHome ? <span className="font-medium">主页</span> : <span>主页</span>}
            </button>
          ) : (
            <span className="flex h-full shrink-0 items-center border-r border-line-soft bg-page px-3 text-ui font-medium text-ink shadow-[inset_0_-2px_0_var(--accent)]">
              主页
            </span>
          )
        ) : null}

        {tabs.map((tab) => {
          const isActive = tab.id === activeTabId;
          const displayTitle = tab.title.trim() || '未命名任务';
          return (
            <div
              key={tab.id}
              data-testid={`workspace-tab-${tab.id}`}
              onAuxClick={(event) => {
                if (event.button === 1) {
                  event.preventDefault();
                  onCloseTab(tab.id);
                }
              }}
              className={cn(
                'group flex h-full min-w-[120px] max-w-[220px] shrink-0 items-center border-r border-line-soft transition-colors',
                isActive
                  ? 'bg-page text-ink shadow-[inset_0_-2px_0_var(--accent)]'
                  : 'bg-surface text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              <button
                type="button"
                role="tab"
                aria-selected={isActive}
                title={displayTitle}
                onClick={() => onSelectTab(tab.id)}
                className="flex h-full min-w-0 flex-1 items-center pl-3 pr-1 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
              >
                {isActive ? (
                  <span className="truncate font-medium">{displayTitle}</span>
                ) : (
                  <span className="truncate">{displayTitle}</span>
                )}
              </button>
              <button
                type="button"
                aria-label={`关闭对话 ${displayTitle}`}
                title="关闭对话"
                onClick={() => onCloseTab(tab.id)}
                className={cn(
                  'mr-1 grid size-6 shrink-0 place-items-center rounded-control text-ink-3 transition-[opacity,background-color,color] duration-150 hover:bg-hover-2 hover:text-ink focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  isActive ? 'opacity-100' : 'opacity-0 group-hover:opacity-100',
                )}
              >
                <Xmark className="size-3" aria-hidden />
              </button>
            </div>
          );
        })}

        {onNewTab ? (
          <button
            type="button"
            onClick={onNewTab}
            disabled={newTabDisabled}
            aria-label="新建对话标签"
            title="新建对话"
            className="grid size-10 shrink-0 place-items-center text-ink-3 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
          >
            <Plus className="size-4" aria-hidden />
          </button>
        ) : null}
      </div>
      {actions ? (
        <div className="ml-2 flex shrink-0 items-center gap-1">{actions}</div>
      ) : null}
    </header>
  );
}
