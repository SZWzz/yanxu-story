import { ROOT_KEY, getFolderNode, type FolderTree, type NoteSummary } from "@app/domain/folder-tree";
import { getFolderSortComparator } from "@app/domain/sort";

/**
 * 首页网格的三个选择器 + 一个空态判定。逐条对齐旧版：
 * `app.js:795-830`（`homepageNotes`）、`:832-856`（`homepageFolders`）、
 * `:858-882`（`homepageBreadcrumb`）、`:926-931`（`isAppEmpty` 的 getter）。
 *
 * **为什么不带缓存**：旧版这三个选择器各自挂着一个 `_homepageCache`，缓存键是
 * `folderPath`，而失效动作要在 `goToHomepageFolder`（`app.js:15003-15008`）与
 * `goHome`（`:15027-15032`）里**各手写一遍**——一处漏写就是「进了目录但内容还是上一个目录的」。
 * 新版没有这份缓存：树本身按引用缓存（`useFolderTree` 的 `selectFolderTree`），
 * 选择器是纯函数，输入不变时重算的成本只是一次 `Object.values`。
 */

/** 网格里最多渲染的笔记卡数（旧版 `app.js:791` 的 `HOMEPAGE_MAX_NOTES`）。 */
export const HOMEPAGE_MAX_NOTES = 50;

/** 目录卡的数据形态：只有这三项（旧版 `app.js:848-852` 的 `map`）。 */
export type HomepageFolderCard = {
  name: string;
  path: string;
  /** 递归计数（含子目录里的笔记），由 `buildFolderTree` 预先算好。 */
  noteCount: number;
};

/**
 * 当前目录下的笔记（`app.js:795-812`）。
 *
 * 口径是「树节点上已有的那个数组」——旧版直接返回 `folderNode.notes`，**不重新排序**；
 * 顺序由 `buildFolderTree` 按 `sortMode` 决定。这里同样不再排一遍：再排一次会让
 * `sortMode = newest/oldest` 这类没有 `name` 序的模式被悄悄改回字母序。
 *
 * 根层取 `getFolderNode(tree, '')`——它返回的是 `__root__` 哨兵节点，根笔记就挂在它上面。
 */
export function homepageNotes(tree: FolderTree, folderPath: string): NoteSummary[] {
  // 非对象守卫与旧版同形（`app.js:801-803` 的 `if (!this.folderTree || typeof this.folderTree !== 'object') return []`）：
  // 少了它，树还没就绪（`undefined`）时 `getFolderNode` 会在**渲染期**抛异常——整块主内容区白屏，
  // 比「一个空网格」坏得多。`homepageFolders` 的根层分支本来就有这条守卫，这里补齐同一条。
  if (!tree || typeof tree !== "object") return [];
  const node = getFolderNode(tree, folderPath || "");
  return node && Array.isArray(node.notes) ? node.notes : [];
}

/**
 * 当前目录下的子目录卡（`app.js:814-856`）。
 *
 * **根层与目录内取的是两处不同的东西**，这不是笔误：
 * - 根层（`folderPath` 为空）：顶层目录是**树对象的键**（`Object.entries(tree)` 去掉
 *   `__root__`），而 `getFolderNode(tree, '')` 返回的哨兵节点 `children` 是**空的**——
 *   拿它当根层的子目录来源会永远得到空网格；
 * - 目录内：`getFolderNode(folderPath).children` 才是子目录。
 *
 * 排序**只看名字、升序、不跟随 `sortMode`**（`app.js:845-847` 写死的 `localeCompare`）：
 * 树的排序模式只作用于笔记。`getFolderSortComparator("a-z")` 就是这条比较器本身
 * （domain 侧与旧版逐字同源），用它而不是再手写一个闭包。
 */
export function homepageFolders(tree: FolderTree, folderPath: string): HomepageFolderCard[] {
  // 非对象守卫在**函数入口**（旧版 `app.js:820-822` 就是在这里判的），不是只判根分支：
  // 目录内那条分支会走到 `getFolderNode`，树未就绪（`undefined`）时它在**渲染期**抛异常，
  // 整块主内容区白屏。`homepageNotes` 的守卫同源（`:801-803`）。
  if (!tree || typeof tree !== "object") return [];
  let children: FolderTree[keyof FolderTree][];
  if (!folderPath) {
    children = Object.entries(tree)
      .filter(([key]) => key !== ROOT_KEY)
      .map(([, folder]) => folder);
  } else {
    const node = getFolderNode(tree, folderPath);
    if (!node) return [];
    children = Object.values(node.children || {});
  }

  return children
    .map((folder) => ({
      name: folder.name,
      path: folder.path,
      noteCount: folder.noteCount || 0,
    }))
    .sort(getFolderSortComparator("a-z"));
}

export type HomepageCrumb = { name: string; path: string };

/**
 * 面包屑（`app.js:858-882`）：根名 + 逐段累积的路径。
 *
 * `filter(Boolean)` 是承重的：`第一卷//第一幕/` 这类路径（用户输入、旧数据的双重斜杠）
 * 不去掉空段会渲染出**没有名字**的一节，而那一节的 path 又会与前一段相同——
 * 点它等于原地不动。
 */
export function homepageBreadcrumb(folderPath: string, rootLabel: string): HomepageCrumb[] {
  const crumbs: HomepageCrumb[] = [{ name: rootLabel, path: "" }];
  const parts = (folderPath || "").split("/").filter(Boolean);
  let current = "";
  for (const part of parts) {
    current = current ? `${current}/${part}` : part;
    crumbs.push({ name: part, path: current });
  }
  return crumbs;
}

/**
 * 整个应用（当前项目）是否为空（`app.js:926-931`）。
 *
 * `Array.isArray` 守卫与旧版同形：输入来自 query 的**可选**字段（`data?.notes`、
 * `data?.folders`），数据还没到时是 `undefined`。少了它，「空项目」会变成一次抛异常，
 * 而抛异常的位置在渲染里——整块主内容区白屏，比「多一个空数组」坏得多。
 */
export function isAppEmpty(notes: NoteSummary[] | undefined, folders: string[] | undefined): boolean {
  const noteList = Array.isArray(notes) ? notes : [];
  const folderList = Array.isArray(folders) ? folders : [];
  return noteList.length === 0 && folderList.length === 0;
}
