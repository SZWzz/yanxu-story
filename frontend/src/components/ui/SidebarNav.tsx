import { type ReactNode } from 'react';
import {
  ArrowDown,
  BookStack,
  Check,
  Delivery,
  Home,
  Plus,
  Search,
  Settings,
  SidebarCollapse,
  SidebarExpand,
  Xmark,
} from 'iconoir-react';
import { Button } from './Button';
import { SegmentedControl } from './SegmentedControl';
import { StatusPill } from './StatusPill';
import { cn } from '../../lib/utils';
import type { ArchiveFilter, SessionAttention } from '../../services/agent';
import type { WorkspaceSection } from '../../domain/workspace';

/** 四种真状态各说各的话：一句"待处理"把"等你点一下"和"服务端没确认"混成了同一格。 */
const ATTENTION_LABEL: Record<SessionAttention, string> = {
  waiting: '等你的确认',
  running: '正在执行',
  unknown: '结果未确认',
  failed: '失败了',
};

const ATTENTION_TONE: Record<SessionAttention, 'orange' | 'red' | 'neutral'> = {
  waiting: 'orange',
  running: 'neutral',
  unknown: 'orange',
  failed: 'red',
};

/**
 * Ported from beautiful-ui `components/primitives/SidebarNav.tsx` @ ff0f74d.
 *
 * ADAPTATION (required by main plan §4 rows 1 and 6):
 *   - The 12 `@central-icons-react/*` imports are a **paid** icon set whose
 *     installer checks `CENTRAL_LICENSE_KEY`; every one is replaced with
 *     `iconoir-react` (MIT). No paid glyph ships here.
 *   - `WORKSPACE`, `NAV_ITEMS` with `count: "3/10"`, the 8 `DEFAULT_RECENTS`
 *     fake chats, `WorkspaceMenu`'s no-op Invite/Sign out, the popsicle brand
 *     mark and the `footerLabel = "Upgrade"` upsell default are all removed.
 *     Everything below is driven by props; an empty list renders as empty.
 */

export interface SidebarTask {
  id: string;
  title: string;
  /** ISO string; formatted by the caller so the timezone stays a product choice. */
  updatedAtLabel: string;
  /** 服务端说这一格在等什么（G1 补的字段）；null 就是不用再管，不挂任何标记。 */
  attention?: SessionAttention | null;
  /** Out of the working set but still listed — the rail must not pretend it vanished. */
  archived?: boolean;
}

export interface SidebarNavProps {
  projectName: string;
  tasks: readonly SidebarTask[];
  selectedTaskId: string | null;
  collapsed: boolean;
  workspaceSection: WorkspaceSection;
  onWorkspaceSelect: (section: WorkspaceSection) => void;
  onCollapsedChange: (collapsed: boolean) => void;
  onSelectTask: (taskId: string) => void;
  onNewTask: () => void;
  onOpenDocuments: () => void;
  onOpenSettings: () => void;
  searchValue: string;
  onSearchChange: (value: string) => void;
  loading?: boolean;
  /** A failed task listing must read as failed, not as "you have no tasks". */
  error?: string | null;
  hasMore?: boolean;
  /** A page already on its way must not be asked for twice. */
  loadingMore?: boolean;
  onLoadMore?: () => void;
  /** Server-side archive scope; the control only appears when the caller can answer. */
  archive?: ArchiveFilter;
  onArchiveChange?: (value: ArchiveFilter) => void;
}

const ARCHIVE_LABELS: Record<ArchiveFilter, string> = {
  active: '进行中',
  archived: '已归档',
  all: '全部',
};

