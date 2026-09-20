import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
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
          <div className="rounded-card border border-line bg-surface p-6" role="status">
            {/* 首页网格占位：Task 8 会用真实网格替换，届时这一行连同它的中文占位一起删掉。
                这里刻意用字面量而不是词表 key——词表里没有「共 N 篇笔记」这类计数文案，
                而为了一个会被替换掉的占位去扩词表，是把临时物的成本永久化。 */}
            <p className="text-sm text-ink-2">{`共 ${notes.data?.notes.length ?? 0} 篇笔记`}</p>
          </div>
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
