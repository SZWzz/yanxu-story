/**
 * 路径前缀改写 —— 旧版散在 6 处的 `folderPrefix = path + '/'` 语义收敛到这一处。
 *
 * 为什么必须集中：`app.js` 的 `_optimisticRenameFolderTree`(`:8400`)、`renameNote` 的收藏改写
 * (`:12009`)、`_finalizeRenameFolder`(`:11413`)、`onFolderDrop`(`:10507`)、
 * `deleteFolder`(`:11454`)、`deleteNote`(`:12052`) 六处各自手写了一遍
 * 「是不是这个目录的子项」判定，其中两处用了 `startsWith(folder)` 而没带尾斜杠
 * （`app.js:10507` 的 `oldPrefix` 与 `:11454` 的 `folderPrefix` 写法不同），
 * 于是「同名前缀的兄弟目录」在某一处会被误伤。
 *
 * 判定口径统一为：**`path + '/'` 前缀**。因此 `a.md` 不是 `a/` 的子项，
 * 而 `a/b/c.md` 是 —— 这正是旧版想要的那条语义（带尾斜杠的 `oldPrefix`/`newPrefix`）。
 */

/** 父目录（不含尾斜杠）。根层条目返回空串。等价于 `domain/path-utils.ts` 的 `folderFromPath`。 */
export function parentFolderOf(path: string): string {
  const index = path.lastIndexOf("/");
  return index === -1 ? "" : path.substring(0, index);
}

/** 单条路径的前缀改写：只在命中 `oldPrefix` 时改写，命中时保留其余部分。 */
export function rewritePathPrefix(path: string, oldPrefix: string, newPrefix: string): string {
  return path.startsWith(oldPrefix) ? newPrefix + path.substring(oldPrefix.length) : path;
}

/**
 * 列表级前缀改写（收藏、笔记路径数组、目录数组都用它）。
 *
 * 前缀**由调用方给出**（必须自带尾斜杠，例如 `path + '/'`），不在这里补：
 * `renameFolder` 那条路径要改的是「目录自身 + 其所有子项」，而「目录自身」是不带
 * 尾斜杠的键——两种语义同时存在时，把补斜杠藏进函数里会让其中一种没法表达。
 */
export function rewritePathList(list: string[], oldPrefix: string, newPrefix: string): string[] {
  return list.map((path) => rewritePathPrefix(path, oldPrefix, newPrefix));
}

/** 按前缀剔除（删除目录时清理收藏、`notes`/`folders` 数组里的子项都用它）。 */
export function dropPathPrefix(list: string[], prefix: string): string[] {
  return list.filter((path) => !path.startsWith(prefix));
}
