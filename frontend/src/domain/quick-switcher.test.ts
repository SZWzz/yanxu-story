import { describe, expect, it } from "vitest";
import { QUICK_SWITCHER_LIMIT, filterQuickSwitcher } from "./quick-switcher";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note" },
  { path: "第一卷/第二幕.md", name: "第二幕", type: "note" },
  { path: "图/开篇.png", name: "开篇", type: "image" },
  ...Array.from({ length: 12 }, (_, index) => ({ path: `批量/${index}.md`, name: `批量${index}`, type: "note" })),
];

describe("filterQuickSwitcher", () => {
  it("只列笔记，不列图片（同名图片不得混进来）", () => {
    expect(filterQuickSwitcher(notes, "开篇").map((n) => n.path)).toEqual(["第一卷/开篇.md"]);
  });

  it("空查询返回列表前 10 条——**不是**按修改时间排序的「最近」", () => {
    expect(QUICK_SWITCHER_LIMIT).toBe(10);
    const result = filterQuickSwitcher(notes, "");
    expect(result).toHaveLength(10);
    expect(result[0].path).toBe("第一卷/开篇.md");
  });

  it("名称与路径都参与匹配，大小写不敏感，最多 10 条", () => {
    expect(filterQuickSwitcher(notes, "第二幕").map((n) => n.name)).toEqual(["第二幕"]);
    expect(filterQuickSwitcher(notes, "第一卷").map((n) => n.path)).toContain("第一卷/开篇.md");
    expect(filterQuickSwitcher(notes, "批量")).toHaveLength(10);
    expect(filterQuickSwitcher(notes, "不存在")).toEqual([]);
  });

  /**
   * 下面四条是任务书那条「大小写不敏感」「不是按修改时间排序」的**可判别版本**：
   * 上面那组夹具里没有任何 ASCII 字母、也没有一个 `modified` 字段，因此
   * 「漏了 toLowerCase」与「按 modified 倒排」两种坏实现都能让它全绿
   * （前者匹配不到就对不上，但 `第一卷`/`第二幕`/`批量` 全是中文字面量，大小写无从生效；
   * 后者在所有 modified 都缺失时比较结果为 0，稳定排序恰好保持原序）。
   * 每一条都写清「坏实现产出什么」。
   */
  it("大小写不敏感：query 小写能命中大写的名称与路径（漏掉 toLowerCase 的实现返回空数组）", () => {
    const ascii = [
      { path: "Chapter/Intro.md", name: "Intro", type: "note" },
      { path: "Chapter/Outro.md", name: "Outro", type: "note" },
    ];
    expect(filterQuickSwitcher(ascii, "intro").map((n) => n.path)).toEqual(["Chapter/Intro.md"]);
    expect(filterQuickSwitcher(ascii, "iNtRo").map((n) => n.path)).toEqual(["Chapter/Intro.md"]);
    // 路径也参与匹配：`chapter` 只出现在路径里，名称里没有。
    expect(filterQuickSwitcher(ascii, "chapter").map((n) => n.path)).toEqual([
      "Chapter/Intro.md",
      "Chapter/Outro.md",
    ]);
  });

  it("空查询取**数组前 10 条**，不是按 modified 倒序（倒排实现会先给出 b.md）", () => {
    const modified = [
      { path: "a.md", name: "A", type: "note", modified: "2020-01-01T00:00:00Z" },
      { path: "b.md", name: "B", type: "note", modified: "2026-01-01T00:00:00Z" },
    ];
    expect(filterQuickSwitcher(modified, "").map((n) => n.path)).toEqual(["a.md", "b.md"]);
    // 反证：同一组数据按 modified 倒序会得到相反的顺序，说明这条夹具**能够**红。
    const byRecency = [...modified].sort((left, right) => right.modified.localeCompare(left.modified));
    expect(byRecency.map((n) => n.path)).not.toEqual(["a.md", "b.md"]);
  });

  it("limit 形参可覆盖上限（写死 10 的实现会在第一条断言上红）", () => {
    expect(filterQuickSwitcher(notes, "批量", 3)).toHaveLength(3);
    expect(filterQuickSwitcher(notes, "", 2).map((n) => n.path)).toEqual([
      "第一卷/开篇.md",
      "第一卷/第二幕.md",
    ]);
  });

  it("列表还没加载（undefined）时返回空数组而不是抛异常（旧版 `(this.notes || [])` 的兜底）", () => {
    expect(filterQuickSwitcher(undefined as unknown as never[], "任意")).toEqual([]);
  });
});
