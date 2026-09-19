import { useEffect, useLayoutEffect, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createProjectService } from "../services/project-service";
import type { WorkspaceSnapshot } from "./workspace-types";
import { activateWorkspaceProject, invokeWorkspace, registerWorkspaceProject, setWorkspaceProjectDraft } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type StoryProjectSetupProps = { initialSnapshot: WorkspaceSnapshot };

const projectService = createProjectService(createApiClient());

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "项目创建失败，请稍后重试。";
}

export default function StoryProjectSetup({ initialSnapshot }: StoryProjectSetupProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [projectId, setProjectId] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [completed, setCompleted] = useState(false);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    if (snapshot.storyProjectClaimId) setProjectId(snapshot.storyProjectClaimId);
  }, [snapshot.storyProjectClaimId]);

  useLayoutEffect(() => {
    if (snapshot.storyWorkspaceView !== "project-setup") return;
    document.getElementById("legacy-story-project-setup")?.remove();
  }, [snapshot.storyWorkspaceView]);

  if (completed || !snapshot.storyWorkspaceOpen || snapshot.storyWorkspaceView !== "project-setup") return null;

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    const id = String(formData.get("project_id") || projectId).trim();
    const displayName = String(formData.get("name") || name).trim();
    const projectDescription = String(formData.get("description") || description).trim();
    if (!id || !displayName || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(id)) return;
    setBusy(true);
    setError("");
    try {
      if (snapshot.storyProjectClaimId) {
        // Claiming an existing unclaimed project still uses the established
        // host action because its server-side pending claim state is private
        // to the legacy controller during this migration slice.
        setWorkspaceProjectDraft({ project_id: id, name: displayName, description: projectDescription });
        await Promise.resolve(invokeWorkspace("claimStoryProject"));
        setCompleted(true);
        return;
      }
      const project = await projectService.createProject({ project_id: id, name: displayName, description: projectDescription });
      registerWorkspaceProject(project);
      activateWorkspaceProject(project);
      void invokeWorkspace("resetAgentSessionForProject", project.id);
      if (snapshot.pendingCreateAction === "chapter") {
        await Promise.resolve(invokeWorkspace("createChapterNote"));
      } else if (snapshot.pendingProjectAction) {
        await Promise.resolve(invokeWorkspace("resumePendingProjectAction", snapshot.pendingProjectAction));
      }
      setCompleted(true);
      setProjectId("");
      setName("");
      setDescription("");
    } catch (submitError) {
      setError(errorText(submitError));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div id="story-project-setup" data-react-project-setup="true" className="story-workspace-scroll flex-1 overflow-y-auto custom-scrollbar">
      <div className="story-workspace-content story-project-setup-content">
        <div className="mb-6">
          <div className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>{snapshot.storyProjectClaimId ? "认领项目" : "新建项目"}</div>
          <p className="mt-2 text-sm leading-6" style={{ color: "var(--text-secondary)" }}>{snapshot.storyProjectClaimId ? "认领已有项目后，它会进入当前工作区。" : "创建一个项目来隔离正文、故事资料和 Agent 上下文。"}</p>
        </div>
        <form className="rounded border p-5 space-y-4" style={{ background: "var(--bg-secondary)", borderColor: "var(--border-primary)" }} onSubmit={submit}>
          <div>
            <label className="block text-sm font-medium mb-1" style={{ color: "var(--text-primary)" }} htmlFor="story-project-setup-id">项目 ID</label>
            <input id="story-project-setup-id" name="project_id" value={projectId} onChange={(event) => setProjectId(event.target.value)} required pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,63}" readOnly={Boolean(snapshot.storyProjectClaimId)} className="w-full rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="my-story" aria-label="项目 ID" />
            <p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>使用字母、数字、点、下划线或连字符，作为项目数据隔离边界。</p>
          </div>
          <div>
            <label className="block text-sm font-medium mb-1" style={{ color: "var(--text-primary)" }} htmlFor="story-project-setup-name">项目名称</label>
            <input id="story-project-setup-name" name="name" value={name} onChange={(event) => setName(event.target.value)} required className="w-full rounded px-3 py-2 text-sm" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="我的故事" aria-label="项目名称" />
          </div>
          <div>
            <label className="block text-sm font-medium mb-1" style={{ color: "var(--text-primary)" }} htmlFor="story-project-setup-description">项目描述（可选）</label>
            <textarea id="story-project-setup-description" name="description" value={description} onChange={(event) => setDescription(event.target.value)} rows={3} className="w-full rounded px-3 py-2 text-sm resize-y" style={{ background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} placeholder="记录这个故事项目的范围。" aria-label="项目描述（可选）" />
          </div>
          {error ? <div className="text-sm" style={{ color: "var(--error, #b91c1c)" }} role="alert">{error}</div> : null}
          <div className="flex items-center justify-end gap-2 pt-2">
            <button type="button" className="rounded px-3 py-2 text-sm" style={{ color: "var(--text-secondary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("closeStoryWorkspace")}>取消</button>
            <button type="submit" className="rounded px-4 py-2 text-sm font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={busy}>{busy ? "处理中…" : snapshot.storyProjectClaimId ? "认领并打开项目" : "创建并打开项目"}</button>
          </div>
        </form>
      </div>
    </div>
  );
}
