import { describe, expect, it } from "vitest";
import { HOMEPAGE_MAX_NOTES, homepageBreadcrumb, homepageFolders, homepageNotes, isAppEmpty } from "./homepage";
import { buildFolderTree } from "@app/domain/folder-tree";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第一卷/第一幕/冲突.md", name: "冲突", type: "note", folder: "第一卷/第一幕" },
  { path: "草稿.md", name: "草稿", type: "note" },
];
const folders = ["第一卷", "第一卷/第一幕", "空目录"];
const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });

describe("homepage 选择器", () => {
  it("根层只列根笔记与顶层目录，进入目录后列该目录的直接内容", () => {
    expect(homepageNotes(tree, "").map((n) => n.name)).toEqual(["草稿"]);
    expect(homepageNotes(tree, "第一卷").map((n) => n.name)).toEqual(["开篇"]);
    // 顶层目录含空目录，且按名称排序
    expect(homepageFolders(tree, "").map((f) => f.name)).toEqual(["第一卷", "空目录"]);
    expect(homepageFolders(tree, "第一卷").map((f) => f.name)).toEqual(["第一幕"]);
    // 目录卡片带 noteCount（递归计数）
    expect(homepageFolders(tree, "").find((f) => f.name === "第一卷")?.noteCount).toBe(2);
  });

  it("面包屑从根名开始逐级展开，路径逐段累积", () => {
    expect(homepageBreadcrumb("", "首页")).toEqual([{ name: "首页", path: "" }]);
    expect(homepageBreadcrumb("第一卷/第一幕", "首页")).toEqual([
      { name: "首页", path: "" },
      { name: "第一卷", path: "第一卷" },
      { name: "第一幕", path: "第一卷/第一幕" },
    ]);
  });

  it("空态判定：笔记与目录都为空", () => {
    expect(isAppEmpty([], [])).toBe(true);
    expect(isAppEmpty(notes, [])).toBe(false);
    expect(isAppEmpty([], folders)).toBe(false);
  });

  it("网格最多渲染 50 张笔记卡（旧版 HOMEPAGE_MAX_NOTES）", () => {
    expect(HOMEPAGE_MAX_NOTES).toBe(50);
  });
});

/**
 * 下面四条是**超出任务书样例**的补充断言。任务书的四条样例只覆盖了「a-z + 一个顶层目录」
 * 这一种输入，而这一族函数有四条口径是样例碰不到的、且都能被实现悄悄改错。逐条对应旧版源码：
 *
 * 1. 目录排序**不看 sortMode**（`app.js:845-847` 是写死的 `localeCompare` 升序）；
 * 2. 笔记顺序直接用树节点上的数组，选择器**不再排一遍**（`app.js:800-802`）；
 * 3. 目录不存在时返回空（`getFolderNode` 返回 null 的两条路，`app.js:917-919`）；
 * 4. 输入不是数组时按空处理（`app.js:928-929` 的 `Array.isArray` 三目），而不是抛异常。
 */
describe("homepage 选择器（口径补充）", () => {
  it("目录卡恒按名称升序，不跟随树的 sortMode", () => {
    // 输入顺序即树里的插入顺序（`buildFolderTree` 只排 notes，不排 children 的键），
    // 因此「甲,乙」在 z-a 下若被实现拿去排序会得到「乙,甲」——这条断言正是为它写的。
    const descTree = buildFolderTree([], ["甲", "乙"], { sortMode: "z-a", hideUnderscoreFolders: false });
    expect(homepageFolders(descTree, "").map((f) => f.name)).toEqual(["甲", "乙"]);
  });

  it("笔记顺序直接取树节点上的顺序，选择器不重新排序", () => {
    const descTree = buildFolderTree(
      [
        { path: "甲.md", name: "甲", type: "note" },
        { path: "乙.md", name: "乙", type: "note" },
      ],
      [],
      { sortMode: "z-a", hideUnderscoreFolders: false },
    );
    // z-a 下树里的顺序是 乙、甲；选择器原样透传（旧版返回 `folderNode.notes` 本身）。
    expect(homepageNotes(descTree, "").map((n) => n.name)).toEqual(["乙", "甲"]);
  });

  it("目录不存在时返回空，不抛异常也不回落到根", () => {
    expect(homepageNotes(tree, "查无此目录")).toEqual([]);
    expect(homepageFolders(tree, "查无此目录")).toEqual([]);
  });

  /**
   * 非对象守卫（旧版 `app.js:801-803` 的 `homepageNotes` 与 `:820-822` 的 `homepageFolders`，
   * 两处都在函数入口）。输入来自 query 的可选字段，树未就绪时是 `undefined`——
   * 少了守卫会在 `getFolderNode` 里**在渲染期**抛异常（整块主内容区白屏），
   * 比「一个空网格」坏得多。
   *
   * 两条都必须**带 folderPath** 验一遍：目录内那条分支才会走到 `getFolderNode`，
   * 而只守卫根分支的实现（本文件上一版的形态）在带路径时照样抛。
   */
  it("树不是对象时两个选择器都返回空，不抛异常（旧版的两处入口守卫）", () => {
    // 输入形态用 `as never` 就是为了表达「运行期可能不是 FolderTree」——类型系统里这不可达，
    // 而它正是守卫要防的那一类（`data?.notes` 这类可选字段的来源）。
    for (const broken of [undefined as never, null as never, "不是树" as never, 42 as never]) {
      expect(homepageNotes(broken, "")).toEqual([]);
      expect(homepageNotes(broken, "第一卷")).toEqual([]);
      expect(homepageFolders(broken, "")).toEqual([]);
      expect(homepageFolders(broken, "第一卷")).toEqual([]);
    }
  });

  it("输入不是数组时按空处理（旧版的 Array.isArray 守卫）", () => {
    expect(isAppEmpty(undefined as never, undefined as never)).toBe(true);
    expect(isAppEmpty(undefined as never, folders)).toBe(false);
  });

  it("面包屑过滤空段：重复斜杠与尾随斜杠不产生空名（旧版的 filter(Boolean)）", () => {
    expect(homepageBreadcrumb("第一卷//第一幕/", "首页")).toEqual([
      { name: "首页", path: "" },
      { name: "第一卷", path: "第一卷" },
      { name: "第一幕", path: "第一卷/第一幕" },
    ]);
  });
});
