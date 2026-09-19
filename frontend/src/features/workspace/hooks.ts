import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { createApiClient } from "@app/services/api-client";
import { createProjectService, type ProjectSummary } from "@app/services/project-service";
import { createDocumentService } from "@app/services/document-service";
import { projectKeys } from "@app/state/query-keys";
import { isProjectReady, resolveActiveProjectId } from "./project-state";

// 模块级单例：与旧版「一个控制器实例」等价，且让 fetchImpl 可注入（测试用）。
const api = createApiClient();
export const projectService = createProjectService(api);
export const documentService = createDocumentService(api);

/** localStorage 里活动项目的键，**逐字保留**（Global Constraints 的键名清单）。 */
const STORED_PROJECT_KEY = "storyProjectId";

/*
 * 活动项目 id 必须是**可订阅**的，不能只是「渲染时读一次 localStorage」。
 *
 * 理由是一次会静默失败的集成：`useSwitchProject` 写完 localStorage 之后如果没有通知，
 * 就没有任何东西会让组件重新渲染——`useNotesQuery(activeId)` 拿到的还是旧 projectId，
 * 于是**切换项目在界面上是个 no-op**：不重新取数、不换数据。
 * 这个缺陷在 oracle 里的表现是「旧版有、新版没有」的 `GET /api/notes?project_id=…`，
 * 也就是把本切片范围内的行为缺失，误读成「未迁移」。
 *
 * 因此这里用 `useSyncExternalStore` 把「读 localStorage」变成一个会通知的订阅：
 * 写入路径**只有** `writeStoredProjectId` 一处，不存在「写了一半」的状态，
 * 也不会出现需要手工双写的第二份副本（那是旧版 `favoritesSet` 那类 bug 的来源）。
 */
const storedProjectListeners = new Set<() => void>();

function readStoredProjectId(): string {
  return localStorage.getItem(STORED_PROJECT_KEY) ?? "";
}

function subscribeStoredProjectId(listener: () => void): () => void {
  storedProjectListeners.add(listener);
  // 另一个标签页改了同一把键时也要跟上（旧版靠 storage 事件；这里显式接上）。
  const onStorage = (event: StorageEvent) => {
    if (event.key === STORED_PROJECT_KEY) listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    storedProjectListeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

function writeStoredProjectId(projectId: string): void {
  localStorage.setItem(STORED_PROJECT_KEY, projectId);
  storedProjectListeners.forEach((listener) => listener());
}

function clearStoredProjectId(): void {
  localStorage.removeItem(STORED_PROJECT_KEY);
  storedProjectListeners.forEach((listener) => listener());
}

export function useProjects() {
  return useQuery({
    queryKey: projectKeys.list(),
    queryFn: ({ signal }) => projectService.listProjects({ signal }),
  });
}

/**
 * 项目作用域的第一个数据查询。本任务只负责「切换项目会按新 key 重新取数」，
 * **树的渲染在 Task 5**，本任务不消费它的数据。
 */
export function useNotesQuery(projectId: string) {
  return useQuery({
    queryKey: projectKeys.notes(projectId),
    queryFn: ({ signal }) => projectService.listNotes(projectId, { signal }),
    enabled: Boolean(projectId),
  });
}

export function useActiveProjectId(): { activeId: string; storedId: string } {
  const { data } = useProjects();
  const storedId = useSyncExternalStore(subscribeStoredProjectId, readStoredProjectId);
  const projects: ProjectSummary[] = data?.projects ?? [];
  const activeId = useMemo(
    () => resolveActiveProjectId({ projects, storedId }) ?? "",
    [projects, storedId],
  );
  return { activeId, storedId };
}

export function useProjectReady(): boolean {
  const { activeId } = useActiveProjectId();
  const { data } = useProjects();
  return isProjectReady({ activeId, projects: data?.projects ?? [] });
}

export function useSwitchProject() {
  const queryClient = useQueryClient();
  // 幂等短路：旧版 `openStoryProject` 对同一 id 直接 return（app.js:2642）。少了这道守卫，
  // 「已经是它了」也会走一遍删除缓存 + 重新取数——一个用户点不出来的差异。
  const switchTo = useCallback(
    (projectId: string) => {
      if (!projectId || projectId === readStoredProjectId()) return;
      // 切换即写入权威来源，并把**项目作用域**的缓存整体丢弃：旧 key 的缓存留着只会
      // 让「切回来」命中 30 秒的 staleTime 而不再取数，与旧版每次切换都重新取数不一致。
      // 跨项目的 `['projects']` 不动。
      writeStoredProjectId(projectId);
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== "projects" && query.queryKey[1] !== projectId,
      });
      // **刻意不**在这里重取项目目录（`['projects']`）。
      // 实测（抓 fetch 调用栈）：切换项目时旧版打出的 `GET /api/story/projects` 全部来自
      // `frontend/react/` 迁移层，Alpine 侧只在初始化与删除项目时调 `loadStoryProjects`
      // （app.js:1017 / :6343）。迁移层已按附录 C 第 4 条排除出对照基准，因此在这里重取
      // 项目目录反而变成「新版多发请求」。跨项目的 `['projects']` 由创建/认领/删除三个
      // 动作各自 invalidate。
    },
    [queryClient],
  );
  return useMutation({ mutationFn: async (projectId: string) => switchTo(projectId) });
}

export function useCreateProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { project_id: string; name: string; description?: string }) =>
      projectService.createProject(input),
    onSuccess: (project) => {
      writeStoredProjectId(project.id);
      void queryClient.invalidateQueries({ queryKey: projectKeys.list() });
    },
  });
}

export function useClaimProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { project_id: string; name: string; description?: string }) =>
      api.json<ProjectSummary>(`/api/story/projects/${encodeURIComponent(input.project_id)}/claim`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: input.name, description: input.description ?? "" }),
      }),
    onSuccess: (project) => {
      writeStoredProjectId(project.id);
      void queryClient.invalidateQueries({ queryKey: projectKeys.list() });
    },
  });
}

/**
 * 保存项目名称/描述。
 *
 * 请求与旧版 `saveStoryProject`（app.js:6296-6310）逐字对齐：
 *   `this.storyRequest('project', { method: 'PUT', body: JSON.stringify(this.storyProjectDraft) })`
 * 即 `PUT /api/story/project?project_id=<id>`，body 是 `{ name, description }`（**不含** id）。
 * 注意任务书正文把这处写成 `PATCH projects/<id>`——那是**任务的笔误**，冻结的旧版
 * 代码是 PUT `project`，此处以冻结代码为准（报告里贴了原文）。
 */
export function useSaveProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { projectId: string; name: string; description?: string }) =>
      projectService.updateProject(input.projectId, {
        name: input.name,
        description: input.description ?? "",
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: projectKeys.list() });
    },
  });
}

export function useDeleteProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (projectId: string) => projectService.deleteProject(projectId),
    onSuccess: (_result, projectId) => {
      if (readStoredProjectId() === projectId) clearStoredProjectId();
      queryClient.removeQueries({ predicate: (query) => query.queryKey[1] === projectId });
      void queryClient.invalidateQueries({ queryKey: projectKeys.list() });
    },
  });
}
