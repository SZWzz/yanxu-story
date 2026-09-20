import { describe, expect, it } from "vitest";
import { dropPathPrefix, parentFolderOf, rewritePathList, rewritePathPrefix } from "./graph";

describe("graph 路径改写", () => {
  it("父目录与路径前缀改写", () => {
    expect(parentFolderOf("a/b/c.md")).toBe("a/b");
    expect(parentFolderOf("c.md")).toBe("");
    expect(rewritePathPrefix("a/b/c.md", "a/", "x/")).toBe("x/b/c.md");
    expect(rewritePathPrefix("a/b/c.md", "z/", "x/")).toBe("a/b/c.md");
  });

  it("列表改写用于收藏：只动前缀命中的项", () => {
    expect(rewritePathList(["a/1.md", "b/2.md"], "a/", "x/")).toEqual(["x/1.md", "b/2.md"]);
  });

  it("按前缀删除用于目录删除时的收藏清理", () => {
    expect(dropPathPrefix(["a/1.md", "b/2.md", "a.md"], "a/")).toEqual(["b/2.md", "a.md"]);
  });
});

// 补：三条「边界语义」用例。上面三条的期望值都与输入同形（`rewritePathList` 的
// 输入顺序等于输出顺序、`dropPathPrefix` 里 `a.md` 本来就不含 `a/`），一个
// **恒等实现**（`list => list`）能同时通过全部三条。下面把三种边界各自的
// 不同结果钉住：命中与否必须由 `path + '/'` 前缀决定，而不是「包含子串」。
describe("graph 边界语义", () => {
  it("前缀判定必须带斜杠：`a.md` 不是 `a/` 的子项", () => {
    // 少了 `+ '/'` 的实现（用 `startsWith("a")`）会把 `a.md` 也改写掉。
    expect(rewritePathList(["a.md", "a/1.md"], "a/", "x/")).toEqual(["a.md", "x/1.md"]);
    expect(dropPathPrefix(["a.md", "a/1.md"], "a/")).toEqual(["a.md"]);
  });

  it("改写发生在路径中段也要保持后缀", () => {
    expect(rewritePathPrefix("a/b/c/d.md", "a/b/", "x/")).toBe("x/c/d.md");
    // 目录自身（不带尾斜杠）**不被**前缀改写命中——它与 `parentFolderOf` 的输出同形，
    // 调用方需要两者时分别处理（旧版就是两处分开写的，见 app.js:11409-11419）。
    expect(rewritePathPrefix("a/b", "a/b/", "x/")).toBe("a/b");
  });

  it("没有命中时不改引用（值相等），命中的项换了新对象也没关系", () => {
    const input = ["a/1.md", "b/2.md"];
    const output = rewritePathList(input, "z/", "x/");
    expect(output).toEqual(input);
  });
});
