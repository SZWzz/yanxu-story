import type { DragEvent, KeyboardEvent, MouseEvent } from "react";
import type { FolderNode, NoteSummary } from "@app/domain/folder-tree";
import type { SortMode } from "@app/domain/sort";
import { getFolderSortComparator } from "@app/domain/sort";
import { EditPencil, NavArrowRight, PagePlus, Trash, mediaIconFor, type MediaKind } from "@app/design/icons";
import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
import { cn } from "@app/utils/cn";

/**
 * 拖拽 MIME —— **隐性契约，必须逐字保留**（Global Constraints「必须保留的既有探针与锚点」）。
 *
 * 来源是冻结的迁移层 `react/app/WorkspaceFilePanel.tsx:351-353`。两版同用一个 MIME
 * 才能在切换阶段互拖；改名会让「旧版拖到新版」静默变成 no-op（拖拽不报错，只是什么也不发生）。
 */
export const DRAG_PATH_MIME = "text/storyide-path";
export const DRAG_KIND_MIME = "text/storyide-kind";

/**
 * 树行的动作出口。组件本身**不碰 service、不碰 localStorage**——它只把「用户点了哪一行」
 * 报上去，具体请求由 FilePanel 转发给 Task 6 的 mutation。
 */
export type TreeHandlers = {
  onOpenNote: (path: string) => void;
  onToggleFolder: (path: string) => void;
  /** `anchor` 是触发它的按钮：下拉要贴着它定位（旧版从 `event.target` 取 `getBoundingClientRect`）。 */
  onRequestNewNote: (folderPath: string, anchor?: HTMLElement) => void;
  onRequestRenameFolder: (folderPath: string, folderName: string) => void;
  onRequestDeleteFolder: (folderPath: string, folderName: string) => void;
  onRequestDeleteNote: (note: NoteSummary) => void;
  /** 有东西被拖到某个目录行上（`''` 表示项目根，由面板的拖拽区承担）。 */
  onDropItem: (targetFolder: string) => void;
};

type TreeRowProps = {
  handlers: TreeHandlers;
  /** 文件夹行（与 `note` 二选一）。 */
  folder?: FolderNode;
  /** 笔记/媒体行。 */
  note?: NoteSummary;
};

/** 子目录顺序：旧版 `getFolderSortComparator()`（`app.js:8572-8574`），只有 z-a 与默认两档。 */
export function sortedFolderNodes(node: FolderNode, sortMode: SortMode): FolderNode[] {
  return Object.values(node.children).sort(getFolderSortComparator(sortMode));
}

/**
 * 文件树的一行：文件夹行或笔记行。
 *
 * **两种行都显式给 `aria-label`**，都不靠「按内容取名」：
 * - **文件夹行**：名字必须是 `展开文件夹 <name>`（`react-workspace-migration.spec.mjs:21` 用
 *   `getByRole("button", { name: /展开文件夹 chapters/ })` 锁住了这个形态），而行内只有「名字」
 *   一个文本节点——按内容取名只会得到 `第一卷`。实测：删掉这个 `aria-label`，FileTree 的两条用例
 *   立刻红在 `Unable to find ... name "展开文件夹 第一卷"`。
 * - **笔记行**：必须显式命名，因为行内嵌着一个带 `aria-label` 的删除按钮，而**真实浏览器推导行名
 *   时会把后代控件（control）的 `aria-label` 计入**。不写显式 `aria-label` 时行名会变成
 *   `草稿 删除文件：草稿`，于是冻结写法 `getByRole("button", { name: "草稿" })` 会**同时命中行与
 *   删除按钮**（Playwright 未给 `exact: true` 时把 `=` 放宽成 `*=`）→ 严格模式违规。
 *   旧版的行是普通 `<div>`（`app.js:8596`），只会命中一个。
 *
 * **这条缺陷在 jsdom 里看不见，原因是测试侧的实现细节、不是事实**：`dom-accessibility-api`
 * 递归时跳过嵌套控件（`skipToStep2E = context.recursion && isControl(current)`）。所以
 * 「删掉笔记行的 `aria-label`，单测仍全绿」只证明了两侧口径不同，**不能**证明这个属性冗余
 * （同一份代码在真实浏览器里的行名是被污染的）。浏览器侧的后果由 Task 10 的 oracle 用例覆盖；
 * 本任务先在 `FileTree.test.tsx` 里用一条结构断言（行上存在 `aria-label` 且等于笔记名）钉住它。
 *
 * 行的角色是 `role="button"`（而不是 `<button>`）+ 内部真按钮：旧版行是 `<div onclick>`
 * 套 `<button onclick>`，照抄成 `<button>` 套 `<button>` 会触发 React 的嵌套校验告警，
 * 而 `next-shell.spec.mjs` 有一条「页面无控制台错误」的用例。
 */
