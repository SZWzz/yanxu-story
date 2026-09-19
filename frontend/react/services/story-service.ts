import type { ApiClient } from "./api-client";
import type {
  ProjectId,
  StoryChapter,
  StoryEntity,
  StoryList,
  StoryProject,
  StoryRelationship,
} from "./service-types";

export type StoryChapterInput = {
  note_path: string;
  title: string;
  content?: string;
  status?: string;
  expected_revision_id?: string;
  expected_updated_at?: string;
};

export type StoryEntityInput = {
  kind: string;
  name: string;
  aliases?: string[];
  summary?: string;
  status?: string;
  expected_updated_at?: string;
};

export type StoryRelationshipInput = {
  source_entity_id: string;
  target_entity_id: string;
  relation_type: string;
  status?: string;
  valid_from?: string | null;
  valid_to?: string | null;
  visibility?: string;
  source?: string;
  confidence?: string;
  revision_id?: string;
  expected_revision_id?: string;
  evidence?: Array<Record<string, unknown>>;
};

export type StoryService = ReturnType<typeof createStoryService>;

function collection<T>(api: ApiClient, path: string, signal?: AbortSignal) {
  return api.json<StoryList<T>>(path, { signal });
}

export function createStoryService(api: ApiClient) {
  const scoped = (projectId: ProjectId) => api.forProject(projectId);

  return {
    getProject(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<StoryProject>("/api/story/project", { signal });
    },

    ensureStoryEntry(projectId: ProjectId, module: string, signal?: AbortSignal) {
      return scoped(projectId).json<{ path?: string; module?: string }>("/api/story/scaffold", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ module }),
      });
    },

    listRules(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/rules", { signal });
    },

    listChapters(projectId: ProjectId, signal?: AbortSignal) {
      return collection<StoryChapter>(scoped(projectId), "/api/story/chapters", signal);
    },

    getChapter(projectId: ProjectId, chapterId: string, signal?: AbortSignal) {
      return scoped(projectId).json<StoryChapter>(`/api/story/chapters/${encodeURIComponent(chapterId)}`, { signal });
    },

    createChapter(projectId: ProjectId, input: StoryChapterInput, signal?: AbortSignal) {
      return scoped(projectId).json<StoryChapter>("/api/story/chapters", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    updateChapter(projectId: ProjectId, chapterId: string, input: Partial<StoryChapterInput>, signal?: AbortSignal) {
      return scoped(projectId).json<StoryChapter>(`/api/story/chapters/${encodeURIComponent(chapterId)}`, {
        method: "PATCH",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    listEntities(projectId: ProjectId, query = "", signal?: AbortSignal) {
      const suffix = query ? `?q=${encodeURIComponent(query)}` : "";
      return collection<StoryEntity>(scoped(projectId), `/api/story/entities${suffix}`, signal);
    },

    listRelationships(projectId: ProjectId, signal?: AbortSignal) {
      return collection<StoryRelationship>(scoped(projectId), "/api/story/relationships", signal);
    },

    listRelationTypes(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/relation-types", { signal });
    },

    createEntity(projectId: ProjectId, input: StoryEntityInput, signal?: AbortSignal) {
      return scoped(projectId).json<StoryEntity>("/api/story/entities", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    updateEntity(projectId: ProjectId, entityId: string, input: Partial<StoryEntityInput>, signal?: AbortSignal) {
      return scoped(projectId).json<StoryEntity>(`/api/story/entities/${encodeURIComponent(entityId)}`, {
        method: "PATCH",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    deleteEntity(projectId: ProjectId, entityId: string, expectedUpdatedAt?: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/entities/${encodeURIComponent(entityId)}`, {
        method: "DELETE",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ confirm: true, expected_updated_at: expectedUpdatedAt || undefined }),
      });
    },

    createRelationship(projectId: ProjectId, input: StoryRelationshipInput, signal?: AbortSignal) {
      return scoped(projectId).json<StoryRelationship>("/api/story/relationships", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    updateRelationship(projectId: ProjectId, relationshipId: string, input: Partial<StoryRelationshipInput>, signal?: AbortSignal) {
      return scoped(projectId).json<StoryRelationship>(`/api/story/relationships/${encodeURIComponent(relationshipId)}`, {
        method: "PATCH",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    deleteRelationship(projectId: ProjectId, relationshipId: string, expectedRevisionId?: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/relationships/${encodeURIComponent(relationshipId)}`, {
        method: "DELETE",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ confirm: true, expected_revision_id: expectedRevisionId || undefined }),
      });
    },

    listCommits(projectId: ProjectId, signal?: AbortSignal) {
      return collection<Record<string, unknown>>(scoped(projectId), "/api/story/commits", signal);
    },

    createCommit(projectId: ProjectId, input: { message: string; author?: string }, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/commits", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    commitDiff(projectId: ProjectId, commitId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/commits/${encodeURIComponent(commitId)}/diff`, { signal });
    },

    restoreCommit(projectId: ProjectId, commitId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/commits/${encodeURIComponent(commitId)}/restore`, {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({}),
      });
    },

    graph(projectId: ProjectId, view = "relationships", signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/graph?view=${encodeURIComponent(view)}`, { signal });
    },

    diagnostics(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/diagnostics", { signal });
    },

    previewDelivery(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/deliveries/preview", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    getDeliveryPreview(projectId: ProjectId, format = "markdown", signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/deliveries/preview?format=${encodeURIComponent(format)}`, { signal });
    },

    listDeliveries(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/deliveries?limit=20", { signal });
    },

    createDelivery(projectId: ProjectId, input: { format: string; title: string }, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/deliveries", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    semanticRefactorPreview(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/semantic/refactor/preview", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    semanticRefactorApply(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/semantic/refactor/apply", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    ragSearch(projectId: ProjectId, query: string, limit = 20, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/rag/search?q=${encodeURIComponent(query)}&limit=${limit}`, { signal });
    },

    contextPreview(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/context/preview", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    listJobs(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/jobs?limit=50", { signal });
    },

    createJob(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/jobs", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    runJob(projectId: ProjectId, jobId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/jobs/${encodeURIComponent(jobId)}/run`, { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify({}) });
    },

    cancelJob(projectId: ProjectId, jobId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify({}) });
    },

    retryJob(projectId: ProjectId, jobId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`/api/story/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify({}) });
    },

    listBackups(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/backups", { signal });
    },

    createBackup(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/backups", { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify(input) });
    },

    restoreBackup(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/backups/restore", { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify(input) });
    },

    listFacts(projectId: ProjectId, signal?: AbortSignal) {
      return collection<Record<string, unknown>>(scoped(projectId), "/api/story/facts", signal);
    },

    createFact(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/facts", { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify(input) });
    },

    listThreads(projectId: ProjectId, signal?: AbortSignal) {
      return collection<Record<string, unknown>>(scoped(projectId), "/api/story/threads", signal);
    },

    createThread(projectId: ProjectId, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>("/api/story/threads", { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify(input) });
    },
  };
}
