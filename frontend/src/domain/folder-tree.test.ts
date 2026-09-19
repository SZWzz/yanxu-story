import { describe, expect, it } from "vitest";
import { ROOT_KEY, buildFolderTree, getFolderNode } from "./folder-tree";

const notes = [
  { path: "草稿.md", name: "草稿", type: "note" },
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第一卷/第一幕/冲突.md", name: "冲突", type: "note", folder: "第一卷/第一幕" },
  { path: "_attachments/图.png", name: "图", type: "image", folder: "_attachments" },
];

const folders = ["第一卷", "第一卷/第一幕", "_attachments", "空目录"];

describe("buildFolderTree", () => {
  it("空文件夹也在树里（后端返回 folders 就是为了让空目录可见）", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(Object.keys(tree).sort()).toEqual(["_attachments", "空目录", "第一卷", "__root__"].sort());
    expect(tree["空目录"].notes).toEqual([]);
    expect(tree["空目录"].noteCount).toBe(0);
  });

  it("根目录笔记放在 __root__ 哨兵下，path 为空串", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(tree[ROOT_KEY].path).toBe("");
    expect(tree[ROOT_KEY].notes.map((n) => n.path)).toEqual(["草稿.md"]);
  });

  it("noteCount 递归累计（含子目录），且**在过滤之前**算出来", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: true });
    // 隐藏的 _attachments 里那 1 篇媒体仍计入……这里它是顶层目录、没有父目录，
    // 因此真正要钉的是「第一卷 = 它自己 1 篇 + 第一幕 1 篇 = 2」。
    expect(tree["第一卷"].noteCount).toBe(2);
    expect(tree["第一卷"].children["第一幕"].noteCount).toBe(1);
    // 隐藏目录被剪掉，但计数口径不变（旧版在渲染期过滤，计数来自未过滤的树）
    expect(tree["_attachments"]).toBeUndefined();
  });

  it("笔记按 sortMode 排进各自目录", () => {
    const inserted = [
      { path: "第一卷/b.md", name: "b", type: "note", folder: "第一卷" },
      { path: "第一卷/a.md", name: "a", type: "note", folder: "第一卷" },
    ];
    const tree = buildFolderTree(inserted, ["第一卷"], { sortMode: "z-a", hideUnderscoreFolders: false });
    expect(tree["第一卷"].notes.map((n) => n.name)).toEqual(["b", "a"]);
  });

  it("children 是字符串键的对象 map，不是数组（旧版模板的 Object.entries 依赖这个形状）", () => {
    const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(Array.isArray(tree["第一卷"].children)).toBe(false);
    expect(Object.keys(tree["第一卷"].children)).toEqual(["第一幕"]);
  });
});

describe("getFolderNode", () => {
  const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });

  it("空路径返回根哨兵；不存在的路径返回 null", () => {
    expect(getFolderNode(tree, "")?.path).toBe("");
    expect(getFolderNode(tree, "第一卷/第一幕")?.name).toBe("第一幕");
    expect(getFolderNode(tree, "第一卷/不存在")).toBeNull();
  });
});
