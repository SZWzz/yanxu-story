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
    const withMissing = [{ name: "x.md" }, { name: "y.md", size: 5 }]; // 输入 [缺, 有]
    // 两个守卫的失效形态不同，断言也必须不同：
    // `|| ''` 缺失会直接抛 TypeError（undefined.localeCompare），`not.toThrow()` 钉得住；
    // `|| 0` 缺失只产出 NaN——NaN 参与比较被当作**相等**，稳定排序于是静默保持原序，
    // `not.toThrow()` 恒真、什么也验不到。承重的是**结果**：`largest` 里缺 size 的条目垫底，
    // `smallest` 里则浮到最前（两者期望顺序相反）。
    expect(() => [...withMissing].sort(getSortComparator("newest"))).not.toThrow();
    expect([...withMissing].sort(getSortComparator("largest")).map((n) => n.name)).toEqual(["y.md", "x.md"]);

    // `smallest` 必须换一个**输入顺序**：沿用上面那个 fixture 时，有守卫得到
    // ["x.md","y.md"]，去掉守卫则 NaN 视为相等、保持原序，也恰好是 ["x.md","y.md"]——
    // 断言恒真（复审实测出来的）。largest 与 smallest 的期望顺序相反，因此不能共用一个
    // fixture：反转共用 fixture 只会把「恒真」从一个方向搬到另一个方向。
    const missingLast = [{ name: "y.md", size: 5 }, { name: "x.md" }]; // 输入 [有, 缺]
    expect([...missingLast].sort(getSortComparator("smallest")).map((n) => n.name)).toEqual(["x.md", "y.md"]);
  });

  it("文件夹比较器只有 z-a 与默认两档（其余模式一律 A-Z）", () => {
    // 数据必须是 locale 中性的 ASCII：不传 locale 的 `localeCompare` 按环境默认排序规则
    // 比较，中文名在 zh_CN 与 C/en-US 下次序相反（旧版就是这么写的，实现本身正确）。
    // 用中文名会让本用例只在中文 locale 的机器上绿，CI（ubuntu-latest）会红。
    const folders = [{ name: "b" }, { name: "a" }];
    expect([...folders].sort(getFolderSortComparator("newest")).map((f) => f.name)).toEqual(["a", "b"]);
    expect([...folders].sort(getFolderSortComparator("z-a")).map((f) => f.name)).toEqual(["b", "a"]);
  });
});
