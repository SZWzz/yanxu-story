import type { ApiClient } from "@app/services/api-client";

export type NoteDocument = {
  path: string;
  content: string;
  metadata?: Record<string, unknown>;
  backlinks?: unknown[];
};

const JSON_HEADERS = { "content-type": "application/json" };

/**
 * 单篇笔记的读写边界。
 *
 * **路径原样进 URL，不逐段编码**——旧版 `loadNote`/`saveNote`/`deleteNote` 都是原始插值
 * （`app.js:10603`、`:11885`、`:12070`），浏览器负责百分号编码；预先逐段编码会得到
 * `%2F` 形态的路径段，与旧版 trace 不一致。
 *
 * 笔记正文保存是 **last-write-wins**：后端 `POST /api/notes/{path}` 永不返回 409，
 * 因此这里**不实现冲突分支**（旧版 `react/app/DocumentEditor.tsx` 按 409 写的那段是死代码，
 * 冲突语义只对章节的 `PATCH /api/story/chapters` 存在，属计划 3）。
 */
export function createDocumentService(api: ApiClient) {
  return {
    read: (projectId: string, path: string, options: { signal?: AbortSignal } = {}) =>
      api.forProject(projectId).json<NoteDocument>(`/api/notes/${path}`, { signal: options.signal }),

    save: (projectId: string, path: string, content: string) =>
      api.forProject(projectId).json<unknown>(`/api/notes/${path}`, {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ content }),
      }),

    create: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>(`/api/notes/${path}`, {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify({ content: "" }),
      }),

    remove: (projectId: string, path: string) =>
      api.forProject(projectId).json<unknown>(`/api/notes/${path}`, { method: "DELETE" }),
  };
}

export type DocumentService = ReturnType<typeof createDocumentService>;
