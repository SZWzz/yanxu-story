import type { GuideBlueprintTarget } from '../features/creation-guidance/service';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { AppNavRail } from '../components/ui/AppNavRail';
import { ConversationPanel } from '../components/ui/ConversationPanel';
import { WorkspaceStatusBar } from '../components/ui/WorkspaceStatusBar';
import { NotificationCenter, type NotificationFilter } from '../features/notifications/NotificationCenter';
import {
  dismissNotification,
  fetchNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationItem,
} from '../services/notifications';
import type { SidebarTask } from '../components/ui/SidebarNav';
import { fetchPlugins } from '../services/plugins';
import type { AccountView } from '../components/ui/AccountMenu';
import type { SidebarSessionActionResult } from '../components/ui/ConversationActions';
import { Button } from '../components/ui/Button';
import { SIMULATIONS_CHANGED_EVENT, fetchWorkspaceSummary } from '../services/simulations';
import { AgentWorkspace } from './AgentWorkspace';
import { SegmentedControl } from '../components/ui/SegmentedControl';
import { useAgentStream } from '../features/agent/useAgentStream';
import {
  SIMULATIONS_CHANGED_EVENT as GROUP_ROOMS_CHANGED,
  fetchSimulationRoom,
  fetchSimulationEvents,
  type SimulationRoom,
  type SimulationStageEvent,
} from '../services/simulations';
import { groupChatTabId, groupChatRoomIdFromTab } from '../domain/groupChat';
import { useLayoutStore } from '../state/layout';
import { useDocumentsStore } from '../state/documents';
import { useAgentStore } from '../state/agent';
import { useThemeStore } from '../state/theme';
import { useBlueprintStore } from '../features/blueprint/state';
import { editorDraftDirty, useEditorDrafts } from '../features/blueprint/editorDrafts';
import type { QuickOpenTarget } from './QuickOpenDialog';
import { writeWorkspaceLocation } from '../state/workspaceLocation';
import { LAYOUT, conversationWidth, dockTreeWidth, mainWidth } from '../domain/layout';
import { WORKSPACE_SECTION_LABELS, isPluginSection, pluginSection, type WorkspaceSection } from '../domain/workspace';
import type { ArchiveFilter } from '../services/agent';
import type { AppConfig } from '../services/config';
import { AppLinkNotice, useAppLinkNavigation, useVersionNavigation } from './useAppLinkNavigation';
import { LazyFeatureLoading, LazyFeatureRegion } from './LazyFeatureRegion';
import { DockedSectionPanel, dockSectionLabel, isDockable, type DockSection, type DockView } from './DockedSectionPanel';
import {
  applyLeaveChoice,
  hasDirtyActiveSection,
  requestLeave,
  type MaterialLeaveReason,
} from '../features/story/material-editing/materialEditCoordinator';

import { useProjectSetup } from '../features/onboarding/useProjectSetup';

function createLazySettingsPage() {
  return lazy(() => import('../features/settings/SettingsPage').then(({ SettingsPage }) => ({
    default: SettingsPage,
  })));
}

const InitialSettingsPage = createLazySettingsPage();

function createLazyVersionWorkspace() {
  return lazy(() => import('../features/version/VersionWorkspace').then(({ VersionWorkspace }) => ({
    default: VersionWorkspace,
  })));
}

const InitialVersionWorkspace = createLazyVersionWorkspace();

function createLazyProjectSwitcher() {
  return lazy(() => import('../features/projects/ProjectSwitcher').then(({ ProjectSwitcher }) => ({
    default: ProjectSwitcher,
  })));
}

const InitialProjectSwitcher = createLazyProjectSwitcher();

function createLazyDocumentDock() {
  return lazy(() => import('./DocumentDock').then(({ DocumentDock }) => ({
    default: DocumentDock,
  })));
}

const InitialDocumentDock = createLazyDocumentDock();
const LazyQuickOpenDialog = lazy(() => import('./QuickOpenDialog').then(module => ({ default: module.QuickOpenDialog })));
const LazyProjectSetupDialog = lazy(() => import('../features/onboarding/ProjectSetupDialog').then(module => ({ default: module.ProjectSetupDialog })));

/**
 * Three-pane shell: project/task rail, agent conversation, document workspace.
 *
 * All layout state lives in `state/layout` (one owner, per project) so a
 * maximize, a collapse or a remount cannot lose the author's arrangement.
 */
