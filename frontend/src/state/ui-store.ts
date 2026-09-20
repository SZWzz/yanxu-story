import { create } from "zustand";
import { clampSidebarWidth } from "@app/shell/sidebar-width";

/**
 * 新建下拉的锚点矩形（**快照**，不是 DOM 元素）。
 *
 * 存快照而不是元素：元素会跨渲染失效（换面板、重挂之后引用指向一个已经不在树上的节点），
 * 而矩形在点击的那一刻就是最终值——旧版也是在那时读一次 `getBoundingClientRect()`
 * （`app.js:11011`）。
 */
export type NewItemAnchor = { top: number; bottom: number; left: number; right: number };

export type PanelName = "files" | "settings";
export type SortMode = "a-z" | "z-a" | "newest" | "oldest" | "largest" | "smallest";
/**
 * 拖拽中的条目。`kind` 是**端点选择**的依据（旧版 `onFolderDrop` 的
 * `isFolder` / `isNote` / `isMedia = !isFolder && !isNote`）：`media` 走
 * `/api/media/move`，`note` 走 `/api/notes/move`，两者不能混。
 * 判别来源是 `data-type`（旧版 `onItemDragStart(this.dataset.path, this.dataset.type || 'note')`），
 * 因此「note.type 不是 note」的条目一律归为 media。
 */
export type DraggedItem = { path: string; kind: "note" | "folder" | "media" } | null;
/**
 * 命名模态的四种分档。`rename-folder` 由 Task 6 加进来：旧版的重命名是**独立**模态
 * （`renameFolderPath` / `renameFolderOldName` / `renameFolderInput` 三个字段），而新版
 * 由同一个 `NameModal` 组件承载（两者结构逐字相同、只有文案来源不同），因此字段沿用
 * `nameModal` 的三态：`targetFolder` 装**旧目录路径**、`value` 装输入内容。
 */
export type NameModalKind = "note" | "folder" | "chapter" | "rename-folder";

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

/**
 * 确认框「点确认之后要做的事」的**唯一**槽位。
 *
 * 不放 state 里：`confirmModal` 因此保持纯数据（与 store 里其它字段同性质），
 * 而回调的生命周期只有两个出口——`runConfirm` 与 `closeConfirm`。
 * 不放调用方的局部 state 里：确认框是全局唯一实例，**任何**调用方打开它之后
 * 都要能被它执行（`ProjectPanel` 的删除项目与 `FilePanel` 的删除文件是同一个框）。
 */
