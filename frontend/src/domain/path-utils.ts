/** 搬运自 `app.js:8327-8345`、`:8423-8431`、`:11058-11069`。 */

export function folderFromPath(path: string): string {
  const index = path.lastIndexOf("/");
  return index === -1 ? "" : path.substring(0, index);
}

export function filenameFromPath(path: string): string {
  return path.split("/").pop() ?? path;
}

export type MediaType = "note" | "image" | "audio" | "video" | "document";

/** `drawing` 是合法**条目类型**但不是可从路径推断出来的类型（它是 PNG，推断为 image）。 */
export function inferTypeFromPath(path: string): MediaType {
  const match = /\.([^./]+)$/.exec(path);
  const ext = match ? match[1].toLowerCase() : "";
  if (ext === "md" || ext === "") return "note";
  if (["png", "jpg", "jpeg", "gif", "svg", "webp"].includes(ext)) return "image";
  if (["mp3", "wav", "ogg", "m4a", "flac"].includes(ext)) return "audio";
  if (["mp4", "webm", "mov", "avi"].includes(ext)) return "video";
  if (ext === "pdf") return "document";
  return "note";
}

/**
 * 保留用途：它是本仓**唯一**的 HTML 转义口径。
 *
 * React 里不需要它——本切片的树不再拼 HTML 字符串。保留在 domain 里的理由：`data-*`、
 * `title`、`aria-label` 这些属性的历史转义口径由它定义（BC-0113 的验收涉及这些属性），
 * 而计划 6 的 Markdown/preview 仍需要一处权威转义函数。**它在本切片没有运行期使用者，
 * 只有单测**；若评审认为这属于死代码，请连同本节一起修订，不要在实现里静默删掉。
 */
export function escapeHtmlAttr(value: string | null | undefined): string {
  if (!value) return "";
  return value
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/**
 * 搬运自 `app.js:11058-11069`。
 *
 * `dropdownTargetFolder` 的三态是**有意义**的：`undefined`=没有显式上下文、`''`=项目根、
 * 其它=目录路径。因此判定必须用 `!== null && !== undefined`，不能写成 falsy 判定——
 * 那会把「在根目录新建」变成「在别处新建」。
 */
export function inferredNewItemTargetFolder(state: {
  dropdownTargetFolder: string | null | undefined;
  currentNote: string;
  selectedHomepageFolder: string;
}): string {
  if (state.dropdownTargetFolder !== null && state.dropdownTargetFolder !== undefined) {
    return state.dropdownTargetFolder;
  }
  // 打开中的文档是最强上下文：全局 + 新建应当继续在当前章节旁边建，即使它是从树或搜索打开的。
  if (state.currentNote) return folderFromPath(state.currentNote);
  return state.selectedHomepageFolder || "";
}
