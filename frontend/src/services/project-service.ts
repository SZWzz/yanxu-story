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
export function createProjectService(api: ApiClient) {
  return {
    listProjects: () =>
      api.json<{ projects: ProjectSummary[]; unclaimed_projects: UnclaimedProject[] }>("/api/story/projects"),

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

    /** 后端要求显式作者确认，缺 `confirm` 会被拒。 */
    deleteProject: (projectId: string) =>
      api.json<unknown>(`/api/story/projects/${encodeURIComponent(projectId)}`, {
        method: "DELETE",
        headers: JSON_HEADERS,
        body: JSON.stringify({ confirm: true }),
      }),

    listNotes: (projectId: string) => api.forProject(projectId).json<NotesResponse>("/api/notes"),

    listTemplates: (projectId: string) =>
      api.forProject(projectId).json<{ templates: TemplateSummary[] }>("/api/templates"),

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
