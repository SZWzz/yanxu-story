import type { GuideBlueprintTarget } from '../features/creation-guidance/service';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { SidebarNav, type SidebarTask } from '../components/ui/SidebarNav';
import { fetchPlugins } from '../services/plugins';
import type { AccountView } from '../components/ui/AccountMenu';
import type { SidebarSessionActionResult } from '../components/ui/ConversationActions';
import { Button } from '../components/ui/Button';
import { AgentWorkspace } from './AgentWorkspace';
import { SegmentedControl } from '../components/ui/SegmentedControl';
import { useAgentStream } from '../features/agent/useAgentStream';
import { useLayoutStore } from '../state/layout';
import { useDocumentsStore } from '../state/documents';
import { useAgentStore } from '../state/agent';
import { useThemeStore } from '../state/theme';
import { useBlueprintStore } from '../features/blueprint/state';
import type { QuickOpenTarget } from './QuickOpenDialog';
import { writeWorkspaceLocation } from '../state/workspaceLocation';
import { LAYOUT, conversationWidth, dockTreeWidth, mainWidth } from '../domain/layout';
import { WORKSPACE_SECTION_LABELS, isPluginSection, pluginSection, type WorkspaceSection } from '../domain/workspace';
import type { ArchiveFilter } from '../services/agent';
import type { AppConfig } from '../services/config';
import { LazyFeatureLoading, LazyFeatureRegion } from './LazyFeatureRegion';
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
  onSelectTask: (taskId: string) => void;
  onNewTask: () => void;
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
  const [versionTab, setVersionTab] = useState<'canon' | 'prose' | 'blueprint' | 'proposals'>('canon');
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
    if (layout.sidebarIsDrawer) setSidebarCollapsed(true);
  }

  const setup = useProjectSetup(projectId, config.workspaceRoot, !hasConfiguredProjects);
  const requireProject = useCallback(() => {
    if (projectConfigured || (setup.facts?.exists && !setup.facts.is_implicit)) return true;
    setup.open();
    return false;
  }, [projectConfigured, setup.facts, setup.open]);

  function openVersion(tab: 'canon' | 'prose' | 'blueprint' | 'proposals' = 'canon') {
    onAuthorNavigate?.();
    navigationEpoch.current += 1;
    const layout = useLayoutStore.getState();
    if (layout.mode === 'maximized') toggleDockMaximized();
    // 版本管理是一整块工作面：文稿栏留在旁边只会把 340px 列表 + 详情压到不可用
    // （1280 实测详情列 68px）。草稿与撤销历史都在，重新点「文稿」即可回来。
    if (useLayoutStore.getState().dockOpen) closeDock();
    if (useLayoutStore.getState().mode === 'single-pane') showTaskPane();
    setVersionTab(tab);
    setCenterSurface('version');
    if (layout.sidebarIsDrawer) setSidebarCollapsed(true);
  }

  function closeVersion() {
    setCenterSurface((current) => (current === 'version' ? 'task' : current));
  }

  /** 版本页的「以此提案编辑」：关掉版本页，切到蓝图工作区并落到那一章。 */
  function openBlueprintAt(scopeKey: string) {
    setCenterSurface('task');
    setWorkspaceSection('blueprint');
    const store = useBlueprintStore.getState();
    // 已经停在这一章就不用重读：重读会让编辑器按服务端基线再 seed 一次，
    // 把刚交过去的提案副本盖掉。
    if (store.projectId !== projectId || store.scopeKey !== scopeKey || !store.current) {
      void store.selectScope(projectId, scopeKey);
    }
  }

  function closeSettings() {
    setCenterSurface((current) => (current === 'settings' ? 'task' : current));
    // Collapsing the mobile drawer replaces its expanded navigation buttons.
    const opener = settingsOpener.current;
    if (opener?.isConnected) opener.focus();
    else regionRef.current?.querySelector<HTMLButtonElement>('aside[aria-label="项目与创作任务"] button[aria-label="设置"]')?.focus();
    settingsOpener.current = null;
  }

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

  const activateWorkspace = useCallback(
    (section: WorkspaceSection) => {
      withMaterialGuard('switch-workspace', () => enterWorkspace(section));
    },
    [enterWorkspace, withMaterialGuard],
  );

  const openDocumentsFullscreen = useCallback(() => {
    if (!requireProject()) return;
    withMaterialGuard('switch-workspace', () => {
      navigationEpoch.current += 1;
      onAuthorNavigate?.();
      // 「项目内容 → 文稿」是一个完整工作面；会话/蓝图里的就近入口仍用 openDock 保留并排阅读。
      initialSectionApplied.current = true;
      setCenterSurface('task');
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
        onSelectTask(taskId);
        enterWorkspace('task');
      });
    },
    [enterWorkspace, onSelectTask, setSidebarCollapsed, withMaterialGuard],
  );

  const createTask = useCallback(() => {
    if (!requireProject()) return;
    withMaterialGuard('switch-workspace', () => {
      enterWorkspace('task');
      onNewTask();
    });
  }, [enterWorkspace, onNewTask, withMaterialGuard, requireProject]);

  const goHome = useCallback(() => {
    withMaterialGuard('switch-workspace', () => {
      enterWorkspace('task');
      onHome?.();
    });
  }, [enterWorkspace, onHome, withMaterialGuard]);

  // The connection is owned here rather than inside the conversation pane: maximising
  // the document workspace unmounts that pane, and an author who is reading a file
  // mid-turn must not lose the stream they are waiting on.
  useAgentStream(projectId, selectedTaskId);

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

  const selected = tasks.find((task) => task.id === selectedTaskId) ?? null;

  /**
   * 标签页标题跟着当前工作面走（2026-11-22 审计 P2-9）。
   *
   * 原来 `document.title` 从不更新：开着某一章时标签页还是应用名，多标签的作者
   * 分不清哪个窗口是哪一章。格式 `任务 · 作品 · 应用名`，缺哪段就省哪段。
   */
  useEffect(() => {
    const parts = [
      selected?.title?.trim() || null,
      // `task` 是默认面，标题里不重复写「任务」；其余面带上名字，
      // 否则多标签的作者分不清哪个窗口是图谱、哪个是蓝图。
      workspaceSection === 'task' ? null : WORKSPACE_SECTION_LABELS[workspaceSection],
      projectName?.trim() || null,
      config.name,
    ].filter((part): part is string => Boolean(part));
    const next = parts.join(' · ');
    if (document.title !== next) document.title = next;
  }, [selected?.title, workspaceSection, projectName, config.name]);
  // The panes divide what is left after the rail, not the whole window — and a rail that
  // floats as a drawer takes nothing at all.
  const roomPx = mainWidth(viewportWidth, sidebarCollapsed || sidebarIsDrawer);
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
      className={showDock ? 'min-w-0 shrink-0' : 'hidden'}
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
    </div>
  ) : null;

  return (
    <div
      ref={regionRef}
      data-resizing={dragging ? 'true' : 'false'}
      data-theme-frame={useFramePageSurface ? 'legacy-page' : 'theme-v2-canvas'}
      className={`flex h-full min-h-0 gap-2 p-2 text-ink ${useFramePageSurface ? 'bg-frame-page' : 'bg-canvas-v2'}`}
    >
      {/* 跳过导航（2026-11-22 审计 P2-3）：键盘作者原本要先过 15 个侧栏控件才到正文。
          只在获得焦点时可见，不占版面。 */}
      <a
        href="#workspace-main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-control focus:bg-surface focus:px-3 focus:py-2 focus:text-ui focus:text-ink focus:shadow-overlay focus:outline-none focus:ring-2 focus:ring-accent"
      >
        跳到正文
      </a>
      {/* 窄窗口里展开侧栏是一层浮起来的抽屉：240px 栏 + 360px 正文放不下 390px 的窗口
          （F01 量到那一档本来就有 6px 页面级横溢）。点遮罩收起，作者永远有一条出路。 */}
      {sidebarIsDrawer && !focused ? (
        <button
          type="button"
          aria-label="关闭任务侧栏"
          onClick={() => setSidebarCollapsed(true)}
          className="fixed inset-0 z-20 bg-scrim"
        />
      ) : null}
      <div
        hidden={focused}
        inert={focused}
        data-rail-mode={sidebarIsDrawer ? 'drawer' : 'inline'}
        data-rail-side={rightSideRail ? 'right' : 'left'}
        data-rail-collapsed={sidebarCollapsed}
        // The rail keeps one palette even when the active workspace changes frame family.
        data-theme-frame="theme-v2-canvas"
        className={
          focused ? 'hidden' : sidebarIsDrawer
            ? 'fixed inset-y-0 left-0 z-30 w-60 shadow-overlay'
            : `shrink-0 overflow-hidden rounded-window bg-page shadow-card transition-[width] duration-[220ms] ease-[cubic-bezier(0.23,1,0.32,1)] ${rightSideRail ? 'order-last ' : ''}${sidebarCollapsed ? 'w-9' : 'w-60'}`
        }
      >
        <SidebarNav
          account={account}
          accountLoading={accountLoading}
          onAccountLogout={onAccountLogout}
          onAccountRelogin={onAccountRelogin}
          onAccountSwitch={onAccountSwitch}
          onAccountRecheck={onAccountRecheck}
          projectName={projectName ?? config.name}
          tasks={tasks}
          selectedTaskId={selectedTaskId}
          collapsed={sidebarCollapsed}
          workspaceSection={workspaceSection}
          pluginPages={pluginPages}
          onWorkspaceSelect={activateWorkspace}
          onCollapsedChange={setSidebarCollapsed}
          onSelectTask={selectTask}
          onNewTask={createTask}
          onHome={goHome}
          newTaskPending={newTaskPending}
          onOpenDocuments={openDocumentsFullscreen}
          onOpenSettings={openSettings}
          settingsOpen={settingsOpen}
          onOpenVersion={() => openVersion()}
          versionOpen={versionOpen}
          documentsOpen={showDock}
          documentsOnlyPane={showDock && !showTask}
          onOpenProjectSwitcher={openProjectSwitcher}
          onQuickOpen={openQuickOpen}
          taskCount={conversationCount}
          documentCount={documentCount}
          searchValue={searchValue}
          onSearchChange={onSearchChange}
          archive={archive}
          onArchiveChange={onArchiveChange}
          onSetTaskArchived={onSetTaskArchived}
          onDeleteTask={onDeleteTask}
          loading={tasksLoading}
          error={tasksError}
          onRetry={onRetryTasks}
          hasMore={hasMoreTasks}
          loadingMore={loadingMoreTasks}
          onLoadMore={onLoadMoreTasks}
        />
      </div>

      <main id="workspace-main" tabIndex={-1} className="flex min-w-0 flex-1 flex-col focus:outline-none">
        {quickNavigationError ? <p role="alert" className="shrink-0 px-3 py-2 text-ui text-red">{quickNavigationError}<Button size="xs" variant="quiet" onClick={openQuickOpen}>重新打开搜索</Button></p> : null}
        <div className="flex min-h-0 min-w-0 flex-1 gap-2">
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
                  initialTab={versionTab}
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
              sessionId={selectedTaskId}
              taskTitle={selected?.title ?? null}
              workspaceSection={workspaceSection}
              onOpenDocuments={openDock}
              onOpenWritingDocuments={openDocumentsFullscreen}
              onSelectTask={onSelectTask}
              onOpenSettings={openSettings}
              onOpenVersion={() => openVersion()}
              onWorkspaceSelect={activateWorkspace}
              onNewTask={createTask}
              browsedChapterId={browsedChapterId}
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
      {mode === 'single-pane' && dockOpen && !focused ? (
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
    </div>
  );
}
