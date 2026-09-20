import { beforeEach, describe, expect, it } from "vitest";
import { applyTranslations, t } from "@app/i18n";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { storyCommitDiffSummary } from "./story-commits";

/**
 * `storyCommitDiffSummary`（`app.js:6271-6283`）的单测。
 *
 * 一处容易搬错的实测事实：三段文本的标签**不是** `t(key)`，而是 `sections` 数组第二项的
 * **英文字面量** `'settings'` / `'relationships'` / `'proposals'`（`:6273-6275`）——
 * 它们是搬运过来的常量，所以断言里可以写死；只有空态那一支才走 `storyLabel('no_state_changes')`。
 * 注意 `entities` 段的标签叫 `settings`（与 §2.8 的命名陷阱同源），别「顺手」改成 entities。
 */
beforeEach(() => {
  applyTranslations({ locale: {}, fallback: {} });
});

describe("storyCommitDiffSummary（app.js:6271-6283）", () => {
  it("三段齐全时按 entities→relationships→proposals 的顺序拼接，分隔符 ' · '", () => {
    expect(
      storyCommitDiffSummary(t, {
        entities: { added: [1, 2, 3], changed: [4] },
        relationships: { removed: [5] },
        proposals: { added: [6, 7] },
      }),
    ).toBe("4 settings · 1 relationships · 2 proposals");
  });

  it("count 是 added + removed + changed 三段长度之和", () => {
    expect(
      storyCommitDiffSummary(t, {
        entities: { added: [1], removed: [2], changed: [3, 4, 5] },
      }),
    ).toBe("5 settings");
  });

  it("缺 added / removed / changed 任一段都走 || [] 守卫，不抛异常", () => {
    expect(storyCommitDiffSummary(t, { entities: { added: [1] } })).toBe("1 settings");
    expect(storyCommitDiffSummary(t, { entities: { removed: [1, 2] } })).toBe("2 settings");
    expect(storyCommitDiffSummary(t, { entities: { changed: [1] } })).toBe("1 settings");
    expect(() => storyCommitDiffSummary(t, { entities: {} })).not.toThrow();
  });

  it("count 为 0 的段被丢掉，不留空段（`count ? … : ''` + filter(Boolean)）", () => {
    expect(
      storyCommitDiffSummary(t, {
        entities: { added: [] },
        relationships: { added: [1] },
        proposals: { removed: [] },
      }),
    ).toBe("1 relationships");
  });

  it("diff 为 null / undefined / 空对象时走空态那支（只有它经过 t()）", () => {
    installSentinelDictionary(["story.no_state_changes"]);
    expect(storyCommitDiffSummary(t, null)).toBe(sentinel("story.no_state_changes"));
    expect(storyCommitDiffSummary(t, undefined)).toBe(sentinel("story.no_state_changes"));
    expect(storyCommitDiffSummary(t, {})).toBe(sentinel("story.no_state_changes"));
    expect(
      storyCommitDiffSummary(t, { entities: { added: [], removed: [], changed: [] } }),
    ).toBe(sentinel("story.no_state_changes"));
  });

  it("G9：空态 key 两语俱在，但回退形态也要钉住——不装 key 时露出字面 key", () => {
    applyTranslations({ locale: {}, fallback: {} });
    expect(storyCommitDiffSummary(t, {})).toBe("story.no_state_changes");
    // 与已装 key 的那条对照：差别只在字典，不在实现。
    installSentinelDictionary(["story.no_state_changes"]);
    expect(storyCommitDiffSummary(t, {})).toBe(sentinel("story.no_state_changes"));
  });
});
