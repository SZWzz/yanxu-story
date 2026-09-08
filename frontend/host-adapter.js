/**
 * Thin host boundary shared by the browser and a future Tauri shell.
 *
 * The browser remains the reference host: all state still goes through the
 * existing HTTP API and Markdown note endpoints.  A desktop host can provide
 * `bridge.request`/`bridge.openPath` without introducing a second editor or a
 * second Story runtime.
 */
export const STORYIDE_HOST_ADAPTER_VERSION = "0.3.0-alpha.1";

export function createStoryIDEHostAdapter({
  fetchImpl = globalThis.fetch,
  bridge = null,
} = {}) {
  if (typeof fetchImpl !== "function" && !bridge?.request) {
    throw new Error("A fetch implementation or host bridge is required");
  }

  async function request(path, options = {}) {
    if (bridge?.request) return bridge.request(path, options);
    return fetchImpl(path, options);
  }

  return {
    version: STORYIDE_HOST_ADAPTER_VERSION,
    mode: bridge ? "desktop" : "browser",
    request,
    async openNote(path) {
      if (bridge?.openPath) return bridge.openPath(path);
      return request(`/api/notes/${encodeURIComponent(path)}`);
    },
    async saveNote(path, content) {
      if (bridge?.saveNote) return bridge.saveNote(path, content);
      return request(`/api/notes/${encodeURIComponent(path)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
    },
    async semanticSnapshot(chapterId, projectId = "default") {
      const suffix = `?project_id=${encodeURIComponent(projectId)}`;
      if (bridge?.semanticSnapshot) return bridge.semanticSnapshot(chapterId, projectId);
      return request(`/api/story/chapters/${encodeURIComponent(chapterId)}/semantic${suffix}`);
    },
  };
}

if (typeof globalThis !== "undefined" && !globalThis.StoryIDEHostAdapter) {
  globalThis.StoryIDEHostAdapter = { createStoryIDEHostAdapter, STORYIDE_HOST_ADAPTER_VERSION };
}
