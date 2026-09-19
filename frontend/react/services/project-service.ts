import type { ApiClient } from "./api-client";
import type {
  NotesResponse,
  ProjectCatalog,
  ProjectId,
  ProjectSummary,
} from "./service-types";

export type ProjectCreateInput = {
  project_id: ProjectId;
  name: string;
  description?: string;
};

export type ProjectService = ReturnType<typeof createProjectService>;

export function createProjectService(api: ApiClient) {
  const scoped = (projectId: ProjectId) => api.forProject(projectId);

  return {
    listProjects() {
      return api.json<ProjectCatalog>("/api/story/projects");
    },

    createProject(input: ProjectCreateInput) {
      return api.json<ProjectSummary>("/api/story/projects", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    deleteProject(projectId: ProjectId) {
      return api.json<{ project_id: ProjectId; storage_removed?: boolean }>(`/api/story/projects/${encodeURIComponent(projectId)}`, {
        method: "DELETE",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
    },

    getProject(projectId: ProjectId) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/project");
    },

    listNotes(projectId: ProjectId, options: { limit?: number; offset?: number } = {}) {
      const query = new URLSearchParams();
      if (options.limit !== undefined) query.set("limit", String(options.limit));
      if (options.offset !== undefined) query.set("offset", String(options.offset));
      const suffix = query.toString() ? `?${query.toString()}` : "";
      return scoped(projectId).json<NotesResponse>(`/api/notes${suffix}`);
    },

    moveNote(projectId: ProjectId, oldPath: string, newPath: string) {
      return scoped(projectId).json<{ oldPath: string; newPath: string }>("/api/notes/move", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ oldPath, newPath }),
      });
    },

    moveFolder(projectId: ProjectId, oldPath: string, newPath: string) {
      return scoped(projectId).json<{ oldPath: string; newPath: string }>("/api/folders/move", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ oldPath, newPath }),
      });
    },

    createFolder(projectId: ProjectId, path: string) {
      return scoped(projectId).json<{ path: string }>("/api/folders", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ path }),
      });
    },

    deleteFolder(projectId: ProjectId, path: string) {
      return scoped(projectId).json<{ success: boolean }>(`/api/folders/${path.split("/").map(encodeURIComponent).join("/")}`, {
        method: "DELETE",
      });
    },
  };
}
