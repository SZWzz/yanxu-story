import { useState } from "react";
import { Collapse, Expand, Folder, NavArrowRight } from "@app/design/icons";
import { filenameFromPath, inferredNewItemTargetFolder } from "@app/domain/path-utils";
import { validateFilename, validatePath, validationErrorMessageKey } from "@app/domain/filename-validator";
import { SORT_ICONS } from "@app/domain/sort";
import { t } from "@app/i18n";
import { useDocumentSessionStore } from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import { cn } from "@app/utils/cn";
import ConfirmModal from "./ConfirmModal";
import FavoritesSection from "./FavoritesSection";
import FileTree from "./FileTree";
import NameModal from "./NameModal";
import NewItemDropdown, { newDropdownPosition, type NewItemAction } from "./NewItemDropdown";
import TemplateModal from "./TemplateModal";
import {
  useActiveProjectId,
  useProjectReady,
  useProjects,
} from "./hooks";
import {
  useCreateFolder,
  useCreateNote,
  useDeleteFolder,
  useDeleteMedia,
  useDeleteNote,
  useMoveItem,
  useRenameFolder,
  type OpenDocument,
} from "./mutations";
import type { TreeHandlers } from "./TreeRow";
import { useFolderTree } from "./useFolderTree";

/** 取一个按钮的锚点矩形（旧版 `event.target.getBoundingClientRect()`，`app.js:11011`）。 */
function rectOf(element: HTMLElement) {
  const rect = element.getBoundingClientRect();
  return { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right };
}

/**
 * 由锚点矩形算出下拉的落点（含超出视口时的上翻）。
 *
 * **没有锚点时给 `{0, 0}` 之前是 Bundle B 的缺口**：首页统计条那条路径没有锚点，
 * 下拉就落在覆盖层左上角。现在锚点由打开方（面板或首页）写进 store，两条路径都带锚点；
 * `null` 只可能是"下拉不是由某次点击打开的"这种非用户路径，保持 0 不会掩盖真正的缺口。
 */
function dropdownPosition(anchor: { top: number; bottom: number; left: number; right: number } | null) {
  if (!anchor) return { top: 0, left: 0 };
  return newDropdownPosition(anchor, {
    innerWidth: typeof window === "undefined" ? 0 : window.innerWidth,
    innerHeight: typeof window === "undefined" ? 0 : window.innerHeight,
  });
}

/**
 * 骨架行的形状（与旧版 `index.html:7370-7430` 的 8 行静态骨架同一形态：
 * 目录行整宽 + 方图标、笔记行缩进 + 小图标，宽度错开）。宽度写成**类名**而不是内联样式。
 */
const SKELETON_ROWS = [
  { key: "row-1", folder: true, indent: false, width: "w-3/5" },
  { key: "row-2", folder: false, indent: true, width: "w-1/2" },
  { key: "row-3", folder: false, indent: true, width: "w-2/3" },
  { key: "row-4", folder: true, indent: false, width: "w-1/2" },
  { key: "row-5", folder: false, indent: true, width: "w-1/3" },
  { key: "row-6", folder: false, indent: true, width: "w-4/5" },
  { key: "row-7", folder: true, indent: false, width: "w-2/5" },
] as const;

