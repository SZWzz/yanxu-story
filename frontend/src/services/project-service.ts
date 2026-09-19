import type { ApiClient } from "@app/services/api-client";

export type ProjectSummary = { id: string; name: string; description?: string };
export type UnclaimedProject = { id: string; has_story_data: boolean };
export type NoteSummary = {
  path: string;
  name: string;
  type: string;
  folder?: string;
  size?: number;
  modified?: string;
  tags?: string[];
};
export type NotesResponse = {
  project_id: string;
  project_root: { id: string; path: string };
  notes: NoteSummary[];
  folders: string[];
  pagination?: unknown;
};
export type TemplateSummary = { name: string; [key: string]: unknown };
export type ProjectCreateInput = { project_id: string; name: string; description?: string };

const JSON_HEADERS = { "content-type": "application/json" };

/**
 * 项目与文件树的服务边界。
 *
 * 两条 URL 口径是**故意**与旧版逐字对齐的（oracle 比对包含查询串与百分号编码）：
 * 1. 项目目录、创建、删除是**全局**请求，不带 `project_id`（后端把它们当作跨项目目录）；
 * 2. 删除文件夹用**整段** `encodeURIComponent`（斜杠转义成 %2F），与旧版 `app.js:11467` 一致；
 *    逐段编码会产出不同的 URL 串，oracle 会报出这条差异。
 */
/** 列表型方法接一个可选的取消信号（硬纪律 3 的落地：异步请求带令牌，迟到响应靠取消丢弃）。 */
export type RequestOptions = { signal?: AbortSignal };

export function createProjectService(api: ApiClient) {
  return {
    listProjects: (options: RequestOptions = {}) =>
      api.json<{ projects: ProjectSummary[]; unclaimed_projects: UnclaimedProject[] }>(
        "/api/story/projects",
        { signal: options.signal },
      ),

    createProject: (input: ProjectCreateInput) =>
      api.json<ProjectSummary>("/api/story/projects", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({
          project_id: input.project_id,
          name: input.name,
          description: input.description ?? "",
        }),
      }),

    /**
     * 保存项目名称/描述。与旧版 `saveStoryProject`（app.js:6296-6310）逐字对齐：
     * `PUT /api/story/project?project_id=<id>`，body 是 `{ name, description }`（不含 id）。
     */
    updateProject: (projectId: string, input: { name: string; description?: string }) =>
      api.forProject(projectId).json<ProjectSummary>("/api/story/project", {
        method: "PUT",
        headers: JSON_HEADERS,
        body: JSON.stringify({ name: input.name, description: input.description ?? "" }),
      }),

    /**
     * 认领未认领的故事数据。与旧版 `claimStoryProject`（app.js:2818-2825）逐字对齐：
     * `POST /api/story/projects/<id>/claim`，body `{ name, description }`（**不含** id，
     * id 在路径里、整段转义）。
     */
    claimProject: (projectId: string, input: { name: string; description?: string }) =>
      api.json<ProjectSummary>(`/api/story/projects/${encodeURIComponent(projectId)}/claim`, {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ name: input.name, description: input.description ?? "" }),
      }),

    /** 后端要求显式作者确认，缺 `confirm` 会被拒。 */
    deleteProject: (projectId: string) =>
      api.json<unknown>(`/api/story/projects/${encodeURIComponent(projectId)}`, {
        method: "DELETE",
        headers: JSON_HEADERS,
        body: JSON.stringify({ confirm: true }),
      }),

    listNotes: (projectId: string, options: RequestOptions = {}) =>
      api.forProject(projectId).json<NotesResponse>("/api/notes", { signal: options.signal }),

    listTemplates: (projectId: string, options: RequestOptions = {}) =>
      api.forProject(projectId).json<{ templates: TemplateSummary[] }>("/api/templates", {
        signal: options.signal,
      }),

    createNoteFromTemplate: (projectId: string, input: { templateName: string; notePath: string }) =>
      api.forProject(projectId).json<{ path: string }>("/api/templates/create-note", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      }),

    createFolder: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>("/api/folders", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ path }),
      }),

    renameFolder: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/folders/rename", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),

    moveFolder: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/folders/move", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),

    deleteFolder: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>(`/api/folders/${encodeURIComponent(path)}`, {
        method: "DELETE",
      }),

    moveNote: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/notes/move", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),

    moveMedia: (projectId: string, oldPath: string, newPath: string) =>
      api.forProject(projectId).json<unknown>("/api/media/move", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ oldPath, newPath }),
      }),
  };
}

export type ProjectService = ReturnType<typeof createProjectService>;
