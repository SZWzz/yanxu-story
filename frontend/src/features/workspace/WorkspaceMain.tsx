import { useEffect, useRef } from "react";
import { t } from "@app/i18n";
import {
  notePathFromLocation,
  selectActive,
  useDocumentSessionStore,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import DocumentSurface from "./document/DocumentSurface";
import ProjectGate from "./ProjectGate";
import ProjectCreator, { type ProjectDraft } from "./ProjectCreator";
import ProjectPanel from "./ProjectPanel";
import {
  useActiveProjectId,
  useClaimProject,
  useCreateProject,
  useNotesQuery,
  useProjectReady,
  useProjects,
  useSwitchProject,
} from "./hooks";

/**
 * 主内容区的派发点。**也是项目创建/认领表单的唯一渲染 owner。**
 *
 * 未就绪 → 项目闸门；就绪 → 首页占位（Task 8 的网格）+ 项目块。
 * 文档编辑面在 Task 7 接进来。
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
  const notes = useNotesQuery(activeId);
  const switchProject = useSwitchProject();
  const createProject = useCreateProject();
  const claimProject = useClaimProject();

  const creatorOpen = useUiStore((state) => state.projectCreatorOpen);
  const creatorClaimId = useUiStore((state) => state.projectCreatorClaimId);
  const openProjectCreator = useUiStore((state) => state.openProjectCreator);
  const closeProjectCreator = useUiStore((state) => state.closeProjectCreator);

  const activeDocument = useDocumentSessionStore(selectActive);

  /**
   * 项目切换 = 关闭当前文档。
   *
   * 旧版 `openStoryProject` 的第一步之一是 `clearProjectDocumentState()`（`app.js:2691`），
   * 它把 `currentNote` 清空、URL 回到首页（`clearCurrentDocumentForStoryProject({updateUrl: true})`）。
   * 少了这一条：切到 B 项目后编辑面仍拿着 A 项目的路径，`DocumentSurface` 会去 B 项目里
   * 读同一篇笔记——一条旧版不存在的请求，而且读到的内容与作者以为的那篇无关。
   *
   * 写在**第一个** effect 的位置上是有意的：同一次提交里后面的「按 URL 打开」effect
   * 会重新读 `location.pathname`，那时它已经被换回 `/`，于是不会用新项目去打开旧路径。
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
    useDocumentSessionStore.getState().requestOpen(activeId, path);
  }, [ready, activeId]);

  /**
   * 浏览器前进/后退（设计 §10 Stage 2 的「前进后退与刷新恢复」在本切片的部分实现：
   * 只恢复笔记与首页目录，媒体查看器与面板状态属后续计划，已登记在覆盖台账里）。
   *
   * 位置读数**只**取自 `location.pathname`：旧版 `popstate` 读的是 `event.state.notePath`，
   * 但那份 state 是旧版自己写进去的；新版写 `{ notePath }` 只是为了与旧版的历史条目形态
   * 保持一致，读取口径以 URL 为准则不依赖它（state 在跨版本的历史条目里并不可靠）。
   */
  useEffect(() => {
    if (!activeId) return;
    const onPopState = () => {
      const path = notePathFromLocation(window.location.pathname);
      const session = useDocumentSessionStore.getState();
      // 回到首页：旧版 popstate 的 else 分支（`currentNote = ''`）——关闭当前文档。
      if (!path) {
        session.close();
        return;
      }
      session.requestOpen(activeId, path);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [activeId]);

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
          {/* 有打开文档 → 文档编辑面；否则首页网格占位（Task 8 会用真实网格替换）。
              `ProjectPanel` **两种情况下都渲染**：它是项目切换的唯一入口，把它挪进占位分支
              会让「打开文档后切不了项目」——而项目切换在旧版永远可达。 */}
          {activeDocument ? (
            // 占位编辑面需要一个有界高度（textarea 靠 flex-1 撑开）；下一行的高度随
            // 真实编辑器（CM6，计划 6）一起再定。
            <div className="flex min-h-[480px] flex-col">
              <DocumentSurface projectId={activeId} path={activeDocument.path} />
            </div>
          ) : (
            <div className="rounded-card border border-line bg-surface p-6" role="status">
              {/* 首页网格占位：Task 8 会用真实网格替换，届时这一行连同它的中文占位一起删掉。
                  这里刻意用字面量而不是词表 key——词表里没有「共 N 篇笔记」这类计数文案，
                  而为了一个会被替换掉的占位去扩词表，是把临时物的成本永久化。 */}
              <p className="text-sm text-ink-2">{`共 ${notes.data?.notes.length ?? 0} 篇笔记`}</p>
            </div>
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
