import { getSortComparator, type SortMode } from "./sort";

export type NoteSummary = {
  path: string;
  name: string;
  type: string;
  folder?: string;
  size?: number;
  modified?: string;
  tags?: string[];
};

export type FolderNode = {
  name: string;
  path: string;
  children: Record<string, FolderNode>;
  notes: NoteSummary[];
  noteCount: number;
};

export type FolderTree = Record<string, FolderNode>;

/** 根目录笔记的哨兵键：path 为空串（旧版 `app.js:8223-8229` 的 `tree['__root__']` 赋值）。 */
export const ROOT_KEY = "__root__";

type BuildOptions = { sortMode: SortMode; hideUnderscoreFolders: boolean };

/**
 * 搬运自 `app.js:8196-8313`（原 `buildFolderTree`，写 `this.folderTree`）。
 *
 * **唯一被授权的改造**：返回值而不是写 `this.*`——「写 this 的副作用函数」正是双事实源的
 * 来源。其余语义逐条保留：
 * - 后端给的**空目录**也要进树（`folders` 参数存在的全部意义）；
 * - 根目录笔记进 `ROOT_KEY` 哨兵；
 * - `children` 保持字符串键的对象 map；
 * - `noteCount` 递归累计，且**在过滤之前**计算——旧版在渲染期过滤下划线目录，计数来自
 *   未过滤的树，隐藏目录里的笔记仍然计入父目录。这个口径要保住，否则首页的目录卡片会
 *   与旧版显示不同的数字；
 * - `hideUnderscoreFolders` 只剪枝，不改计数。
 */
export function buildFolderTree(
  notes: NoteSummary[],
  folders: string[],
  options: BuildOptions,
): FolderTree {
  const tree: FolderTree = {};

  for (const folderPath of folders) {
    const parts = folderPath.split("/");
    let current = tree;
    parts.forEach((part, index) => {
      const fullPath = parts.slice(0, index + 1).join("/");
      current[part] ??= { name: part, path: fullPath, children: {}, notes: [], noteCount: 0 };
      current = current[part].children;
    });
  }

  for (const note of notes) {
    if (!note.folder) {
      tree[ROOT_KEY] ??= { name: "", path: "", children: {}, notes: [], noteCount: 0 };
      tree[ROOT_KEY].notes.push(note);
      continue;
    }
    const parts = note.folder.split("/");
    let current = tree;
    for (let i = 0; i < parts.length; i += 1) {
      current[parts[i]] ??= {
        name: parts[i],
        path: parts.slice(0, i + 1).join("/"),
        children: {},
        notes: [],
        noteCount: 0,
      };
      if (i === parts.length - 1) current[parts[i]].notes.push(note);
      else current = current[parts[i]].children;
    }
  }

  const comparator = getSortComparator(options.sortMode);
  const sortNotes = (node: FolderNode) => {
    if (node.notes.length > 0) node.notes = [...node.notes].sort(comparator);
    Object.values(node.children).forEach(sortNotes);
  };
  if (tree[ROOT_KEY]) tree[ROOT_KEY].notes = [...tree[ROOT_KEY].notes].sort(comparator);
  Object.values(tree).forEach((node) => {
    if (node !== tree[ROOT_KEY]) sortNotes(node);
  });

  const calculateNoteCounts = (node: FolderNode): number => {
    const direct = node.notes.length;
    const children = Object.values(node.children);
    if (children.length === 0) {
      node.noteCount = direct;
      return direct;
    }
    const nested = children.reduce((total, child) => total + calculateNoteCounts(child), 0);
    node.noteCount = direct + nested;
    return node.noteCount;
  };
  Object.values(tree).forEach(calculateNoteCounts);

  return options.hideUnderscoreFolders ? pruneHiddenFolders(tree) : tree;
}

/** 剪掉名字以 `_` 开头的目录（`_attachments`、`_templates`），保留已算好的 noteCount。 */
function pruneHiddenFolders(tree: FolderTree): FolderTree {
  const prune = (nodes: Record<string, FolderNode>): Record<string, FolderNode> => {
    const out: Record<string, FolderNode> = {};
    for (const [key, node] of Object.entries(nodes)) {
      if (key !== ROOT_KEY && node.name.startsWith("_")) continue;
      out[key] = { ...node, children: prune(node.children) };
    }
    return out;
  };
  return prune(tree);
}

/** 搬运自 `app.js:902-924`（`getFolderNode`）。 */
export function getFolderNode(tree: FolderTree, folderPath = ""): FolderNode | null {
  if (!folderPath) {
    return tree[ROOT_KEY] ?? { name: "", path: "", children: {}, notes: [], noteCount: 0 };
  }
  const parts = folderPath.split("/").filter(Boolean);
  let level: Record<string, FolderNode> = tree;
  let node: FolderNode | null = null;
  for (const part of parts) {
    if (!level[part]) return null;
    node = level[part];
    level = node.children;
  }
  return node;
}
