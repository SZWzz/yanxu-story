import type { ApiClient } from "./api-client";
import type { SettingsSnapshot } from "./service-types";

export type SettingsService = ReturnType<typeof createSettingsService>;

export function createSettingsService(api: ApiClient) {
  return {
    config(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/config", { signal });
    },

    themes(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/themes", { signal });
    },

    theme(themeId: string, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>(`/api/themes/${encodeURIComponent(themeId)}`, { signal });
    },

    locales(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/locales", { signal });
    },

    locale(localeCode: string, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>(`/api/locales/${encodeURIComponent(localeCode)}`, { signal });
    },

    modelSettings(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/model-settings", { signal });
    },

    saveModelSettings(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/model-settings", {
        method: "PUT",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    ragSettings(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/rag-settings", { signal });
    },

    saveRagSettings(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/rag-settings", {
        method: "PUT",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    agenticRagSettings(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/agentic-rag-settings", { signal });
    },

    saveAgenticRagSettings(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/agentic-rag-settings", {
        method: "PUT",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    embeddingSettings(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/embedding-settings", { signal });
    },

    saveEmbeddingSettings(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/embedding-settings", {
        method: "PUT",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    rerankerSettings(signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/reranker-settings", { signal });
    },

    saveRerankerSettings(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/reranker-settings", {
        method: "PUT",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    modelCatalog(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/model-settings/models", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    agenticRagModelCatalog(input: Record<string, unknown>, signal?: AbortSignal) {
      return api.json<SettingsSnapshot>("/api/story/agentic-rag-settings/models", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },
  };
}
