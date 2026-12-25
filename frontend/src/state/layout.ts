import { create } from 'zustand';
import {
  LAYOUT,
  canSplit,
  clampDockWidth,
  defaultDockWidth,
  mainWidth,
  shouldAutoCollapseSidebar,
} from '../domain/layout';

/**
 * Layout preferences, one set per project (main plan §3.1: a new project starts
 * with the dock collapsed, later visits restore that project's own choice).
 *
 * Only the persisted slice is written to storage; viewport size is runtime state
 * and must never be restored from a previous window.
 */

const STORAGE_KEY = 'storyide.layout.v1';
const NAV_RAIL_MODE_KEY = 'storyide.nav-rail-mode.v1';

export type NavRailMode = 'auto' | 'expanded' | 'compact';

function readNavRailMode(): NavRailMode {
  try {
    const raw = localStorage.getItem(NAV_RAIL_MODE_KEY);
    if (raw === 'expanded' || raw === 'compact' || raw === 'auto') return raw;
    return 'auto';
  } catch {
    return 'auto';
  }
}

function persistNavRailMode(mode: NavRailMode) {
  try {
    localStorage.setItem(NAV_RAIL_MODE_KEY, mode);
  } catch {
    /* storage unavailable */
  }
}

export interface ProjectLayout {
  dockOpen: boolean;
  dockWidthPx: number;
  dockMaximized: boolean;
  sidebarCollapsed: boolean;
  /** 写作区在会话栏的哪一边。存的是作者的选择，与窗口宽度无关。 */
  dockSide: DockSide;
}

export type DockSide = 'right' | 'left';

export type WorkspaceMode = 'task-only' | 'split' | 'single-pane' | 'maximized';
export type Pane = 'task' | 'document';

const defaultProjectLayout = (viewportWidth: number): ProjectLayout => ({
  dockOpen: false,
  dockWidthPx: viewportWidth > 0 ? defaultDockWidth(viewportWidth) : 0,
  dockMaximized: false,
  sidebarCollapsed: false,
  dockSide: 'right',
});

interface LayoutState extends ProjectLayout {
  activeProjectId: string | null;
  viewportWidth: number;
  viewportHeight: number;
  mode: WorkspaceMode;
  pane: Pane;
  /**
   * `sidebarCollapsed` is what the rail looks like; these two are why. Keeping them
   * apart is what lets a narrow window close the rail and a wider one open it again
   * without forgetting that the author had closed it on purpose.
   */
  authoredSidebarCollapsed: boolean;
  autoCollapsed: boolean;
  /** Derived, never persisted: an open rail in a narrow window floats over the panes. */
  sidebarIsDrawer: boolean;
  /** Global preference for the main left navigation rail width. */
  navRailMode: NavRailMode;
  /** Widths the dock had before maximizing, so 返回任务 restores the layout. */
  byProject: Record<string, ProjectLayout>;

  reset: () => void;
  hydrate: () => void;
  setProject: (projectId: string) => void;
  setViewport: (width: number, height: number) => void;
  setNavRailMode: (mode: NavRailMode) => void;
  openDock: () => void;
  closeDock: () => void;
  toggleDock: () => void;
  setDockWidth: (widthPx: number) => void;
  resizeDockBy: (deltaPx: number) => void;
  setDockSide: (side: DockSide) => void;
  toggleDockSide: () => void;
  toggleDockMaximized: () => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  toggleSidebar: () => void;
  showTaskPane: () => void;
  showDocumentPane: () => void;
}

function deriveMode(layout: ProjectLayout, viewportWidth: number): WorkspaceMode {
  if (!layout.dockOpen) return 'task-only';
  if (layout.dockMaximized) return 'maximized';
  if (!canSplit(viewportWidth)) return 'single-pane';
  return 'split';
}

/**
 * A narrow window closes the rail; the author's own choice is what persists. They are
 * combined here rather than stored as one flag so the rail can reopen when there is
 * room again — an auto-collapse written into the preference was permanent, and the
 * first measurement of a fresh shell is 0 wide, so every visit started collapsed.
 */
function railCollapsed(authored: boolean, auto: boolean): boolean {
  return authored || auto;
}

/**
 * An open rail in a window below the breakpoint floats: the same 240px that reads as a
 * task list on a desktop would otherwise leave a 390px phone with no conversation at all.
 */
function railIsDrawer(rail: boolean, viewportWidth: number): boolean {
  return !rail && shouldAutoCollapseSidebar(viewportWidth);
}

/**
 * The width the conversation and the dock can actually divide. Every dock decision is
 * measured against this, not against the window: a 1280 window with a 240px rail does
 * not have 1280px of pane in it, and the two columns overlapped when they were sized
 * as if it did.
 */
