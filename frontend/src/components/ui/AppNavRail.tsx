import {
  Bell,
  BookStack,
  ChatBubble,
  Compass,
  Delivery,
  GitBranch,
  GitCommit,
  GraphUp,
  Group,
  NavArrowDown,
  Page,
  Search,
  Settings,
  SidebarCollapse,
  SidebarExpand,
  User,
} from 'iconoir-react';
import { cn } from '../../lib/utils';
import type { WorkspaceSection } from '../../domain/workspace';
import { AccountMenu, type AccountView } from './AccountMenu';

export interface AppNavRailProps {
  brandName: string;
  projectName: string;
  compact: boolean;
  workspaceSection: WorkspaceSection;
  settingsOpen: boolean;
  versionOpen: boolean;
  /** 版本管理停靠在右侧坞时，底部入口仍保持高亮，但不熄灭「对话」。 */
  versionDocked?: boolean;
  /** 文稿工作区此刻是否实际可见（右侧 Dock 显示开始页或分区页面时不算）。 */
  documentsOpen: boolean;
  documentsOnlyPane: boolean;
  hasDirtyNarrativeDraft?: boolean;
  attentionCount?: number;
  pendingProposalsCount?: number;
  notificationUnreadCount?: number;
  notificationsOpen?: boolean;
  documentCount?: number;
  pluginPages?: readonly { section: WorkspaceSection; title: string }[];
  account?: AccountView | null;
  accountLoading?: boolean;
  onWorkspaceSelect: (section: WorkspaceSection) => void;
  /** 此刻停靠在右侧坞里的页面：导航上同样亮起。 */
  dockedSections?: readonly WorkspaceSection[];
  onHome?: () => void;
  onOpenDocuments: () => void;
  onOpenVersion?: () => void;
  onOpenNotifications?: () => void;
  onOpenSettings: () => void;
  onOpenProjectSwitcher?: () => void;
  onQuickOpen?: () => void;
  onToggleSidebar?: () => void;
  sidebarExpanded?: boolean;
  onAccountLogout?: () => void;
  onAccountRelogin?: () => void;
  onAccountSwitch?: () => void;
  onAccountRecheck?: () => void;
}

/**
 * Primary global navigation rail (single column on non-chat pages; left column
 * of the dual-rail shell on the conversation workspace).
 *
 * Only real `yanxu-story` capabilities are rendered here: no placeholder market,
 * connection, or cron items.
 */
