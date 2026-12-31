import { type ReactNode, useEffect, useRef, useState } from 'react';
import {
  ArrowDown,
  BookStack,
  Compass,
  Delivery,
  GitBranch,
  GitCommit,
  GraphUp,
  Group,
  Home,
  NavArrowDown,
  Page,
  Plus,
  Search,
  Settings,
  SidebarCollapse,
  SidebarExpand,
  Xmark,
} from 'iconoir-react';
import { Button } from './Button';
import { StatusPill } from './StatusPill';
import { GlideMenu } from './GlideMenu';
import { cn } from '../../lib/utils';
import { ConversationActions, type SidebarSessionActionResult } from './ConversationActions';
import { AccountMenu, type AccountView } from './AccountMenu';
import type { ArchiveFilter, SessionAttention } from '../../services/agent';
import type { WorkspaceSection } from '../../domain/workspace';

/**
 * 左栏：项目与创作任务。
 *
 * Ported from beautiful-ui `components/primitives/SidebarNav.tsx` @ ff0f74d（保持来源登记；
 * 那一版的付费图标集、演示用假会话列表与升级入口都没有进来）。
 *
 * 结构照 Figma「首屏 · 101/102」（节点 `17:3515` / `17:3030`）重排：
 *   1. 顶部一行是**项目切换**＋折叠（不是标题文字，也不是一颗大按钮）；
 *   2. 中间是「对话」分组：清晰的标题与操作行、状态筛选和任务列表；
 *   3. 底部是「项目内容」四格（文稿／故事资料／图谱／交付），再下面是单独的「设置」。
 *
 * 三条不动的纪律（F01–F07 已经量过，重排不许弄丢）：
 *   - 折叠态里隐形的内容必须一起退出 Tab 序列（`inert`），否则键盘作者会走进一条看不见字的 36px 窄栏；
 *   - 失败的列表读作“读不到”，不读作“没有任务”；
 *   - 任务行上的标记来自服务端状态，旧失败不一直挂红。
 */

/** 区分等待作者、队列等待、实际执行与不同的异常状态。 */
const ATTENTION_LABEL: Record<SessionAttention, string> = {
  queued: '排队中',
  waiting: '等你的确认',
  running: '正在执行',
  unknown: '结果未确认',
  failed: '失败了',
};

/** 任务行里的状态**只用圆点承担颜色**（规范 §1.5）：文字一律 ink-3，
 * 颜色是线索不是正文。 */
const ATTENTION_DOT: Record<SessionAttention, string> = {
  queued: 'bg-ink-3',
  waiting: 'bg-orange',
  running: 'bg-ink-3',
  unknown: 'bg-orange',
  failed: 'bg-red',
};

export interface SidebarTask {
  id: string;
  title: string;
  /** ISO string; formatted by the caller so the timezone stays a product choice. */
  updatedAtLabel: string;
  /** 服务端说这一格在等什么（G1 补的字段）；null 就是不用再管，不挂任何标记。 */
  attention?: SessionAttention | null;
  /** Out of the working set but still listed — the rail must not pretend it vanished. */
  archived?: boolean;
  /** Optional custom agent ID stored in `session.context.custom_agent_id`. */
  customAgentId?: string | null;
  /** Optional display name snapshot stored in `session.context.custom_agent_name`. */
  customAgentName?: string | null;
}