function roomOf(state: {
  viewportWidth: number;
  authoredSidebarCollapsed: boolean;
  autoCollapsed: boolean;
}): number {
  const rail = railCollapsed(state.authoredSidebarCollapsed, state.autoCollapsed);
  // 抽屉态按「栏已折叠」算宽：那 240px 浮在内容之上，不从正文里扣。
  return mainWidth(state.viewportWidth, rail || railIsDrawer(rail, state.viewportWidth));
}

/**
 * Clamp only once the window has actually been measured. A width the author chose
 * before the first resize callback must not be silently discarded by clamping
 * against an unknown (zero) viewport.
 */
function fitDockWidth(viewportWidth: number, requestedPx: number): number {
  if (viewportWidth <= 0) return Math.max(0, Math.round(requestedPx));
  return clampDockWidth(viewportWidth, requestedPx);
}

function readStored(): Record<string, ProjectLayout> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) return {};
    const out: Record<string, ProjectLayout> = {};
    for (const [projectId, value] of Object.entries(parsed as Record<string, unknown>)) {
      const candidate = value as Partial<ProjectLayout>;
      if (
        typeof candidate?.dockOpen === 'boolean' &&
        typeof candidate.dockWidthPx === 'number' &&
        typeof candidate.dockMaximized === 'boolean' &&
        typeof candidate.sidebarCollapsed === 'boolean'
      ) {
        out[projectId] = {
          dockOpen: candidate.dockOpen,
          dockWidthPx: candidate.dockWidthPx,
          dockMaximized: candidate.dockMaximized,
          sidebarCollapsed: candidate.sidebarCollapsed,
          // 在这个字段存在之前存的布局没有它：默认靠右，而不是把整条偏好丢掉。
          dockSide: candidate.dockSide === 'left' ? 'left' : 'right',
        };
      }
    }
    return out;
  } catch {
    // A corrupt preference file must not break boot; the defaults are safe.
    return {};
  }
}

function persist(byProject: Record<string, ProjectLayout>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(byProject));
  } catch {
    /* storage full or blocked: layout still works for this session */
  }
}

const initial = {
  activeProjectId: null as string | null,
  viewportWidth: 0,
  viewportHeight: 0,
  pane: 'task' as Pane,
  byProject: {} as Record<string, ProjectLayout>,
  authoredSidebarCollapsed: false,
  autoCollapsed: false,
  sidebarIsDrawer: false,
  navRailMode: readNavRailMode(),
  ...defaultProjectLayout(0),
  mode: 'task-only' as WorkspaceMode,
};