export function AppNavRail({
  brandName,
  projectName,
  compact,
  workspaceSection,
  settingsOpen,
  versionOpen,
  versionDocked = false,
  documentsOpen,
  documentsOnlyPane,
  hasDirtyNarrativeDraft = false,
  attentionCount = 0,
  pendingProposalsCount = 0,
  notificationUnreadCount,
  notificationsOpen = false,
  documentCount,
  pluginPages = [],
  account = null,
  accountLoading = false,
  onWorkspaceSelect,
  dockedSections = [],
  onHome,
  onOpenDocuments,
  onOpenVersion,
  onOpenNotifications,
  onOpenSettings,
  onOpenProjectSwitcher,
  onQuickOpen,
  onToggleSidebar,
  sidebarExpanded = true,
  onAccountLogout,
  onAccountRelogin,
  onAccountSwitch,
  onAccountRecheck,
}: AppNavRailProps) {
  const totalNoticeCount = notificationUnreadCount ?? (attentionCount + pendingProposalsCount);
  const navVisible = !settingsOpen && !versionOpen && !documentsOnlyPane;
  const documentsActive = documentsOpen && !settingsOpen && !versionOpen;
  const projectInitial = [...projectName.trim()][0] ?? '·';

  const primaryItems: Array<{
    key: string;
    label: string;
    title?: string;
    icon: typeof ChatBubble;
    active: boolean;
    dot?: boolean;
    count?: number;
    onClick: (event: React.MouseEvent) => void;
  }> = [
    {
      key: 'task',
      label: '对话',
      icon: ChatBubble,
      active: navVisible && workspaceSection === 'task',
      onClick: () => onWorkspaceSelect('task'),
    },
    {
      key: 'agents',
      label: '智能体',
      icon: User,
      active: (navVisible && workspaceSection === 'agents') || dockedSections.includes('agents'),
      onClick: (event) => select('agents', event),
    },
    {
      key: 'stage',
      label: '推演剧场',
      title: '角色演绎剧场（多智能体扮演对话演练）',
      icon: Group,
      active: (navVisible && workspaceSection === 'stage') || dockedSections.includes('stage'),
      onClick: (event) => select('stage', event),
    },
    {
      key: 'story',
      label: '故事资料',
      icon: BookStack,
      active: (navVisible && workspaceSection === 'story') || dockedSections.includes('story'),
      onClick: (event) => select('story', event),
    },
    {
      key: 'graph',
      label: '图谱',
      icon: GraphUp,
      active: (navVisible && workspaceSection === 'graph') || dockedSections.includes('graph'),
      onClick: (event) => select('graph', event),
    },
    {
      key: 'blueprint',
      label: '蓝图',
      icon: Compass,
      active: (navVisible && workspaceSection === 'blueprint') || dockedSections.includes('blueprint'),
      dot: hasDirtyNarrativeDraft,
      onClick: (event) => select('blueprint', event),
    },
    {
      key: 'plot',
      label: '剧情图',
      icon: GitBranch,
      active: (navVisible && workspaceSection === 'plot') || dockedSections.includes('plot'),
      onClick: (event) => select('plot', event),
    },
    {
      key: 'delivery',
      label: '交付',
      icon: Delivery,
      active: (navVisible && workspaceSection === 'delivery') || dockedSections.includes('delivery'),
      onClick: (event) => select('delivery', event),
    },
    {
      key: 'documents',
      label: '文稿',
      icon: Page,
      active: documentsActive,
      count: documentCount,
      onClick: onOpenDocuments,
    },
  ];

  const select = (section: WorkspaceSection, event: React.MouseEvent) => {
    void event;
    onWorkspaceSelect(section);
  };

  return (
    <aside
      data-testid="app-nav-rail"
      data-rail-compact={compact ? 'true' : 'false'}
      data-theme-frame="theme-v2-canvas"
      aria-label="全局导航"
      className={cn(
        'relative z-30 flex h-full min-h-0 shrink-0 flex-col overflow-x-hidden overflow-y-auto overscroll-contain border-r border-line bg-canvas text-ink select-none',
        compact ? 'w-12 items-center px-1 py-3' : 'w-[156px] px-2 py-3',
      )}
    >
      {/* Brand Header preserving original logo assets */}
      <div className={cn('mb-3 flex shrink-0 items-center', compact ? 'flex-col gap-2' : 'gap-1')}>
        <button
          type="button"
          onClick={onHome ?? (() => onWorkspaceSelect('task'))}
          aria-label="首页"
          title={`${brandName} · 返回首页`}
          className={cn(
            'flex min-w-0 items-center gap-2 rounded-control p-1 text-left transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
            !compact && 'w-full',
          )}
        >
          <img
            src="/static/logo.svg"
            alt=""
            aria-hidden="true"
            width="24"
            height="28"
            loading="lazy"
            decoding="async"
            className="size-5 shrink-0 object-contain dark:hidden"
          />
          <img
            src="/static/logo-dark.svg"
            alt=""
            aria-hidden="true"
            width="24"
            height="28"
            loading="lazy"
            decoding="async"
            className="hidden size-5 shrink-0 object-contain dark:block"
          />
          {!compact ? (
            <span className="min-w-0 truncate text-ui font-semibold tracking-tight text-ink">
              {brandName}
            </span>
          ) : null}
        </button>
      </div>

      {/* Primary Workspace Navigation */}
      <nav aria-label="项目内容" className={cn('flex shrink-0 flex-col gap-1', compact && 'items-center')}>
        {onQuickOpen ? (
          <button
            type="button"
            onClick={onQuickOpen}
            aria-label="搜索与跳转"
            aria-keyshortcuts="Meta+K Control+K"
            title="搜索当前项目（⌘ / Ctrl K）"
            className={cn(
              'mb-1 flex items-center rounded-control text-ui font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 bg-inset/70 px-2 text-left',
            )}
          >
            <Search className="size-4 shrink-0" aria-hidden />
            {!compact ? <span className="min-w-0 flex-1 truncate">搜索</span> : null}
          </button>
        ) : null}
        {primaryItems.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.key}
              type="button"
              onClick={item.onClick}
              aria-label={item.label}
              aria-pressed={item.active}
              title={item.dot ? `${item.title ?? item.label}（有未保存草稿）` : (item.title ?? item.label)}
              className={cn(
                'relative flex items-center rounded-control text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 px-2 text-left',
                item.active
                  ? 'bg-accent-tint text-accent-ink font-semibold'
                  : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {!compact ? <span className="min-w-0 flex-1 truncate">{item.label}</span> : null}
              {!compact && item.count !== undefined ? (
                <span className="shrink-0 font-mono text-meta text-ink-3 numeric">{item.count}</span>
              ) : null}
              {item.dot ? (
                <span
                  aria-hidden
                  className={cn(
                    'size-1.5 shrink-0 rounded-full bg-orange',
                    compact && 'absolute top-1 right-1',
                  )}
                />
              ) : null}
            </button>
          );
        })}

        {pluginPages.map((page) => {
          const active = navVisible && workspaceSection === page.section;
          return (
            <button
              key={page.section}
              type="button"
              onClick={(event) => select(page.section, event)}
              aria-label={page.title}
              aria-pressed={active}
              title={page.title}
              className={cn(
                'flex items-center rounded-control text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 px-2 text-left',
                active
                  ? 'bg-accent-tint text-accent-ink font-semibold'
                  : 'text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              <Page className="size-4 shrink-0" aria-hidden />
              {!compact ? <span className="min-w-0 flex-1 truncate">{page.title}</span> : null}
            </button>
          );
        })}
      </nav>

      <span className="flex-1" />

      {/* Secondary / Utility Rail Footer */}
      <div className={cn('flex shrink-0 flex-col gap-1 border-t border-line-soft pt-2', compact && 'items-center')}>
        {onOpenVersion ? (
          <button
            type="button"
            onClick={onOpenVersion}
            aria-label={pendingProposalsCount > 0 ? `版本管理（${pendingProposalsCount} 项待确认）` : '版本管理'}
            aria-pressed={versionOpen || versionDocked}
            title="版本管理与提案"
            className={cn(
              'relative flex items-center rounded-control text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 px-2 text-left',
              versionOpen || versionDocked
                ? 'bg-accent-tint text-accent-ink font-semibold'
                : 'text-ink-2 hover:bg-hover hover:text-ink',
            )}
          >
            <GitCommit className="size-4 shrink-0" aria-hidden />
            {!compact ? <span className="min-w-0 flex-1 truncate">版本管理</span> : null}
            {pendingProposalsCount > 0 ? (
              <span
                className={cn(
                  'inline-flex min-w-5 items-center justify-center rounded-full px-1 font-mono text-meta font-semibold text-accent-ink numeric',
                  versionOpen || versionDocked ? 'bg-surface/90 ring-1 ring-accent-ring' : 'bg-accent-tint',
                  compact && 'absolute -top-0.5 -right-0.5 min-w-4 px-1',
                )}
              >
                {pendingProposalsCount > 99 ? '99+' : pendingProposalsCount}
              </span>
            ) : null}
          </button>
        ) : null}

        {onOpenNotifications || totalNoticeCount > 0 ? (
          <button
            type="button"
            onClick={() => {
              if (onOpenNotifications) onOpenNotifications();
              else if (pendingProposalsCount > 0 && onOpenVersion) onOpenVersion();
              else onWorkspaceSelect('task');
            }}
            aria-label={totalNoticeCount > 0 ? `通知：${totalNoticeCount} 条未读` : '通知'}
            aria-pressed={onOpenNotifications ? notificationsOpen : undefined}
            title={onOpenNotifications
              ? (totalNoticeCount > 0 ? `${totalNoticeCount} 条未读通知` : '通知')
              : `${attentionCount} 个对话需关注 · ${pendingProposalsCount} 条提案待确认`}
            className={cn(
              'relative flex items-center rounded-control text-ui font-medium transition-colors text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 px-2 text-left',
              notificationsOpen && 'bg-accent-tint text-accent-ink',
            )}
          >
            <Bell className="size-4 shrink-0" aria-hidden />
            {!compact ? <span className="min-w-0 flex-1 truncate">通知</span> : null}
            {totalNoticeCount > 0 ? (
              <span
                className={cn(
                  'inline-flex min-w-5 items-center justify-center rounded-full px-1 font-mono text-meta font-semibold text-accent-ink numeric',
                  notificationsOpen ? 'bg-surface/90 ring-1 ring-accent-ring' : 'bg-accent-tint',
                  compact && 'absolute -top-0.5 -right-0.5 min-w-4 px-1',
                )}
              >
                {totalNoticeCount > 99 ? '99+' : totalNoticeCount}
              </span>
            ) : null}
          </button>
        ) : null}

        {onToggleSidebar && workspaceSection === 'task' && !settingsOpen && !versionOpen ? (
          <button
            type="button"
            onClick={onToggleSidebar}
            aria-expanded={sidebarExpanded}
            aria-label={sidebarExpanded ? '折叠任务侧栏' : '展开任务侧栏'}
            title={sidebarExpanded ? '收起对话列表' : '展开对话列表'}
            className={cn(
              'flex items-center rounded-control text-ui font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 px-2 text-left',
            )}
          >
            {sidebarExpanded ? (
              <SidebarCollapse className="size-4 shrink-0" aria-hidden />
            ) : (
              <SidebarExpand className="size-4 shrink-0" aria-hidden />
            )}
            {!compact ? (
              <span className="min-w-0 flex-1 truncate">
                {sidebarExpanded ? '收起列表' : '展开列表'}
              </span>
            ) : null}
          </button>
        ) : null}

        <button
          type="button"
          onClick={onOpenSettings}
          aria-label="设置"
          aria-pressed={settingsOpen}
          title="设置"
          className={cn(
            'flex items-center rounded-control text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
            compact ? 'size-8 justify-center' : 'h-8 w-full gap-2 px-2 text-left',
            settingsOpen
              ? 'bg-accent-tint text-accent-ink font-semibold'
              : 'text-ink-2 hover:bg-hover hover:text-ink',
          )}
        >
          <Settings className="size-4 shrink-0" aria-hidden />
          {!compact ? <span className="min-w-0 flex-1 truncate">设置</span> : null}
        </button>

        {accountLoading ? (
          <span
            aria-hidden
            className={cn('mt-1 animate-pulse rounded-control bg-inset', compact ? 'size-7' : 'h-8 w-full')}
          />
        ) : null}
        {account ? (
          <div className="mt-1">
            <AccountMenu
              account={account}
              variant={compact ? 'avatar' : 'row'}
              onLogout={onAccountLogout ?? (() => {})}
              onRelogin={onAccountRelogin}
              onSwitchAccount={onAccountSwitch}
              onRecheck={onAccountRecheck}
            />
          </div>
        ) : null}

        {/* Project Switcher */}
        <button
          type="button"
          onClick={onOpenProjectSwitcher}
          disabled={onOpenProjectSwitcher === undefined}
          aria-label="切换项目"
          title={projectName}
          className={cn(
            'mt-1 flex items-center rounded-control border border-line bg-surface text-left text-ui font-medium text-ink transition-colors hover:border-line-strong hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:hover:border-line disabled:hover:bg-surface',
            compact ? 'size-8 justify-center p-0' : 'min-h-8 w-full gap-2 px-2 py-1',
          )}
        >
          <span
            aria-hidden
            className="grid size-5 shrink-0 place-items-center rounded-chip bg-accent-tint text-meta font-semibold text-accent-ink"
          >
            {projectInitial}
          </span>
          {!compact ? (
            <>
              <span className="min-w-0 flex-1 line-clamp-3 whitespace-normal break-words text-meta font-medium leading-tight">{projectName}</span>
              <NavArrowDown className="size-3 shrink-0 text-ink-3" aria-hidden />
            </>
          ) : null}
        </button>
      </div>
    </aside>
  );
}
