import { create } from "zustand";
import { clampSidebarWidth } from "@app/shell/sidebar-width";

export type PanelName = "files" | "settings";
export type SortMode = "a-z" | "z-a" | "newest" | "oldest" | "largest" | "smallest";
export type DraggedItem = { path: string; kind: "note" | "folder" } | null;
export type NameModalKind = "note" | "folder" | "chapter";

const SORT_MODES: SortMode[] = ["a-z", "z-a", "newest", "oldest", "largest", "smallest"];

/**
 * 读布尔偏好。**`fallback` 是承重参数**：`localStorage.getItem()` 在键不存在时返回 `null`，
 * 把「没存过」与「存了 false」折成同一个值，会让「旧版默认 true」的字段在全新 profile 上
 * 渲染成另一个状态。
 *
 * 具体到 `favoritesExpanded`：旧版默认 **true**（`app.js:62` 的 `default: true`、`app.js:365`
 * 的字段初始化），而早先的 `readBool("favoritesExpanded")` 在空 profile 上给 `false`——表现是
 * 「新装的机器上收藏区是收起的，旧版是展开的」。因此本文件每个 `readBool` 调用点都必须显式
 * 写出该字段的缺省值（与旧版逐字一致），不允许省略。
 */
function readBool(key: string, fallback: boolean): boolean {
  const stored = localStorage.getItem(key);
  return stored === null ? fallback : stored === "true";
}

function readString(key: string, fallback: string): string {
  return localStorage.getItem(key) ?? fallback;
}

function write(key: string, value: string | number | boolean) {
  localStorage.setItem(key, typeof value === "string" ? value : String(value));
}