/**
 * 文件面板：外壳 + 项目根 + 收藏区 + 工具条 + 拖拽区 + 文件树 + 命名/确认/模板/新建下拉。
 *
 * id/class 逐条来自既有冻结断言（**不要改名**）：
 * - `#sidebar-file-panel` / `.sidebar-file-panel`、`#sidebar-files-header`、
 *   `#sidebar-project-tree`、`#sidebar-project-root`、`#global-new-button`（含
 *   `.sidebar-new-button`）、`#sidebar-tree-toolbar`（含 `.sidebar-tree-toolbar-actions`
 *   一个容器与 `.sidebar-tree-toolbar-action` 三个按钮）、`#sidebar-drag-zone`
 *   —— `ui-repair.spec.mjs:415-440` 的「左侧文件面板使用稳定的导航控件层级」；
 * - `#project-root-label` —— `ui-repair.spec.mjs:388`；
 * - `#global-new-button` —— `react-workspace-migration.spec.mjs:83/95/106/125`；
 * - 未选项目时面板必须有真内容 —— `next-shell.spec.mjs:102` 在没有任何项目时就断言
 *   `#sidebar-file-panel` 可见（空壳会红在那条上）。
 *
 * 面板**自己取活动项目**（无 props）：与首页网格共用 `['notes', projectId]`
 * （`useFolderTree` 内部复用 `useNotesQuery`），因此这里不会为取数多打一条请求。
 *
 * **面板不渲染项目创建表单**（Task 6 收掉的实测缺陷）：未就绪卡片的入口只调用
 * `openProjectCreator()`，表单由 `WorkspaceMain` 渲染**一份**——旧版也只有一个创建面
 * （`openStoryProjectCreator()`，`app.js:2784-2797`）。两处各渲染一份时 DOM 里会出现
 * 两个 `#story-project-setup-id`。
 */
