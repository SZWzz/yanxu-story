/**
 * Quick Switcher 的过滤器。搬运自 `app.js:14453-14467`（原 `filterQuickSwitcher`），
 * 逐条对齐，**不加不改**：
 *
 * - 只列**笔记**（`n.type === 'note'`），媒体条目不进来——旧版注释写的是
 *   「Only include actual notes, not images」，而实现是白名单式的 `=== 'note'`；
 * - 空查询（`''` 或全是空白）返回 `notes` 的**前 `limit` 条**，即数组顺序，
 *   **不是**按 `modified` 排序的「最近」；
 * - 有查询时 `name` 与 `path` 都参与匹配，`toLowerCase()` 之后 `includes`；
 * - 上限硬编码 10（`slice(0, 10)`），本文件把它提成 `QUICK_SWITCHER_LIMIT`。
 *
 * 已知偏离（收口台账 D6，沿用旧版语义）：`quick_switcher.recent_hint` 的文案是
 * 「显示最近文档」，而这条路径返回的是**列表前 10 条**。真正的「最近修改」排序是新行为
 * （要按 `modified` 排序），不属于本切片；这里保留旧版语义是为了让两侧的可见结果一致。
 * 另一处实测发现：旧版 `openQuickSwitcher`（`app.js:14433-14444`）用 `this.allNotes || []`
 * 填初始结果，而 `allNotes` **在全仓库不存在**——那一行恒为空数组，初始结果实际由
 * `index.html:10542-10608` 的 `x-effect` 调 `filterQuickSwitcher('')` 填上。
 */

/** 结果上限（旧版两处 `slice(0, 10)` 的字面量）。 */
export const QUICK_SWITCHER_LIMIT = 10;

/**
 * 过滤器只需要这三个字段。**刻意不复用 `domain/folder-tree` 的 `NoteSummary`**：
 * 那个类型带着 `size` / `modified` / `tags`，会让人以为「最近」这类排序在这里可用
 * （它恰恰不是本函数的行为）。
 */
export type QuickSwitcherNote = {
  path: string;
  name: string;
  type: string;
  /** 次级文案（旧版行内的 `x-show="note.folder"`）：空/缺失时那一行不渲染。 */
  folder?: string;
};

export function filterQuickSwitcher(
  notes: QuickSwitcherNote[],
  query: string,
  limit: number = QUICK_SWITCHER_LIMIT,
): QuickSwitcherNote[] {
  // `|| []` 与旧版 `(this.notes || [])` 同形：列表还没加载时不得抛异常。
  const onlyNotes = (notes || []).filter((note) => note.type === "note");
  if (!query || !query.trim()) {
    // 旧版注释把这条叫 "Show recent notes when no query"，实现是数组前 N 条。
    return onlyNotes.slice(0, limit);
  }
  const needle = query.toLowerCase();
  return onlyNotes
    .filter(
      (note) =>
        note.name.toLowerCase().includes(needle) || note.path.toLowerCase().includes(needle),
    )
    .slice(0, limit);
}
