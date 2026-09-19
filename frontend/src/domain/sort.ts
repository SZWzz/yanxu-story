/** 搬运自 `app.js:7002-7010`（`sortModes` / `sortModeIcons`）与 `:7028-7053`（两个比较器）。 */
export type SortMode = "a-z" | "z-a" | "newest" | "oldest" | "largest" | "smallest";

export const SORT_MODES: SortMode[] = ["a-z", "z-a", "newest", "oldest", "largest", "smallest"];

export const SORT_ICONS: Record<SortMode, string> = {
  "a-z": "A↓",
  "z-a": "Z↓",
  newest: "🕐↓",
  oldest: "🕐↑",
  largest: "📄↓",
  smallest: "📄↑",
};

type Sortable = { name: string; modified?: string; size?: number };
type Named = { name: string };

/**
 * 笔记比较器。`|| ''` 与 `|| 0` 是承重的：`modified`/`size` 只出现在 `/api/notes` 返回的
 * 对象上，任何缺字段的条目（乐观插入的占位、媒体条目）都不能让排序抛异常。
 */
export function getSortComparator(mode: SortMode): (a: Sortable, b: Sortable) => number {
  switch (mode) {
    case "z-a":
      return (a, b) => b.name.toLowerCase().localeCompare(a.name.toLowerCase());
    case "newest":
      return (a, b) => (b.modified || "").localeCompare(a.modified || "");
    case "oldest":
      return (a, b) => (a.modified || "").localeCompare(b.modified || "");
    case "largest":
      return (a, b) => (b.size || 0) - (a.size || 0);
    case "smallest":
      return (a, b) => (a.size || 0) - (b.size || 0);
    case "a-z":
    default:
      return (a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase());
  }
}

/**
 * 文件夹比较器：只有 `z-a` 与默认两档。
 *
 * 旧版同一个比较器在模板（`index.html:7366`）与 JS（`app.js:8572-8574`）各调一次，
 * 顶层与嵌套两层排序的代码位置是分裂的；这里合并到一处（见计划 §8 的有意偏离第 9 条）。
 */
export function getFolderSortComparator(mode: SortMode): (a: Named, b: Named) => number {
  if (mode === "z-a") return (a, b) => b.name.toLowerCase().localeCompare(a.name.toLowerCase());
  return (a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase());
}