function readFavorites(): string[] {
  try {
    const raw = localStorage.getItem("noteFavorites");
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

type UiState = {
  activePanel: PanelName;
  sidebarPanelCollapsed: boolean;
  sidebarWidth: number;
  isResizing: boolean;
  mobileSidebarOpen: boolean;
  sortMode: SortMode;
  hideUnderscoreFolders: boolean;
  favorites: string[];
  favoritesExpanded: boolean;
  expandedFolders: Set<string>;
  draggedItem: DraggedItem;
  dragOverFolder: string | null;
  selectedHomepageFolder: string;
  newDropdownOpen: boolean;
  newDropdownAction: string;
  templateModalOpen: boolean;
  nameModal: { kind: NameModalKind; targetFolder: string; value: string } | null;
  confirmModal: { message: string; confirmLabel: string; cancelLabel: string; danger: boolean } | null;
  quickSwitcherOpen: boolean;
  projectGateError: string;
  /** 面板上的可读错误（每个失败都必须有文本，见 Task 6 的 errors.ts）。 */
  panelError: string;

  hydrateFromLocalStorage: () => void;
  resetForTests: () => void;
  openSidebarPanel: (panel: PanelName, options: { isMobile: boolean }) => void;
  toggleSidebarCollapsed: () => void;
  setSidebarWidth: (width: number) => void;
  commitSidebarWidth: (width: number) => void;
  setResizing: (resizing: boolean) => void;
  setMobileSidebarOpen: (open: boolean) => void;
  cycleSortMode: () => void;
  setSortMode: (mode: SortMode) => void;
  toggleHideUnderscoreFolders: () => void;
  setFavorites: (paths: string[]) => void;
  toggleFavorite: (path: string) => void;
  setFavoritesExpanded: (expanded: boolean) => void;
  toggleFolderExpanded: (path: string) => void;
  expandFolderForNote: (notePath: string) => void;
  expandAllFolders: (folders: string[]) => void;
  collapseAllFolders: () => void;
  setDraggedItem: (item: DraggedItem) => void;
  setDragOverFolder: (path: string | null) => void;
  goToHomepageFolder: (path: string) => void;
  openNameModal: (kind: NameModalKind, targetFolder: string, initialValue: string) => void;
  updateNameModalValue: (value: string) => void;
  closeNameModal: () => void;
  askConfirm: (options: { message: string; confirmLabel: string; cancelLabel: string; danger?: boolean }) => void;
  closeConfirm: () => void;
  setQuickSwitcherOpen: (open: boolean) => void;
  setNewDropdownOpen: (open: boolean, action?: string) => void;
  setTemplateModalOpen: (open: boolean) => void;
  setProjectGateError: (message: string) => void;
  setPanelError: (message: string) => void;
};

/**
 * 纯 UI 状态。**这里是唯一权威**：不得再出现需要手工双写的第二份副本
 * （旧版的 `favoritesSet`、`_sharedNotePathsList`、`folderTree` 副本就是这么来的）。
 * 业务事实与当前文档都不在这里——前者在 query cache，后者在 document-session。
 */
export const useUiStore = create<UiState>((set, get) => ({
  // 首屏同步读：旧版在字段初始化里直接读 localStorage 就是为了避免闪一次默认值（app.js:419-426）。
  activePanel: "files",
  sidebarPanelCollapsed: readBool("sidebarPanelCollapsed", false),
  sidebarWidth: clampSidebarWidth(Number(readString("sidebarWidth", "256")) || 256),
  isResizing: false,
  mobileSidebarOpen: false,
  sortMode: (SORT_MODES.includes(readString("sortMode", "a-z") as SortMode)
    ? readString("sortMode", "a-z")
    : "a-z") as SortMode,
  hideUnderscoreFolders: readBool("hideUnderscoreFolders", false),
  favorites: readFavorites(),
  favoritesExpanded: readBool("favoritesExpanded", true),
  expandedFolders: new Set<string>(),
  draggedItem: null,
  dragOverFolder: null,
  selectedHomepageFolder: "",
  newDropdownOpen: false,
  newDropdownAction: readString("newButtonAction", "chooser"),
  templateModalOpen: false,
  nameModal: null,
  confirmModal: null,
  quickSwitcherOpen: false,
  projectGateError: "",
  panelError: "",

  hydrateFromLocalStorage: () =>
    set({
      sortMode: readString("sortMode", "a-z") as SortMode,
      hideUnderscoreFolders: readBool("hideUnderscoreFolders", false),
      sidebarWidth: clampSidebarWidth(Number(readString("sidebarWidth", "256")) || 256),
      sidebarPanelCollapsed: readBool("sidebarPanelCollapsed", false),
      favoritesExpanded: readBool("favoritesExpanded", true),
      favorites: readFavorites(),
    }),

  resetForTests: () =>
    set({
      activePanel: "files",
      sidebarPanelCollapsed: false,
      sidebarWidth: 256,
      isResizing: false,
      mobileSidebarOpen: false,
      sortMode: "a-z",
      hideUnderscoreFolders: false,
      favorites: [],
      favoritesExpanded: true,
      expandedFolders: new Set<string>(),
      draggedItem: null,
      dragOverFolder: null,
      selectedHomepageFolder: "",
      newDropdownOpen: false,
      templateModalOpen: false,
      nameModal: null,
      confirmModal: null,
      quickSwitcherOpen: false,
      projectGateError: "",
      panelError: "",
    }),

  // 旧版语义（app.js:6918-6936）逐条对齐：settings 永不折叠；移动端不改折叠态。
  openSidebarPanel: (panel, { isMobile }) => {
    const { activePanel, sidebarPanelCollapsed } = get();
    if (isMobile) {
      set({ activePanel: panel });
      return;
    }
    if (panel === "settings") {
      set({ activePanel: panel, sidebarPanelCollapsed: false });
      // 旧版只在真的从折叠态展开时才写回（app.js:6927-6935 的 `if (this.sidebarPanelCollapsed)`）；
      // 本来就展开时无条件写会在 localStorage 里留下一次多余的持久化。
      if (sidebarPanelCollapsed) write("sidebarPanelCollapsed", false);
      return;
    }
    if (sidebarPanelCollapsed) {
      set({ activePanel: panel, sidebarPanelCollapsed: false });
      write("sidebarPanelCollapsed", false);
      return;
    }
    if (activePanel === panel) {
      set({ sidebarPanelCollapsed: true });
      write("sidebarPanelCollapsed", true);
      return;
    }
    set({ activePanel: panel });
  },

  // 旧版 `toggleSidebarPanel()`（app.js:6898-6902）在 settings 面板下是 **no-op**：
  // 设置页有自己的整屏布局，折叠开关在那里不生效。少了这道守卫就是一个用户可见的偏离，
  // 而折叠态不进请求序列，oracle 抓不到它。
  toggleSidebarCollapsed: () => {
    if (get().activePanel === "settings") return;
    const next = !get().sidebarPanelCollapsed;
    write("sidebarPanelCollapsed", next);
    set({ sidebarPanelCollapsed: next });
  },

  setSidebarWidth: (width) => set({ sidebarWidth: clampSidebarWidth(width) }),
  commitSidebarWidth: (width) => {
    const clamped = clampSidebarWidth(width);
    write("sidebarWidth", clamped);
    set({ sidebarWidth: clamped });
  },
  setResizing: (isResizing) => set({ isResizing }),
  setMobileSidebarOpen: (mobileSidebarOpen) => set({ mobileSidebarOpen }),

  cycleSortMode: () => {
    const next = SORT_MODES[(SORT_MODES.indexOf(get().sortMode) + 1) % SORT_MODES.length];
    write("sortMode", next);
    set({ sortMode: next });
  },
  setSortMode: (sortMode) => {
    write("sortMode", sortMode);
    set({ sortMode });
  },
  toggleHideUnderscoreFolders: () => {
    const next = !get().hideUnderscoreFolders;
    write("hideUnderscoreFolders", next);
    set({ hideUnderscoreFolders: next });
  },

  setFavorites: (favorites) => {
    localStorage.setItem("noteFavorites", JSON.stringify(favorites));
    set({ favorites });
  },
  toggleFavorite: (path) => {
    const current = get().favorites;
    const next = current.includes(path) ? current.filter((item) => item !== path) : [...current, path];
    localStorage.setItem("noteFavorites", JSON.stringify(next));
    set({ favorites: next });
  },
  setFavoritesExpanded: (favoritesExpanded) => {
    write("favoritesExpanded", favoritesExpanded);
    set({ favoritesExpanded });
  },

  // Set 必须换新引用：订阅者按引用比较（硬纪律 2 的落地方式）。
  toggleFolderExpanded: (path) => {
    const next = new Set(get().expandedFolders);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    set({ expandedFolders: next });
  },
  expandFolderForNote: (notePath) => {
    const parts = notePath.split("/");
    if (parts.length <= 1) return;
    parts.pop();
    const next = new Set(get().expandedFolders);
    let current = "";
    parts.forEach((part, index) => {
      current = index === 0 ? part : `${current}/${part}`;
      next.add(current);
    });
    set({ expandedFolders: next });
  },
  expandAllFolders: (folders) => set({ expandedFolders: new Set(folders) }),
  collapseAllFolders: () => set({ expandedFolders: new Set<string>() }),

  setDraggedItem: (draggedItem) => set({ draggedItem }),
  setDragOverFolder: (dragOverFolder) => set({ dragOverFolder }),
  goToHomepageFolder: (path) => set({ selectedHomepageFolder: path || "" }),

  openNameModal: (kind, targetFolder, initialValue) =>
    set({ nameModal: { kind, targetFolder, value: initialValue } }),
  updateNameModalValue: (value) => {
    const modal = get().nameModal;
    if (modal) set({ nameModal: { ...modal, value } });
  },
  closeNameModal: () => set({ nameModal: null }),

  askConfirm: ({ message, confirmLabel, cancelLabel, danger = false }) =>
    set({ confirmModal: { message, confirmLabel, cancelLabel, danger } }),
  closeConfirm: () => set({ confirmModal: null }),

  setQuickSwitcherOpen: (quickSwitcherOpen) => set({ quickSwitcherOpen }),
  setNewDropdownOpen: (newDropdownOpen, action) =>
    set(action ? { newDropdownOpen, newDropdownAction: action } : { newDropdownOpen }),
  setTemplateModalOpen: (templateModalOpen) => set({ templateModalOpen }),
  setProjectGateError: (projectGateError) => set({ projectGateError }),
  setPanelError: (panelError) => set({ panelError }),
}));
