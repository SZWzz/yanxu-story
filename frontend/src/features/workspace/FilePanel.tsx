import { useState } from "react";
import { Collapse, Expand, Folder, NavArrowRight } from "@app/design/icons";
import { SORT_ICONS } from "@app/domain/sort";
import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
import { cn } from "@app/utils/cn";
import FavoritesSection from "./FavoritesSection";
import FileTree from "./FileTree";
import ProjectCreator, { type ProjectDraft } from "./ProjectCreator";
import { useActiveProjectId, useClaimProject, useCreateProject, useProjectReady, useProjects } from "./hooks";
import type { TreeHandlers } from "./TreeRow";
import { useFolderTree } from "./useFolderTree";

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
 * 文件面板：外壳 + 项目根 + 收藏区 + 工具条 + 拖拽区 + 文件树。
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
 */
export default function FilePanel() {
  const ready = useProjectReady();
  const { activeId } = useActiveProjectId();
  const { data } = useProjects();
  const createProject = useCreateProject();
  const claimProject = useClaimProject();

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
  const draggedItem = useUiStore((state) => state.draggedItem);
  const dragOverFolder = useUiStore((state) => state.dragOverFolder);
  const setDragOverFolder = useUiStore((state) => state.setDragOverFolder);

  // `projectRootExpanded` 是**面板本地**状态，默认 true（旧版 `app.js:438` 的字段初始化）。
  // 它不属于 ui-store：Task 1 的 store 契约里没有这个字段，而「面板内的一处折叠」不需要
  // 跨组件可见。它**只**决定项目块内容的显示；拖拽态与展开态都在 store 里（硬纪律 2）。
  const [projectRootExpanded, setProjectRootExpanded] = useState(true);
  // 新建下拉的目标目录（旧版 `dropdownTargetFolder` 的三态：null=无显式上下文、''=项目根）。
  // 下拉本体与命名模态是 Task 6 的 `NewItemDropdown` / `NameModal`，本任务只把上下文记下来。
  const [dropdownTargetFolder, setDropdownTargetFolder] = useState<string | null>(null);
  const [creator, setCreator] = useState<{ mode: "create" | "claim"; projectId?: string } | null>(null);

  const { notes, folders, tree, projectRoot, isLoading, isError } = useFolderTree(activeId, {
    sortMode,
    hideUnderscoreFolders,
  });

  const projects = data?.projects ?? [];
  const activeProject = projects.find((project) => project.id === activeId) ?? null;
  // 三级回退（旧版 `index.html:7249`）：项目名 → 项目根 id → 活动项目 id。
  // 末尾的 `|| ""` 保证未选项目时渲染的是空串而不是 `undefined` 文案。
  const projectLabel = activeProject?.name || projectRoot?.id || activeId || "";

  const handlers: TreeHandlers = {
    // 打开文档本体归 Task 7 的文档会话；本任务先做旧版 `loadNote` 的树侧动作
    // （`app.js:10603` 在打开后展开该文档所在的各级目录），否则从树里打开深层文档时
    // 用户看不到自己点的是哪一条。
    onOpenNote: (path) => expandFolderForNote(path),
    onToggleFolder: (path) => toggleFolderExpanded(path),
    onRequestNewNote: (folderPath) => {
      setDropdownTargetFolder(folderPath);
      setNewDropdownOpen(true, newDropdownAction);
    },
    // 重命名 / 删除的模态与请求是 Task 6 的 `NameModal` / `ConfirmModal`，本任务**不预先造**
    // 一半的实现：三个出口在这里显式空置（`TreeRow` 已经把 `path` 与 `name` 一并递上来，
    // Task 6 接上时不需要改树）。空置的是**动作**，不是按钮——按钮、可访问名与回调接线
    // 都已经由 FileTree.test.tsx 的用例钉住。
    onRequestRenameFolder: () => undefined,
    onRequestDeleteFolder: () => undefined,
    onRequestDeleteNote: () => undefined,
  };

  const hasAnyEntry = notes.length > 0 || folders.length > 0;

  // 面板内的项目创建/认领表单。与 WorkspaceMain 用的是同一对 mutation 与同一个
  // `ProjectCreator`：闸门的创建入口必须是**同一个**（BC-0011「唯一入口」），
  // 因此这里不做第二套请求路径，只换承载它的位置。
  const creatorForm = creator ? (
    <ProjectCreator
      mode={creator.mode}
      projectId={creator.projectId}
      onSubmit={(draft: ProjectDraft) => {
        const done = { onSuccess: () => setCreator(null) };
        if (creator.mode === "claim" && creator.projectId) {
          claimProject.mutate({ ...draft, project_id: creator.projectId }, done);
          return;
        }
        createProject.mutate(draft, done);
      }}
      onCancel={() => setCreator(null)}
    />
  ) : null;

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
          onClick={() => {
            // 旧版头部的 `@click`：先清掉显式上下文（`dropdownTargetFolder = null`）再开下拉。
            setDropdownTargetFolder(null);
            setNewDropdownOpen(true, newDropdownAction);
          }}
          className="sidebar-new-button flex items-center gap-1 rounded-control bg-accent px-2 py-1 text-xs font-medium text-white"
        >
          <span>{t("sidebar.new_button")}</span>
        </button>
      </div>

      <div id="sidebar-project-tree" className="sidebar-project-tree flex-1 overflow-y-auto p-2">
        {creator && creatorForm}

        {/* 未就绪：**只**渲染面板自己的状态卡（旧版 `index.html:7235-7241`，`role="status"`，
            卡片**不带任何 id**）。工具条、拖拽区、项目根块一律不渲染——旧版把整块挂在
            `x-show="storyProjectReady()"` + `x-show="projectRoot"` 之下（BI-0778 / BI-0779）。
            曾经在这里复用 `ProjectGate`：它把自己的 `#story-project-gate`（以及
            `#story-project-gate-select`）也带到侧栏，与主内容区的同一组件**重复 id**，
            而且等于给一个不存在的项目提供展开/折叠/排序/拖拽。 */}
        {!creator && !ready && (
          <div
            role="status"
            className="mt-1 rounded-card border border-dashed border-line bg-inset p-3"
          >
            <div className="text-sm font-medium text-ink">{t("story.project_required")}</div>
            <p className="mt-1 text-xs leading-5 text-ink-3">{t("story.project_entry_description")}</p>
            <button
              type="button"
              onClick={() => setCreator({ mode: "create" })}
              className="mt-3 w-full rounded-control bg-accent px-2 py-1.5 text-xs font-medium text-white"
            >
              {t("story.create_open_project")}
            </button>
          </div>
        )}

        {!creator && ready && (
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
              onClick={() => {
                setDropdownTargetFolder("");
                setNewDropdownOpen(true, newDropdownAction);
              }}
              className="rounded-chip px-1.5 py-0.5 text-xs text-ink-2"
            >
              +
            </button>
          </div>

          {/* 旧版这里是 `x-show="projectRootExpanded"`（BI-0780）：DOM 保留、只切换显示，
              与 AppShell 折叠态同一条纪律（卸载会带来状态丢失与跨断点的空容器）。 */}
          <div className={cn("border-t border-line px-1.5 pb-1.5", !projectRootExpanded && "hidden")}>
            <FavoritesSection notes={notes} onOpenNote={handlers.onOpenNote} />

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
                  // 移动请求归 Task 6（`move.failed_note` / `folders.cannot_move_into_self`）。
                  event.preventDefault();
                  if (draggedItem) setDragOverFolder(null);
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

        {/* 面板级错误文本：任何失败都必须有可见说明（设计 §8.5 的「无文本说明的 error 状态」）。
            文案沿用既有词表里的工作区加载失败 key——Task 6 的 errors.ts 会用服务端消息替换它。 */}
        {!creator && isError && (
          <div role="alert" className="px-2 py-2 text-xs text-red">
            {t("settings.workspace_load_error")}
          </div>
        )}
      </div>
    </div>
  );
}