export function SidebarNav({
  projectName,
  tasks,
  selectedTaskId,
  collapsed,
  workspaceSection,
  onWorkspaceSelect,
  onCollapsedChange,
  onSelectTask,
  onNewTask,
  onOpenDocuments,
  onOpenSettings,
  searchValue,
  onSearchChange,
  loading = false,
  error = null,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  archive = 'active',
  onArchiveChange,
}: SidebarNavProps) {
  return (
    <aside
      data-sidebar-collapsed={collapsed ? 'true' : 'false'}
      aria-label="项目与创作任务"
      className="flex h-full flex-col gap-2 bg-page text-ink"
    >
      <div className="sidebar-row sidebar-project-row flex items-center gap-1 px-2 pt-2">
        <span className={collapsed ? 'sr-only' : 'sidebar-copy truncate text-[13px] font-semibold'}>
          {projectName}
        </span>
        {/* One control, two stacked icons. Two buttons would both be named
            "展开任务侧栏" while collapsed, which reads as a duplicate to a screen
            reader and puts an unreachable control in the tab order. */}
        <button
          type="button"
          onClick={() => onCollapsedChange(!collapsed)}
          aria-expanded={!collapsed}
          aria-controls="sidebar-task-list"
          aria-label={collapsed ? '展开任务侧栏' : '折叠任务侧栏'}
          title={collapsed ? '展开任务侧栏' : '折叠任务侧栏'}
          className="sidebar-toggle size-7 shrink-0 rounded-full text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
        >
          <SidebarCollapse className="sidebar-collapse-control size-4" aria-hidden />
          <SidebarExpand className="sidebar-expand-control size-4" aria-hidden />
        </button>
      </div>

      <div className="sidebar-row px-2">
        <Button
          variant="primary"
          size="sm"
          className="w-full justify-start"
          onClick={onNewTask}
          aria-label="新建创作任务"
        >
          <Plus className="size-4" aria-hidden />
          <span className="sidebar-copy">新建任务</span>
        </Button>
      </div>

      <div className="sidebar-row sidebar-workspace-actions px-2">
        <nav aria-label="创作工作区" className="flex flex-col gap-0.5">
          <WorkspaceAction
            icon={<BookStack className="size-5 shrink-0" aria-hidden />}
            label="故事资料"
            active={workspaceSection === 'story'}
            onClick={() => onWorkspaceSelect('story')}
          />
          <WorkspaceAction
            icon={<Delivery className="size-5 shrink-0" aria-hidden />}
            label="交付"
            active={workspaceSection === 'delivery'}
            onClick={() => onWorkspaceSelect('delivery')}
          />
        </nav>
      </div>

      {/* 折叠时这些内容整块隐形（标题 opacity 0），但控件本身还留在 Tab 序列里 ——
          F01 在真浏览器里量到键盘用户会走进一条看不见文字的 36px 窄栏。隐形就退出可达。 */}
      <div className="sidebar-row sidebar-copy px-2" inert={collapsed}>
        <label className="sr-only" htmlFor="sidebar-search">
          搜索任务
        </label>
        <div className="relative">
          <Search
            className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-ink-3"
            aria-hidden
          />
          <input
            id="sidebar-search"
            type="search"
            value={searchValue}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="搜索任务"
            className="h-8 w-full rounded-control bg-field pr-7 pl-8 text-[13px] text-ink shadow-inset-field placeholder:text-ink-3"
          />
          {searchValue && (
            <button
              type="button"
              onClick={() => onSearchChange('')}
              aria-label="清除搜索"
              className="absolute top-1/2 right-1.5 size-5 -translate-y-1/2 rounded-full text-ink-3 hover:bg-hover hover:text-ink"
            >
              <Xmark className="size-3.5" aria-hidden />
            </button>
          )}
        </div>
      </div>

      {onArchiveChange && (
        <div className="sidebar-row sidebar-copy px-2" inert={collapsed}>
          <SegmentedControl
            ariaLabel="任务归档筛选"
            options={['active', 'archived', 'all'] as const}
            labels={ARCHIVE_LABELS}
            value={archive}
            onChange={onArchiveChange}
            className="w-full"
          />
        </div>
      )}

      <nav
        id="sidebar-task-list"
        aria-label="当前项目的创作任务"
        inert={collapsed}
        className="min-h-0 flex-1 overflow-y-auto px-2 pb-2"
      >
        {error ? (
          <TaskState text={error} tone="red" />
        ) : loading ? (
          <TaskState text="正在载入任务…" />
        ) : tasks.length === 0 ? (
          <TaskState
            text={searchValue ? `没有匹配「${searchValue}」的任务` : '还没有创作任务'}
          />
        ) : (
          <ul className="flex flex-col gap-0.5">
            {tasks.map((task) => {
              const selected = task.id === selectedTaskId;
              return (
                <li key={task.id}>
                  <button
                    type="button"
                    aria-current={selected ? 'true' : undefined}
                    onClick={() => onSelectTask(task.id)}
                    className={cn(
                      'sidebar-row flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left',
                      selected ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
                    )}
                  >
                    <span className="sidebar-copy min-w-0 flex-1">
                      <span className="block truncate text-[13px]">{task.title}</span>
                      <span className="block truncate text-[11px] text-ink-3">
                        {task.updatedAtLabel}
                      </span>
                    </span>
                    {task.attention ? (
                      <StatusPill
                        tone={ATTENTION_TONE[task.attention]}
                        dot={false}
                        className="shrink-0 text-[11px]"
                      >
                        {ATTENTION_LABEL[task.attention]}
                      </StatusPill>
                    ) : null}
                    {task.archived && (
                      <StatusPill dot={false} className="shrink-0 text-[11px]">
                        已归档
                      </StatusPill>
                    )}
                    {selected && !collapsed && (
                      <Check className="size-3.5 shrink-0 text-ink-3" aria-hidden />
                    )}
                  </button>
                </li>
              );
            })}
            {hasMore && onLoadMore && (
              <li>
                <Button
                  variant="quiet"
                  size="xs"
                  className="w-full"
                  onClick={onLoadMore}
                  disabled={loadingMore}
                  aria-busy={loadingMore || undefined}
                >
                  加载更多
                  <ArrowDown className="size-3.5" aria-hidden />
                </Button>
              </li>
            )}
          </ul>
        )}
      </nav>

      <div className="sidebar-row sidebar-footer-actions flex flex-col gap-2 border-t border-line px-2 py-2">
        <FooterAction
          icon={<Home className="size-4" aria-hidden />}
          label="文稿工作区"
          onClick={onOpenDocuments}
        >
          文稿工作区
        </FooterAction>
        <FooterAction
          icon={<Settings className="size-4" aria-hidden />}
          label="设置"
          onClick={onOpenSettings}
        >
          设置
        </FooterAction>
      </div>
    </aside>
  );
}

function FooterAction({
  icon,
  label,
  children,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="sidebar-row sidebar-footer-action flex items-center gap-2 rounded-control px-2 py-1.5 text-[13px] text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
    >
      {icon}
      <span className="sidebar-copy">{children}</span>
    </button>
  );
}

function WorkspaceAction({
  icon,
  label,
  active,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      title={label}
      onClick={onClick}
      className={cn(
        'sidebar-row sidebar-workspace-action flex min-h-9 w-full cursor-pointer items-center gap-2 rounded-control px-2 text-left text-[13px] transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
        active ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
      )}
    >
      {icon}
      <span className="sidebar-copy">{label}</span>
    </button>
  );
}

function TaskState({ text, tone }: { text: string; tone?: 'red' }) {
  return (
    <p
      role={tone === 'red' ? 'alert' : 'status'}
      className={cn(
        // `sidebar-copy` collapses to zero opacity and no pointer events, so the
        // message never wraps down the 36px collapsed rail.
        'sidebar-copy px-1 py-3 text-[13px]',
        tone === 'red' ? 'text-red' : 'text-ink-3',
      )}
    >
      {text}
    </p>
  );
}
