import type { NoteSummary } from "./folder-tree";

/** 搬运自 `app.js:8646-8648`（`storySystemDocumentNames`）。 */
export const SYSTEM_NOTE_PATHS = new Set(["人物.md", "世界.md", "关系.md", "故事线.md"]);

/**
 * 搬运自 `app.js:8650-8653`。
 *
 * 三条件缺一不可，理由各自独立：类型过滤挡媒体（同名图片）、`includes('/')` 挡子目录里的
 * 同名文件、集合成员判定挡普通笔记。少任何一条都会把不该进「故事资料」分组的条目放进去。
 */
export function isStorySystemNote(note: NoteSummary | null | undefined): boolean {
  if (!note || note.type !== "note") return false;
  const path = String(note.path ?? "");
  return !path.includes("/") && SYSTEM_NOTE_PATHS.has(path);
}