export function ProjectShell({
  config,
  account = null,
  accountLoading = false,
  authorName = '',
  onAccountLogout,
  onAccountRelogin,
  onAccountSwitch,
  onAccountRecheck,
  projectId,
  tasks,
  selectedTaskId,
  initialSection = null,
  onAuthorNavigate,
  locationRestorePending = false,
  onRetryTasks,
  searchValue,
  onSearchChange,
  archive = 'active',
  onArchiveChange,
  onSetTaskArchived,
  onDeleteTask,
  tasksLoading = false,
  tasksError = null,
  hasMoreTasks = false,
  loadingMoreTasks = false,
  onLoadMoreTasks,
  onSelectTask,
  onNewTask,
  onChatWithAgent,
  onHome,
  newTaskPending = false,
  onSwitchProject,
  onProjectsChanged,
  conversationCount,
  documentCount,
  projectName,
  projectConfigured = true,
  hasConfiguredProjects = false,
}: {
  config: AppConfig;
  account?: AccountView | null;
  accountLoading?: boolean;
  /** 首页问候里的作者名；空串表示不拼名字（密码工作区没有"人"）。 */
  authorName?: string;
  onAccountLogout?: () => void;
  onAccountRelogin?: () => void;
  onAccountSwitch?: () => void;
  onAccountRecheck?: () => void;
  projectId: string;
  /** 轨道顶部显示的项目名（来自项目目录，不是应用名）。 */
  projectName?: string;
  /** App supplies catalog-backed project identity; legacy shell callers already own a configured project. */
  projectConfigured?: boolean;
  hasConfiguredProjects?: boolean;
  tasks: readonly SidebarTask[];
  selectedTaskId: string | null;
  /** 刷新后恢复的工作面；null = 没有可信提示，走默认 task。 */
  initialSection?: WorkspaceSection | null;
  /** Explicit navigation cancels a pending App restoration; async reads never call this. */
  onAuthorNavigate?: () => void;
  locationRestorePending?: boolean;
  onRetryTasks?: () => void;
  searchValue: string;
  onSearchChange: (value: string) => void;
  archive?: ArchiveFilter;
  onArchiveChange?: (value: ArchiveFilter) => void;
  onSetTaskArchived?: (taskId: string, archived: boolean) => Promise<SidebarSessionActionResult>;
  onDeleteTask?: (taskId: string) => Promise<SidebarSessionActionResult>;
  tasksLoading?: boolean;
  tasksError?: string | null;
  hasMoreTasks?: boolean;
  loadingMoreTasks?: boolean;
  onLoadMoreTasks?: () => void;
  onSelectTask: (taskId: string | null) => void;
  onNewTask: (targetAgent?: { agentId: string; name: string; roleKind?: string } | null) => void;
  /** The Agents detail view uses this to open a new chat target inside the same 对话 workspace. */
  onChatWithAgent?: (agent: { agentId: string; name: string; roleKind?: 'director' | 'character' | 'analyst' | 'critic' } | null) => void;
  onHome?: () => void;
  newTaskPending?: boolean;
  /** 切到另一个项目：所有前端请求都显式带 project_id，所以由 App 持有活动项目。 */
  onSwitchProject?: (projectId: string) => void;
  onProjectsChanged?: () => void;
  /** 左栏「对话 N」的 N（服务端目录数的，不是当前分页条数）。 */
  conversationCount?: number;
  /** 左栏「文稿 N」的 N。 */
  documentCount?: number;
}) {
  /**
   * 中栏一时刻只站一个工作面（2026-12-13 评审 P0）。
   *
   * 以前 `settingsOpen` 与 `versionOpen` 是两个独立布尔：从版本管理点设置，两块
   * 会并排出现、两块都高亮，版本详情只剩 166px。作者看到的是"两个当前工作面"，
   * 而产品只有一个中栏。这里收敛成单一状态，入口只改它，渲染只认它。
   */
  const [centerSurface, setCenterSurface] = useState<'task' | 'settings' | 'version'>('task');
  const settingsOpen = centerSurface === 'settings';
  const versionOpen = centerSurface === 'version';
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [focusProject, setFocusProject] = useState<string | null>(null);
  const [quickOpenFor, setQuickOpenFor] = useState<string | null>(null);
  const [quickNavigationError, setQuickNavigationError] = useState<string | null>(null);
  const quickOpener = useRef<HTMLElement | null>(null);
  const navigationEpoch = useRef(0);
  const [returnWriting, setReturnWriting] = useState<{ projectId: string; documentId: string; label: string; focused: boolean; maximized: boolean; section: WorkspaceSection } | null>(null);
  /**
   * 设置面板是「藏着但不拆」（B06 步骤 3）：切工作面只是把展示收起来，同一个项目的
   * 实例与作者已经填的表单原地留着；换项目才重新挂一份。`hidden` + `inert` 保它
   * 不吃焦点、不吃快捷键。
   */
  const [settingsMountedFor, setSettingsMountedFor] = useState<string | null>(null);
  /** 设置里还有没有未保存的改动 —— 有的话切项目先问作者，不静默丢。 */
  const [settingsDirty, setSettingsDirty] = useState(false);
  /** 递增即「放弃本地改动」：设置页各组把输入还原到服务端那一版。 */
  const [settingsDiscardToken, setSettingsDiscardToken] = useState(0);
  /** 被拦下来的那个目标项目；非空时界面上就在问作者。 */
  const [pendingSwitch, setPendingSwitch] = useState<string | null>(null);
  const [workspaceSection, setWorkspaceSection] = useState<WorkspaceSection>('task');
  const [selectedStageGroupId, setSelectedStageGroupId] = useState<string | null>(null);
  /** 右侧坞里已停靠的页面（与「文稿」共用一条标签栏）与当前可见的那一页。 */
  const [dockPanels, setDockPanels] = useState<DockSection[]>([]);
  const [dockView, setDockView] = useState<DockView>('documents');
  /** 右侧顶部按钮打开的是「开始」页；左侧导航/文稿入口打开的是原本文稿工作区。 */
  const [dockStartPage, setDockStartPage] = useState(false);
  /** 开始标签是否已打开：右侧顶部按钮打开开始页后为 true。 */
  const [dockStartOpen, setDockStartOpen] = useState(false);
  /**
   * 文稿标签是否已打开：从开始页的文稿入口、左侧导航或打开文稿后为 true；
   * 作者点「关闭文稿」后为 false；null 表示还没显式决定，按文稿工作区是否可见推导。
   */
  const [dockDocumentsOpen, setDockDocumentsOpen] = useState<boolean | null>(null);
  useEffect(() => {
    setDockPanels([]);
    setDockView('documents');
    setDockStartPage(false);
    setDockStartOpen(false);
    setDockDocumentsOpen(null);
  }, [projectId]);
  /** Local room selection lives beside the single-agent id owned by App. */
  const [selectedGroupTabId, setSelectedGroupTabId] = useState<string | null>(null);
  const activeTabId = selectedGroupTabId ?? selectedTaskId;
  const selectedGroupRoomId = groupChatRoomIdFromTab(activeTabId ?? '');
  // A room id must never become a single-Agent session id in the store or on the wire.
  const selectedSessionId = selectedGroupRoomId ? null : selectedTaskId;
  const [groupChatCreateRequest, setGroupChatCreateRequest] = useState(false);
  const [groupChats, setGroupChats] = useState<Record<string, SimulationRoom>>({});
  const [groupChatEvents, setGroupChatEvents] = useState<Record<string, SimulationStageEvent[]>>({});
  const [groupChatReadState, setGroupChatReadState] = useState<Record<string, 'loading' | 'ready' | 'failed'>>({});
  const [openTabIds, setOpenTabIds] = useState<string[]>(() => {
    try {
      const raw = window.sessionStorage.getItem(`storyide.openTabs.${projectId}`);
      const parsed = raw ? (JSON.parse(raw) as unknown) : [];
      return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string' && id.length > 0) : [];
    } catch {
      return [];
    }
  });
  const [tabTitleCache, setTabTitleCache] = useState<Record<string, string>>({});
  const [pendingProposalsCount, setPendingProposalsCount] = useState(0);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notificationUnreadCount, setNotificationUnreadCount] = useState(0);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [notificationsLoading, setNotificationsLoading] = useState(false);
  const [notificationsError, setNotificationsError] = useState<string | null>(null);
  const [notificationFilter, setNotificationFilter] = useState<NotificationFilter>('all');
  const notificationRequestSeq = useRef(0);
  const groupChatRequestSeq = useRef<Record<string, number>>({});
  const [pluginPages, setPluginPages] = useState<{ section: WorkspaceSection; title: string }[]>([]);
  const [pluginPagesLoaded, setPluginPagesLoaded] = useState(false);

  useEffect(() => {
    let live = true;
    const refresh = () => {
      void fetchPlugins().then((result) => {
        if (!live) return;
        if (result.kind !== 'ok') {
          setPluginPages([]);
          setPluginPagesLoaded(true);
          return;
        }
        setPluginPages(result.plugins.flatMap((plugin) => (plugin.pages ?? [])
          .filter((page) => page.nav === 'workspace')
          .map((page) => ({ section: pluginSection(plugin.id, page.id), title: page.title }))));
        setPluginPagesLoaded(true);
      });
    };
    refresh();
    window.addEventListener('storyide:plugins-changed', refresh);
    return () => {
      live = false;
      window.removeEventListener('storyide:plugins-changed', refresh);
    };
  }, [projectId]);

  useEffect(() => {
    if (!pluginPagesLoaded) return;
    if (isPluginSection(workspaceSection) && !pluginPages.some((page) => page.section === workspaceSection)) {
      setWorkspaceSection('task');
    }
  }, [pluginPages, pluginPagesLoaded, workspaceSection]);

  /**
   * 蓝图面此刻浏览的那一章（B10）：只看**显式在蓝图面上**选的那一章，避免其它面上的
   * 遗留作用域把 Composer 的「任务章/浏览章」判断带歪。
   */
  const blueprintScopeKey = useBlueprintStore((state) => state.scopeKey);
  const hasDirtyNarrativeDraft = useEditorDrafts((state) =>
    Object.values(state.buffers).some((buffer) => buffer.identity.projectId === projectId && editorDraftDirty(buffer)),
  );
  const browsedChapterId =
    workspaceSection === 'blueprint' && blueprintScopeKey.startsWith('chapter:')
      ? blueprintScopeKey.slice('chapter:'.length)
      : null;
  const initialSectionApplied = useRef(false);

  // 刷新后恢复到上次的工作面 —— 只应用**一次**。迟到的提示不能抢走作者刚点的那一格。
  useEffect(() => {
    if (initialSectionApplied.current || !initialSection) return;
    initialSectionApplied.current = true;
    setWorkspaceSection(initialSection);
  }, [initialSection]);

  // 位置提示只写 ID：项目 + 工作面 + 会话 + 蓝图作用域。不存正文/版本。
  useEffect(() => {
    // App waits for config/catalog before it can trust the prior location. Do not let
    // this shell's temporary task default erase that hint before the restore decision.
    if (!initialSectionApplied.current || locationRestorePending) return;
    writeWorkspaceLocation({
      projectId,
      section: workspaceSection,
      sessionId: selectedTaskId,
      blueprintScopeKey:
        workspaceSection === 'blueprint' ? useBlueprintStore.getState().scopeKey : null,
    });
  }, [projectId, workspaceSection, selectedTaskId, locationRestorePending, blueprintScopeKey]);
  const sidebarCollapsed = useLayoutStore((state) => state.sidebarCollapsed);
  const sidebarIsDrawer = useLayoutStore((state) => state.sidebarIsDrawer);
  const dockOpen = useLayoutStore((state) => state.dockOpen);
  const dockWidthPx = useLayoutStore((state) => state.dockWidthPx);
  const dockSide = useLayoutStore((state) => state.dockSide);
  const toggleDockSide = useLayoutStore((state) => state.toggleDockSide);
  const mode = useLayoutStore((state) => state.mode);
  const pane = useLayoutStore((state) => state.pane);
  const focused = focusProject === projectId && dockOpen && (mode !== 'single-pane' || pane === 'document');
  const viewportWidth = useLayoutStore((state) => state.viewportWidth);
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const setViewport = useLayoutStore((state) => state.setViewport);
  const setDockWidth = useLayoutStore((state) => state.setDockWidth);
  const resizeDockBy = useLayoutStore((state) => state.resizeDockBy);
  const setSidebarCollapsed = useLayoutStore((state) => state.setSidebarCollapsed);
  const openDock = useLayoutStore((state) => state.openDock);
  const closeDock = useLayoutStore((state) => state.closeDock);
  const toggleDockMaximized = useLayoutStore((state) => state.toggleDockMaximized);
  const showTaskPane = useLayoutStore((state) => state.showTaskPane);
  const showDocumentPane = useLayoutStore((state) => state.showDocumentPane);

  const [dragging, setDragging] = useState(false);
  const regionRef = useRef<HTMLDivElement>(null);
  const settingsRef = useRef<HTMLElement>(null);
  const settingsRegionRef = useRef<HTMLDivElement>(null);
  const switcherOpener = useRef<HTMLElement | null>(null);
  const switcherWasOpen = useRef(false);
  /** 弹层关掉之后焦点要回到打开它的那个控件，否则键盘作者得从头 Tab 一遍才能继续干活。 */
  const settingsOpener = useRef<HTMLElement | null>(null);
  /** 进入设置/版本管理这类自带二级导航的整页工作面时，临时收起主侧栏消除双侧栏挤压，退出时还原。 */
  const sidebarBeforeFullscreen = useRef<boolean | null>(null);

  const collapseSidebarForFullscreen = useCallback(() => {
    const layout = useLayoutStore.getState();
    // Collapse on narrow/laptop viewports (< 1440px) or drawer mode to eliminate the
    // 240px + 220px double-sidebar squeeze while keeping wide-screen triggers mounted.
    const shouldCollapse =
      layout.sidebarIsDrawer || (layout.viewportWidth > 0 && layout.viewportWidth < 1440);
    if (!shouldCollapse) return;
    if (sidebarBeforeFullscreen.current === null) {
      sidebarBeforeFullscreen.current = layout.authoredSidebarCollapsed;
    }
    if (!layout.sidebarCollapsed) setSidebarCollapsed(true);
  }, [setSidebarCollapsed]);

  const restoreSidebarAfterFullscreen = useCallback(() => {
    if (sidebarBeforeFullscreen.current !== null) {
      const previous = sidebarBeforeFullscreen.current;
      sidebarBeforeFullscreen.current = null;
      setSidebarCollapsed(previous);
    }
  }, [setSidebarCollapsed]);

  function openSettings() {
    initialSectionApplied.current = true;
    onAuthorNavigate?.();
    navigationEpoch.current += 1;
    settingsOpener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    // 设置占的是中栏：文稿全屏/单栏时先让它成为可见主面，否则导航看起来没反应（UI-03）。
    // 最大化只**取消最大化**（保留文稿面板与草稿），不是关掉文稿。
    const layout = useLayoutStore.getState();
    if (layout.mode === 'maximized') toggleDockMaximized();
    if (useLayoutStore.getState().mode === 'single-pane') showTaskPane();
    // 中栏太窄时文稿栏先让位：1280 下并排只剩 ~400px，设置表单会被压成一条缝。
    // 1512 下仍有 ~500px，保留"边看文稿边改设置"的既定用法。
    const current = useLayoutStore.getState();
    if (
      current.mode === 'split' &&
      current.dockOpen &&
      mainWidth(current.viewportWidth, current.sidebarCollapsed || current.sidebarIsDrawer) -
        current.dockWidthPx <
        480
    ) {
      closeDock();
    }
    setSettingsMountedFor(projectId);
    setCenterSurface('settings');
    collapseSidebarForFullscreen();
  }

  const setup = useProjectSetup(projectId, config.workspaceRoot, !hasConfiguredProjects);
  const requireProject = useCallback(() => {
    if (projectConfigured || (setup.facts?.exists && !setup.facts.is_implicit)) return true;
    setup.open();
    return false;
  }, [projectConfigured, setup.facts, setup.open]);

  /** 版本页的「以此提案编辑」：关掉版本页，切到蓝图工作区并落到那一章。 */
  function openBlueprintAt(scopeKey: string) {
    setCenterSurface('task');
    setWorkspaceSection('blueprint');
    restoreSidebarAfterFullscreen();
    const store = useBlueprintStore.getState();
    // 已经停在这一章就不用重读：重读会让编辑器按服务端基线再 seed 一次，
    // 把刚交过去的提案副本盖掉。
    if (store.projectId !== projectId || store.scopeKey !== scopeKey || !store.current) {
      void store.selectScope(projectId, scopeKey);
    }
  }

  const restoreSettingsFocusPending = useRef(false);

  function closeSettings() {
    setCenterSurface((current) => (current === 'settings' ? 'task' : current));
    restoreSidebarAfterFullscreen();
    restoreSettingsFocusPending.current = true;
  }

  useEffect(() => {
    if (settingsOpen || !restoreSettingsFocusPending.current) return;
    restoreSettingsFocusPending.current = false;
    const opener = settingsOpener.current;
    settingsOpener.current = null;
    if (opener?.isConnected) opener.focus();
    else regionRef.current?.querySelector<HTMLButtonElement>('aside[aria-label="项目与创作任务"] button[aria-label="设置"]')?.focus();
  }, [settingsOpen]);

  const setSettingsPageRef = useCallback((element: HTMLElement | null) => {
    settingsRef.current = element;
    if (!element || !settingsOpen) return;
    const activeElement = document.activeElement;
    if (activeElement === settingsRegionRef.current || activeElement === settingsOpener.current) {
      element.focus();
    }
  }, [settingsOpen]);

  useEffect(() => {
    if (!settingsOpen) return;
    const activeElement = document.activeElement;
    if (
      activeElement === settingsOpener.current ||
      activeElement === settingsRegionRef.current ||
      activeElement === document.body
    ) {
      (settingsRef.current ?? settingsRegionRef.current)?.focus();
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('[role="dialog"], [role="alertdialog"]')) closeSettings();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [settingsOpen]);

  // 换项目就是换一份工作区：旧项目的脏标记与挂载点不能跟过去。
  useEffect(() => {
    setFocusProject(null);
    setSettingsDirty(false);
    setSettingsMountedFor(null);
    setPendingSwitch(null);
    setCenterSurface('task');
    settingsOpener.current = null;
  }, [projectId]);

  useEffect(() => {
    if (switcherWasOpen.current && !switcherOpen) switcherOpener.current?.focus();
    switcherWasOpen.current = switcherOpen;
  }, [switcherOpen]);

  const openProjectSwitcher = useCallback(() => {
    const active = document.activeElement;
    switcherOpener.current = active instanceof HTMLElement ? active : null;
    setSwitcherOpen(true);
  }, []);

  const closeProjectSwitcher = useCallback(() => {
    setSwitcherOpen(false);
  }, []);
  const openQuickOpen = useCallback(() => {
    navigationEpoch.current += 1;
    setQuickNavigationError(null);
    const candidate = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    quickOpener.current = candidate?.closest('details:not([open])') ? regionRef.current?.querySelector<HTMLElement>('.cm-content') ?? null : candidate;
    setQuickOpenFor(projectId);
  }, [projectId]);
  const closeQuickOpen = useCallback((restore = true) => {
    setQuickOpenFor(null);
    if (restore) requestAnimationFrame(() => { if (quickOpener.current?.isConnected) quickOpener.current.focus(); });
  }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.isComposing || event.altKey || event.shiftKey || !(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k') return;
      event.preventDefault();
      event.stopPropagation();
      if (event.repeat) return;
      if (document.querySelector('[role="dialog"], [role="alertdialog"]') && quickOpenFor !== projectId) return;
      if (quickOpenFor === projectId) closeQuickOpen(); else openQuickOpen();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [projectId, quickOpenFor, openQuickOpen, closeQuickOpen]);
  useEffect(() => { navigationEpoch.current += 1; setQuickOpenFor(null); setReturnWriting(null); setQuickNavigationError(null); }, [projectId]);

  /**
   * 离开资料面这件事**只在这里问一次**（UI-01/HUP-01）。
   *
   * 资料面的编辑区都挂在 `materialEditCoordinator` 上，所以导航不必知道具体字段：
   * 有未保存输入就弹同一张四选一对话框；没有就同步放行，保持点一下就切的手感。
   * 连点只会产生一次询问；等待期间项目已经换了，这次导航作废（迟到保存不能把人带走）。
   */
  const liveProjectId = useRef(projectId);
  liveProjectId.current = projectId;
  const leaveInFlight = useRef<Promise<boolean> | null>(null);

  const leaveMaterials = useCallback(
    (reason: MaterialLeaveReason): Promise<boolean> => {
      if (!hasDirtyActiveSection()) return Promise.resolve(true);
      if (leaveInFlight.current !== null) return Promise.resolve(false);
      const expected = projectId;
      const pending = (async () => {
        const choice = await requestLeave(reason);
        const left = await applyLeaveChoice(choice);
        return left && liveProjectId.current === expected;
      })();
      leaveInFlight.current = pending;
      void pending.finally(() => {
        if (leaveInFlight.current === pending) leaveInFlight.current = null;
      });
      return pending;
    },
    [projectId],
  );

  /**
   * 切项目的唯一入口。资料面与设置里的未保存改动都不静默丢：先问资料，再问设置。
   */
  const requestProjectSwitch = useCallback(
    (next: string) => {
      if (next === projectId) return;
      const perform = () => {
        if (settingsDirty) {
          setPendingSwitch(next);
          return;
        }
        // 明确换作品也属于作者导航；首次无位置提示时从这里开始保存位置。
        initialSectionApplied.current = true;
        onSwitchProject?.(next);
      };
      // 干净路径保持同步：没有脏编辑区时不多等一个微任务。
      if (!hasDirtyActiveSection()) {
        perform();
        return;
      }
      void (async () => {
        if (await leaveMaterials('switch-project')) perform();
      })();
    },
    [leaveMaterials, onSwitchProject, projectId, settingsDirty],
  );

  /** 有未保存输入才变成异步（先问）；干净的常见路径仍然同步换面。 */
  const withMaterialGuard = useCallback(
    (reason: MaterialLeaveReason, action: () => void) => {
      if (!hasDirtyActiveSection()) {
        action();
        return;
      }
      void (async () => {
        if (await leaveMaterials(reason)) action();
      })();
    },
    [leaveMaterials],
  );

  /** 换面时保留写作上下文；查资料只取消文稿最大化。 */
  const enterWorkspace = useCallback(
    (section: WorkspaceSection) => {
      onAuthorNavigate?.();
      navigationEpoch.current += 1;
      setFocusProject(null);
      // 作者已经自己选过工作面了：迟到的刷新提示一律作废。
      initialSectionApplied.current = true;
      setWorkspaceSection(section);
      // 从设置/版本管理里点工作面：它们占的就是中栏那块，不关掉就看不到自己刚选的面。
      setCenterSurface('task');
      restoreSidebarAfterFullscreen();
      const layout = useLayoutStore.getState();
      if (layout.mode === 'maximized') {
        if (section === 'story' && useDocumentsStore.getState().activeDocumentId) {
          toggleDockMaximized();
          showTaskPane();
        } else closeDock();
      }
      else if (layout.mode === 'single-pane' && layout.pane === 'document') showTaskPane();
      // 选中的工作区需要可见：从窄屏抽屉进入资料/交付后收起遮挡正文的抽屉。
      if (layout.sidebarIsDrawer) setSidebarCollapsed(true);
    },
    [closeDock, onAuthorNavigate, setSidebarCollapsed, showTaskPane, toggleDockMaximized],
  );

  /** 导航默认把页面停靠到右侧坞；对话留在中栏，不被打断。 */
  const openInDock = useCallback(
    (section: DockSection) => {
      if (!requireProject()) return;
      onAuthorNavigate?.();
      navigationEpoch.current += 1;
      initialSectionApplied.current = true;
      setFocusProject(null);
      setDockPanels((current) => (current.includes(section) ? current : [...current, section]));
      setDockView(section);
      openDock();
      const layout = useLayoutStore.getState();
      if (layout.dockMaximized) toggleDockMaximized();
      if (useLayoutStore.getState().mode === 'single-pane') showDocumentPane();
      if (layout.sidebarIsDrawer) setSidebarCollapsed(true);
    },
    [onAuthorNavigate, openDock, requireProject, setSidebarCollapsed, showDocumentPane, toggleDockMaximized],
  );

  /** 「开始」页入口：资料面先切到对应的面（人物/故事线），再停靠进右侧坞。 */
  const openDockFromStart = useCallback(
    (section: DockSection, face?: 'threads' | 'entities') => {
      if (section !== 'story' || !face) {
        openInDock(section);
        return;
      }
      void import('../state/story').then(
        ({ useStoryStore }) => {
          useStoryStore.getState().setFace(face);
          openInDock('story');
        },
        () => openInDock('story'),
      );
    },
    [openInDock],
  );

  /** 右侧顶部按钮：打开右侧坞的「开始」页。 */
  const openStartPage = useCallback(() => {
    setDockStartOpen(true);
    setDockView('documents');
    setDockStartPage(true);
    openDock();
  }, [openDock]);

  /** 原本文稿工作区：左侧导航、开始页的「文稿」入口、坞内页面打开文稿都走这里。 */
  const openDocumentsDock = useCallback(() => {
    setDockDocumentsOpen(true);
    setDockView('documents');
    setDockStartPage(false);
    openDock();
  }, [openDock]);

  /** 关闭顶层「文稿」标签：只移除标签，不收起右侧 Dock；当前正停在文稿页时回到开始页。 */
  const closeDocumentsTab = useCallback(() => {
    setDockDocumentsOpen(false);
    const activeDocumentId = useDocumentsStore.getState().activeDocumentId;
    const documentsTabActive = dockView === 'documents' && !dockStartPage && !activeDocumentId;
    if (!documentsTabActive) return;
    setDockStartOpen(true);
    setDockStartPage(true);
  }, [dockView, dockStartPage]);

  const closeDockPanel = useCallback(
    (section: DockSection) => {
      withMaterialGuard('switch-workspace', () => {
        setDockPanels((current) => current.filter((item) => item !== section));
        setDockView((current) => (current === section ? 'documents' : current));
        // 文稿标签已被作者关掉时，关闭分区页面不能落回一个没有标签的文稿页。
        if (dockView === section && dockDocumentsOpen === false && !dockStartPage && !useDocumentsStore.getState().activeDocumentId) {
          setDockStartOpen(true);
          setDockStartPage(true);
        }
      });
    },
    [withMaterialGuard, dockView, dockDocumentsOpen, dockStartPage],
  );

  const activateWorkspace = useCallback(
    (section: WorkspaceSection) => {
      withMaterialGuard('switch-workspace', () => {
        // 同一页只能有一个实例（资料面共享 store）：全屏打开时先把坞里那份收起来。
        if (isDockable(section)) {
          setDockPanels((current) => current.filter((item) => item !== section));
          setDockView((current) => (current === section ? 'documents' : current));
          if (dockView === section && dockDocumentsOpen === false && !dockStartPage && !useDocumentsStore.getState().activeDocumentId) {
            setDockStartOpen(true);
            setDockStartPage(true);
          }
        }
        enterWorkspace(section);
      });
    },
    [enterWorkspace, withMaterialGuard, dockView, dockDocumentsOpen, dockStartPage],
  );

  const {
    versionTab, versionProposalsView, versionTargetProposalId, versionNavToken,
    setVersionTab, setVersionProposalsView, setVersionTargetProposalId, setVersionNavToken,
    openVersion, closeVersion, popOutDockPanel,
  } = useVersionNavigation({
    versionOpen, navigationEpoch, dockView, dockDocumentsOpen, dockStartPage, setDockPanels, setDockView, setDockStartOpen, setDockStartPage, setCenterSurface, onAuthorNavigate, closeDock, showTaskPane, toggleDockMaximized, collapseSidebarForFullscreen, restoreSidebarAfterFullscreen, activateWorkspace,
  });

  const openDocumentsFullscreen = useCallback(() => {
    if (!requireProject()) return;
    withMaterialGuard('switch-workspace', () => {
      navigationEpoch.current += 1;
      onAuthorNavigate?.();
      // 「项目内容 → 文稿」是一个完整工作面；会话/蓝图里的就近入口仍用 openDock 保留并排阅读。
      initialSectionApplied.current = true;
      setCenterSurface('task');
      setDockDocumentsOpen(true);
      setDockView('documents');
      setDockStartPage(false);
      openDock();
      if (!useLayoutStore.getState().dockMaximized) toggleDockMaximized();
      if (useLayoutStore.getState().sidebarIsDrawer) setSidebarCollapsed(true);
    });
  }, [onAuthorNavigate, openDock, setSidebarCollapsed, toggleDockMaximized, withMaterialGuard, requireProject]);
  const chooseQuickOpen = useCallback((target: QuickOpenTarget) => {
    closeQuickOpen(false);
    withMaterialGuard('switch-workspace', () => {
      const documents = useDocumentsStore.getState();
      const current = documents.openDocuments.find(document => document.documentId === documents.activeDocumentId && (!document.projectId || document.projectId === projectId));
      if (current && (target.kind === 'material' || target.path !== current.path)) setReturnWriting({ projectId, documentId: current.documentId, label: current.path.split('/').pop()?.replace(/\.md$/i, '') ?? current.path, focused, maximized: useLayoutStore.getState().dockMaximized, section: workspaceSection });
      if (target.kind === 'material') {
        const epoch = ++navigationEpoch.current;
        void import('../state/story').then(({ useStoryStore }) => {
          if (liveProjectId.current !== projectId || navigationEpoch.current !== epoch) return;
          useStoryStore.getState().setFace('entities');
          useStoryStore.getState().requestEntityOpen(target.id);
          enterWorkspace('story');
        }).catch(() => {
          if (liveProjectId.current === projectId && navigationEpoch.current === epoch) setQuickNavigationError('资料界面暂时无法加载，请重新打开搜索后再试。');
        });
      } else {
        documents.requestOpenPath(target.path);
        openDocumentsFullscreen();
      }
    });
  }, [closeQuickOpen, withMaterialGuard, projectId, focused, workspaceSection, enterWorkspace, openDocumentsFullscreen]);
  const returnToWriting = useCallback(() => {
    if (!returnWriting || returnWriting.projectId !== projectId) return;
    withMaterialGuard('switch-workspace', () => {
      navigationEpoch.current += 1;
      const target = useDocumentsStore.getState().openDocuments.find(document => document.documentId === returnWriting.documentId && (!document.projectId || document.projectId === projectId));
      if (!target) { setReturnWriting(null); return; }
      useDocumentsStore.getState().setActive(target.documentId);
      setCenterSurface('task');
      setWorkspaceSection(returnWriting.section);
      setDockDocumentsOpen(true);
      setDockView('documents');
      setDockStartPage(false);
      openDock();
      if (useLayoutStore.getState().dockMaximized !== returnWriting.maximized) toggleDockMaximized();
      if (useLayoutStore.getState().mode === 'single-pane') showDocumentPane();
      setFocusProject(returnWriting.focused ? projectId : null);
      setReturnWriting(null);
      requestAnimationFrame(() => regionRef.current?.querySelector<HTMLElement>('.cm-content')?.focus());
    });
  }, [returnWriting, projectId, withMaterialGuard, openDock, toggleDockMaximized, showDocumentPane]);

  const openGuideBlueprint = useCallback((target: GuideBlueprintTarget) => {
    withMaterialGuard('switch-workspace', () => {
      // 起步提示有两条入口：**看草案**是审阅一份待确认提案（版本管理页的收件箱），
      // **看蓝图**是回到蓝图工作区。混成一条会把"我想看这一章现在怎么规划的"也送进收件箱。
      if (target.draftId) {
        openVersion('proposals');
        return;
      }
      void useBlueprintStore.getState().loadCurrent(projectId, target.scopeKey);
      enterWorkspace('blueprint');
    });
  }, [projectId, withMaterialGuard, enterWorkspace, openVersion]);

  const openChapterBlueprint = useCallback(
    (chapterId: string) => {
      // 先把作用域换成这一章（loadCurrent 同步落 scopeKey），再切面 —— 这样位置提示记的
      // 也是这一章，而不是又回到全书。
      void useBlueprintStore.getState().loadCurrent(projectId, `chapter:${chapterId}`);
      activateWorkspace('blueprint');
    },
    [activateWorkspace, projectId],
  );

  /**
   * 交付预检说"还没有章节"时的就近入口（2026-11-22 审计 P2-1）：
   * 全书蓝图才有「新建章节」，所以先把作用域切回全书再切面。
   */
  const openBookBlueprint = useCallback(() => {
    void useBlueprintStore.getState().loadCurrent(projectId, 'book');
    activateWorkspace('blueprint');
  }, [activateWorkspace, projectId]);

  const openStoryTarget = useCallback(
    (target: 'threads' | 'entities') => {
      void import('../state/story').then(
        ({ useStoryStore }) => {
          useStoryStore.getState().setFace(target);
          activateWorkspace('story');
        },
        () => activateWorkspace('story'),
      );
    },
    [activateWorkspace],
  );

  const openNarrativeTarget = useCallback(
    (target: 'threads' | 'book-blueprint') => {
      if (target === 'threads') {
        openStoryTarget('threads');
        return;
      }
      openBookBlueprint();
    },
    [openBookBlueprint, openStoryTarget],
  );

  /**
   * 文稿侧的就近动作（B13）：只**预填**一句话，然后把人送到 agent 那一面。
   * 预填不等于发送：要不要发、要不要改，由作者按发送键决定。
   */
  const discussChapter = useCallback(
    (chapterId: string, title: string) => {
      useAgentStore.getState().prefillComposer(`讨论《${title}》（章 ${chapterId}）：`);
      activateWorkspace('task');
    },
    [activateWorkspace],
  );

  const reviewChapter = useCallback(
    (chapterId: string, savedRevisionId: string | null) => {
      useAgentStore
        .getState()
        .prefillComposer(
          `审阅本章已保存正文：章 ${chapterId}${savedRevisionId ? `，保存版本 ${savedRevisionId}` : ''}。` +
            '只审服务器上已保存的那一版，不要改动正文，也不要采用任何候选。',
        );
      activateWorkspace('task');
    },
    [activateWorkspace],
  );

  const selectTask = useCallback(
    (taskId: string) => {
      // 先收起窄屏抽屉，再走材质保护：保护若弹出确认/异步等待，收起仍然立即生效，
      // 390px 下正文不会等确认期间被 240px 栏挤到 126px。
      if (typeof window !== 'undefined' && window.innerWidth < 1280) {
        setSidebarCollapsed(true);
      }
      withMaterialGuard('switch-workspace', () => {
        if (groupChatRoomIdFromTab(taskId)) {
          // A room tab stays in the same existing 对话 workspace. Clear the
          // single-agent selection so no ordinary session stream is subscribed.
          setSelectedGroupTabId(taskId);
          if (selectedTaskId !== null) onSelectTask(null);
          enterWorkspace('task');
          return;
        }
        setSelectedGroupTabId(null);
        onSelectTask(taskId);
        enterWorkspace('task');
      });
    },
    [enterWorkspace, onSelectTask, selectedTaskId, setSidebarCollapsed, withMaterialGuard],
  );

  const { openVersionDocked, openBlueprintDockedScope, handleOpenAppLink, appLinkNotice, dismissAppLinkNotice } = useAppLinkNavigation({
    projectId, tasks, workspaceSection, openInDock, setCenterSurface, setWorkspaceSection, requireProject, withMaterialGuard, selectTask, setVersionTab, setVersionProposalsView, setVersionTargetProposalId, setVersionNavToken,
  });

  const createTask = useCallback((targetAgent?: { agentId: string; name: string; roleKind?: string } | null) => {
    if (!requireProject()) return;
    withMaterialGuard('switch-workspace', () => {
      setSelectedGroupTabId(null);
      setGroupChatCreateRequest(false);
      enterWorkspace('task');
      onNewTask(targetAgent);
    });
  }, [enterWorkspace, onNewTask, withMaterialGuard, requireProject]);

  const goHome = useCallback(() => {
    withMaterialGuard('switch-workspace', () => {
      setSelectedGroupTabId(null);
      enterWorkspace('task');
      onHome?.();
    });
  }, [enterWorkspace, onHome, withMaterialGuard]);

  // The connection is owned here rather than inside the conversation pane: maximising
  // the document workspace unmounts that pane, and an author who is reading a file
  // mid-turn must not lose the stream they are waiting on.
  useAgentStream(projectId, selectedGroupRoomId ? null : selectedTaskId);

  useEffect(() => {
    const node = regionRef.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      // 量**边框盒**，不是 `contentRect`（内容盒）：这个观察器回答的是"窗有多宽"，
      // 而自动折叠阈值（`LAYOUT.narrowBreakpointPx`）也是按窗宽定的。用内容盒会把
      // 根元素自己的内边距（U05 给根加的 8px × 2）从"窗宽"里扣掉，于是 1280 的视口
      // 被算成 1264、侧栏提前 16px 自动折叠 —— `agent-tasks.spec.ts` 就是这么红起来的。
      const width = entry.borderBoxSize?.[0]?.inlineSize ?? entry.target.getBoundingClientRect().width;
      const height = entry.borderBoxSize?.[0]?.blockSize ?? entry.target.getBoundingClientRect().height;
      setViewport(Math.round(width), Math.round(height));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [setViewport]);

  useEffect(() => {
    setSelectedGroupTabId(null);
  }, [projectId]);

  // One decision table, so the render below cannot drift out of sync with the mode.
  // A single-pane layout must show exactly one face: rendering both let the dock's
  // fixed width push the conversation off screen.
  const showDock =
    dockOpen &&
    !settingsOpen &&
    !versionOpen &&
    (mode === 'split' ||
      mode === 'maximized' ||
      (mode === 'single-pane' && pane === 'document'));
  const showTask = !focused && (
    mode === 'single-pane'
      ? pane === 'task'
      : mode === 'maximized'
        ? false
        : !dockOpen || mode === 'split');
  const showSeparator = mode === 'split' && showDock && !focused;
  const rightSideRail =
    !sidebarIsDrawer &&
    !settingsOpen &&
    workspaceSection === 'task' &&
    sidebarCollapsed &&
    !showDock &&
    viewportWidth >= 768 &&
    viewportWidth < 1024;
  const darkGraphUsesV2Canvas =
    showTask && workspaceSection === 'graph' && resolvedTheme === 'dark';
  const useFramePageSurface =
    (settingsOpen && viewportWidth < 1800) ||
    (showTask && workspaceSection === 'delivery') ||
    (showTask && workspaceSection === 'graph' && !darkGraphUsesV2Canvas);

  const saveOpenTabs = useCallback((nextProjectId: string, ids: string[]) => {
    try {
      if (ids.length > 0) window.sessionStorage.setItem(`storyide.openTabs.${nextProjectId}`, JSON.stringify(ids));
      else window.sessionStorage.removeItem(`storyide.openTabs.${nextProjectId}`);
    } catch {
      // ignore restricted storage contexts
    }
  }, []);

  // A room tab uses the same reading column as an ordinary Agent session.
  // Fetch it only when selected, and quietly refresh while visible. Merely
  // opening a room never starts or advances a model run.
  const refreshSelectedGroupChat = useCallback(async () => {
    const roomId = groupChatRoomIdFromTab(selectedGroupTabId ?? '');
    if (!roomId) return;
    const seq = (groupChatRequestSeq.current[roomId] ?? 0) + 1;
    groupChatRequestSeq.current[roomId] = seq;
    const requestProjectId = projectId;
    const alive = () => liveProjectId.current === requestProjectId
      && groupChatRequestSeq.current[roomId] === seq;
    setGroupChatReadState(previous => ({ ...previous, [roomId]: previous[roomId] ?? 'loading' }));
    const [detail, transcript] = await Promise.all([
      fetchSimulationRoom(requestProjectId, roomId),
      fetchSimulationEvents(requestProjectId, roomId),
    ]);
    if (!alive()) return;
    if (detail.kind !== 'ok') {
      setGroupChatReadState(previous => ({ ...previous, [roomId]: 'failed' }));
      return;
    }
    if (detail.value.room_mode !== 'group_chat' && detail.value.room_mode !== 'collaboration') {
      setGroupChatReadState(previous => ({ ...previous, [roomId]: 'failed' }));
      return;
    }
    setGroupChats(previous => ({ ...previous, [roomId]: detail.value }));
    if (transcript.kind === 'ok') {
      setGroupChatEvents(previous => ({ ...previous, [roomId]: transcript.value.events }));
      setGroupChatReadState(previous => ({ ...previous, [roomId]: 'ready' }));
    } else {
      setGroupChatReadState(previous => ({ ...previous, [roomId]: 'failed' }));
    }
  }, [projectId, selectedGroupTabId]);

  useEffect(() => {
    setSelectedGroupTabId(null);
    setGroupChatCreateRequest(false);
    // Room caches belong to one project only. Clear them on a project switch
    // (including the one render before the active-room reset takes effect).
    for (const roomId of Object.keys(groupChatRequestSeq.current)) {
      groupChatRequestSeq.current[roomId] = (groupChatRequestSeq.current[roomId] ?? 0) + 1;
    }
    setGroupChats({});
    setGroupChatEvents({});
    setGroupChatReadState({});
    setSelectedStageGroupId(null);
    try {
      const raw = window.sessionStorage.getItem(`storyide.openTabs.${projectId}`);
      const parsed = raw ? (JSON.parse(raw) as unknown) : [];
      setOpenTabIds(Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string' && id.length > 0) : []);
    } catch {
      setOpenTabIds([]);
    }
    setTabTitleCache({});
  }, [projectId]);

  useEffect(() => {
    if (!activeTabId) return;
    setOpenTabIds((prev) => {
      if (prev.includes(activeTabId)) return prev;
      const next = [...prev, activeTabId];
      saveOpenTabs(projectId, next);
      return next;
    });
  }, [activeTabId, projectId, saveOpenTabs]);

  const groupChatIsActive = Boolean(selectedGroupRoomId && groupChats[selectedGroupRoomId]?.live_progress);
  useEffect(() => {
    if (!selectedGroupRoomId) return;
    let live = true;
    const refresh = () => {
      if (live && document.visibilityState !== 'hidden') void refreshSelectedGroupChat();
    };
    void refreshSelectedGroupChat();
    // Poll briskly while a member is actively thinking/streaming; stay quiet when idle.
    const intervalMs = groupChatIsActive ? 1200 : 20000;
    const timer = window.setInterval(refresh, intervalMs);
    window.addEventListener(GROUP_ROOMS_CHANGED, refresh);
    return () => {
      live = false;
      window.clearInterval(timer);
      window.removeEventListener(GROUP_ROOMS_CHANGED, refresh);
    };
  }, [groupChatIsActive, projectId, refreshSelectedGroupChat, selectedGroupRoomId]);

  useEffect(() => {
    if (tasks.length === 0) return;
    setTabTitleCache((prev) => {
      let changed = false;
      const next = { ...prev };
      for (const task of tasks) {
        if (next[task.id] !== task.title) {
          next[task.id] = task.title;
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [tasks]);

  const closeSessionTab = useCallback((tabId: string) => {
    const index = openTabIds.indexOf(tabId);
    if (index === -1) return;
    const next = openTabIds.filter((id) => id !== tabId);
    setOpenTabIds(next);
    saveOpenTabs(projectId, next);
    if (tabId === activeTabId) {
      if (next.length > 0) {
        const fallbackId = next[Math.min(index, next.length - 1)];
        if (groupChatRoomIdFromTab(fallbackId)) {
          setSelectedGroupTabId(fallbackId);
          onSelectTask(null);
        } else {
          setSelectedGroupTabId(null);
          onSelectTask(fallbackId);
        }
      } else {
        setSelectedGroupTabId(null);
        onHome?.();
      }
    }
  }, [activeTabId, onHome, onSelectTask, openTabIds, projectId, saveOpenTabs]);

  const handleDeleteTask = useCallback(async (taskId: string): Promise<SidebarSessionActionResult> => {
    if (!onDeleteTask) return 'failed';
    const result = await onDeleteTask(taskId);
    if (result === 'ok') closeSessionTab(taskId);
    return result;
  }, [closeSessionTab, onDeleteTask]);

  const openTabs = openTabIds.map((id) => ({
    id,
    title: groupChatRoomIdFromTab(id)
      ? groupChats[groupChatRoomIdFromTab(id)!]?.title ?? tabTitleCache[id] ?? '群聊'
      : tasks.find((task) => task.id === id)?.title ?? tabTitleCache[id] ?? '未命名任务',
  }));

  const selectedGroupRoom = selectedGroupRoomId ? groupChats[selectedGroupRoomId] ?? null : null;
  const selected = tasks.find((task) => task.id === selectedTaskId) ?? null;
  const activeTitle = selectedGroupRoom?.title ?? selected?.title ?? null;

  /**
   * 标签页标题跟着当前工作面走（2026-11-22 审计 P2-9）。
   *
   * 原来 `document.title` 从不更新：开着某一章时标签页还是应用名，多标签的作者
   * 分不清哪个窗口是哪一章。格式 `任务 · 作品 · 应用名`，缺哪段就省哪段。
   */
  useEffect(() => {
    const parts = [
      activeTitle?.trim() || null,
      // `task` 是默认面，标题里不重复写「任务」；其余面带上名字，
      // 否则多标签的作者分不清哪个窗口是图谱、哪个是蓝图。
      workspaceSection === 'task' ? null : WORKSPACE_SECTION_LABELS[workspaceSection],
      projectName?.trim() || null,
      config.name,
    ].filter((part): part is string => Boolean(part));
    const next = parts.join(' · ');
    if (document.title !== next) document.title = next;
  }, [activeTitle, workspaceSection, projectName, config.name]);
  const isChatSurface = workspaceSection === 'task' && !settingsOpen && !versionOpen;
  const showConversationColumn = isChatSurface && !focused && !sidebarCollapsed;
  const navRailMode = useLayoutStore((state) => state.navRailMode);
  const navRailCompact =
    !focused &&
    (sidebarIsDrawer ||
      navRailMode === 'compact' ||
      (navRailMode !== 'expanded' &&
        viewportWidth > 0 &&
        viewportWidth < 1440 &&
        ((isChatSurface && showDock) || viewportWidth < 1320)));
  const attentionCount = tasks.filter((task) => Boolean(task.attention)).length;
  const activeNavWidthPx = focused
    ? 0
    : navRailCompact
      ? LAYOUT.navRailCollapsedPx
      : LAYOUT.navRailExpandedPx;
  const activeConvWidthPx =
    showConversationColumn && !sidebarIsDrawer ? LAYOUT.conversationPanelPx : 0;
  const roomPx =
    viewportWidth > 0
      ? Math.max(0, viewportWidth - activeNavWidthPx - activeConvWidthPx - (showSeparator ? LAYOUT.gutterPx : 0))
      : mainWidth(viewportWidth, sidebarCollapsed || sidebarIsDrawer);
  const maxDock = Math.max(LAYOUT.dockMinPx, roomPx - LAYOUT.conversationMinPx);
  // 只显示一栏时停靠方向不可用：按钮置灰，理由放在 title 提示中，不占页头空间。
  const dockSideLockedReason =
    mode === 'maximized'
      ? '这一屏只显示文稿（放大态），停靠方向等返回任务后再改。'
      : mode === 'single-pane'
        ? '这一屏只显示一栏（窗口太窄），停靠方向等窗口放宽后再改。'
        : null;

  // 分隔条按写作区在哪一边量宽：“右边那根”与“左边那根”拉的方向是反的，
  // 数值本身是同一个（从正文那一侧量到屏边）。
  const startDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const node = event.currentTarget;
    node.setPointerCapture(event.pointerId);
    setDragging(true);

    const move = (moveEvent: PointerEvent) => {
      const bounds = regionRef.current?.getBoundingClientRect();
      if (!bounds) return;
      setDockWidth(
        dockSide === 'left' ? moveEvent.clientX - bounds.left : bounds.right - moveEvent.clientX,
      );
    };
    const stop = () => {
      node.removeEventListener('pointermove', move);
      node.removeEventListener('pointerup', stop);
      node.removeEventListener('pointercancel', stop);
      if (node.hasPointerCapture(event.pointerId)) node.releasePointerCapture(event.pointerId);
      setDragging(false);
    };
    node.addEventListener('pointermove', move);
    node.addEventListener('pointerup', stop);
    node.addEventListener('pointercancel', stop);
  };

  const separatorNode = showSeparator ? (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="调整文稿工作区宽度"
      aria-valuenow={dockWidthPx}
      aria-valuemin={LAYOUT.dockMinPx}
      aria-valuemax={maxDock}
      tabIndex={0}
      onPointerDown={startDrag}
      onKeyDown={(event) => {
        // 方向键跟着分隔条的几何走：靠右时向左拉是变宽，靠左时正好相反。
        // Home / End 不跟几何走，它们量的是「最窄 / 最宽」。
        if (event.key === 'ArrowLeft') {
          event.preventDefault();
          resizeDockBy(dockSide === 'left' ? -LAYOUT.resizeStepPx : LAYOUT.resizeStepPx);
        } else if (event.key === 'ArrowRight') {
          event.preventDefault();
          resizeDockBy(dockSide === 'left' ? LAYOUT.resizeStepPx : -LAYOUT.resizeStepPx);
        } else if (event.key === 'Home') {
          event.preventDefault();
          setDockWidth(LAYOUT.dockMinPx);
        } else if (event.key === 'End') {
          event.preventDefault();
          setDockWidth(maxDock);
        }
      }}
      className="w-2 shrink-0 cursor-col-resize touch-none rounded-full bg-line hover:bg-line-strong"
    />
  ) : null;

  const keepWritingMounted = returnWriting?.projectId === projectId && dockOpen;
  const dockNode = showDock || keepWritingMounted ? (
    <div
      hidden={!showDock}
      inert={!showDock}
      className={showDock ? 'flex min-w-0 shrink-0 flex-col' : 'hidden'}
      style={{ width: focused || mode === 'maximized' ? '100%' : dockWidthPx }}
    >
      <LazyFeatureRegion area="文稿" onReturn={closeDock}>
        <Suspense fallback={<LazyFeatureLoading area="文稿" onReturn={closeDock} />}>
          <InitialDocumentDock
            projectId={projectId}
            focused={focused}
            onToggleFocus={() => setFocusProject(current => current === projectId ? null : projectId)}
            onReturnWriting={returnWriting?.projectId === projectId && !showTask ? returnToWriting : undefined}
            onQuickOpen={openQuickOpen}
            autosaveDelayMs={config.autosaveDelayMs}
            maximized={mode === 'maximized'}
            onToggleMaximize={toggleDockMaximized}
            onOpenBlueprint={openChapterBlueprint}
            onOpenStoryTarget={openStoryTarget}
            onOpenDockSection={openDockFromStart}
            showStartPage={dockStartPage}
            startTabOpen={dockStartOpen || dockStartPage}
            documentsTabOpen={dockDocumentsOpen ?? (!dockStartPage && dockView === 'documents')}
            onOpenDocumentsWorkspace={openDocumentsDock}
            dockPanels={dockPanels}
            dockView={dockView}
            onSelectDockView={(view) => {
              setDockView(view);
              // 坞顶的「文稿」标签是原本文稿工作区；开始页只由右侧顶部按钮进入。
              if (view === 'documents') {
                setDockStartPage(false);
              }
            }}
            onSelectDocumentsTab={() => {
              setDockView('documents');
              setDockStartPage(false);
              setDockDocumentsOpen(true);
            }}
            onShowStartPage={() => {
              setDockStartOpen(true);
              setDockView('documents');
              setDockStartPage(true);
            }}
            onCloseDocumentsTab={closeDocumentsTab}
            onCloseDockPanel={closeDockPanel}
            onPopOutDockPanel={popOutDockPanel}
            dockSectionLabelOf={(section) => dockSectionLabel(section, pluginPages)}
            showDocumentsContent={dockView === 'documents'}
            onDiscussChapter={discussChapter}
            onReviewChapter={reviewChapter}
            onClose={() => { setFocusProject(null); closeDock(); }}
            treeWidthPx={dockTreeWidth(dockWidthPx || 0)}
            dockSide={dockSide}
            onToggleDockSide={toggleDockSide}
            dockSideLockedReason={dockSideLockedReason}
          />
        </Suspense>
      </LazyFeatureRegion>
      {dockPanels.map((section) => (
        <div key={section} className={dockView === section ? 'flex min-h-0 flex-1 flex-col' : 'hidden'} hidden={dockView !== section} inert={dockView !== section}>
          <DockedSectionPanel
            section={section}
            projectId={projectId}
            projectName={projectName ?? config.name}
            sessionId={selectedSessionId}
            stageGroupId={selectedStageGroupId}
            onSelectSection={openInDock}
            onOpenChat={() => activateWorkspace('task')}
            onOpenDocument={openDocumentsDock}
            onOpenSettings={openSettings}
            onOpenVersion={openVersionDocked}
            onOpenBlueprint={openChapterBlueprint}
            onOpenBlueprintBook={openBookBlueprint}
            versionInitialTab={versionTab}
            versionInitialProposalsView={versionProposalsView}
            versionTargetProposalId={versionTargetProposalId}
            versionNavToken={versionNavToken}
            onOpenBlueprintScope={openBlueprintDockedScope}
            onSelectTask={selectTask}
            onContinueWorkflow={(prompt) => {
              useAgentStore.getState().prefillComposer(prompt);
              setCenterSurface('task');
              setWorkspaceSection('task');
            }}
            onChatWithAgent={(target) => {
              if (onChatWithAgent) onChatWithAgent(target);
              else createTask(target);
            }}
          />
        </div>
      ))}
    </div>
  ) : null;

  useEffect(() => {
    let live = true;
    const refresh = () => {
      void fetchWorkspaceSummary(projectId).then((res) => {
        if (!live) return;
        if (res.kind === 'ok' && res.value.proposals_available) {
          setPendingProposalsCount(res.value.pending_proposals_total);
        } else {
          setPendingProposalsCount(0);
        }
      });
    };
    refresh();
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, refresh);
    return () => {
      live = false;
      window.removeEventListener(SIMULATIONS_CHANGED_EVENT, refresh);
    };
  }, [projectId, centerSurface, workspaceSection]);

  const refreshNotifications = useCallback(async (silent = false) => {
    const seq = ++notificationRequestSeq.current;
    if (!silent) setNotificationsLoading(true);
    const result = await fetchNotifications(projectId, {
      limit: 50,
      unreadOnly: notificationFilter === 'unread',
    });
    if (seq !== notificationRequestSeq.current || liveProjectId.current !== projectId) return;
    if (result.kind === 'ok') {
      setNotifications(result.notifications);
      setNotificationUnreadCount(result.unreadCount);
      setNotificationsError(null);
    } else if (result.kind === 'unauthorized') {
      setNotificationsError('需要登录后才能读取通知。');
    } else {
      setNotificationsError(result.detail);
    }
    if (!silent) setNotificationsLoading(false);
  }, [notificationFilter, projectId]);

  useEffect(() => {
    let live = true;
    const refresh = () => {
      if (live && document.visibilityState !== 'hidden') void refreshNotifications(true);
    };
    void refreshNotifications(false);
    const timer = window.setInterval(refresh, 15_000);
    window.addEventListener('focus', refresh);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      live = false;
      window.clearInterval(timer);
      window.removeEventListener('focus', refresh);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [refreshNotifications]);

  useEffect(() => {
    setNotifications([]);
    setNotificationUnreadCount(0);
    setNotificationsOpen(false);
    setNotificationsLoading(false);
    setNotificationsError(null);
    setNotificationFilter('all');
  }, [projectId]);

  const openNotifications = useCallback(() => {
    setNotificationsOpen(true);
    void refreshNotifications(false);
  }, [refreshNotifications]);

  const markOneNotificationRead = useCallback(async (notificationId: string) => {
    const target = notifications.find(item => item.id === notificationId);
    if (!target || target.read) return;
    const requestProjectId = projectId;
    // A GET started before this mutation must not reinstall its pre-mutation list.
    notificationRequestSeq.current += 1;
    setNotifications(previous => previous.map(item => item.id === notificationId
      ? { ...item, read: true, read_at: item.read_at ?? new Date().toISOString() }
      : item));
    setNotificationUnreadCount(previous => Math.max(0, previous - 1));
    const result = await markNotificationRead(requestProjectId, notificationId);
    if (liveProjectId.current !== requestProjectId) return;
    if (result.kind !== 'ok') {
      setNotificationsError(result.kind === 'failed' ? result.detail : '需要登录后才能更新通知。');
      void refreshNotifications(true);
    }
  }, [notifications, projectId, refreshNotifications]);

  const markAllNotificationsReadAction = useCallback(async () => {
    const requestProjectId = projectId;
    notificationRequestSeq.current += 1;
    setNotifications(previous => previous.map(item => item.read
      ? item
      : { ...item, read: true, read_at: item.read_at ?? new Date().toISOString() }));
    setNotificationUnreadCount(0);
    const result = await markAllNotificationsRead(requestProjectId);
    if (liveProjectId.current !== requestProjectId) return;
    if (result.kind !== 'ok') {
      setNotificationsError(result.kind === 'failed' ? result.detail : '需要登录后才能更新通知。');
      void refreshNotifications(true);
    }
  }, [projectId, refreshNotifications]);

  const dismissOneNotification = useCallback(async (notificationId: string) => {
    const requestProjectId = projectId;
    const target = notifications.find(item => item.id === notificationId);
    notificationRequestSeq.current += 1;
    setNotifications(previous => previous.filter(item => item.id !== notificationId));
    if (target && !target.read) setNotificationUnreadCount(previous => Math.max(0, previous - 1));
    const result = await dismissNotification(requestProjectId, notificationId);
    if (liveProjectId.current !== requestProjectId) return;
    if (result.kind !== 'ok') {
      setNotificationsError(result.kind === 'failed' ? result.detail : '需要登录后才能更新通知。');
      void refreshNotifications(true);
    }
  }, [notifications, projectId, refreshNotifications]);

  const openNotification = (item: NotificationItem) => {
    if (!item.read) void markOneNotificationRead(item.id);
    setNotificationsOpen(false);
    const target = item.target;
    if (target.section === 'task' && typeof target.taskId === 'string' && target.taskId) {
      selectTask(target.taskId);
      return;
    }
    if (target.section === 'version') {
      openVersion(target.tab === 'proposals' ? 'proposals' : 'canon');
      return;
    }
    if (item.kind.startsWith('proposal')) {
      openVersion('proposals');
      return;
    }
    activateWorkspace('task');
  };

  useEffect(() => {
    const onNewShortcut = (event: KeyboardEvent) => {
      if (event.isComposing || event.altKey || event.shiftKey || !(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'n') return;
      if (document.querySelector('[role="dialog"], [role="alertdialog"]')) return;
      event.preventDefault();
      createTask();
    };
    window.addEventListener('keydown', onNewShortcut);
    return () => window.removeEventListener('keydown', onNewShortcut);
  }, [createTask]);

  const openStageRoom = useCallback(
    (groupId?: string) => {
      if (groupId !== undefined) setSelectedStageGroupId(groupId);
      activateWorkspace('stage');
    },
    [activateWorkspace],
  );

  const openGroupChatRoom = useCallback(
    (groupId?: string, create = false) => {
      if (create) {
        if (!requireProject()) return;
        setGroupChatCreateRequest(true);
        withMaterialGuard('switch-workspace', () => enterWorkspace('task'));
        return;
      }
      if (!groupId) return;
      setGroupChatCreateRequest(false);
      selectTask(groupChatTabId(groupId));
    },
    [enterWorkspace, requireProject, selectTask, withMaterialGuard],
  );

  const documentsTabActive = showDock && dockView === 'documents' && !dockStartPage && !settingsOpen && !versionOpen;
  const documentsFullscreen = showDock && !showTask && !settingsOpen && !versionOpen;
  const statusModeLabel = settingsOpen
    ? '设置'
    : versionOpen
      ? '版本管理'
      : documentsFullscreen
        ? '文稿'
        : WORKSPACE_SECTION_LABELS[workspaceSection] ?? '创作';

  return (
    <div
      ref={regionRef}
      data-resizing={dragging ? 'true' : 'false'}
      data-theme-frame={useFramePageSurface ? 'legacy-page' : 'theme-v2-canvas'}
      className="flex h-full min-h-0 gap-0 bg-canvas text-ink"
    >
      {/* 跳过导航（2026-11-22 审计 P2-3）：键盘作者原本要先过侧栏控件才到正文。
          只在获得焦点时可见，不占版面。 */}
      <a
        href="#workspace-main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-control focus:bg-surface focus:px-3 focus:py-2 focus:text-ui focus:text-ink focus:shadow-overlay focus:outline-none focus:ring-2 focus:ring-accent"
      >
        跳到正文
      </a>
      <AppLinkNotice notice={appLinkNotice} onClose={dismissAppLinkNotice} />
      {/* 窄窗口里展开对话列表是一层浮起来的抽屉；点遮罩收起。 */}
      {sidebarIsDrawer && showConversationColumn ? (
        <button
          type="button"
          aria-label="关闭任务侧栏"
          onClick={() => setSidebarCollapsed(true)}
          className="fixed inset-0 z-20 bg-scrim"
        />
      ) : null}

      {/* Primary Global Navigation Rail: single column on non-chat pages; left half of dual-rail on chat. */}
      {!focused ? (
        <AppNavRail
          brandName={config.name}
          projectName={projectName ?? config.name}
          compact={navRailCompact}
          workspaceSection={workspaceSection}
          settingsOpen={settingsOpen}
          versionOpen={versionOpen}
          versionDocked={showDock && dockView === 'version'}
          // 左侧「文稿」只在文稿工作区实际可见时选中：设置/版本管理打开或右侧 Dock 显示「开始」/分区页面时不算。
          documentsOpen={documentsTabActive}
          documentsOnlyPane={showDock && !showTask}
          hasDirtyNarrativeDraft={hasDirtyNarrativeDraft}
          attentionCount={attentionCount}
          pendingProposalsCount={pendingProposalsCount}
          notificationUnreadCount={notificationUnreadCount}
          notificationsOpen={notificationsOpen}
          documentCount={documentCount}
          pluginPages={pluginPages}
          account={account}
          accountLoading={accountLoading}
          onWorkspaceSelect={activateWorkspace}
          dockedSections={showDock && dockView !== 'documents' && dockView !== 'version' ? [dockView] : []}
          onHome={goHome}
          onOpenDocuments={openDocumentsFullscreen}
          onOpenVersion={() => openVersion()}
          onOpenNotifications={openNotifications}
          onOpenSettings={openSettings}
          onOpenProjectSwitcher={openProjectSwitcher}
          onQuickOpen={openQuickOpen}
          onToggleSidebar={() => setSidebarCollapsed(!sidebarCollapsed)}
          sidebarExpanded={!sidebarCollapsed}
          onAccountLogout={onAccountLogout}
          onAccountRelogin={onAccountRelogin}
          onAccountSwitch={onAccountSwitch}
          onAccountRecheck={onAccountRecheck}
        />
      ) : null}

      {/* Second-column Conversation Panel: shown EXCLUSIVELY on the 对话 surface. */}
      {showConversationColumn ? (
        <div
          data-rail-mode={sidebarIsDrawer ? 'drawer' : 'inline'}
          data-rail-side={rightSideRail ? 'right' : 'left'}
          data-rail-collapsed={sidebarCollapsed}
          className={
            sidebarIsDrawer
              ? 'fixed inset-y-0 left-12 z-30 w-[264px] max-w-[calc(100vw-3rem)] shadow-overlay'
              : 'w-[264px] shrink-0 overflow-hidden'
          }
        >
          <ConversationPanel
            projectId={projectId}
            projectName={projectName ?? config.name}
            tasks={tasks}
            taskCount={conversationCount}
            selectedTaskId={activeTabId}
            searchValue={searchValue}
            onSearchChange={onSearchChange}
            archive={archive}
            onArchiveChange={onArchiveChange}
            onSetTaskArchived={onSetTaskArchived}
            onDeleteTask={onDeleteTask ? handleDeleteTask : undefined}
            onSelectTask={selectTask}
            onNewTask={createTask}
            onOpenGroupChat={openGroupChatRoom}
            onOpenStage={openStageRoom}
            newTaskPending={newTaskPending}
            loading={tasksLoading}
            error={tasksError}
            onRetry={onRetryTasks}
            hasMore={hasMoreTasks}
            loadingMore={loadingMoreTasks}
            onLoadMore={onLoadMoreTasks}
          />
        </div>
      ) : null}

      <main id="workspace-main" tabIndex={-1} className="flex min-w-0 flex-1 flex-col bg-surface focus:outline-none">
        {quickNavigationError ? <p role="alert" className="shrink-0 px-3 py-2 text-ui text-red">{quickNavigationError}<Button size="xs" variant="quiet" onClick={openQuickOpen}>重新打开搜索</Button></p> : null}
        <div className="flex min-h-0 min-w-0 flex-1 gap-0">
        {dockSide === 'left' ? dockNode : null}
        {dockSide === 'left' ? separatorNode : null}

        {// 设置是一整块工作面，不是压在对话上的弹层：它占的是中栏那块地方，所以作者
          // 能边看文稿边改设置，也不会改了半截顺手把整层关掉。切换工作面时它只是被
          // 收起来（hidden + inert），实例与表单留在原地（B06 步骤 3）。
          settingsMountedFor === projectId ? (
          <div
            className={settingsOpen && !focused ? 'min-w-0 flex-1' : 'min-w-0 hidden'}
            hidden={!settingsOpen || focused}
            inert={!settingsOpen || focused}
            data-testid="settings-pane"
            ref={settingsRegionRef}
            tabIndex={-1}
          >
            <LazyFeatureRegion
              area="设置"
              onReturn={closeSettings}
            >
              <Suspense fallback={<LazyFeatureLoading area="设置" onReturn={closeSettings} />}>
                <InitialSettingsPage
                  projectId={projectId}
                  projectName={config.name}
                  onClose={closeSettings}
                  onSwitchProject={onSwitchProject}
                  onNavigateSection={(section) => {
                    closeSettings();
                    activateWorkspace(section);
                  }}
                  visible={settingsOpen}
                  onDirtyChange={setSettingsDirty}
                  discardToken={settingsDiscardToken}
                  ref={setSettingsPageRef}
                />
              </Suspense>
            </LazyFeatureRegion>
          </div>
        ) : null}
        {versionOpen ? (
          <div className="min-w-0 flex-1" data-testid="version-pane">
            <LazyFeatureRegion area="版本管理" onReturn={closeVersion}>
              <Suspense fallback={<LazyFeatureLoading area="版本管理" onReturn={closeVersion} />}>
                <InitialVersionWorkspace
                  projectId={projectId}
                  onClose={closeVersion}
                  onOpenBlueprint={openBlueprintAt}
                  onSelectTask={(id) => { closeVersion(); selectTask(id); }}
                  initialTab={versionTab}
                  initialProposalsView={versionProposalsView}
                  initialProposalId={versionTargetProposalId}
                  navigationToken={versionNavToken}
                  onContinueWorkflow={(prompt) => {
                    useAgentStore.getState().prefillComposer(prompt);
                    setCenterSurface('task');
                    setWorkspaceSection('task');
                  }}
                />
              </Suspense>
            </LazyFeatureRegion>
          </div>
        ) : null}
        {showTask && !settingsOpen && !versionOpen ? (
          <div
            className="flex min-w-0 flex-1 flex-col"
            style={
              mode === 'split' ? { maxWidth: conversationWidth(roomPx, dockWidthPx) } : undefined
            }
          >
            {returnWriting?.projectId === projectId && workspaceSection === 'story' ? <nav aria-label="查阅返回" className="flex shrink-0 items-center justify-between gap-2 px-3 py-2 text-ui text-ink-2"><span className="min-w-0 truncate">查阅资料 · 文稿已保留</span><Button size="sm" variant="quiet" aria-label="返回写作文稿" onClick={returnToWriting}>返回《{returnWriting.label}》</Button></nav> : null}
            <div className="min-h-0 flex-1">
            <AgentWorkspace
              config={config}
              projectId={projectId}
              projectName={projectName}
              authorName={authorName}
              sessionId={selectedSessionId}
              activeTabId={activeTabId}
              taskTitle={activeTitle}
              workspaceSection={workspaceSection}
              groupChatRoom={selectedGroupRoom}
              groupChatEvents={selectedGroupRoomId ? groupChatEvents[selectedGroupRoomId] ?? [] : []}
              groupChatReadState={selectedGroupRoomId ? groupChatReadState[selectedGroupRoomId] ?? 'loading' : 'ready'}
              onRefreshGroupChat={() => { void refreshSelectedGroupChat(); }}
              onGroupChatRoomChange={(room) => {
                setGroupChats(previous => ({ ...previous, [room.group_id]: room }));
                setTabTitleCache(previous => {
                  const key = groupChatTabId(room.group_id);
                  return previous[key] === room.title ? previous : { ...previous, [key]: room.title };
                });
              }}
              onGroupChatDeleted={(roomId) => {
                const tabId = groupChatTabId(roomId);
                setOpenTabIds(previous => {
                  const next = previous.filter(id => id !== tabId);
                  saveOpenTabs(projectId, next);
                  return next;
                });
                if (activeTabId === tabId) {
                  setSelectedGroupTabId(null);
                  if (selectedTaskId !== null) onSelectTask(null);
                  onHome?.();
                }
                setGroupChats(previous => {
                  const next = { ...previous };
                  delete next[roomId];
                  return next;
                });
              }}
              onDismissGroupChatCreate={() => setGroupChatCreateRequest(false)}
              onGroupChatCreated={(roomId) => {
                setGroupChatCreateRequest(false);
                selectTask(groupChatTabId(roomId));
              }}
              onOpenDocuments={openStartPage}
              onOpenWritingDocuments={openDocumentsFullscreen}
              documentsOpen={showDock}
              onCloseDocuments={closeDock}
              onSelectTask={selectTask}
              onOpenSettings={openSettings}
              onOpenVersion={openVersionDocked}
              onOpenNarrativeTarget={openNarrativeTarget}
              onOpenAppLink={handleOpenAppLink}
              onWorkspaceSelect={activateWorkspace}
              onNewTask={createTask}
              onChatWithAgent={(target) => {
                if (onChatWithAgent) onChatWithAgent(target);
                else createTask(target);
              }}
              tabs={openTabs}
              onCloseTab={closeSessionTab}
              onShowHome={goHome}
              browsedChapterId={browsedChapterId}
              selectedStageGroupId={selectedStageGroupId}
              groupChatCreateRequest={groupChatCreateRequest}
              onOpenStageGroup={openStageRoom}
              onOpenBlueprint={openChapterBlueprint}
              onOpenBlueprintBook={openBookBlueprint}
              onOpenGuideBlueprint={openGuideBlueprint}
              onRequireProject={requireProject}
            />
            </div>
          </div>
        ) : null}

        {dockSide === 'right' ? separatorNode : null}
        {dockSide === 'right' ? dockNode : null}
      </div>

      {/* 单栏时的切换条是**占位底栏**（Figma 203：346×44，居中一个 对话/文稿 分段），
          不再是浮在正文上的小药丸 —— F 线实测它压住输入区控制行（y958–984 vs y948–976）。 */}
      {mode === 'single-pane' && dockOpen && !focused && workspaceSection === 'task' && centerSurface === 'task' ? (
        <nav
          aria-label="工作面切换"
          className="flex h-11 shrink-0 items-center justify-center border-t border-line"
        >
          <SegmentedControl
            ariaLabel="工作面"
            options={['task', 'document'] as const}
            labels={{ task: '对话', document: '文稿' }}
            value={pane}
            onChange={(next) => (next === 'task' ? showTaskPane() : showDocumentPane())}
          />
        </nav>
      ) : null}
      {!focused ? (
        <WorkspaceStatusBar
          projectName={projectName ?? config.name}
          modeLabel={statusModeLabel}
          clientVersion={config.version}
          harnessVersion={config.harnessVersion}
        />
      ) : null}
      </main>

      {/* 设置里有未保存的改动、而作者要切项目：留在原地把选择摆出来（B06 步骤 3）。 */}
      {pendingSwitch ? (
        <div
          role="alertdialog"
          aria-label="设置里有未保存的改动"
          data-testid="settings-switch-prompt"
          className="fixed inset-x-0 bottom-4 z-30 mx-auto flex w-fit max-w-[46ch] flex-wrap items-center gap-2 rounded-control bg-surface p-3 text-ui shadow-card"
        >
          <span>设置里有未保存的改动：先保存，或者明确放弃后再切到另一个项目。</span>
          <Button
            size="xs"
            variant="quiet"
            onClick={() => {
              setPendingSwitch(null);
              // 「留在设置」= 把设置面重新显示出来，作者才有地方保存。
              openSettings();
            }}
          >
            留在设置
          </Button>
          <Button
            size="xs"
            variant="accent"
            onClick={() => {
              const next = pendingSwitch;
              setSettingsDiscardToken((token) => token + 1);
              setSettingsDirty(false);
              setPendingSwitch(null);
              initialSectionApplied.current = true;
              onSwitchProject?.(next);
            }}
          >
            放弃改动并切换
          </Button>
        </div>
      ) : null}

      {/* 项目切换器也是一个浮层（007）：换项目是换整个工作区，不是往正文里加一页。 */}
      {switcherOpen && onSwitchProject ? (
        <div
          role="presentation"
          data-testid="project-switcher-backdrop"
          className="fixed inset-0 z-40 flex items-start justify-center p-8"
        >
          <div className="w-full max-w-[560px]">
            <LazyFeatureRegion area="项目" onReturn={closeProjectSwitcher}>
              <Suspense fallback={<LazyFeatureLoading area="项目" onReturn={closeProjectSwitcher} />}>
                <InitialProjectSwitcher
                  currentProjectId={projectId}
                  onClose={closeProjectSwitcher}
                  onSwitched={(next: string) => {
                    closeProjectSwitcher();
                    requestProjectSwitch(next);
                  }}
                  onChanged={() => { onProjectsChanged?.(); setup.retry(); }}
                  onOpenSetup={() => { closeProjectSwitcher(); setup.open(); }}
                />
              </Suspense>
            </LazyFeatureRegion>
          </div>
        </div>
      ) : null}
      {quickOpenFor === projectId ? <LazyFeatureRegion area="搜索" onReturn={() => closeQuickOpen()}><Suspense fallback={<LazyFeatureLoading area="搜索" onReturn={() => closeQuickOpen()} />}><LazyQuickOpenDialog key={projectId} projectId={projectId} projectName={projectName ?? config.name} onClose={() => closeQuickOpen()} onChoose={chooseQuickOpen} /></Suspense></LazyFeatureRegion> : null}
      {setup.visible ? <LazyFeatureRegion area="初始化" onReturn={setup.dismiss}><Suspense fallback={<div role="dialog" aria-modal="true" aria-label="正在加载初始化设置" className="fixed inset-0 z-50 grid place-content-center bg-canvas/90 text-ui text-ink-2">正在准备初始化设置…<Button className="mt-3" onClick={setup.dismiss}>稍后设置</Button></div>}><LazyProjectSetupDialog key={setup.facts?.scope ?? `${config.workspaceRoot}:${projectId}`} setup={setup} projectId={projectId} workspaceRoot={config.workspaceRoot} onProjectsChanged={() => onProjectsChanged?.()} onOpenProject={requestProjectSwitch} /></Suspense></LazyFeatureRegion> : null}
      {notificationsOpen ? (
        <NotificationCenter
          side="left"
          notifications={notifications}
          unreadCount={notificationUnreadCount}
          loading={notificationsLoading}
          error={notificationsError}
          filter={notificationFilter}
          onFilterChange={setNotificationFilter}
          onClose={() => setNotificationsOpen(false)}
          onRefresh={() => { void refreshNotifications(false); }}
          onMarkAllRead={() => { void markAllNotificationsReadAction(); }}
          onMarkRead={(notificationId) => { void markOneNotificationRead(notificationId); }}
          onDismiss={(notificationId) => { void dismissOneNotification(notificationId); }}
          onOpenNotification={openNotification}
        />
      ) : null}
    </div>
  );
}
