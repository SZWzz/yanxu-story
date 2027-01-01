import { authorErrorDetail } from '../lib/authorLabels';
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
import { useChildInspectorStore } from '../state/childInspector';
import { useDraftReviewStore } from '../state/draftReview';
import { DockComparison } from './DockComparison';
import { DockSeparator } from './DockSeparator';
import { useDockPages } from './useDockPages';
import { useChildDock } from './useChildDock';
import { AgentWorkspace } from './AgentWorkspace';
import { SegmentedControl } from '../components/ui/SegmentedControl';
import { useAgentStream } from '../features/agent/useAgentStream';
import { useOpenChapterTask } from '../features/agent/chapterTask';
import { usePlotNavigation } from '../features/plotNavigation';
import { groupChatTabId } from '../domain/groupChat';
import { useProjectSessionTabs } from './useProjectSessionTabs';
import { useLayoutStore } from '../state/layout';
import { ChapterActions } from '../features/chapters/ChapterActions';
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
import { DockedSectionPanel, dockSectionLabel, isConversationPanel, isDockable, type DockSection, type DockView } from './DockedSectionPanel';
import { useProjectNavigationGuard } from './useProjectNavigationGuard';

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
  const [connectionRequest, setConnectionRequest] = useState(0);
  const [workspaceSection, setWorkspaceSection] = useState<WorkspaceSection>('task');
  const [selectedStageGroupId, setSelectedStageGroupId] = useState<string | null>(null);
  const [groupChatCreateRequest, setGroupChatCreateRequest] = useState(false);
  const {
    dockPanels, setDockPanels, dockView, setDockView, dockStartPage, setDockStartPage,
    dockStartOpen, setDockStartOpen, dockDocumentsOpen, setDockDocumentsOpen,
  } = useDockPages(config.workspaceRoot, projectId);
  useEffect(() => {
    setSelectedStageGroupId(null);
    setGroupChatCreateRequest(false);
  }, [projectId]);
  const {
    activeTabId, selectedSessionId, selectedGroupRoomId, openTabs, activeTitle, selectSessionTab,
    setGroupTabId, closeSessionTab, handleDeleteTask, selectedGroupRoom, groupChatEvents,
    groupChatReadState, refreshSelectedGroupChat, onGroupChatRoomChange, onGroupChatDeleted,
  } = useProjectSessionTabs({ projectId, tasks, selectedTaskId, onSelectTask, onHome, onDeleteTask });
  const [pendingProposalsCount, setPendingProposalsCount] = useState(0);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [notificationUnreadCount, setNotificationUnreadCount] = useState(0);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [notificationsLoading, setNotificationsLoading] = useState(false);
  const [notificationsError, setNotificationsError] = useState<string | null>(null);
  const [notificationFilter, setNotificationFilter] = useState<NotificationFilter>('all');
  const notificationRequestSeq = useRef(0);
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

  function openModelSettings() {
    setConnectionRequest(request => request + 1);
    openSettings();
  }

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
  const { facts: setupFacts, open: openSetup } = setup;
  const requireProject = useCallback(() => {
    if (projectConfigured || (setupFacts?.exists && !setupFacts.is_implicit)) return true;
    openSetup();
    return false;
  }, [projectConfigured, setupFacts, openSetup]);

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

  const closeSettings = useCallback(() => {
    setCenterSurface((current) => (current === 'settings' ? 'task' : current));
    restoreSidebarAfterFullscreen();
    restoreSettingsFocusPending.current = true;
  }, [restoreSidebarAfterFullscreen]);

  useEffect(() => {
    if (settingsOpen || !restoreSettingsFocusPending.current) return;
    restoreSettingsFocusPending.current = false;
    const opener = settingsOpener.current;
    settingsOpener.current = null;
    if (opener?.isConnected) opener.focus();
    else regionRef.current?.querySelector<HTMLButtonElement>('aside[aria-label="全局导航"] button[aria-label="设置"]')?.focus();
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
  }, [settingsOpen, closeSettings]);

  // 换项目就是换一份工作区：旧项目的脏标记与挂载点不能跟过去。
  useEffect(() => {
    setFocusProject(null);
    setSettingsMountedFor(null);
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

  const liveProjectId = useRef(projectId);
  liveProjectId.current = projectId;
  const switchProject = useCallback((next: string) => {
    // 明确换作品也属于作者导航；首次无位置提示时从这里开始保存位置。
    initialSectionApplied.current = true;
    onSwitchProject?.(next);
  }, [onSwitchProject]);
  const {
    withMaterialGuard, requestProjectSwitch, pendingSwitch, settingsDiscardToken,
    setSettingsDirty, discardSettingsAndSwitch, cancelSwitch,
  } = useProjectNavigationGuard(projectId, switchProject);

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
    [closeDock, onAuthorNavigate, restoreSidebarAfterFullscreen, setSidebarCollapsed, showTaskPane, toggleDockMaximized],
  );

  // The rail can be clicked before either project read finishes. Remember
  // only a navigation target, never a task creation or a submission.
  const pendingDock = useRef<{ view: DockView; projectId: string; root: string; epoch: number; inDock?: boolean } | null>(null);
  const awaitingProject = !projectConfigured && setupFacts === null && setup.error === null;
  const openInDock = useCallback(
    (view: DockView, { resumed, inDock }: { resumed?: boolean; inDock?: boolean } = {}) => {
      if (awaitingProject) {
        // Cancel automatic location restoration as soon as the author chooses a destination.
        onAuthorNavigate?.();
        pendingDock.current = { view, inDock, projectId, root: config.workspaceRoot, epoch: ++navigationEpoch.current };
        return;
      }
      if (!requireProject()) return;
      const open = () => {
        if (!resumed) onAuthorNavigate?.();
        navigationEpoch.current += 1;
        initialSectionApplied.current = true;
        // The rail's manuscript button opens the full workspace. Other pages
        // stay docked next to the conversation.
        if (view === 'documents') {
          setCenterSurface('task');
          setDockDocumentsOpen(true);
          setDockStartPage(false);
        } else {
          setFocusProject(null);
          setDockPanels(current => current.includes(view) ? current : [...current, view]);
        }
        setDockView(view);
        openDock();
        const layout = useLayoutStore.getState();
        if (!inDock && layout.dockMaximized !== (view === 'documents')) toggleDockMaximized();
        if (view !== 'documents') showDocumentPane();
        if (layout.sidebarIsDrawer) setSidebarCollapsed(true);
      };
      if (view === 'documents') withMaterialGuard('switch-workspace', open);
      else open();
    },
    [setDockDocumentsOpen, setDockPanels, setDockStartPage, setDockView, awaitingProject, config.workspaceRoot, onAuthorNavigate, openDock, projectId, requireProject,
      setSidebarCollapsed, showDocumentPane, toggleDockMaximized, withMaterialGuard],
  );
  useEffect(() => {
    const pending = pendingDock.current;
    if (!pending || awaitingProject) return;
    pendingDock.current = null;
    if (pending.projectId !== projectId || pending.root !== config.workspaceRoot ||
        pending.epoch !== navigationEpoch.current || setup.visible) return;
    openInDock(pending.view, { resumed: true, inDock: pending.inDock });
  }, [awaitingProject, config.workspaceRoot, openInDock, projectId, setup.visible]);

  /** 从标签栏或开始页切换页面时保留作者选择的大小和对照布局。 */
  const openDockPage = useCallback(
    (section: DockSection, face?: 'threads' | 'entities') => {
      const open = () => openInDock(section, { inDock: true });
      if (section !== 'story' || !face) return open();
      const epoch = ++navigationEpoch.current;
      const current = () => liveProjectId.current === projectId && navigationEpoch.current === epoch;
      void import('../state/story').then(
        ({ useStoryStore }) => {
          if (!current()) return;
          useStoryStore.getState().setFace(face);
          open();
        },
        () => { if (current()) open(); },
      );
    },
    [openInDock, projectId],
  );

  /** 右侧顶部按钮：打开右侧坞的「开始」页。 */
  const openStartPage = useCallback(() => {
    navigationEpoch.current += 1;
    setDockStartOpen(true);
    setDockView('documents');
    setDockStartPage(true);
    openDock();
    showDocumentPane();
  }, [setDockStartOpen, setDockStartPage, setDockView, openDock, showDocumentPane]);

  /** 原本文稿工作区：左侧导航、开始页的「文稿」入口、坞内页面打开文稿都走这里。 */
  const openDocumentsDock = useCallback(() => {
    navigationEpoch.current += 1;
    setDockDocumentsOpen(true);
    setDockView('documents');
    setDockStartPage(false);
    openDock();
    // Keep the author's choice when the window becomes single-pane just after this click.
    showDocumentPane();
  }, [setDockDocumentsOpen, setDockStartPage, setDockView, openDock, showDocumentPane]);

  /** 关闭顶层「文稿」标签：只移除标签，不收起右侧 Dock；当前正停在文稿页时回到开始页。 */
  const closeDocumentsTab = useCallback(() => {
    setDockDocumentsOpen(false);
    const activeDocumentId = useDocumentsStore.getState().activeDocumentId;
    const documentsTabActive = dockView === 'documents' && !dockStartPage && !activeDocumentId;
    if (!documentsTabActive) return;
    setDockStartOpen(true);
    setDockStartPage(true);
  }, [setDockDocumentsOpen, setDockStartOpen, setDockStartPage, dockView, dockStartPage]);

  const closeDockPanel = useCallback(
    (section: DockSection) => {
      if (section === 'child') {
        useChildInspectorStore.getState().closeChild();
        return;
      }
      if (section === 'draft') {
        useDraftReviewStore.getState().closeDraft();
        return;
      }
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
    [setDockPanels, setDockStartOpen, setDockStartPage, setDockView, withMaterialGuard, dockView, dockDocumentsOpen, dockStartPage],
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
    [setDockPanels, setDockStartOpen, setDockStartPage, setDockView, enterWorkspace, withMaterialGuard, dockView, dockDocumentsOpen, dockStartPage],
  );

  const {
    versionTab, versionProposalsView, versionTargetProposalId, versionNavToken,
    setVersionTab, setVersionProposalsView, setVersionTargetProposalId, setVersionNavToken,
    openVersion, closeVersion, popOutDockPanel,
  } = useVersionNavigation({
    versionOpen, navigationEpoch, dockView, dockDocumentsOpen, dockStartPage, setDockPanels, setDockView, setDockStartOpen, setDockStartPage, setCenterSurface, onAuthorNavigate, closeDock, showTaskPane, toggleDockMaximized, collapseSidebarForFullscreen, restoreSidebarAfterFullscreen, activateWorkspace,
  });

  const openDocumentsFullscreen = useCallback(() => openInDock('documents'), [openInDock]);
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
        documents.requestOpenPath(target.path, undefined, projectId);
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
  }, [setDockDocumentsOpen, setDockStartPage, setDockView, returnWriting, projectId, withMaterialGuard, openDock, toggleDockMaximized, showDocumentPane]);

  const openGuideBlueprint = useCallback((target: GuideBlueprintTarget) => {
    withMaterialGuard('switch-workspace', () => {
      const store = useBlueprintStore.getState();
      store.requestNavigation(projectId, target.scopeKey, 'plan');
      void store.loadCurrent(projectId, target.scopeKey);
      if (target.draftId) store.requestReview(projectId, target.scopeKey, target.draftId);
      enterWorkspace('blueprint');
    });
  }, [projectId, withMaterialGuard, enterWorkspace]);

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

  const { openChapterTask, openBookTask, continueChapter, chapterTaskNotice, dismissChapterTaskNotice } = useOpenChapterTask({
    projectId, activeTabId, navigationEpoch, requireProject, withMaterialGuard, selectSessionTab, enterWorkspace, openInDock,
  });
  const discussChapter = (chapterId: string, title: string) =>
    openChapterTask({ chapterId, title, text: `讨论《${title}》：`, readOnly: true });
  const reviewChapter = (chapterId: string, savedRevisionId: string | null, title: string) =>
    openChapterTask({ chapterId, title, readOnly: true,
      text: `请审阅《${title}》已保存的正文${savedRevisionId ? `（保存版本 ${savedRevisionId}）` : ''}。` +
        '只看这个版本，不含未保存的修改。请给出建议，不改正文，也不采用任何候选。',
    });

  const selectTask = useCallback(
    (taskId: string, onSelected?: () => void) => {
      // 先收起窄屏抽屉，再走材质保护：保护若弹出确认/异步等待，收起仍然立即生效，
      // 390px 下正文不会等确认期间被 240px 栏挤到 126px。
      if (typeof window !== 'undefined' && window.innerWidth < 1280) {
        setSidebarCollapsed(true);
      }
      withMaterialGuard('switch-workspace', () => {
        selectSessionTab(taskId);
        enterWorkspace('task');
        if (typeof onSelected === 'function') onSelected();
      });
    },
    [enterWorkspace, selectSessionTab, setSidebarCollapsed, withMaterialGuard],
  );

  const { openVersionDocked, openBlueprintDockedScope, handleOpenAppLink, appLinkNotice, dismissAppLinkNotice } = useAppLinkNavigation({
    projectId, navigationEpoch, sessionId: selectedSessionId, tasks, workspaceSection, openInDock, setCenterSurface, setWorkspaceSection, requireProject, withMaterialGuard, selectTask, setVersionTab, setVersionProposalsView, setVersionTargetProposalId, setVersionNavToken,
  });

  const createTask = useCallback((targetAgent?: { agentId: string; name: string; roleKind?: string } | null) => {
    if (!requireProject()) return;
    withMaterialGuard('switch-workspace', () => {
      setGroupTabId(null);
      setGroupChatCreateRequest(false);
      enterWorkspace('task');
      onNewTask(targetAgent);
    });
  }, [enterWorkspace, onNewTask, withMaterialGuard, requireProject, setGroupTabId]);

  const goHome = useCallback(() => {
    withMaterialGuard('switch-workspace', () => {
      setGroupTabId(null);
      enterWorkspace('task');
      onHome?.();
    });
  }, [enterWorkspace, onHome, withMaterialGuard, setGroupTabId]);

  // The connection is owned here rather than inside the conversation pane: maximising
  // the document workspace unmounts that pane, and an author who is reading a file
  // mid-turn must not lose the stream they are waiting on.
  useAgentStream(projectId, selectedSessionId);
  const plotRequest = usePlotNavigation(s => s.request);
  useEffect(() => {
    if (!plotRequest) return;
    usePlotNavigation.getState().consume();
    if (plotRequest.projectId !== projectId || plotRequest.sessionId !== selectedTaskId || selectedGroupRoomId) return;
    handleOpenAppLink({ kind: 'plot', chapterId: plotRequest.chapterId, graphId: plotRequest.graphId });
  }, [plotRequest, projectId, selectedTaskId, selectedGroupRoomId, handleOpenAppLink]);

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
  const panels = useChildDock(projectId, selectedSessionId, showDock, dockView, dockPanels, setDockView);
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

  const documentsFullscreen = showDock && !showTask;
  const statusModeLabel = settingsOpen ? '设置'
    : versionOpen ? '版本管理'
    : documentsFullscreen ? (dockView === 'documents' ? '文稿' : dockSectionLabel(dockView, pluginPages))
    : workspaceSection === 'task' ? WORKSPACE_SECTION_LABELS.task : dockSectionLabel(workspaceSection, pluginPages);
  const surfaceTitle = showTask && centerSurface === 'task' && workspaceSection === 'task'
    ? activeTitle?.trim() : statusModeLabel;
  useEffect(() => {
    const parts = [
      surfaceTitle,
      projectName?.trim() || null,
      config.name,
    ].filter((part): part is string => Boolean(part));
    const next = parts.join(' · ');
    if (document.title !== next) document.title = next;
  }, [surfaceTitle, projectName, config.name]);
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
      ? '文稿已放大。返回任务后可调整文稿栏的位置。'
      : mode === 'single-pane'
        ? '这一屏只显示一栏（窗口太窄），停靠方向等窗口放宽后再改。'
        : null;

  const separatorNode = showSeparator ? (
    <DockSeparator regionRef={regionRef} maxDock={maxDock} setDragging={setDragging} />
  ) : null;

  const keepWritingMounted = returnWriting?.projectId === projectId && dockOpen;
  // Keep pending draft revisions when the author switches tabs or returns to chat on narrow screens.
  const dockNode = showDock || keepWritingMounted || panels.includes('draft') ? (
    <div
      key="document-dock"
      hidden={!showDock}
      inert={!showDock}
      className={showDock ? 'flex min-w-0 shrink-0 flex-col' : 'hidden'}
      style={{ width: !focused && mode === 'split' ? dockWidthPx : '100%' }}
    >
      <DockComparison key={JSON.stringify([config.workspaceRoot, projectId])} workspaceRoot={config.workspaceRoot} projectId={projectId} focused={focused}>
        <LazyFeatureRegion area="文稿" onReturn={closeDock}>
          <Suspense fallback={isConversationPanel(dockView)
            ? <div aria-hidden className="h-10 shrink-0 border-b border-line-soft bg-surface" />
            : <LazyFeatureLoading area="文稿" onReturn={closeDock} />}>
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
              onOpenChapterWorkflow={chapterId => handleOpenAppLink({ kind: 'blueprint-chapter', chapterId, tab: 'workflow' })}
              onOpenChapterPlot={chapterId => handleOpenAppLink({ kind: 'plot', chapterId })}
              onOpenStoryTarget={openStoryTarget}
              workspaceRoot={config.workspaceRoot}
              onOpenAppLink={handleOpenAppLink}
              onOpenSection={openDockPage}
              onOpenDockSection={openDockPage}
              showStartPage={dockStartPage}
              startTabOpen={dockStartOpen || dockStartPage}
              documentsTabOpen={dockDocumentsOpen ?? (!dockStartPage && (dockView === 'documents' || isConversationPanel(dockView)))}
              onOpenDocumentsWorkspace={openDocumentsDock}
              dockPanels={panels}
              dockView={dockView}
              onSelectDockView={(view) => {
                navigationEpoch.current += 1;
                showDocumentPane();
                setDockView(view);
                // 坞顶的「文稿」标签是原本文稿工作区；开始页只由右侧顶部按钮进入。
                if (view === 'documents') {
                  setDockStartPage(false);
                }
              }}
              onSelectDocumentsTab={openDocumentsDock}
              onShowStartPage={openStartPage}
              onCloseDocumentsTab={closeDocumentsTab}
              onCloseDockPanel={closeDockPanel}
              onPopOutDockPanel={isConversationPanel(dockView) || dockView === 'context' ? undefined : popOutDockPanel}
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
        {panels.map((section) => section === 'child' && (!showDock || dockView !== section) ? null : (
          <div key={section} className={dockView === section ? 'flex min-h-0 flex-1 flex-col' : 'hidden'} hidden={dockView !== section} inert={dockView !== section}>
            <DockedSectionPanel
              section={section}
              visible={showDock && dockView === section}
              projectId={projectId}
              projectName={projectName ?? config.name}
              sessionId={selectedSessionId}
              groupChatActive={Boolean(selectedGroupRoomId)}
              stageGroupId={selectedStageGroupId}
              onOpenAppLink={handleOpenAppLink}
              onSelectSection={openDockPage}
              onOpenChat={() => activateWorkspace('task')}
              onOpenDocument={openDocumentsDock}
              onOpenDocuments={openDocumentsDock}
              onOpenSettings={openModelSettings}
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
      </DockComparison>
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
      setNotificationsError(authorErrorDetail(result.detail));
    }
    // A background refresh can supersede the foreground read that set loading.
    setNotificationsLoading(false);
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

  const invalidateNotificationList = useCallback(() => {
    // An older GET must neither reinstall the pre-mutation list nor leave
    // its loading indicator behind when the last visible item is removed.
    notificationRequestSeq.current += 1;
    setNotificationsLoading(false);
  }, []);

  const markOneNotificationRead = useCallback(async (notificationId: string) => {
    const target = notifications.find(item => item.id === notificationId);
    if (!target || target.read) return;
    const requestProjectId = projectId;
    invalidateNotificationList();
    setNotifications(previous => previous.map(item => item.id === notificationId
      ? { ...item, read: true, read_at: item.read_at ?? new Date().toISOString() }
      : item));
    setNotificationUnreadCount(previous => Math.max(0, previous - 1));
    const result = await markNotificationRead(requestProjectId, notificationId);
    if (liveProjectId.current !== requestProjectId) return;
    if (result.kind !== 'ok') {
      setNotificationsError(result.kind === 'failed' ? authorErrorDetail(result.detail) : '需要登录后才能更新通知。');
      void refreshNotifications(true);
    }
  }, [notifications, projectId, refreshNotifications, invalidateNotificationList]);

  const markAllNotificationsReadAction = useCallback(async () => {
    const requestProjectId = projectId;
    invalidateNotificationList();
    setNotifications(previous => previous.map(item => item.read
      ? item
      : { ...item, read: true, read_at: item.read_at ?? new Date().toISOString() }));
    setNotificationUnreadCount(0);
    const result = await markAllNotificationsRead(requestProjectId);
    if (liveProjectId.current !== requestProjectId) return;
    if (result.kind !== 'ok') {
      setNotificationsError(result.kind === 'failed' ? authorErrorDetail(result.detail) : '需要登录后才能更新通知。');
      void refreshNotifications(true);
    }
  }, [projectId, refreshNotifications, invalidateNotificationList]);

  const dismissOneNotification = useCallback(async (notificationId: string) => {
    const requestProjectId = projectId;
    const target = notifications.find(item => item.id === notificationId);
    invalidateNotificationList();
    setNotifications(previous => previous.filter(item => item.id !== notificationId));
    if (target && !target.read) setNotificationUnreadCount(previous => Math.max(0, previous - 1));
    const result = await dismissNotification(requestProjectId, notificationId);
    if (liveProjectId.current !== requestProjectId) return;
    if (result.kind !== 'ok') {
      setNotificationsError(result.kind === 'failed' ? authorErrorDetail(result.detail) : '需要登录后才能更新通知。');
      void refreshNotifications(true);
    }
  }, [notifications, projectId, refreshNotifications, invalidateNotificationList]);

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

  return (
    <ChapterActions.Provider value={{
      projectId, sessionId: selectedSessionId, task: openChapterTask, openBookTask, continueChapter, home: goHome,
      open: handleOpenAppLink,
      workflow: (chapterId, stage) => handleOpenAppLink({ kind: 'blueprint-chapter', chapterId, tab: 'workflow', stage }),
      document: path => withMaterialGuard('switch-workspace', () => {
        if (liveProjectId.current !== projectId) return;
        useDocumentsStore.getState().requestOpenPath(path, undefined, projectId);
        openDocumentsFullscreen();
      }),
    }}>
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
      <AppLinkNotice notice={chapterTaskNotice} onClose={dismissChapterTaskNotice} />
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
          dockedSections={showDock && dockView !== 'documents' && dockView !== 'version' && dockView !== 'context' && !isConversationPanel(dockView) ? [dockView] : []}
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
          id="conversation-column"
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
                  projectName={projectName ?? config.name}
                  connectionRequest={connectionRequest}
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
              groupChatEvents={groupChatEvents}
              groupChatReadState={groupChatReadState}
              onRefreshGroupChat={() => { void refreshSelectedGroupChat(); }}
              onGroupChatRoomChange={onGroupChatRoomChange}
              onGroupChatDeleted={onGroupChatDeleted}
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
              onOpenSettings={openModelSettings}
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
            labels={{ task: '对话', document: isConversationPanel(dockView) ? dockSectionLabel(dockView) : '文稿' }}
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
              cancelSwitch();
              // 「留在设置」= 把设置面重新显示出来，作者才有地方保存。
              openSettings();
            }}
          >
            留在设置
          </Button>
          <Button
            size="xs"
            variant="accent"
            onClick={discardSettingsAndSwitch}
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
    </ChapterActions.Provider>
  );
}