let pendingConfirmAction: (() => void) | null = null;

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
  /**
   * 打开下拉时那个按钮的矩形（`null` = 没有锚点）。
   *
   * **放在 store 而不是 `FilePanel` 的本地 state**：下拉是**共享**的（首页统计条的
   * 「新建」也开它），锚点留在面板的局部 state 里时，从首页打开就拿不到锚点、
   * 下拉落在 `{0, 0}`（覆盖层左上角，视觉上"飘"到屏幕外）。
   */
  newItemAnchor: NewItemAnchor | null;
  templateModalOpen: boolean;
  nameModal: { kind: NameModalKind; targetFolder: string; value: string } | null;
  /**
   * 确认框的**展示数据**（旧版 `confirmModalTitle/Message/Danger/ConfirmLabel/CancelLabel`）。
   *
   * 全应用**只有一个**确认框实例（渲染 owner 是 `FilePanel`，它始终挂载）：它既服务面板的
   * 删除文件夹/删除文件，也服务主内容区 `ProjectPanel` 的删除项目。Task 3 曾在 `ProjectPanel`
   * 里留了一个「最小确认框」并注明由 Task 6 接管——本切片接管后删掉了那一份：两个实例同时
   * 出现时，覆盖层（z-1250）会盖住内联的那个，而覆盖层上的按钮**没有**对应动作，
   * 结果是「点确认什么都不发生」。
   */
  confirmModal: {
    /** 标题，空串表示用默认的 `common.confirm_title`（旧版 `confirmModalTitle = title || t(...)`）。 */
    title: string;
    message: string;
    confirmLabel: string;
    cancelLabel: string;
    danger: boolean;
  } | null;
  quickSwitcherOpen: boolean;
  /**
   * Quick Switcher 的**打开版本号**：`setQuickSwitcherOpen(true)` 每次都自增。
   *
   * 存在的理由是一次实测出来的可见偏离（Task 9 评审 I3）：快捷键在浮层**已经开着**时再按
   * 一次，旧版 `openQuickSwitcher`（`app.js:14433-14444`）**无条件**把 `quickSwitcherQuery`
   * 清空、`quickSwitcherIndex` 归 0；而新版的浮层是条件渲染的，`true → true` 不会重挂，
   * 查询词与选中项就留了下来（「关掉即卸载、重开自然归零」只对「先关再开」成立）。
   * 每次打开产生一个新的版本号，外壳把它当 `key` 用（`AppShell`），重挂即归零——
   * 语义与旧版「每次打开都重置」等价，且不需要在组件之间传 ref 或再引一个数据源。
   */
  quickSwitcherSession: number;
  projectGateError: string;
  /** 面板上的可读错误（每个失败都必须有文本，见 Task 6 的 errors.ts）。 */
  panelError: string;
  /**
   * 项目创建/认领表单是否打开，以及它承载的认领 id（空串 = 新建模式）。
   *
   * **存在的理由是一次实测出来的双渲染**：Task 5 的未就绪卡片与主内容区闸门各自渲染了
   * 一份 `ProjectCreator`，两处都打开时 DOM 里有 **2 个** `#story-project-setup-id`。
   * 旧版只有**一个**创建面（`openStoryProjectCreator()` 把 `storyWorkspaceView` 置为
   * `project-setup`，表单出现在故事工作区里，`app.js:2784-2797`），两个入口都指向它。
   * 这里同样：两个入口都只调用 `openProjectCreator()`，`ProjectCreator` 只由
   * `WorkspaceMain` 渲染一份。
   */
  projectCreatorOpen: boolean;
  projectCreatorClaimId: string;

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
  /** 整集替换（mutation 的乐观改写需要「在现有集合上增删」而 store 里没有增删原语）。 */
  setExpandedFolders: (folders: string[]) => void;
  setDraggedItem: (item: DraggedItem) => void;
  setDragOverFolder: (path: string | null) => void;
  goToHomepageFolder: (path: string) => void;
  openNameModal: (kind: NameModalKind, targetFolder: string, initialValue: string) => void;
  updateNameModalValue: (value: string) => void;
  closeNameModal: () => void;
  /**
   * 打开确认框。`action` 是点「确认」之后要做的事——**必须**在这里给，不能让调用方
   * 自己再存一份：确认框是全局唯一的一个实例（见 `confirmModal` 的说明），
   * 谁打开它、它就执行谁的动作。
   */
  askConfirm: (
    options: { message: string; confirmLabel: string; cancelLabel: string; danger?: boolean; title?: string },
    action?: () => void,
  ) => void;
  /** 确认框点「确认」：执行动作并关闭。 */
  runConfirm: () => void;
  closeConfirm: () => void;
  setQuickSwitcherOpen: (open: boolean) => void;
  setNewDropdownOpen: (open: boolean, action?: string) => void;
  /** 记下打开下拉的那个按钮的矩形（见 `newItemAnchor` 的说明）。 */
  setNewItemAnchor: (anchor: NewItemAnchor | null) => void;
  setTemplateModalOpen: (open: boolean) => void;
  setProjectGateError: (message: string) => void;
  setPanelError: (message: string) => void;
  /** 打开唯一的项目创建/认领表单；给了 `claimProjectId` 就是认领模式（见字段说明）。 */
  openProjectCreator: (claimProjectId?: string) => void;
  closeProjectCreator: () => void;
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
  newItemAnchor: null,
  templateModalOpen: false,
  nameModal: null,
  confirmModal: null,
  quickSwitcherOpen: false,
  quickSwitcherSession: 0,
  projectGateError: "",
  panelError: "",
  projectCreatorOpen: false,
  projectCreatorClaimId: "",

  hydrateFromLocalStorage: () =>
    set({
      sortMode: readString("sortMode", "a-z") as SortMode,
      hideUnderscoreFolders: readBool("hideUnderscoreFolders", false),
      sidebarWidth: clampSidebarWidth(Number(readString("sidebarWidth", "256")) || 256),
      sidebarPanelCollapsed: readBool("sidebarPanelCollapsed", false),
      favoritesExpanded: readBool("favoritesExpanded", true),
      favorites: readFavorites(),
    }),

  resetForTests: () => {
    // 模块级槽位**不在 state 里**，`set()` 清不掉它：漏了这行，上一个用例留下的
    // 确认回调会在下一个用例里被 `runConfirm` 执行（跨用例串味的经典形态）。
    pendingConfirmAction = null;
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
      newItemAnchor: null,
      templateModalOpen: false,
      nameModal: null,
      confirmModal: null,
      quickSwitcherOpen: false,
      quickSwitcherSession: 0,
      projectGateError: "",
      panelError: "",
      projectCreatorOpen: false,
      projectCreatorClaimId: "",
    });
  },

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
  setExpandedFolders: (folders) => set({ expandedFolders: new Set(folders) }),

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

  // 动作放在**模块级槽位**而不是 state 里：`confirmModal` 始终保持「可渲染的纯数据」，
  // 而「谁在什么时候清掉回调」不再是双事实源问题——清它的只有 runConfirm/closeConfirm。
  askConfirm: ({ title = "", message, confirmLabel, cancelLabel, danger = false }, action) => {
    pendingConfirmAction = action ?? null;
    set({ confirmModal: { title, message, confirmLabel, cancelLabel, danger } });
  },
  runConfirm: () => {
    const action = pendingConfirmAction;
    pendingConfirmAction = null;
    set({ confirmModal: null });
    action?.();
  },
  closeConfirm: () => {
    pendingConfirmAction = null;
    set({ confirmModal: null });
  },

  // 每次**打开**都自增版本号（见 `quickSwitcherSession` 的说明）：已经是打开状态时再按一次
  // 快捷键，外壳据此重挂浮层，查询词与选中项归零——旧版 `openQuickSwitcher` 就是这样。
  // 关闭不自增：关掉会卸载浮层，状态本来就没了。
  setQuickSwitcherOpen: (open) =>
    open
      ? set((state) => ({ quickSwitcherOpen: true, quickSwitcherSession: state.quickSwitcherSession + 1 }))
      : set({ quickSwitcherOpen: false }),
  setNewDropdownOpen: (newDropdownOpen, action) =>
    set(action ? { newDropdownOpen, newDropdownAction: action } : { newDropdownOpen }),
  setNewItemAnchor: (newItemAnchor) => set({ newItemAnchor }),
  setTemplateModalOpen: (templateModalOpen) => set({ templateModalOpen }),
  setProjectGateError: (projectGateError) => set({ projectGateError }),
  setPanelError: (panelError) => set({ panelError }),

  openProjectCreator: (claimProjectId = "") =>
    set({ projectCreatorOpen: true, projectCreatorClaimId: claimProjectId }),
  closeProjectCreator: () => set({ projectCreatorOpen: false, projectCreatorClaimId: "" }),
}));
