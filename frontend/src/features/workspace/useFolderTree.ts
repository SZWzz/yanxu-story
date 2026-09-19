import { buildFolderTree, type FolderTree, type NoteSummary } from "@app/domain/folder-tree";
import type { SortMode } from "@app/domain/sort";
import { useMemo } from "react";
import { useNotesQuery } from "./hooks";

type Options = { sortMode: SortMode; hideUnderscoreFolders: boolean };

let cacheKey: { notes: unknown; folders: unknown; sortMode: SortMode; hide: boolean } | null = null;
let cacheValue: FolderTree | null = null;

/**
 * 派生数据缓存：按**源数据引用 + 选项**缓存（设计 §8.3）。
 *
 * 不按渲染计算，也不做「每次调用都重建」——旧版 `_homepageCache` 与每秒重建整棵树
 * 正是「整棵树按显示刷新率重渲染」的成因。这里用引用相等做键：同一份 notes/folders
 * 数组引用 + 同一组选项 → 同一个树对象。
 *
 * 实现是**单条**缓存（不是无界 Map）：同一时刻只有一个活动项目、一棵树，因此单条足够，
 * 且不会随项目切换无限增长。测试之间用 `resetFolderTreeCacheForTests()` 清空，避免串味。
 */
export function resetFolderTreeCacheForTests(): void {
  cacheKey = null;
  cacheValue = null;
}

export function selectFolderTree(notes: NoteSummary[], folders: string[], options: Options): FolderTree {
  if (
    cacheValue
    && cacheKey
    && cacheKey.notes === notes
    && cacheKey.folders === folders
    && cacheKey.sortMode === options.sortMode
    && cacheKey.hide === options.hideUnderscoreFolders
  ) {
    return cacheValue;
  }
  cacheValue = buildFolderTree(notes, folders, {
    sortMode: options.sortMode,
    hideUnderscoreFolders: options.hideUnderscoreFolders,
  });
  cacheKey = {
    notes,
    folders,
    sortMode: options.sortMode,
    hide: options.hideUnderscoreFolders,
  };
  return cacheValue;
}

/**
 * 文件树的数据来源：**文件树与首页网格共用同一个 query**（`['notes', projectId]`），
 * 否则两处会各自取一份数据、在时间上分叉。
 *
 * `保留 800ms 延迟遮罩` 的语义由「有数据前显示骨架」承担：旧版是延迟 800ms 才显示遮罩，
 * 目的只是避免快取数时的闪烁；React 侧用「首次加载中显示骨架」达到同一效果，且不引入定时器。
 */
export function useFolderTree(projectId: string, options: Options) {
  // 复用 Task 3 的查询，**不另开一个 useQuery**：文件树与首页网格必须共用同一个 query，
  // 否则两处各取一份数据、在时间上分叉（设计 §9 的「文件树与首页网格数据不同源」）。
  const query = useNotesQuery(projectId);
  const notes = useMemo(() => query.data?.notes ?? [], [query.data]);
  const folders = useMemo(() => query.data?.folders ?? [], [query.data]);
  const tree = selectFolderTree(notes, folders, options);
  return {
    query,
    notes,
    folders,
    tree,
    projectRoot: query.data?.project_root ?? null,
    isLoading: query.isPending,
    isError: query.isError,
  };
}
