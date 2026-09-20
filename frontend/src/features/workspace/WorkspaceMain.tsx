import { useEffect, useRef } from "react";
import { t } from "@app/i18n";
import { filenameFromPath } from "@app/domain/path-utils";
import {
  hydrateAutosaveDelay,
  notePathFromLocation,
  selectActive,
  useDocumentSessionStore,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import DocumentSurface from "./document/DocumentSurface";
import HomeGrid, { type HomepageHandlers } from "./HomeGrid";
import ProjectGate from "./ProjectGate";
import ProjectCreator, { type ProjectDraft } from "./ProjectCreator";
import ProjectPanel from "./ProjectPanel";
import { useDeleteFolder, useDeleteMedia, useDeleteNote } from "./mutations";
import { useFolderTree } from "./useFolderTree";
import {
  useActiveProjectId,
  useClaimProject,
  useCreateProject,
  useProjectReady,
  useProjects,
  useSwitchProject,
} from "./hooks";

/** 取一个按钮的锚点矩形（与 `FilePanel` 的 `rectOf` 同一个口径：只留四个边）。 */
function rectOf(element: HTMLElement) {
  const rect = element.getBoundingClientRect();
  return { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right };
}

/**
 * 主内容区的派发点。**也是项目创建/认领表单的唯一渲染 owner。**
 *
 * 未就绪 → 项目闸门；就绪且没有打开文档 → 首页网格（`HomeGrid`）；有打开文档 →
 * 文档编辑面（`DocumentSurface`）。项目块两种情况都在。
 *
 * **为什么表单在这里只有一份**：Task 5 实测到「面板的未就绪卡片」与「主内容区的闸门」
 * 各自渲染一份 `ProjectCreator`，两处都打开时 DOM 里有 **2 个** `#story-project-setup-id`
 * （严格模式定位器会直接抛错，`aria-live` 区也会变成两个）。旧版只有**一个**创建面：
 * `openStoryProjectCreator()`（`app.js:2784-2797`）把 `storyWorkspaceView` 置为
 * `project-setup`，表单出现在故事工作区里，面板卡片与上下文栏的按钮都指向它。
 * 这里照同一形态做：两个入口都只调用 `ui-store` 的 `openProjectCreator()`，
 * 表单由本组件按 `projectCreatorOpen` 渲染**一份**。
 *
 * `mode="claim"` 的认领入口也在这一份里：闸门的「未见项目」列表给出认领按钮
 * （`ProjectGate` 的 `onClaim`），它带上那个未认领项目的 id → 同一个表单切到认领模式。
 * 这条路径在本切片是**可达**的，所以必须接上，不能留一个到不了的分支。
 *
 * **`useNotesQuery(activeId)` 必须有真实调用方**：项目切换在旧版会打出一串
 * `GET /api/notes?project_id=…`，那是本任务第一个 oracle 用例要比对的东西。
 * 定义了查询却没人调用，新版在切换时**一个笔记请求都不会发**，那条用例就只能把
 * `GET /api/notes`（本切片范围内的行为）塞进未迁移清单——本切片最容易被漏掉的集成缺口。
 * Task 5 的 `useFolderTree` 与 Task 8 的首页会复用同一个 query key，不会因此多打请求。
 */
export default function WorkspaceMain() {
  const { data } = useProjects();
  const { activeId } = useActiveProjectId();
  const ready = useProjectReady();
  const switchProject = useSwitchProject();
  const createProject = useCreateProject();
  const claimProject = useClaimProject();

  const creatorOpen = useUiStore((state) => state.projectCreatorOpen);
  const creatorClaimId = useUiStore((state) => state.projectCreatorClaimId);
  const openProjectCreator = useUiStore((state) => state.openProjectCreator);
  const closeProjectCreator = useUiStore((state) => state.closeProjectCreator);

  const sortMode = useUiStore((state) => state.sortMode);
  const hideUnderscoreFolders = useUiStore((state) => state.hideUnderscoreFolders);
  const selectedHomepageFolder = useUiStore((state) => state.selectedHomepageFolder);
  const goToHomepageFolder = useUiStore((state) => state.goToHomepageFolder);
  const setNewDropdownOpen = useUiStore((state) => state.setNewDropdownOpen);
  const setNewItemAnchor = useUiStore((state) => state.setNewItemAnchor);
  const newDropdownAction = useUiStore((state) => state.newDropdownAction);
  const askConfirm = useUiStore((state) => state.askConfirm);

  /**
   * 首页网格与文件树**共用同一棵派生树**（`useFolderTree` 内部的 `useNotesQuery` 与
   * `selectFolderTree` 缓存），因此把占位换成真实网格不会多打任何请求——
   * 旧版首页与侧栏也是同一份 `this.notes` / `this.folderTree`。
   */
  const { notes, folders, tree, isLoading } = useFolderTree(activeId, {
    sortMode,
    hideUnderscoreFolders,
  });

  const deleteNote = useDeleteNote(activeId);
  const deleteFolder = useDeleteFolder(activeId);
  const deleteMedia = useDeleteMedia(activeId);

  const activeDocument = useDocumentSessionStore(selectActive);

  /**
   * 启动时取一次自动保存的防抖延时（旧版 `loadConfig()`，`app.js:1015` 在 boot 里调）。
   *
   * **必须在启动时取**，不能等第一次打字再懒取：懒取会把 `GET /api/config` 插进
   * 「打字 → 自动保存」所在的录制窗口里，而旧版这一条发生在启动阶段、在窗口之外——
   * 一条时序不对的请求就是一条 oracle 会报出来的假差异。
   */
  useEffect(() => {
    void hydrateAutosaveDelay();
  }, []);

  /**
   * 项目切换 = 关闭当前文档。
   *
   * 旧版 `openStoryProject` 的第一步之一是 `clearProjectDocumentState()`（`app.js:2691`），
   * 它把 `currentNote` 清空、URL 回到首页（`clearCurrentDocumentForStoryProject({updateUrl: true})`）。
   * 少了这一条：切到 B 项目后编辑面仍拿着 A 项目的路径——`data-note-path`、写 history 的深链接、
   * 目录展开都还指着 A 项目的那一篇，而当前项目已经是 B。
   *
   * 写在**第一个** effect 的位置上是有意的：同一次提交里后面的「按 URL 打开」effect
   * 会重新读 `location.pathname`，那时它已经被换回 `/`，于是不会拿旧路径去新项目里开一篇。
   */
  const previousProjectRef = useRef("");
  useEffect(() => {
    if (previousProjectRef.current && previousProjectRef.current !== activeId) {
      useDocumentSessionStore.getState().close();
      if (window.location.pathname !== "/") {
        window.history.replaceState({ homepageFolder: "" }, "", "/");
      }
    }
    previousProjectRef.current = activeId;
  }, [activeId]);

  /**
   * 深链接 / 刷新恢复：URL 里是哪篇笔记就打开哪篇。
   *
   * 对应旧版 `loadItemFromURL()`（`app.js:10737`）→ `loadNote(path, false)`——**不写历史**，
   * 因此刷新与直接进入深链接都不会多出一条后退记录（写历史只在编辑面真正打开一篇文档时发生）。
   * 项目未就绪时不猜（旧版这时直接 `replaceState` 回首页）。
   */
  useEffect(() => {
    if (!ready || !activeId) return;
    const path = notePathFromLocation(window.location.pathname);
    if (!path) return;
    // `dedupeInFlight`：这条 effect 在 StrictMode 下会跑两遍，而旧版由 URL 进入时只发一条
    // `GET /api/notes/<path>`。用户动作（点树/点卡/前进后退）不带这个开关——旧版那些路径
    // 每次都重新 fetch，挂住的请求要靠重发才救得回来。
    useDocumentSessionStore.getState().requestOpen(activeId, path, { dedupeInFlight: true });
  }, [ready, activeId]);

  /**
   * 浏览器前进/后退（设计 §10 Stage 2 的「前进后退与刷新恢复」在本切片的部分实现：
   * 只恢复笔记与首页目录，媒体查看器与面板状态属后续计划，已登记在覆盖台账里）。
   *
   * 位置读数**只**取自 `location.pathname`：旧版 `popstate` 读的是 `event.state.notePath`，
   * 但那份 state 是旧版自己写进去的；新版写 `{ notePath }` 只是为了与旧版的历史条目形态
   * 保持一致，读取口径以 URL 为准则不依赖它（state 在跨版本的历史条目里并不可靠）。
   *
   * **首页目录是这条规则的例外，它有明确的旧版依据**（`app.js:1063-1070`）：回到首页那一支
   * 会读 `event.state.homepageFolder` 恢复目录，state 里没有这个字段才回根。
   * 少了它，「进目录」写下的那条历史条目在后退时**读不回来**——于是 `goToHomepageFolder`
   * 的 `pushState` 变成一次只增加历史长度、不产生任何可观察效果的写入，
   * 而后退从一篇笔记回到首页会把用户丢到项目根（丢位置）。
   */
  useEffect(() => {
    if (!activeId) return;
    const onPopState = (event: PopStateEvent) => {
      const path = notePathFromLocation(window.location.pathname);
      const session = useDocumentSessionStore.getState();
      if (path) {
        session.requestOpen(activeId, path);
        return;
      }
      // 回到首页：旧版 popstate 的 else 分支（`currentNote = ''`）——关闭当前文档。
      session.close();
      const state = event.state as { homepageFolder?: unknown } | null;
      // 只有真的是字符串才用它：`homepageFolder: undefined` 与「state 里没有这个字段」
      // 在旧版是同一支（回根），把 `undefined` 当目录会让所选目录变成 `"undefined"`。
      goToHomepageFolder(state && typeof state.homepageFolder === "string" ? state.homepageFolder : "");
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [activeId, goToHomepageFolder]);

  /**
   * 首页导航（旧版 `goToHomepageFolder`，`app.js:14993-15016`）。
   *
   * 三件事，逐条对齐：关掉当前文档（`currentNote = ''` + `noteContent = ''` 在本切片就是
   * 关闭文档会话）、换当前目录、`pushState({ homepageFolder }, '', '/')`。
   *
   * 面包屑的根那节与目录卡走的是**同一个**入口（旧版也是同一个方法，`index.html:9040`），
   * 只是路径分别是 `''` 与目录路径——因此「回首页」不需要第二个 handler，
   * `goHome`（`app.js:15019-15046`）多出来的只是清撤销栈，那是计划 6 的编辑器状态。
   */
  const openHomepageFolder = (path: string) => {
    useDocumentSessionStore.getState().close();
    goToHomepageFolder(path || "");
    window.history.pushState({ homepageFolder: path || "" }, "", "/");
  };

  /** 危险动作的确认出参（与 `FilePanel` 的 `confirmDelete` 同形：确认框是全局唯一的那一个）。 */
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
   * 首页网格的动作出口。确认文案逐条对齐旧版的三个调用点：
   * `deleteFolder`（`app.js:11446` 用**目录名**）、`deleteNote`（`:12042` 用**笔记名**）、
   * `deleteMedia`（`:9259-9261` 用**文件名**——不是笔记名，媒体条目的 `name` 是别名）。
   */
  const handlers: HomepageHandlers = {
    onOpenFolder: openHomepageFolder,
    /**
     * 打开一张卡。
     *
     * **媒体条目的「打开」在本切片不实现**（媒体查看器属计划 6），这一行就是那条守卫：
     * 少了它，点一张图片会走 `requestOpen` → `DocumentSurface` 去 `GET /api/notes/<图片>.png`
     * ——一条旧版不存在的请求（旧版走 `viewMedia`，读的是同一个 URL 但语义是图片的二进制，
     * 而这个切片没有承载它的表面）。删除那一侧不受影响：`HomeGrid` 已经按类型分流到
     * `onDeleteMedia` 了。
     */
    onOpenItem: (path, type) => {
      if (type !== "note") return;
      useDocumentSessionStore.getState().requestOpen(activeId, path);
    },
    onDeleteFolder: (path, name) =>
      confirmDelete(t("folders.confirm_delete", { name }), () => deleteFolder.mutate(path)),
    onDeleteNote: (path, name) =>
      confirmDelete(t("notes.confirm_delete", { name }), () => deleteNote.mutate(path)),
    onDeleteMedia: (path) =>
      confirmDelete(
        t("media.confirm_delete", { name: filenameFromPath(path) }),
        () => deleteMedia.mutate(path),
      ),
    /**
     * 统计条/欢迎态的「新建」（旧版 `dropdownTargetFolder = selectedHomepageFolder;
     * toggleNewDropdown($event)`）：走的**就是**侧栏那一个下拉实例，因此这里只写 store 的
     * 开关，`FilePanel` 会照着渲染。落点由 `FilePanel` 的 `inferredNewItemTargetFolder`
     * 算出（`dropdownTargetFolder` 为空 → `selectedHomepageFolder`），与旧版这条路径同果。
     *
     * **锚点也由这里写进 store**（原先是登记在案的 Bundle B 缺口：位置是 `FilePanel` 的本地
     * state，主内容区够不到，于是首次从首页打开时下拉落在 `{0, 0}`）。现在两边都写
     * `newItemAnchor`，`FilePanel` 统一按它定位——与旧版读被点按钮的
     * `getBoundingClientRect()`（`app.js:11011`）同形。
     */
    onNewItem: (anchor) => {
      setNewItemAnchor(anchor ? rectOf(anchor) : null);
      setNewDropdownOpen(true, newDropdownAction);
    },
  };

  const projects = data?.projects ?? [];
  const unclaimed = data?.unclaimed_projects ?? [];

  const handleSubmit = (draft: ProjectDraft) => {
    const done = { onSuccess: () => closeProjectCreator() };
    if (creatorClaimId) {
      claimProject.mutate({ ...draft, project_id: creatorClaimId }, done);
      return;
    }
    createProject.mutate(draft, done);
  };

  return (
    <div id="main-content-area" className="h-full overflow-y-auto p-4">
      {creatorOpen ? (
        <ProjectCreator
          mode={creatorClaimId ? "claim" : "create"}
          projectId={creatorClaimId}
          onSubmit={handleSubmit}
          onCancel={closeProjectCreator}
        />
      ) : ready ? (
        <div className="space-y-4">
          {/* 有打开文档 → 文档编辑面；否则首页网格（旧版 `index.html:8953` 那一段的
              `x-if="!currentNote && !currentMedia"`）。
              两态互斥由**文档会话**决定，而不是首页自己的开关：文档会话是「当前文档」的
              唯一事实源（Task 7），再放一个 `homepageVisible` 就是第二个事实源。
              `ProjectPanel` **两种情况下都渲染**：它是项目切换的唯一入口，把它挪进其中一个分支
              会让「打开文档后切不了项目」——而项目切换在旧版永远可达。 */}
          {activeDocument ? (
            // 占位编辑面需要一个有界高度（textarea 靠 flex-1 撑开）；下一行的高度随
            // 真实编辑器（CM6，计划 6）一起再定。
            <div className="flex min-h-[480px] flex-col">
              {/* `projectId` 取**条目自己**的，而不是当前的 `activeId`：项目切换的那一次提交里，
                  子组件的 effect 会先于本组件的 `close()` 跑（React 的被动效应子先父后），
                  两边会短暂地看到「新项目 + 旧路径」。
                  读取（会话 store 按文档身份）与保存（`saveNow()` 取条目自己的 projectId/path）
                  都已经不看这个 prop，所以它不是取数或写入的风险点；剩下受影响的是三件小事：
                  写 history 的深链接、`expandFolderForNote(path)`、以及 `data-note-path`。
                  取条目自己的身份，是为了让这三件也永远与「当前是哪篇文档」一致。 */}
              <DocumentSurface projectId={activeDocument.projectId} path={activeDocument.path} />
            </div>
          ) : (
            <HomeGrid
              projectReady={ready}
              tree={tree}
              notes={notes}
              folders={folders}
              selectedFolder={selectedHomepageFolder}
              loading={isLoading}
              handlers={handlers}
            />
          )}
          <ProjectPanel />
        </div>
      ) : (
        <ProjectGate
          projects={projects}
          unclaimed={unclaimed}
          onSelect={(projectId) => switchProject.mutate(projectId)}
          onCreate={() => openProjectCreator()}
          onClaim={(projectId) => openProjectCreator(projectId)}
        />
      )}
    </div>
  );
}