export const useLayoutStore = create<LayoutState>((set, get) => {
  /** Commit the active project's layout, recompute the derived mode, persist. */
  function commit(patch: Partial<ProjectLayout>, extra: Partial<LayoutState> = {}) {
    const state = get();
    const authored = patch.sidebarCollapsed ?? state.authoredSidebarCollapsed;
    const auto = extra.autoCollapsed ?? state.autoCollapsed;
    const rail = railCollapsed(authored, auto);
    // A viewport the caller is about to apply has to be the one this decision uses,
    // or a resize derives its mode from the window the author just left.
    const viewportWidth = extra.viewportWidth ?? state.viewportWidth;
    const drawer = railIsDrawer(rail, viewportWidth);
    const merged: ProjectLayout = {
      dockOpen: patch.dockOpen ?? state.dockOpen,
      dockWidthPx: patch.dockWidthPx ?? state.dockWidthPx,
      dockMaximized: patch.dockMaximized ?? state.dockMaximized,
      // Only the author's own choice is stored; a window that happens to be narrow
      // is not a preference.
      sidebarCollapsed: authored,
      dockSide: patch.dockSide ?? state.dockSide,
    };
    const byProject = state.activeProjectId
      ? { ...state.byProject, [state.activeProjectId]: merged }
      : state.byProject;
    set({
      ...merged,
      authoredSidebarCollapsed: authored,
      autoCollapsed: auto,
      sidebarCollapsed: rail,
      sidebarIsDrawer: drawer,
      byProject,
      mode: deriveMode(merged, mainWidth(viewportWidth, rail || drawer)),
      ...extra,
    });
    persist(byProject);
  }

  return {
    ...initial,

    reset: () => set({ ...initial, navRailMode: 'auto', byProject: {} }),

    hydrate: () => {
      const byProject = readStored();
      const navRailMode = readNavRailMode();
      set({ byProject, navRailMode });
      const active = get().activeProjectId;
      if (active && byProject[active]) {
        const layout = byProject[active];
        const auto = get().autoCollapsed;
        const viewportWidth = get().viewportWidth;
        const rail = railCollapsed(layout.sidebarCollapsed, auto);
        set({
          ...layout,
          authoredSidebarCollapsed: layout.sidebarCollapsed,
          autoCollapsed: auto,
          sidebarCollapsed: rail,
          sidebarIsDrawer: railIsDrawer(rail, viewportWidth),
          mode: deriveMode(layout, mainWidth(viewportWidth, rail || railIsDrawer(rail, viewportWidth))),
        });
      }
    },

    setProject: (projectId) => {
      const state = get();
      const auto = shouldAutoCollapseSidebar(state.viewportWidth);
      const stored = state.byProject[projectId];
      const layout =
        stored ?? { ...defaultProjectLayout(mainWidth(state.viewportWidth, auto)), sidebarCollapsed: false };
      const byProject = stored ? state.byProject : { ...state.byProject, [projectId]: layout };
      const rail = railCollapsed(layout.sidebarCollapsed, auto);
      const drawer = railIsDrawer(rail, state.viewportWidth);
      set({
        activeProjectId: projectId,
        byProject,
        ...layout,
        mode: deriveMode(layout, mainWidth(state.viewportWidth, rail || drawer)),
        pane: 'task',
        autoCollapsed: auto,
        authoredSidebarCollapsed: layout.sidebarCollapsed,
        sidebarCollapsed: rail,
        sidebarIsDrawer: drawer,
      });
      persist(byProject);
    },

    setViewport: (width, height) => {
      const state = get();
      const auto = shouldAutoCollapseSidebar(width);
      const rail = railCollapsed(state.authoredSidebarCollapsed, auto);
      const roomPx = mainWidth(width, rail || railIsDrawer(rail, width));
      // A dock width saved from a wider window must be re-clamped to this one.
      const dockWidthPx = state.dockOpen
        ? fitDockWidth(roomPx, state.dockWidthPx || defaultDockWidth(roomPx))
        : state.dockWidthPx;
      commit({ dockWidthPx }, { viewportWidth: width, viewportHeight: height, autoCollapsed: auto });
    },

    setNavRailMode: (mode) => {
      persistNavRailMode(mode);
      set({ navRailMode: mode });
    },

    openDock: () => {
      const state = get();
      commit({
        dockOpen: true,
        dockWidthPx: state.dockWidthPx || defaultDockWidth(roomOf(state)),
      });
      if (get().mode === 'single-pane') set({ pane: 'document' });
    },

    closeDock: () => {
      commit({ dockOpen: false, dockMaximized: false });
      set({ pane: 'task' });
    },

    toggleDock: () => (get().dockOpen ? get().closeDock() : get().openDock()),

    setDockWidth: (widthPx) => commit({ dockWidthPx: fitDockWidth(roomOf(get()), widthPx) }),

    resizeDockBy: (deltaPx) =>
      commit({ dockWidthPx: fitDockWidth(roomOf(get()), get().dockWidthPx + deltaPx) }),

    /**
     * 写作区在哪一边是作者的选择，跟窗口宽度无关，也不需要重算宽度：
     * 宽度是同一根分隔条量出来的，换边只换顺序。
     */
    setDockSide: (side) => {
      const next: DockSide = side === 'left' ? 'left' : 'right';
      if (next === get().dockSide) return;
      commit({ dockSide: next });
    },

    toggleDockSide: () => get().setDockSide(get().dockSide === 'left' ? 'right' : 'left'),

    toggleDockMaximized: () => {
      const state = get();
      // Width is untouched: 返回任务 must land back on the previous layout.
      commit({ dockMaximized: !state.dockMaximized, dockOpen: true });
    },

    /**
     * 作者按下「展开任务侧栏」是一次明确的表态，那次因为窗口窄而发生的自动折叠必须让位。
     * 之前它只改 `authored`，`auto` 仍为真 ⇒ 折叠状态一字不变，按钮看起来是坏的
     * （F01 在 1024–1279px 实测：点了没有任何反应，也没有一句解释）。
     * 下一次真正的 resize 仍按窗口宽度重新判。
     */
    setSidebarCollapsed: (collapsed) =>
      commit({ sidebarCollapsed: collapsed }, collapsed ? {} : { autoCollapsed: false }),

    // The author's own flag, not the effective one: while the window is narrow the
    // rail stays shut whatever they press, so toggling the visible state would
    // appear to do nothing and then flip back.
    toggleSidebar: () => commit({ sidebarCollapsed: !get().authoredSidebarCollapsed }),

    showTaskPane: () => set({ pane: 'task' }),

    showDocumentPane: () => set({ pane: 'document' }),
  };
});

export const LAYOUT_STORAGE_KEY = STORAGE_KEY;
export const LAYOUT_STEP_PX = LAYOUT.resizeStepPx;
