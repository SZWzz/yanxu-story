import type { ApiClient } from "./api-client";
import type { NoteDocument, ProjectId } from "./service-types";

export type DocumentSaveInput = {
  content: string;
  syncStoryRules?: boolean;
};

export type DocumentService = ReturnType<typeof createDocumentService>;

function pathForNote(notePath: string) {
  return `/api/notes/${notePath.split("/").map(encodeURIComponent).join("/")}`;
}

export function createDocumentService(api: ApiClient) {
  const scoped = (projectId: ProjectId) => api.forProject(projectId);

  return {
    create(projectId: ProjectId, notePath: string, content = "", signal?: AbortSignal) {
      return scoped(projectId).json<{ success: boolean; path: string; content?: string }>(pathForNote(notePath), {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ content }),
      });
    },

    open(projectId: ProjectId, notePath: string, signal?: AbortSignal) {
      return scoped(projectId).json<NoteDocument>(pathForNote(notePath), { signal });
    },

    save(projectId: ProjectId, notePath: string, input: DocumentSaveInput, signal?: AbortSignal) {
      return scoped(projectId).json<{ success: boolean; path: string; content?: string }>(pathForNote(notePath), {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ content: input.content, sync_story_rules: input.syncStoryRules }),
      });
    },

    remove(projectId: ProjectId, notePath: string, signal?: AbortSignal) {
      return scoped(projectId).json<{ success: boolean }>(pathForNote(notePath), { method: "DELETE", signal });
    },

    backlinks(projectId: ProjectId, notePath: string, signal?: AbortSignal) {
      return scoped(projectId).json<{ backlinks: unknown[] }>(`${pathForNote(notePath)}/backlinks`, { signal });
    },

    append(projectId: ProjectId, notePath: string, content: string, signal?: AbortSignal) {
      return scoped(projectId).json<{ success: boolean; path: string }>(pathForNote(notePath), {
        method: "PATCH",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ content }),
      });
    },
  };
}