export interface SidebarNavProps {
  onQuickOpen?: () => void;
  /** Who is signed in at the bottom of the rail; null hides the entry entirely. */
  account?: AccountView | null;
  accountLoading?: boolean;
  onAccountLogout?: () => void;
  onAccountRelogin?: () => void;
  onAccountSwitch?: () => void;
  onAccountRecheck?: () => void;
  projectName: string;
  /** 打开项目切换器（007）：它是左栏最上面那一格，不是弹在正文上的东西。 */
  onOpenProjectSwitcher?: () => void;
  tasks: readonly SidebarTask[];
  /** 「对话 N」里的 N 是**全部对话数**，不受当前筛选与分页影响。 */
  taskCount?: number;
  /** 「文稿 N」里的 N；读不到就不画那个数字。 */
  documentCount?: number;
  selectedTaskId: string | null;
  collapsed: boolean;
  workspaceSection: WorkspaceSection;
  hasDirtyNarrativeDraft?: boolean;
  pluginPages?: readonly { section: WorkspaceSection; title: string }[];
  onWorkspaceSelect: (section: WorkspaceSection) => void;
  onCollapsedChange: (collapsed: boolean) => void;
  onSelectTask: (taskId: string) => void;
  /** 新建服务端会话，并切换到该会话。 */
  onNewTask: () => void;
  /** 返回当前欢迎页，不创建会话。 */
  onHome?: () => void;
  newTaskPending?: boolean;
  onOpenDocuments: () => void;
  onOpenSettings: () => void;
  /** 版本管理是整页工作面，和设置同一层。 */
  onOpenVersion?: () => void;
  versionOpen?: boolean;
  /** 设置页开着的时候，「设置」那一格要说得出“现在在这里”。 */
  settingsOpen?: boolean;
  /** 文稿栏开着的时候，「文稿」那一格同理。 */
  documentsOpen?: boolean;
  /** 文稿是当前唯一可见工作面时，不再标记被遮住的工作区入口。 */
  documentsOnlyPane?: boolean;
  searchValue: string;
  onSearchChange: (value: string) => void;
  loading?: boolean;
  /** A failed task listing must read as failed, not as "you have no tasks". */
  error?: string | null;
  onRetry?: () => void;
  hasMore?: boolean;
  /** A page already on its way must not be asked for twice. */
  loadingMore?: boolean;
  onLoadMore?: () => void;
  /** Server-side archive scope; the control only appears when the caller can answer. */
  archive?: ArchiveFilter;
  onArchiveChange?: (value: ArchiveFilter) => void;
  onSetTaskArchived?: (taskId: string, archived: boolean) => Promise<SidebarSessionActionResult>;
  onDeleteTask?: (taskId: string) => Promise<SidebarSessionActionResult>;
}

const ARCHIVE_LABELS: Record<ArchiveFilter, string> = {
  active: '进行中',
  archived: '已归档',
  all: '全部',
};

/** 项目标记：名字第一个字，色块用 accent-tint（设计里 20×20 / 圆角 6）。 */
function ProjectMark({ name }: { name: string }) {
  const initial = [...name.trim()][0] ?? '·';
  return (
    <span
      aria-hidden
      className="grid size-5 shrink-0 place-items-center rounded-chip bg-accent-tint text-meta font-medium text-accent-ink"
    >
      {initial}
    </span>
  );
}

