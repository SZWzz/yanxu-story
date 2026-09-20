import { describe, expect, it } from "vitest";
import { dropPathPrefix, parentFolderOf, rewriteFolderPath, rewriteNotePath } from "./graph";

describe("graph 路径改写", () => {
  it("父目录", () => {
    expect(parentFolderOf("a/b/c.md")).toBe("a/b");
    expect(parentFolderOf("c.md")).toBe("");
  });

  it("目录自身按等值改写、后代按边界前缀改写", () => {
    expect(rewriteFolderPath("a", "a", "x")).toBe("x");
    expect(rewriteFolderPath("a/b", "a", "x")).toBe("x/b");
    expect(rewriteFolderPath("a/b/c", "a", "x")).toBe("x/b/c");
    expect(rewriteFolderPath("z", "a", "x")).toBe("z");
  });

  it("笔记只判边界前缀，未命中返回 null", () => {
    expect(rewriteNotePath("a/c.md", "a", "x")).toBe("x/c.md");
    expect(rewriteNotePath("a/b/c.md", "a", "x")).toBe("x/b/c.md");
    expect(rewriteNotePath("z/c.md", "a", "x")).toBeNull();
  });

  it("按前缀删除用于目录删除时的收藏清理", () => {
    expect(dropPathPrefix(["a/1.md", "b/2.md", "a.md"], "a/")).toEqual(["b/2.md", "a.md"]);
  });
});

// 下面四组是评审 C1 要求补的用例。第一版实现用的是**裸 `startsWith(oldPath)`**（两个分支各自
// 缺一条规则），这四组全部会红——它们就是钉死那个缺陷的断言。
describe("graph 边界语义（评审 C1）", () => {
  it("兄弟目录不被误伤：改 `稿` 不动 `稿纸`", () => {
    expect(rewriteFolderPath("稿纸", "稿", "第一卷")).toBe("稿纸");
    expect(rewriteFolderPath("稿纸/一", "稿", "第一卷")).toBe("稿纸/一");
    expect(rewriteNotePath("稿纸/一.md", "稿", "第一卷")).toBeNull();
    // 命中边界的那一条仍然要改。
    expect(rewriteFolderPath("稿/一", "稿", "第一卷")).toBe("第一卷/一");
    expect(rewriteNotePath("稿/一.md", "稿", "第一卷")).toBe("第一卷/一.md");
  });

  it("自我延伸只发生一次：`第一卷` → `第一卷修订` 不会变成 `第一卷修订修订`", () => {
    expect(rewriteFolderPath("第一卷", "第一卷", "第一卷修订")).toBe("第一卷修订");
    expect(rewriteFolderPath("第一卷/第一幕", "第一卷", "第一卷修订")).toBe("第一卷修订/第一幕");
    expect(rewriteNotePath("第一卷/开篇.md", "第一卷", "第一卷修订")).toBe("第一卷修订/开篇.md");
  });

  it("改写是幂等的：同一批参数作用第二遍不再改任何东西", () => {
    // 这条直接把「自我延伸」钉死：第一版实现第二遍会把结果再改一次
    // （`第一卷修订/第一幕` → `第一卷修订修订/第一幕`，因为它对**已产出的新路径**
    // 又做了一次裸前缀匹配）。
    const folders = ["第一卷", "第一卷/第一幕", "第一卷/第一幕/更深", "卷一", "第一卷修订"];
    const notes = ["第一卷/开篇.md", "第一卷/第一幕/二.md", "卷一/别的.md"];
    for (const folder of folders) {
      const once = rewriteFolderPath(folder, "第一卷", "第一卷修订");
      expect(rewriteFolderPath(once, "第一卷", "第一卷修订")).toBe(once);
    }
    for (const note of notes) {
      const once = rewriteNotePath(note, "第一卷", "第一卷修订");
      if (once === null) continue;
      // 笔记的「幂等」形态与目录不同：`rewriteNotePath` 对未命中的路径返回 `null`。
      // 改写后的路径已经不是**旧路径**的后代，因此第二遍必须返回 `null`——
      // 一个裸前缀实现会在这里返回 `第一卷修订修订/…`（第二遍仍然「命中」）。
      expect(rewriteNotePath(once, "第一卷", "第一卷修订")).toBeNull();
    }
  });

  it("同名前缀的文件不算后代：`第一卷修订` / `第一卷修订.md` 都不受 `第一卷` 影响", () => {
    expect(rewriteFolderPath("第一卷修订", "第一卷", "第二卷")).toBe("第一卷修订");
    expect(rewriteNotePath("第一卷修订.md", "第一卷", "第二卷")).toBeNull();
    expect(rewriteNotePath("第一卷修订/一.md", "第一卷", "第二卷")).toBeNull();
  });
});
