import { useState } from "react";
import { t } from "@app/i18n";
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
 * 主内容区的派发点。
 *
 * 未就绪 → 项目闸门；就绪 → 首页占位（Task 8 的网格）+ 项目块。
 * 文档编辑面在 Task 7 接进来。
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
  const [creator, setCreator] = useState<{ mode: "create" | "claim"; projectId?: string } | null>(null);

  const projects = data?.projects ?? [];
  const unclaimed = data?.unclaimed_projects ?? [];

  if (creator) {
    const handleSubmit = (draft: ProjectDraft) => {
      const done = { onSuccess: () => setCreator(null) };
      if (creator.mode === "claim" && creator.projectId) {
        claimProject.mutate({ ...draft, project_id: creator.projectId }, done);
        return;
      }
      createProject.mutate(draft, done);
    };
    return (
      <div id="main-content-area" className="h-full overflow-y-auto p-4">
        <ProjectCreator
          mode={creator.mode}
          projectId={creator.projectId}
          onSubmit={handleSubmit}
          onCancel={() => setCreator(null)}
        />
      </div>
    );
  }

  return (
    <div id="main-content-area" className="h-full overflow-y-auto p-4">
      {ready ? (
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
          onCreate={() => setCreator({ mode: "create" })}
          onClaim={(projectId) => setCreator({ mode: "claim", projectId })}
        />
      )}
    </div>
  );
}
