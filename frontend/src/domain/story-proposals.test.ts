import { describe, expect, it } from "vitest";
import { mergeStoryProposals, type StoryProposal } from "./story-proposals";

/**
 * `mergeStoryProposals`（`app.js:2545-2555`）的单测。
 *
 * **G8**：所有排序键都是 ASCII（`p-1` / `p-2` / `p-3`、ISO 时间串）。生产代码用的是**不带 locale
 * 参数**的 `localeCompare`，其结果在 ICU 下随 locale 变；把中文当排序键就等于制造一条
 * 「只在某个 locale 下绿」的用例（计划 2 §4.4 第 16 条为这件事红过）。忠实搬运、不改比较器。
 */
const ids = (merged: StoryProposal[]) => merged.map((item) => item.id);

describe("mergeStoryProposals（app.js:2545-2555）", () => {
  it("两个比较键：时间倒序为主键，**同时间**时 id 倒序生效", () => {
    const merged = mergeStoryProposals({
      proposals: [
        { id: "p-1", updated_at: "2026-01-02T00:00:00Z" },
        { id: "p-2", updated_at: "2026-01-01T00:00:00Z" },
        { id: "p-3", updated_at: "2026-01-02T00:00:00Z" },
      ],
    });
    // p-3 与 p-1 时间相同 → 第二比较键决定；只留主键时稳定排序会保持输入序 [p-1, p-3]。
    expect(ids(merged)).toEqual(["p-3", "p-1", "p-2"]);
    // 把整个回调取反（升序）会得到完全相反的结果。
    expect(ids(merged)).not.toEqual(["p-2", "p-1", "p-3"]);
  });

  it("第二比较键的 ASCII 形状：p-1 / p-2 / p-10 按字典序而非数值序", () => {
    const merged = mergeStoryProposals({
      proposals: [
        { id: "p-1", updated_at: "2026-01-02T00:00:00Z" },
        { id: "p-2", updated_at: "2026-01-02T00:00:00Z" },
        { id: "p-10", updated_at: "2026-01-02T00:00:00Z" },
      ],
    });
    expect(ids(merged)).toEqual(["p-2", "p-10", "p-1"]);
  });

  it("没有 updated_at 时退到 created_at（第二档），两档都无则退到空串（第三档，且不抛）", () => {
    const merged = mergeStoryProposals({
      proposals: [
        { id: "p-created", created_at: "2026-01-05T00:00:00Z" },
        { id: "p-updated", updated_at: "2026-01-02T00:00:00Z" },
      ],
    });
    expect(ids(merged)).toEqual(["p-created", "p-updated"]);

    const undated = { proposals: [{ id: "p-none" }, { id: "p-dated", updated_at: "2026-01-01T00:00:00Z" }] };
    expect(() => mergeStoryProposals(undated)).not.toThrow();
    // `|| ''` 摘掉后时间会变成字面量 "undefined"，数字在 ICU 下排在字母之前 → 顺序翻转。
    // 所以判别力在**顺序**上，不在抛不抛异常上（外层还有 String() 兜着，永远不会抛）。
    expect(ids(mergeStoryProposals(undated))).toEqual(["p-dated", "p-none"]);
  });

  it("updated_at 与 created_at 同时存在时只看 updated_at", () => {
    const merged = mergeStoryProposals({
      proposals: [
        { id: "p-new-created", created_at: "2026-03-03T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" },
        { id: "p-old-created", created_at: "2026-01-01T00:00:00Z", updated_at: "2026-02-02T00:00:00Z" },
      ],
    });
    expect(ids(merged)).toEqual(["p-old-created", "p-new-created"]);
  });

  it("跨响应按 id 去重，**后出现者胜**（byId.set 的语义）", () => {
    const merged = mergeStoryProposals(
      { proposals: [{ id: "p-1", title: "first", updated_at: "2026-01-01T00:00:00Z" }] },
      { proposals: [{ id: "p-1", title: "second", updated_at: "2026-01-02T00:00:00Z" }] },
    );
    expect(merged).toHaveLength(1);
    expect(merged[0]?.title).toBe("second");
  });

  it("去重后再排序：位置由排序决定，不由出现顺序决定", () => {
    const merged = mergeStoryProposals(
      { proposals: [{ id: "p-1", updated_at: "2026-01-09T00:00:00Z" }] },
      { proposals: [{ id: "p-2", updated_at: "2026-01-02T00:00:00Z" }] },
    );
    expect(ids(merged)).toEqual(["p-1", "p-2"]);
  });

  it("非数组的 response / proposals 一律丢掉（:2547），不抛异常", () => {
    const merged = mergeStoryProposals(
      null,
      undefined,
      {},
      { proposals: "not-an-array" },
      { proposals: [] },
      { proposals: [{ id: "p-1" }] },
    );
    expect(ids(merged)).toEqual(["p-1"]);
    expect(mergeStoryProposals()).toEqual([]);
  });

  it("无 id 的条目被丢掉（:2548），包括 id 为空串与条目本身为 null", () => {
    const merged = mergeStoryProposals({
      proposals: [{}, { id: "" }, null, undefined, { id: "p-keep" }],
    });
    expect(ids(merged)).toEqual(["p-keep"]);
  });
});