export function SidebarNav({
  onQuickOpen,
  projectName,
  onOpenProjectSwitcher,
  tasks,
  taskCount,
  documentCount,
  account = null,
  accountLoading = false,
  onAccountLogout,
  onAccountRelogin,
  onAccountSwitch,
  onAccountRecheck,
  selectedTaskId,
  collapsed,
  workspaceSection,
  hasDirtyNarrativeDraft = false,
  pluginPages = [],
  onWorkspaceSelect,
  onCollapsedChange,
  onSelectTask,
  onNewTask,
  onHome,
  newTaskPending = false,
  onOpenDocuments,
  onOpenSettings,
  onOpenVersion,
  versionOpen,
  settingsOpen = false,
  documentsOpen = false,
  documentsOnlyPane = false,
  searchValue,
  onSearchChange,
  loading = false,
  error = null,
  onRetry,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  archive = 'active',
  onArchiveChange,
  onSetTaskArchived,
  onDeleteTask,
}: SidebarNavProps) {
  const conversations = taskCount ?? tasks.length;
  const [conversationExpanded, setConversationExpanded] = useState(true);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [searchOpen, setSearchOpen] = useState(Boolean(searchValue.trim()));
  const searchInputRef = useRef<HTMLInputElement>(null);
  const searchTriggerRef = useRef<HTMLButtonElement>(null);
  const searchWasOpen = useRef(false);
  const workspaceNavVisible = !settingsOpen && !documentsOnlyPane && !versionOpen;
  const homeActive =
    selectedTaskId === null && workspaceSection === 'task' && workspaceNavVisible;

  useEffect(() => {
    if (searchOpen && !collapsed) {
      searchInputRef.current?.focus();
    } else if (!searchOpen && searchWasOpen.current && !collapsed) {
      searchTriggerRef.current?.focus();
    }
    searchWasOpen.current = searchOpen;
  }, [collapsed, searchOpen]);

  useEffect(() => {
    if (collapsed) setSearchOpen(false);
    else if (searchValue.trim()) setSearchOpen(true);
  }, [collapsed, searchValue]);

  // 折叠轨道是**另一套摆法**，不是把展开那一栏“隐形”（项目标记 / 展开 / 首页 /
  // 五个工作区 / 设置）。这里不渲染列表与搜索，避免隐藏内容留在 Tab 序列里。
  if (collapsed) {
    return (
      <aside
        data-sidebar-collapsed="true"
        aria-label="项目与创作任务"
        className="flex h-full flex-col items-center gap-2 overflow-y-auto bg-page py-3 text-ink [scrollbar-width:none]"
      >
        <button
          type="button"
          onClick={onOpenProjectSwitcher}
          disabled={onOpenProjectSwitcher === undefined}
          aria-label="切换项目"
          title={projectName}
          className="grid size-7 shrink-0 place-items-center rounded-control hover:bg-hover focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent"
        >
          <ProjectMark name={projectName} />
        </button>
        <button
          type="button"
          onClick={() => onCollapsedChange(false)}
          aria-expanded={false}
          aria-controls="sidebar-task-list"
          aria-label="展开任务侧栏"
          title="展开任务侧栏"
          className="sidebar-toggle grid size-7 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent"
        >
          <SidebarCollapse className="sidebar-collapse-control size-4" aria-hidden />
          <SidebarExpand className="sidebar-expand-control size-4" aria-hidden />
        </button>
        <button
          type="button"
          onClick={onNewTask}
          aria-label={newTaskPending ? '正在创建对话' : '新建对话'}
          aria-busy={newTaskPending || undefined}
          title={newTaskPending ? '正在创建对话…' : '新建对话'}
          disabled={newTaskPending}
          className="relative z-10 grid size-7 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent disabled:cursor-wait disabled:opacity-50"
        >
          <Plus className="size-[18px]" aria-hidden />
        </button>
        {onQuickOpen ? <button type="button" aria-label="搜索与跳转" aria-keyshortcuts="Meta+K Control+K" title="搜索当前项目（⌘ / Ctrl K）" onClick={onQuickOpen} className="grid size-7 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"><Search className="size-4" aria-hidden /></button> : null}
        <GlideMenu className="flex flex-col items-center gap-2">
          <CollapsedAction
            icon={<Home className="size-[18px]" aria-hidden />}
            label="首页"
            active={homeActive}
            onClick={onHome ?? onNewTask}
          />
        </GlideMenu>
        <GlideMenu className="flex flex-col items-center gap-2">
          <nav aria-label="项目内容" className="flex flex-col items-center gap-2">
            <CollapsedAction icon={<Page className="size-[18px]" aria-hidden />} label="文稿" active={documentsOpen} onClick={onOpenDocuments} />
            <CollapsedAction icon={<BookStack className="size-[18px]" aria-hidden />} label="故事资料" active={workspaceNavVisible && workspaceSection === 'story'} onClick={() => onWorkspaceSelect('story')} />
            <CollapsedAction icon={<Group className="size-[18px]" aria-hidden />} label="推演剧场" active={workspaceNavVisible && workspaceSection === 'stage'} onClick={() => onWorkspaceSelect('stage')} />
            <CollapsedAction icon={<GraphUp className="size-[18px]" aria-hidden />} label="图谱" active={workspaceNavVisible && workspaceSection === 'graph'} onClick={() => onWorkspaceSelect('graph')} />
            <CollapsedAction icon={<Compass className="size-[18px]" aria-hidden />} label="蓝图" active={workspaceNavVisible && workspaceSection === 'blueprint'} onClick={() => onWorkspaceSelect('blueprint')} />
            <CollapsedAction icon={<GitBranch className="size-[18px]" aria-hidden />} label="剧情图" active={workspaceNavVisible && workspaceSection === 'plot'} onClick={() => onWorkspaceSelect('plot')} />
            <CollapsedAction icon={<Delivery className="size-[18px]" aria-hidden />} label="交付" active={workspaceNavVisible && workspaceSection === 'delivery'} onClick={() => onWorkspaceSelect('delivery')} />
            {pluginPages.slice(0, 3).map((page) => (
              <CollapsedAction
                key={page.section}
                icon={<Page className="size-[18px]" aria-hidden />}
                label={page.title}
                active={workspaceNavVisible && workspaceSection === page.section}
                onClick={() => onWorkspaceSelect(page.section)}
              />
            ))}
          </nav>
        </GlideMenu>
        <span className="flex-1" />
        <GlideMenu className="flex flex-col items-center gap-2">
          {onOpenVersion ? (
            <CollapsedAction
              icon={<GitCommit className="size-[18px]" aria-hidden />}
              label="版本管理"
              active={versionOpen === true}
              onClick={onOpenVersion}
            />
          ) : null}
          <CollapsedAction
            icon={<Settings className="size-[18px]" aria-hidden />}
            label="设置"
            active={settingsOpen === true}
            onClick={onOpenSettings}
          />
        </GlideMenu>
        {accountLoading ? <AccountRowSkeleton collapsed /> : null}
        {account ? (
          <AccountMenu
            account={account}
            variant="avatar"
            onLogout={onAccountLogout ?? (() => {})}
            onRelogin={onAccountRelogin}
            onSwitchAccount={onAccountSwitch}
            onRecheck={onAccountRecheck}
          />
        ) : null}
      </aside>
    );
  }
  return (
    <aside
      data-sidebar-collapsed={collapsed ? 'true' : 'false'}
      aria-label="项目与创作任务"
      className="flex h-full flex-col gap-2 overflow-y-auto bg-page p-3 text-ink"
    >
      {/* 行 · 顶部 · 项目与折叠：项目切换 184×28（含标记、名字、箭头）＋ 折叠 28×28。 */}
      <div className="sidebar-row sidebar-project-row flex shrink-0 items-center gap-1">
        <button
          type="button"
          onClick={onOpenProjectSwitcher}
          disabled={onOpenProjectSwitcher === undefined}
          aria-label="切换项目"
          title={projectName}
          className="flex h-7 min-w-0 flex-1 items-center gap-2 rounded-control bg-surface px-1.5 text-left transition-colors duration-150 hover:bg-hover focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent disabled:hover:bg-surface"
        >
          <ProjectMark name={projectName} />
          <span className="sidebar-copy min-w-0 flex-1 truncate text-ui font-medium">{projectName}</span>
          <NavArrowDown className="sidebar-copy size-3.5 shrink-0 text-ink-3" aria-hidden />
        </button>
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
          className="sidebar-toggle grid size-7 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent"
        >
          <SidebarCollapse className="sidebar-collapse-control size-4" aria-hidden />
          <SidebarExpand className="sidebar-expand-control size-4" aria-hidden />
        </button>
      </div>

      <GlideMenu className="sidebar-row flex shrink-0 flex-col border-b border-line-soft pb-2">
        {onQuickOpen ? <SidebarPrimaryAction icon={<Search className="size-[18px] shrink-0" aria-hidden />} label="搜索与跳转" onClick={onQuickOpen} /> : null}
        <SidebarPrimaryAction
          icon={<Home className="size-[18px] shrink-0" aria-hidden />}
          label="首页"
          active={homeActive}
          onClick={onHome ?? onNewTask}
        />
      </GlideMenu>

      {/* 对话标题、快捷新建与搜索共用一行；搜索展开时覆盖标题内容。 */}
      <section aria-label="对话" className={cn("flex flex-1 flex-col gap-1", conversationExpanded ? "min-h-44" : "min-h-11")}>
        <div className="sidebar-row sidebar-conversation-head relative flex h-8 shrink-0 items-center gap-1 rounded-control px-1">
          <button
            type="button"
            aria-expanded={conversationExpanded}
            aria-controls="sidebar-conversation-content"
            aria-label={conversationExpanded ? '折叠对话列表' : '展开对话列表'}
            title={conversationExpanded ? '折叠对话列表' : '展开对话列表'}
            onClick={() => setConversationExpanded((value) => !value)}
            className="flex h-full min-w-0 items-center gap-2 rounded-control text-left text-ink focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent"
          >
            <ArrowDown className={cn('sidebar-copy size-3 shrink-0 text-ink-3 transition-transform duration-150', !conversationExpanded && '-rotate-90')} aria-hidden />
            <span className="sidebar-copy text-ui font-medium">对话</span>
            <span className="sidebar-copy inline-flex min-w-5 items-center justify-center rounded-chip bg-hover px-1 text-meta font-mono text-ink-3" data-testid="conversation-count">
              {conversations}
            </span>
          </button>
          <button
            type="button"
            onClick={onNewTask}
            aria-label={newTaskPending ? '正在创建对话' : '新建对话'}
            aria-busy={newTaskPending || undefined}
            title={newTaskPending ? '正在创建对话…' : '新建对话'}
            disabled={newTaskPending}
            className="relative z-10 grid size-6 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent disabled:cursor-wait disabled:opacity-50"
          >
            <Plus className="size-3.5" aria-hidden />
          </button>
          <span className="flex-1" />
          <label className="sr-only" htmlFor="sidebar-search">
            搜索对话
          </label>
          <button
            ref={searchTriggerRef}
            type="button"
            aria-label={searchValue ? '展开搜索对话，当前筛选已生效' : '搜索对话'}
            aria-expanded={searchOpen}
            aria-controls="sidebar-search-control"
            aria-hidden={searchOpen}
            tabIndex={searchOpen ? -1 : 0}
            onClick={() => setSearchOpen(true)}
            className={cn(
              'absolute top-0 right-0 z-10 grid size-8 place-items-center rounded-control text-ink-3 transition-[opacity,background-color,color] duration-150 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
              searchOpen && 'pointer-events-none opacity-0',
              searchValue && 'text-accent-ink',
            )}
          >
            <Search className="size-3.5" aria-hidden />
            {searchValue ? <span aria-hidden className="absolute right-1 top-1 size-1.5 rounded-full bg-accent" /> : null}
          </button>
          <div
            id="sidebar-search-control"
            aria-hidden={!searchOpen}
            className={cn(
              'absolute top-0 right-0 z-20 flex h-8 items-center overflow-hidden rounded-control bg-field text-ink-3 shadow-hairline transition-[width,opacity] duration-200 ease-out focus-within:text-ink-2 focus-within:inset-ring-2 focus-within:inset-ring-accent',
              searchOpen ? 'pointer-events-auto w-full opacity-100' : 'pointer-events-none w-8 opacity-0',
            )}
            style={{ transitionTimingFunction: 'cubic-bezier(0.23,1,0.32,1)' }}
          >
            <Search className="ml-2 size-3.5 shrink-0" aria-hidden />
            <input
              ref={searchInputRef}
              id="sidebar-search"
              type="search"
              value={searchValue}
              onChange={(event) => onSearchChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Escape') {
                  event.preventDefault();
                  setSearchOpen(false);
                }
              }}
              tabIndex={searchOpen ? 0 : -1}
              placeholder="搜索对话"
              aria-label="搜索对话"
              className="ml-2 min-w-0 flex-1 bg-transparent pr-1 text-ui text-ink outline-none placeholder:text-ink-3"
            />
            {searchValue ? (
              <button
                type="button"
                onClick={() => onSearchChange('')}
                aria-label="清除搜索"
                tabIndex={searchOpen ? 0 : -1}
                className="flex size-6 shrink-0 items-center justify-center rounded-control text-ink-3 hover:bg-hover hover:text-ink"
              >
                <Xmark className="size-3.5" aria-hidden />
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setSearchOpen(false)}
              aria-label="收起搜索"
              tabIndex={searchOpen ? 0 : -1}
              className="flex size-8 shrink-0 items-center justify-center rounded-control text-ink-3 hover:bg-hover hover:text-ink"
            >
              <SidebarCollapse className="size-3.5" aria-hidden />
            </button>
          </div>
        </div>

        <div
          id="sidebar-conversation-content"
          hidden={!conversationExpanded}
          className="sidebar-row flex min-h-0 flex-1 flex-col gap-1"
        >
          {onArchiveChange ? (
            <div className="sidebar-filter-row sidebar-copy flex h-7 shrink-0 items-center justify-between px-1">
              <span className="text-meta text-ink-3">状态</span>
              <div className="relative w-20 shrink-0">
                <select
                  aria-label="任务归档筛选"
                  value={archive}
                  onChange={(event) => onArchiveChange(event.target.value as ArchiveFilter)}
                  className="h-6 w-full appearance-none rounded-chip bg-hover pr-5 pl-2 text-ui text-ink-2 shadow-none transition-colors hover:bg-hover-2 focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent"
                >
                  {(['active', 'archived', 'all'] as const).map((option) => (
                    <option key={option} value={option}>
                      {ARCHIVE_LABELS[option]}
                    </option>
                  ))}
                </select>
                <ArrowDown
                  className="pointer-events-none absolute top-1/2 right-1 size-2.5 -translate-y-1/2 text-ink-3"
                  aria-hidden
                />
              </div>
            </div>
          ) : null}

        {actionNotice ? (
          <p role="status" className="sidebar-copy px-1 text-meta text-ink-2">
            {actionNotice}
          </p>
        ) : null}

        <nav
          id="sidebar-task-list"
          aria-label="当前项目的创作任务"
          className="min-h-11 flex-1 overflow-y-auto"
        >
          {error ? (
            <div><TaskState text={error} tone="red" />{onRetry ? <Button size="xs" variant="quiet" className="ml-1" disabled={loading} onClick={onRetry}>重新读取对话</Button> : null}</div>
          ) : loading ? (
            <TaskState text="正在载入任务…" />
          ) : tasks.length === 0 ? (
            <TaskState text={searchValue ? `没有匹配「${searchValue}」的任务` : '还没有对话'} />
          ) : (
            <GlideMenu className="flex flex-col gap-1">
              <ul className="flex flex-col gap-1">
                {tasks.map((task) => {
                const selected = task.id === selectedTaskId;
                return (
                  <li key={task.id} data-menu-row className="group/task relative">
                    <button
                      type="button"
                      data-testid="sidebar-task-select"
                      aria-current={selected ? 'true' : undefined}
                      onClick={() => onSelectTask(task.id)}
                      className={cn(
                        'sidebar-row relative z-10 flex h-11 w-full items-center gap-2 rounded-control border-l-2 py-0 pr-2.5 pl-2.5 text-left transition-[padding,background-color,color] duration-150 group-hover/task:pr-9 group-focus-within/task:pr-9 group-has-[button[aria-expanded=true]]/task:pr-9 [@media(hover:none)]:pr-9',
                        selected
                          ? 'border-accent bg-surface text-ink'
                          : 'border-transparent text-ink-2 hover:text-ink',
                      )}
                    >
                      <span className="sidebar-copy flex min-w-0 flex-1 flex-col gap-1">
                        <span
                          title={task.title}
                          className={cn('block truncate text-ui leading-snug', selected && 'font-medium')}
                        >
                          {task.title}
                        </span>
                        <span data-testid="sidebar-task-meta" className="flex min-w-0 items-center gap-1 text-meta leading-none text-ink-3 numeric">
                          {task.attention ? (
                            <>
                              <span
                                aria-hidden
                                className={cn('size-1.5 shrink-0 rounded-full', ATTENTION_DOT[task.attention])}
                              />
                              <span className="shrink-0">{ATTENTION_LABEL[task.attention]}</span>
                              <span aria-hidden>·</span>
                            </>
                          ) : null}
                          <span className="truncate">{task.updatedAtLabel}</span>
                        </span>
                      </span>
                      {task.archived && (
                        <StatusPill dot={false} className="shrink-0 text-meta">
                          已归档
                        </StatusPill>
                      )}
                    </button>
                    {onSetTaskArchived || onDeleteTask ? (
                      <ConversationActions
                        task={task}
                        onSetArchived={onSetTaskArchived}
                        onDelete={onDeleteTask}
                        onNotice={setActionNotice}
                      />
                    ) : null}
                  </li>
                );
                })}
                {hasMore && onLoadMore && (
                <li data-menu-row>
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
            </GlideMenu>
          )}
        </nav>
        </div>
      </section>

      {/* 导航 · 项目内容：文稿（开文稿栏）／故事资料／图谱／蓝图／交付。蓝图在交付之上。 */}
      <GlideMenu className="sidebar-row flex shrink-0 flex-col gap-1">
        <nav aria-label="项目内容" className="sidebar-workspace-actions flex flex-col gap-1">
          <NavItem
            icon={<Page className="size-[18px] shrink-0" aria-hidden />}
            label="文稿"
            active={documentsOpen}
            count={documentCount}
            onClick={onOpenDocuments}
          />
          <NavItem
            icon={<BookStack className="size-[18px] shrink-0" aria-hidden />}
            label="故事资料"
            active={workspaceNavVisible && workspaceSection === 'story'}
            onClick={() => onWorkspaceSelect('story')}
          />
          <NavItem
            icon={<Group className="size-[18px] shrink-0" aria-hidden />}
            label="推演剧场"
            active={workspaceNavVisible && workspaceSection === 'stage'}
            onClick={() => onWorkspaceSelect('stage')}
          />
          <NavItem
            icon={<GraphUp className="size-[18px] shrink-0" aria-hidden />}
            label="图谱"
            active={workspaceNavVisible && workspaceSection === 'graph'}
            onClick={() => onWorkspaceSelect('graph')}
          />
          <NavItem
            icon={<Compass className="size-[18px] shrink-0" aria-hidden />}
            label="蓝图"
            active={workspaceNavVisible && workspaceSection === 'blueprint'}
            badgeDot={hasDirtyNarrativeDraft}
            onClick={() => onWorkspaceSelect('blueprint')}
          />
          <NavItem
            icon={<GitBranch className="size-[18px] shrink-0" aria-hidden />}
            label="剧情图"
            active={workspaceNavVisible && workspaceSection === 'plot'}
            onClick={() => onWorkspaceSelect('plot')}
          />
          <NavItem
            icon={<Delivery className="size-[18px] shrink-0" aria-hidden />}
            label="交付"
            active={workspaceNavVisible && workspaceSection === 'delivery'}
            onClick={() => onWorkspaceSelect('delivery')}
          />
          {pluginPages.map((page) => (
            <NavItem
              key={page.section}
              icon={<Page className="size-[18px] shrink-0" aria-hidden />}
              label={page.title}
              active={workspaceNavVisible && workspaceSection === page.section}
              onClick={() => onWorkspaceSelect(page.section)}
            />
          ))}
        </nav>
      </GlideMenu>

      {/* 底部 · 设置：它是单独一条，不跟在「项目内容」四格里；账号入口在它下面。 */}
      <div className="sidebar-row sidebar-footer-actions shrink-0 border-t border-line pt-2">
        <GlideMenu className="flex flex-col">
          {onOpenVersion ? (
            <FooterAction
              icon={<GitCommit className="size-4" aria-hidden />}
              label="版本管理"
              active={versionOpen === true}
              onClick={onOpenVersion}
            >
              版本管理
            </FooterAction>
          ) : null}
          <FooterAction
            icon={<Settings className="size-4" aria-hidden />}
            label="设置"
            active={settingsOpen === true}
            onClick={onOpenSettings}
          >
            设置
          </FooterAction>
        </GlideMenu>
        {accountLoading ? <AccountRowSkeleton /> : null}
        {account ? (
          <div className="mt-1">
            <AccountMenu
              account={account}
              variant="row"
              onLogout={onAccountLogout ?? (() => {})}
              onRelogin={onAccountRelogin}
              onSwitchAccount={onAccountSwitch}
              onRecheck={onAccountRecheck}
            />
          </div>
        ) : null}
      </div>
    </aside>
  );
}

function AccountRowSkeleton({ collapsed = false }: { collapsed?: boolean }) {
  if (collapsed) {
    return <span aria-hidden className="mt-1 size-7 animate-pulse rounded-full bg-inset" />;
  }
  return (
    <div aria-hidden className="mt-1 flex h-11 items-center gap-2 px-2">
      <span className="size-7 animate-pulse rounded-full bg-inset" />
      <span className="grid flex-1 gap-1">
        <span className="h-2.5 w-16 animate-pulse rounded-chip bg-inset" />
        <span className="h-2 w-24 animate-pulse rounded-chip bg-inset" />
      </span>
    </div>
  );
}


function FooterAction({
  icon,
  label,
  active = false,
  children,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  /** 这一格现在是不是作者所在的地方。 */
  active?: boolean;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      data-menu-row
      type="button"
      onClick={onClick}
      aria-label={label}
      aria-pressed={active}
      title={label}
      className={cn(
        'sidebar-row sidebar-footer-action relative z-10 flex h-8 w-full items-center gap-2 rounded-control px-2 text-ui focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
        active ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:text-ink',
      )}
    >
      {icon}
      <span className="sidebar-copy">{children}</span>
    </button>
  );
}

function SidebarPrimaryAction({
  icon,
  label,
  active = false,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  active?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      data-menu-row
      type="button"
      aria-current={active ? 'page' : undefined}
      title={label}
      onClick={onClick}
      className={cn(
        'sidebar-row relative z-10 flex h-8 w-full items-center gap-2 rounded-control px-2 text-left text-ui transition-colors duration-150 focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
        active ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:text-ink',
      )}
    >
      {icon}
      <span className="sidebar-copy min-w-0 flex-1 truncate">{label}</span>
    </button>
  );
}

function NavItem({
  icon,
  label,
  active,
  count,
  badgeDot = false,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  active: boolean;
  /** 读不到就不画（设计里只有「文稿」那一格有数）。 */
  count?: number;
  badgeDot?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      data-menu-row
      type="button"
      aria-label={label}
      aria-description={badgeDot ? '有未保存草稿' : undefined}
      aria-pressed={active}
      title={badgeDot ? `${label}（有未保存草稿）` : label}
      onClick={onClick}
      className={cn(
        'sidebar-row sidebar-workspace-action relative z-10 flex h-8 w-full cursor-pointer items-center gap-2 rounded-control px-2 text-left text-ui transition-colors duration-150 focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
        active ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:text-ink',
      )}
    >
      {icon}
      <span className="sidebar-copy min-w-0 flex-1 truncate">{label}</span>
      {badgeDot ? <span aria-hidden className="sidebar-copy size-1.5 shrink-0 rounded-full bg-orange" /> : null}
      {count !== undefined && (
        <span className="sidebar-copy text-ui text-ink-3">{count}</span>
      )}
    </button>
  );
}

function CollapsedAction({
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
      data-menu-row
      type="button"
      aria-label={label}
      aria-pressed={active}
      title={label}
      onClick={onClick}
      className={cn(
        'relative z-10 grid size-7 shrink-0 place-items-center rounded-control transition-colors duration-150 focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
        active ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:text-ink',
      )}
    >
      {icon}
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
        'sidebar-copy px-1 py-3 text-ui',
        tone === 'red' ? 'text-red' : 'text-ink-3',
      )}
    >
      {text}
    </p>
  );
}
