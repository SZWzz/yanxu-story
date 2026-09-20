import { ApiError } from "@app/services/api-client";

/**
 * 取服务端的可读文案。
 *
 * **关键事实**：本仓后端用 FastAPI 的 `HTTPException(detail=...)`，错误体是
 * `{"detail": "…"}`（不是 `{code, message}`）。而 api-client 的 `ApiError` 只从
 * `code`/`message` 两个字段取文案，因此**约定俗成的 `error.message` 在多数失败里是
 * 「StoryIDE API request failed (400)」这种泛化文案，真正的 detail 在 `error.details` 里。**
 * 想要旧版那种「Both oldPath and newPath required」「Folder already exists」的用户可读
 * 文案，必须显式读 `details.detail`。
 *
 * 逐条对照旧版的取文案方式：
 * - `_finalizeCreateNote` / `_finalizeCreateFolder` / `_finalizeRenameFolder` / `renameNote` /
 *   `deleteNote` / `deleteFolder` / `deleteMedia`：旧版**不读** `detail`，一律
 *   `ErrorHandler.handle(...)` → 泛化的 `Failed to <operation>. Please try again.`；
 * - `onFolderDrop`（`app.js:10532`）与 `createNoteFromTemplate`（`app.js:7801`）**读**
 *   `errorData.detail`，失败时优先显示服务端文案。
 *
 * 新版统一走「服务端 detail 优先，否则 api-client 的 message」——这是把旧版那两处的
 * 正确做法推广到全部写操作。差异只在**失败文案**上，而旧版那批泛化文案本身就是
 * 「用户看不出发生了什么」的形态；请求序列不受影响（两侧失败都只多一次 `GET /api/notes`）。
 */
export function serverMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const detail = (error.details as { detail?: unknown } | null | undefined)?.detail;
    if (typeof detail === "string" && detail) return detail;
    return error.message;
  }
  return error instanceof Error ? error.message : "";
}

/**
 * 只取服务端的 `detail`（拿不到就返回**空串**），给「detail 优先、否则回落固定文案」的调用点用。
 *
 * 与 `serverMessage` 的区别是**不回落**到 api-client 的泛化 message：旧版 `onFolderDrop`
 * （`app.js:10532-10533`）的形态是 `errorData.detail || t('move.failed_folder')`——
 * 回落目标是**按条目类型分档**的固定文案，而不是「StoryIDE API request failed (400)」。
 * 非 `ApiError`（网络层失败）仍取 `error.message`，因为旧版那两处写的也是 `error.message || t(key)`。
 */
export function serverDetail(error: unknown): string {
  if (error instanceof ApiError) {
    const detail = (error.details as { detail?: unknown } | null | undefined)?.detail;
    return typeof detail === "string" ? detail : "";
  }
  return error instanceof Error ? error.message : "";
}