export default function TreeRow({ handlers, folder, note }: TreeRowProps) {
  const expandedFolders = useUiStore((state) => state.expandedFolders);
  const toggleFolderExpanded = useUiStore((state) => state.toggleFolderExpanded);
  const dragOverFolder = useUiStore((state) => state.dragOverFolder);
  const setDragOverFolder = useUiStore((state) => state.setDragOverFolder);
  const setDraggedItem = useUiStore((state) => state.setDraggedItem);
  const sortMode = useUiStore((state) => state.sortMode);

  if (folder) {
    const expanded = expandedFolders.has(folder.path);
    const isEmpty = folder.notes.length === 0 && Object.keys(folder.children).length === 0;
    const isDragOver = dragOverFolder === folder.path;

    const beginDrag = (event: DragEvent<HTMLDivElement>) => {
      event.dataTransfer.setData(DRAG_PATH_MIME, folder.path);
      event.dataTransfer.setData(DRAG_KIND_MIME, "folder");
      event.dataTransfer.effectAllowed = "move";
      setDraggedItem({ path: folder.path, kind: "folder" });
    };
    const stopRowClick = (event: MouseEvent<HTMLDivElement>) => event.stopPropagation();
    const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
      // **冒泡守卫**（与 `HomeGrid.activateCard` 同一形态、同一缺陷）：行内的三个 hover 按钮
      // （新建/重命名/删除）都是这一行的**后代**，在它们上面按 Enter/Space 会冒泡到这里——
      // 执行的是「展开/折叠目录」而不是那个按钮，`preventDefault` 还会取消按钮自身的 Enter 激活。
      // 鼠标路径靠 `stopRowClick` 与断言守住，键盘路径原先一条断言都没有。
      if (event.target !== event.currentTarget) return;
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      handlers.onToggleFolder(folder.path);
    };

    return (
      <div>
        <div
          className={cn(
            "folder-item hover-accent group relative flex cursor-pointer items-center gap-1 rounded-chip px-2 py-1 text-sm text-ink hover:bg-hover",
            isDragOver && "drag-item-over bg-accent-tint",
          )}
          data-path={folder.path}
          data-name={folder.name}
          role="button"
          tabIndex={0}
          aria-label={`展开文件夹 ${folder.name}`}
          aria-expanded={expanded}
          draggable
          onDragStart={beginDrag}
          onDragEnd={() => setDraggedItem(null)}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOverFolder(folder.path);
          }}
          onDragEnter={(event) => {
            event.preventDefault();
            setDragOverFolder(folder.path);
          }}
          onDragLeave={() => setDragOverFolder(null)}
          onDrop={(event) => {
            // 移动请求由面板转发给 Task 6 的 `useMoveItem`（守卫与文案在那里）。
            // `stopPropagation` 不能少：外层还有嵌套的目录行，不拦住会让一次投放
            // 同时落到祖先目录上（旧版靠每个目录各自 `ondrop` 处理，没有冒泡这回事）。
            event.preventDefault();
            event.stopPropagation();
            setDragOverFolder(null);
            handlers.onDropItem(folder.path);
          }}
          onClick={() => handlers.onToggleFolder(folder.path)}
          onKeyDown={onKeyDown}
        >
          <span
            aria-hidden="true"
            className={cn(
              "flex h-4 w-4 shrink-0 items-center justify-center text-ink-3 transition-transform",
              expanded && "rotate-90",
            )}
          >
            <NavArrowRight />
          </span>
          <span className="flex min-w-0 flex-1 items-center gap-1 overflow-hidden" title={folder.name}>
            <span className="truncate font-medium">{folder.name}</span>
            {isEmpty && expanded && (
              <span className="text-xs font-normal text-ink-3">{`(${t("folders.empty")})`}</span>
            )}
          </span>
          {/* 行内按钮**绝对定位**在右端，而不是作为 flex 子项：旧版就是 `absolute right-2`
              + `pointer-events: none`（`index.html:1540` 起的 `.hover-buttons` 规则）。
              排在流里的后果实测过：一整行的几何中心会落到按钮上，于是点击「文件夹行」
              实际点到了「新建文档」按钮——树看起来点不动。`opacity-0` 时还要 `pointer-events-none`，
              否则用户会点到看不见的按钮。 */}
          <span
            className="hover-buttons absolute right-2 top-1/2 flex -translate-y-1/2 gap-1 opacity-0 pointer-events-none transition-opacity group-hover:opacity-100 group-hover:pointer-events-auto group-focus-within:opacity-100 group-focus-within:pointer-events-auto"
            onClick={stopRowClick}
          >
            <button
              type="button"
              className="rounded-chip bg-inset px-1.5 py-0.5 text-xs text-ink-2"
              aria-label={t("sidebar.new_note_in_folder", { name: folder.name })}
              title={t("sidebar.new_note")}
              onClick={(event) => handlers.onRequestNewNote(folder.path, event.currentTarget)}
            >
              <PagePlus aria-hidden="true" className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              className="rounded-chip bg-inset px-1.5 py-0.5 text-xs text-ink-2"
              aria-label={t("sidebar.rename_folder_for", { name: folder.name })}
              title={t("sidebar.rename_folder")}
              onClick={() => handlers.onRequestRenameFolder(folder.path, folder.name)}
            >
              <EditPencil aria-hidden="true" className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              className="rounded-chip bg-inset px-1 py-0.5 text-xs text-red"
              aria-label={t("sidebar.delete_folder_for", { name: folder.name })}
              title={t("sidebar.delete_folder")}
              onClick={() => handlers.onRequestDeleteFolder(folder.path, folder.name)}
            >
              <Trash aria-hidden="true" className="h-3.5 w-3.5" />
            </button>
          </span>
        </div>

        {expanded && (
          <div className="folder-contents pl-2.5">
            {sortedFolderNodes(folder, sortMode).map((child) => (
              <TreeRow key={child.path} folder={child} handlers={handlers} />
            ))}
            {folder.notes.map((item) => (
              <TreeRow key={item.path} note={item} handlers={handlers} />
            ))}
          </div>
        )}
      </div>
    );
  }

  if (!note) return null;

  const MediaIcon = mediaIconFor(note.type as MediaKind);
  // 删除按钮的 title 按类型分档（旧版 `renderNoteItem` 的三分支，`app.js:8600-8606`）。
  const deleteTitle = note.type === "note"
    ? t("toolbar.delete_note")
    : note.type === "drawing"
      ? t("toolbar.delete_drawing")
      : t("toolbar.delete_image");

  return (
    <div
      className="note-item hover-accent group relative flex cursor-pointer items-center gap-1 rounded-chip px-2 py-1 text-sm text-ink hover:bg-hover"
      data-path={note.path}
      data-name={note.name}
      data-type={note.type}
      role="button"
      tabIndex={0}
      aria-label={note.name}
      draggable
      onDragStart={(event) => {
        event.dataTransfer.setData(DRAG_PATH_MIME, note.path);
        event.dataTransfer.setData(DRAG_KIND_MIME, note.type || "note");
        event.dataTransfer.effectAllowed = "move";
        // 端点选择靠 `kind`：`note` 之外的类型（image/audio/video/document/drawing）
        // 一律走 `/api/media/move`（旧版 `isMedia = !isFolder && !isNote`）。
        setDraggedItem({ path: note.path, kind: note.type === "note" ? "note" : "media" });
      }}
      onDragEnd={() => setDraggedItem(null)}
      onClick={() => handlers.onOpenNote(note.path)}
      onKeyDown={(event) => {
        // 同上：行内的删除按钮是这一行的后代，键盘事件会冒泡上来。
        if (event.target !== event.currentTarget) return;
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        handlers.onOpenNote(note.path);
      }}
    >
      {MediaIcon ? (
        <MediaIcon aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-ink-3" />
      ) : null}
      <span className="truncate pr-7" title={note.name}>
        {note.name}
      </span>
      <button
        type="button"
        className="note-delete-btn absolute right-2 top-1/2 -translate-y-1/2 rounded-chip px-1 py-0.5 text-xs text-red opacity-0 pointer-events-none transition-opacity group-hover:opacity-100 group-hover:pointer-events-auto group-focus-within:opacity-100 group-focus-within:pointer-events-auto"
        aria-label={t("sidebar.delete_file_for", { name: note.name })}
        title={deleteTitle}
        onClick={(event) => {
          // 旧版 `handleDeleteItemClick` 先 `stopPropagation()` 再删除，否则会顺带打开该笔记。
          event.stopPropagation();
          handlers.onRequestDeleteNote(note);
        }}
      >
        <Trash aria-hidden="true" className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
