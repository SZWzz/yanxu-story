import { describe, expect, it } from "vitest";
import { SORT_ICONS, SORT_MODES, getFolderSortComparator, getSortComparator } from "./sort";

const notes = [
  { name: "b.md", modified: "2026-01-02T00:00:00Z", size: 20 },
  { name: "A.md", modified: "2026-03-01T00:00:00Z", size: 10 },
  { name: "c.md", modified: "2025-12-31T00:00:00Z", size: 30 },
];

describe("sort", () => {
  it("排序模式与图标表逐字来自旧版 app.js:7002-7010", () => {
    expect(SORT_MODES).toEqual(["a-z", "z-a", "newest", "oldest", "largest", "smallest"]);
    expect(SORT_ICONS).toEqual({
      "a-z": "A↓",
      "z-a": "Z↓",
      newest: "🕐↓",
      oldest: "🕐↑",
      largest: "📄↓",
      smallest: "📄↑",
    });
  });

  it("名称排序按小写比较（大小写不敏感）", () => {
    const sorted = [...notes].sort(getSortComparator("a-z"));
    expect(sorted.map((n) => n.name)).toEqual(["A.md", "b.md", "c.md"]);
    expect([...notes].sort(getSortComparator("z-a")).map((n) => n.name)).toEqual(["c.md", "b.md", "A.md"]);
  });

  it("时间与体积排序，且容忍缺失字段（旧版的 || '' 与 || 0 是承重的）", () => {
    expect([...notes].sort(getSortComparator("newest")).map((n) => n.name)).toEqual(["A.md", "b.md", "c.md"]);
    expect([...notes].sort(getSortComparator("oldest")).map((n) => n.name)).toEqual(["c.md", "b.md", "A.md"]);
    expect([...notes].sort(getSortComparator("largest")).map((n) => n.name)).toEqual(["c.md", "b.md", "A.md"]);
    const withMissing = [{ name: "x.md" }, { name: "y.md", size: 5 }];
    expect(() => [...withMissing].sort(getSortComparator("largest"))).not.toThrow();
    expect(() => [...withMissing].sort(getSortComparator("newest"))).not.toThrow();
  });

  it("文件夹比较器只有 z-a 与默认两档（其余模式一律 A-Z）", () => {
    const folders = [{ name: "第二卷" }, { name: "第一卷" }];
    expect([...folders].sort(getFolderSortComparator("newest")).map((f) => f.name)).toEqual(["第二卷", "第一卷"]);
    expect([...folders].sort(getFolderSortComparator("z-a")).map((f) => f.name)).toEqual(["第一卷", "第二卷"]);
  });
});
