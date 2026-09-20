/**
 * 目录改名/移动时的路径改写 —— 旧版 `_optimisticRenameFolderTree`（`app.js:8400-8415`）
 * 的语义集中到这一处。
 *
 * **两条不同的规则，不能混用**（旧版就是**两个分支**）：
 * 1. **目录自身**用**等值**（`f === oldPath`）；
 * 2. **后代**（子目录与笔记）用**以 `oldPath + '/'` 为界**的前缀。
 *
 * 为什么不能用裸 `startsWith(oldPath)`（本文件的第一版就是那么写的，评审 C1 抓到的缺陷）：
 * - **兄弟被误伤**：`稿` → `第一卷` 时，兄弟目录 `稿纸` 会变成 `第一卷纸`；
 * - **自我延伸**：`第一卷` → `第一卷修订` 时，等值分支先产出 `第一卷修订`，它又被裸前缀分支
 *   匹配一次，于是 `第一卷/第一幕` 变成 `第一卷修订修订/第一幕`。
 *
 * 这两种错误都不会被「成功后不重取」的乐观路径纠正——幽灵行留在树上、可以点击，
 * 之后会为不存在的路径发请求，升级成 oracle 能抓到的请求序列差异。
 *
 * 因此本模块**不提供**接受裸前缀的通用改写函数：前缀的 `'/'` 边界由这里补。
 */

/** 父目录（不含尾斜杠）。根层条目返回空串。等价于 `domain/path-utils.ts` 的 `folderFromPath`。 */
export function parentFolderOf(path: string): string {
  const index = path.lastIndexOf("/");
  return index === -1 ? "" : path.substring(0, index);
}

/**
 * 目录路径的改写：**先等值、再边界前缀**。
 * 未命中（既不是该目录自身、也不是它的后代）时原样返回。
 */
export function rewriteFolderPath(folder: string, oldPath: string, newPath: string): string {
  if (folder === oldPath) return newPath;
  const oldPrefix = `${oldPath}/`;
  return folder.startsWith(oldPrefix) ? `${newPath}/${folder.substring(oldPrefix.length)}` : folder;
}

/**
 * 笔记/媒体路径的改写：**只判边界前缀**（笔记没有「自身」这一档）。
 * 未命中返回 `null`，由调用方决定跳过——返回原值会让「没命中」与「命中但路径不变」不可区分。
 */
export function rewriteNotePath(path: string, oldPath: string, newPath: string): string | null {
  const oldPrefix = `${oldPath}/`;
  return path.startsWith(oldPrefix) ? `${newPath}/${path.substring(oldPrefix.length)}` : null;
}

/**
 * 按前缀剔除（删除目录时清理收藏、`notes`/`folders` 数组里的子项都用它）。
 * 前缀由调用方给出且**必须自带尾斜杠**（`path + '/'`）——这样 `a.md` 不会被 `a` 误删。
 */
export function dropPathPrefix(list: string[], prefix: string): string[] {
  return list.filter((path) => !path.startsWith(prefix));
}