export default function FilePanel() {
  const ready = useProjectReady();
  const { activeId } = useActiveProjectId();
  const { data } = useProjects();

  const sortMode = useUiStore((state) => state.sortMode);
  const hideUnderscoreFolders = useUiStore((state) => state.hideUnderscoreFolders);
  const cycleSortMode = useUiStore((state) => state.cycleSortMode);
  const expandAllFolders = useUiStore((state) => state.expandAllFolders);
  const collapseAllFolders = useUiStore((state) => state.collapseAllFolders);
  const toggleFolderExpanded = useUiStore((state) => state.toggleFolderExpanded);
  const expandFolderForNote = useUiStore((state) => state.expandFolderForNote);
  const newDropdownOpen = useUiStore((state) => state.newDropdownOpen);
  const newDropdownAction = useUiStore((state) => state.newDropdownAction);
  const setNewDropdownOpen = useUiStore((state) => state.setNewDropdownOpen);
  const newItemAnchor = useUiStore((state) => state.newItemAnchor);
  const setNewItemAnchor = useUiStore((state) => state.setNewItemAnchor);
  const draggedItem = useUiStore((state) => state.draggedItem);
  const dragOverFolder = useUiStore((state) => state.dragOverFolder);
  const setDragOverFolder = useUiStore((state) => state.setDragOverFolder);
  const panelError = useUiStore((state) => state.panelError);
  const openProjectCreator = useUiStore((state) => state.openProjectCreator);
  const selectedHomepageFolder = useUiStore((state) => state.selectedHomepageFolder);

  const nameModal = useUiStore((state) => state.nameModal);
  const openNameModal = useUiStore((state) => state.openNameModal);
  const updateNameModalValue = useUiStore((state) => state.updateNameModalValue);
  const closeNameModal = useUiStore((state) => state.closeNameModal);
  const confirmModal = useUiStore((state) => state.confirmModal);
  const askConfirm = useUiStore((state) => state.askConfirm);
  const runConfirm = useUiStore((state) => state.runConfirm);
  const closeConfirm = useUiStore((state) => state.closeConfirm);
  const templateModalOpen = useUiStore((state) => state.templateModalOpen);
  const setTemplateModalOpen = useUiStore((state) => state.setTemplateModalOpen);

  /**
   * 新建/从模板新建成功之后**打开这篇文档**（旧版 `_finalizeCreateNote` → `loadNote`）。
   *
   * 正文已经在 mutation 的返回值里（`POST` 之后那次 `GET` 的结果），因此这里走
   * `openWithContent`：**不再多发一条 `GET /api/notes/<path>`**（多一条就是 oracle 的 onlyInNext）。
   */
  const openDocumentFromMutation: OpenDocument = (projectId, path, content, revisionId) =>
    useDocumentSessionStore.getState().openWithContent(projectId, path, content, revisionId);

  const createNote = useCreateNote(activeId, openDocumentFromMutation);
  const createFolder = useCreateFolder(activeId);
  const renameFolder = useRenameFolder(activeId);
  const deleteNote = useDeleteNote(activeId);
  const deleteFolder = useDeleteFolder(activeId);
  const deleteMedia = useDeleteMedia(activeId);
  const moveItem = useMoveItem(activeId);

  // `projectRootExpanded` 是**面板本地**状态，默认 true（旧版 `app.js:438` 的字段初始化）。
  // 它不属于 ui-store：Task 1 的 store 契约里没有这个字段，而「面板内的一处折叠」不需要
  // 跨组件可见。它**只**决定项目块内容的显示；拖拽态与展开态都在 store 里（硬纪律 2）。
  const [projectRootExpanded, setProjectRootExpanded] = useState(true);
  // 新建下拉的目标目录（旧版 `dropdownTargetFolder` 的三态：null = 无显式上下文、'' = 项目根）。
  const [dropdownTargetFolder, setDropdownTargetFolder] = useState<string | null>(null);

  const { notes, folders, tree, projectRoot, isLoading, isError } = useFolderTree(activeId, {
    sortMode,
    hideUnderscoreFolders,
  });

  const projects = data?.projects ?? [];
  const activeProject = projects.find((project) => project.id === activeId) ?? null;
  // 三级回退（旧版 `index.html:7249`）：项目名 → 项目根 id → 活动项目 id。
  // 末尾的 `|| ""` 保证未选项目时渲染的是空串而不是 `undefined` 文案。
  const projectLabel = activeProject?.name || projectRoot?.id || activeId || "";

  /**
   * 新建落点（旧版 `inferredNewItemTargetFolder`）：`dropdownTargetFolder` 的 `null` 与 `''`
   * 是**两种不同**的上下文，因此这里必须原样传三态，不能折成 falsy 判定。
   * `currentNote` 在本切片恒为空串（打开文档归 Task 7 的文档会话），Task 7 接上后
   * 这个调用点会拿到真实值，不需要改结构。
   */
  const inferredTarget = () =>
    inferredNewItemTargetFolder({
      dropdownTargetFolder,
      currentNote: "",
      selectedHomepageFolder,
    });

  /**
   * 打开下拉，并把**锚点矩形**记进 store（旧版 `_openNewDropdownChooser`，`app.js:11007-11026`）。
   *
   * 锚点存的是**矩形快照**而不是元素、也不是算好的坐标：下拉是共享的（首页统计条也开它），
   * 而定位发生在 `FilePanel` 的渲染里——快照让"谁打开的"与"谁来渲染"解耦。
   * 计算（含超出视口时的上翻）仍在渲染处做一次，用与旧版同值的 `newDropdownPosition`。
   */
  const openDropdown = (anchor: HTMLElement | null, targetFolder: string | null) => {
    setDropdownTargetFolder(targetFolder);
    setNewItemAnchor(anchor ? rectOf(anchor) : null);
    setNewDropdownOpen(true, newDropdownAction);
  };

  /** 危险动作的确认出参（旧版 `confirmModalAsk` 的两个失败分支都是 danger: true）。 */
  const confirmDelete = (message: string, action: () => void) =>
    askConfirm(
      {
        message,
        confirmLabel: t("common.delete"),
        cancelLabel: t("common.cancel"),
        danger: true,
      },
      action,
    );

  /**
   * 命名模态的上下文与被校验的名字。
   *
   * 校验口径逐条来自旧版 `submitCreateNameModal`（app.js:11176-11228）：
   * 有显式目标目录时校验**单段文件名**，在项目根新建时校验**整条路径**
   * （`validatePath` 允许斜杠，于是「文件夹/名称」这种一次建多级仍可用）。
   */
  const nameModalTarget = nameModal ? nameModal.targetFolder : "";
  const nameModalValidation = !nameModal
    ? null
    : nameModal.kind === "rename-folder"
      ? validateFilename(nameModal.value)
      : nameModalTarget
        ? validateFilename(nameModal.value)
        : validatePath(nameModal.value);

  /** 重名检查（旧版 `submitCreateNameModal`：`this.notes.find(...)` / `this.allFolders.includes(...)`，
      命中即拒绝、**不发请求**）。重命名**不做**这条检查——旧版 `submitRenameFolderModal` 里没有，
      加上它会凭空多一条旧版没有的拒绝路径。 */
  const nameModalError = (() => {
    const none: { key: string; params?: Record<string, string | number> } = { key: "" };
    if (!nameModal || !nameModalValidation) return none;
    if (!nameModalValidation.valid) {
      return { key: validationErrorMessageKey(nameModalValidation, nameModal.kind === "folder" ? "folder" : "note") };
    }
    if (nameModal.kind === "rename-folder" || !nameModal.value.trim()) return none;
    const sanitized = nameModalValidation.sanitized;
    // `{{name}}` 的参数逐条对齐旧版：目录传**目录名**（`app.js:11223` 的 `validatedName`），
    // 笔记传**完整路径**（`:11202` 的 `notePath`，含目录与 `.md`）。两者不同不是笔误——
    // 旧版就是这么写的，而用户看到的文案跟着它走。
    if (nameModal.kind === "folder") {
      const folderPath = nameModalTarget ? `${nameModalTarget}/${sanitized}` : sanitized;
      return folders.includes(folderPath)
        ? { key: "folders.already_exists", params: { name: sanitized } }
        : none;
    }
    const fileName = sanitized.toLowerCase().endsWith(".md") ? sanitized : `${sanitized}.md`;
    const notePath = nameModalTarget ? `${nameModalTarget}/${fileName}` : fileName;
    return notes.some((note) => note.path === notePath)
      ? { key: "notes.already_exists", params: { name: notePath } }
      : none;
  })();

  const submitNameModal = () => {
    if (!nameModal) return;
    const kind = nameModal.kind;
    const raw = nameModal.value.trim();
    // 空名：旧版直接关掉模态（`app.js:11177-11181`），不弹错误。
    if (!raw) {
      closeNameModal();
      return;
    }
    if (nameModalError.key) return;
    const sanitized = nameModalValidation && nameModalValidation.valid ? nameModalValidation.sanitized : raw;
    const done = { onSuccess: () => closeNameModal() };

    if (kind === "rename-folder") {
      // `targetFolder` 在 rename-folder 这个 kind 下承载的是**旧目录路径**（`oldPath`）。
      // 旧版 `submitRenameFolderModal`（app.js:11376-11398）：换掉路径的最后一段。
      const oldPath = nameModalTarget;
      const parts = oldPath.split("/");
      parts[parts.length - 1] = sanitized;
      const newPath = parts.join("/");
      // 名字没变 → 旧版直接关掉模态，不发请求。
      if (!oldPath || newPath === oldPath) {
        closeNameModal();
        return;
      }
      renameFolder.mutate({ oldPath, newPath }, done);
      return;
    }

    if (kind === "chapter") {
      // 章节创建走故事域（`POST /api/story/chapters`）并绑定 revision，属**计划 3**。
      // 本切片没有任何入口会打开 `kind="chapter"` 的命名模态（新建下拉的「新建章节」
      // 由计划 3 接上）。这里显式返回而不是落到笔记分支上：落到笔记分支会创建一个
      // **没有章节绑定**的普通文档——一个静默产生错误数据的路径。
      return;
    }

    if (kind === "folder") {
      const folderPath = nameModalTarget ? `${nameModalTarget}/${sanitized}` : sanitized;
      createFolder.mutate({ path: folderPath, parentFolder: nameModalTarget }, done);
      return;
    }

    const fileName = sanitized.toLowerCase().endsWith(".md") ? sanitized : `${sanitized}.md`;
    const notePath = nameModalTarget ? `${nameModalTarget}/${fileName}` : fileName;
    createNote.mutate(notePath, done);
  };

  /**
   * 新建下拉的动作派发。下拉**只上报点了哪一项**，落点与后续动作都在这里决定
   * （旧版 `toggleNewDropdown` 的 `switch`，`app.js:10996-11004`）。
   */
  const handleNewItemAction = (action: NewItemAction) => {
    // **就绪守卫**（与快捷键那条路径同一个分歧，评审 I4 的同类）：旧版每个创建路径的第一句
    // 都是 `requireProjectForDocumentAction(...)`（`app.js:11090` 的 `createNote`、`:11308` 的
    // `createFolder`、`:7750` 的 `createNoteFromTemplate`、`:11285` 的 `createNewDrawing`）——
    // 未就绪时它**打开项目创建器**、返回 false，命名模态根本不出现，因此这条路径上
    // **一条请求都不发**。少了这道守卫，无项目时点「新建文档」会开出一个可提交的命名模态，
    // 于是发出旧版不存在的 `POST /api/notes/...`（oracle 的「无项目 → 新建 → 输入 → 回车」用例）。
    // `openStoryProjectCreator` 的第一句就是 `closeDropdown()`（`app.js:2785`），所以这里先关下拉
    // 与旧版一致。
    setNewDropdownOpen(false);
    if (!ready) {
      openProjectCreator();
      return;
    }
    switch (action) {
      case "project":
        openProjectCreator();
        return;
      case "note":
        openNameModal("note", inferredTarget(), "");
        return;
      case "folder":
        openNameModal("folder", inferredTarget(), "");
        return;
      case "template":
        setTemplateModalOpen(true);
        return;
      case "chapter":
      case "drawing":
        // 「新建章节」的落点是 `createChapterNote`（故事域，计划 3）、
        // 「新建画布」的落点是 `createNewDrawing`（画布运行时，计划 6）。
        // 本切片按 Task 5 对 `onOpenNote` 的同一条处置：**按钮与转发接线已就位、动作留空**，
        // 不在这里造一半的实现（两条都已在计划里具名，见设计 §6 的任务切分）。
        return;
    }
  };

  /** 拖拽落点：`''` 是项目根（拖拽区），其余是目录行。移动请求归 `useMoveItem`。 */
  const handleDropItem = (targetFolder: string) => {
    const dragged = useUiStore.getState().draggedItem;
    setDragOverFolder(null);
    if (!dragged) return;
    moveItem.mutate({ path: dragged.path, kind: dragged.kind, targetFolder });
  };

  const handlers: TreeHandlers = {
    /**
     * 打开文档（旧版 `handleItemClick` → `openItem` → `loadNote(path, true)`）。
     *
     * 这里只做**一件事**：把该文档登记成当前文档。正文的读取、目录展开、URL 写入都由
     * `DocumentSurface` 在打开时完成——只有它知道「正文是什么时候到的」，也只有它持有
     * 读一次的副作用（正文不进 query cache 的那条规则落在那一边）。
     */
    onOpenNote: (path) => {
      const item = notes.find((entry) => entry.path === path);
      if (item && item.type !== "note") {
        // 媒体查看器属后续计划（设计 §6 的任务切分）。本切片保留旧版 `loadNote` 的树侧
        // 动作，位置感不丢，但**不**按笔记去读一篇媒体文件（那会打出一条必然 404 的请求）。
        expandFolderForNote(path);
        return;
      }
      useDocumentSessionStore.getState().requestOpen(activeId, path);
    },
    onToggleFolder: (path) => toggleFolderExpanded(path),
    onRequestNewNote: (folderPath, anchor) => openDropdown(anchor ?? null, folderPath),
    // 路径与展示名都要：`oldPath` 提交时才用得上（见 `submitNameModal`），而描述文案要的是
    // 目录名本身——把路径当名字显示在嵌套目录上是错的。
    onRequestRenameFolder: (folderPath, folderName) =>
      openNameModal("rename-folder", folderPath, folderName),
    onRequestDeleteFolder: (folderPath, folderName) =>
      confirmDelete(t("folders.confirm_delete", { name: folderName }), () =>
        deleteFolder.mutate(folderPath),
      ),
    // 旧版 `handleDeleteItemClick`（app.js:8475-8482）：`data-type !== 'note'` 的一律走 deleteMedia，
    // 确认文案也随之换 key（`notes.confirm_delete` vs `media.confirm_delete`），
    // 且媒体那条传的是**文件名**而不是笔记名。
    onRequestDeleteNote: (note) => {
      const isNote = note.type === "note";
      const displayName = isNote ? note.name : (note.path.split("/").pop() ?? note.path);
      confirmDelete(
        isNote
          ? t("notes.confirm_delete", { name: displayName })
          : t("media.confirm_delete", { name: displayName }),
        () => (isNote ? deleteNote.mutate(note.path) : deleteMedia.mutate(note.path)),
      );
    },
    onDropItem: handleDropItem,
  };

  const hasAnyEntry = notes.length > 0 || folders.length > 0;

  return (
    <div id="sidebar-file-panel" className="sidebar-file-panel flex h-full flex-col">
      <div id="sidebar-files-header" className="sidebar-files-header flex items-center justify-between px-3 py-2">
        <span>{t("sidebar.files")}</span>
        <button
          id="global-new-button"
          type="button"
          aria-haspopup="menu"
          aria-expanded={newDropdownOpen}
          aria-label={t("sidebar.new_button")}
          onClick={(event) => {
            // 旧版头部的 `@click`：先清掉显式上下文（`dropdownTargetFolder = null`）再开下拉。
            openDropdown(event.currentTarget, null);
          }}
          className="sidebar-new-button flex items-center gap-1 rounded-control bg-accent px-2 py-1 text-xs font-medium text-white"
        >
          <span>{t("sidebar.new_button")}</span>
        </button>
      </div>

      <div id="sidebar-project-tree" className="sidebar-project-tree flex-1 overflow-y-auto p-2">
        {/* 未就绪：**只**渲染面板自己的状态卡（旧版 `index.html:7235-7241`，`role="status"`，
            卡片**不带任何 id**）。工具条、拖拽区、项目根块一律不渲染——旧版把整块挂在
            `x-show="storyProjectReady()"` + `x-show="projectRoot"` 之下（BI-0778 / BI-0779）。
            曾经在这里复用 `ProjectGate`：它把自己的 `#story-project-gate`（以及
            `#story-project-gate-select`）也带到侧栏，与主内容区的同一组件**重复 id**，
            而且等于给一个不存在的项目提供展开/折叠/排序/拖拽。
            入口本身**只**调用 `openProjectCreator()`：表单由 `WorkspaceMain` 渲染一份，
            与主内容区的入口指向同一个实例（旧版语义，`app.js:2784-2797`）。 */}
        {!ready && (
          <div
            role="status"
            className="mt-1 rounded-card border border-dashed border-line bg-inset p-3"
          >
            <div className="text-sm font-medium text-ink">{t("story.project_required")}</div>
            <p className="mt-1 text-xs leading-5 text-ink-3">{t("story.project_entry_description")}</p>
            <button
              type="button"
              onClick={() => openProjectCreator()}
              className="mt-3 w-full rounded-control bg-accent px-2 py-1.5 text-xs font-medium text-white"
            >
              {t("story.create_open_project")}
            </button>
          </div>
        )}

        {ready && (
        <div id="sidebar-project-root" className="sidebar-project-root mb-2 rounded-lg">
          <div className="sidebar-project-root-header flex items-center gap-1 px-2 py-1.5">
            <button
              type="button"
              aria-expanded={projectRootExpanded}
              // 旧版 `index.html:7247`：`(项目名 || 根 id || 活动 id) + ' ' + t('sidebar.project_root')`。
              // `sidebar.project_root` 在两个词表里都不存在（只有 `story.project_root`），
              // 旧版同样渲染出字面 key——保持同一形态，不在这里「顺手修正」。
              aria-label={`${projectLabel} ${t("sidebar.project_root")}`}
              onClick={() => setProjectRootExpanded((expanded) => !expanded)}
              className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-sm font-semibold text-ink"
            >
              <NavArrowRight
                aria-hidden="true"
                className={cn(
                  "h-3.5 w-3.5 shrink-0 transition-transform",
                  projectRootExpanded && "rotate-90",
                )}
              />
              <Folder aria-hidden="true" className="h-4 w-4 shrink-0 text-orange" />
              <span id="project-root-label" className="truncate">
                {projectLabel}
              </span>
            </button>
            <button
              type="button"
              aria-label={t("sidebar.new_note")}
              title={t("sidebar.new_note")}
              onClick={(event) => openDropdown(event.currentTarget, "")}
              className="rounded-chip px-1.5 py-0.5 text-xs text-ink-2"
            >
              +
            </button>
          </div>

          {/* 旧版这里是 `x-show="projectRootExpanded"`（BI-0780）：DOM 保留、只切换显示，
              与 AppShell 折叠态同一条纪律（卸载会带来状态丢失与跨断点的空容器）。 */}
          <div className={cn("border-t border-line px-1.5 pb-1.5", !projectRootExpanded && "hidden")}>
            <FavoritesSection notes={notes} onOpenNote={handlers.onOpenNote} />

            {/* 面板级错误文本：任何失败都必须有可见说明（设计 §8.5 的「无文本说明的 error 状态」）。
                文案由 mutation 的 `onError` 写进 store（`errors.ts` 的 `serverMessage`，
                优先服务端 detail）；完整的 toast 体系（`data-react-toast-region`）属计划 4。 */}
            {panelError ? (
              <div role="alert" className="mb-1 rounded-chip border border-red px-2 py-1 text-xs text-red">
                {panelError}
              </div>
            ) : null}

            <div id="sidebar-tree-toolbar" className="sidebar-tree-toolbar px-2 py-1 text-xs">
              <div className="sidebar-tree-toolbar-main mb-1 flex items-center justify-between">
                <span className="text-ink-3">{t("sidebar.folders_and_notes")}</span>
                <div className="sidebar-tree-toolbar-actions flex gap-0.5">
                  <button
                    type="button"
                    title={t(`sidebar.sort_${sortMode}`)}
                    aria-label={t(`sidebar.sort_${sortMode}`)}
                    onClick={cycleSortMode}
                    className="sidebar-tree-toolbar-action rounded-chip px-1.5 py-0.5 text-xs opacity-70 hover:opacity-100"
                  >
                    {/* 排序指示是**文字**（`A↓` / `🕐↓` 那类），不是图标：
                        它是旧版可观察的内容（`app.js:7002-7010` 的 `sortModeIcons`），
                        换成图形会改变这一格的文本节点。 */}
                    <span>{SORT_ICONS[sortMode]}</span>
                  </button>
                  <button
                    type="button"
                    title={t("sidebar.expand_all")}
                    aria-label={t("sidebar.expand_all")}
                    onClick={() => expandAllFolders(folders)}
                    className="sidebar-tree-toolbar-action rounded-chip px-1.5 py-0.5 text-xs opacity-70 hover:opacity-100"
                  >
                    <Expand aria-hidden="true" className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    title={t("sidebar.collapse_all")}
                    aria-label={t("sidebar.collapse_all")}
                    onClick={collapseAllFolders}
                    className="sidebar-tree-toolbar-action rounded-chip px-1.5 py-0.5 text-xs opacity-70 hover:opacity-100"
                  >
                    <Collapse aria-hidden="true" className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              {/* 双用途：平时是提示文案，拖拽时是「移动到项目根目录」的落点（BI-0783/0784）。 */}
              <div
                id="sidebar-drag-zone"
                className={cn(
                  "sidebar-drag-zone mb-2 flex h-7 items-center justify-center rounded-control border-2 px-2 text-center text-xs font-medium transition-all",
                  draggedItem
                    ? dragOverFolder === ""
                      ? "border-dashed border-accent bg-accent-tint text-accent"
                      : "border-dashed border-line-strong text-ink-2"
                    : "border-transparent text-ink-3",
                )}
                onDragOver={(event) => {
                  event.preventDefault();
                  if (draggedItem) setDragOverFolder("");
                }}
                onDragEnter={(event) => {
                  event.preventDefault();
                  if (draggedItem) setDragOverFolder("");
                }}
                onDragLeave={() => {
                  if (draggedItem) setDragOverFolder(null);
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  handleDropItem("");
                }}
              >
                <span>{draggedItem ? t("sidebar.root_folder") : t("sidebar.drag_hint")}</span>
              </div>
            </div>

            {isLoading && notes.length === 0 && (
              <div
                aria-busy="true"
                aria-label={t("sidebar.loading_notes")}
                role="status"
                className="space-y-1 px-2 py-2"
              >
                {/* 骨架是**静态 CSS**，没有定时器（硬纪律 2）：显示条件只有
                    「首次加载中且还没有数据」这一条。宽度用类名而不是内联像素值——
                    内联样式会压过一切非 `!important` 的类（本项目已经踩过的坑）。 */}
                {SKELETON_ROWS.map((row) => (
                  <div
                    key={row.key}
                    className={cn("flex items-center gap-2 py-1.5", row.indent ? "pl-7 pr-2" : "px-2")}
                  >
                    <div className={cn("shrink-0 animate-pulse rounded bg-hover", row.folder ? "h-4 w-4" : "h-3 w-3")} />
                    <div className={cn("h-3 animate-pulse rounded bg-hover", row.width)} />
                  </div>
                ))}
              </div>
            )}

            {!isLoading && !hasAnyEntry && (
              <div className="px-3 py-4 text-center text-sm text-ink-3">
                <span>{t("sidebar.no_notes_yet")}</span>
                <br />
                <span>{t("sidebar.create_first")}</span>
              </div>
            )}

            <FileTree tree={tree} handlers={handlers} />
          </div>
        </div>
        )}

        {/* 目录加载本身失败（`useNotesQuery` 的 error）：与面板级错误分开一格——它没有
            服务端 detail 可读，只有「加载失败」这一条信息。 */}
        {ready && isError && (
          <div role="alert" className="px-2 py-2 text-xs text-red">
            {t("settings.workspace_load_error")}
          </div>
        )}
      </div>

      {newDropdownOpen && (
        <NewItemDropdown
          position={dropdownPosition(newItemAnchor)}
          onAction={handleNewItemAction}
          onClose={() => setNewDropdownOpen(false)}
        />
      )}

      {templateModalOpen && (
        <TemplateModal
          projectId={activeId}
          // 模板建出来的笔记同样要**打开**（旧版 `_finalizeCreateNote` → `loadNote`）：
          // 正文来自 mutation 的返回值，因此不会再补一条 GET。
          openDocument={openDocumentFromMutation}
          targetFolder={inferredTarget()}
          onClose={() => setTemplateModalOpen(false)}
        />
      )}

      {nameModal && (
        <NameModal
          kind={nameModal.kind}
          targetFolder={nameModal.targetFolder}
          // 展示名 = 路径的最后一段。**必须**从路径推、不能用 `value`：`value` 是输入框里的
          // 实时内容，拿它当描述会让「为文件夹 X 输入新名称」里的 X 跟着用户打字一起变。
          name={nameModal.kind === "rename-folder" ? filenameFromPath(nameModal.targetFolder) : undefined}
          value={nameModal.value}
          error={nameModalError.key}
          errorParams={nameModalError.params}
          busy={createNote.isPending || createFolder.isPending || renameFolder.isPending}
          onSubmit={submitNameModal}
          onChange={(value) => updateNameModalValue(value)}
          onCancel={closeNameModal}
        />
      )}

      {/* 全应用**唯一的**确认框实例。渲染 owner 放在这里是结构性的：本组件在 AppShell 里
          **始终挂载**（折叠态只是宽度置 0 + `md:invisible`，DOM 不卸载），因此面板的删除动作
          与主内容区 `ProjectPanel` 的删除项目都能用到同一个实例。 */}
      {confirmModal && (
        <ConfirmModal
          title={confirmModal.title}
          message={confirmModal.message}
          confirmLabel={confirmModal.confirmLabel}
          cancelLabel={confirmModal.cancelLabel}
          danger={confirmModal.danger}
          onConfirm={runConfirm}
          onCancel={closeConfirm}
        />
      )}
    </div>
  );
}
