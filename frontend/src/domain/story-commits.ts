/**
 * commit diff 的一句话摘要。搬运自 `frontend/app.js:6271-6283`
 * （`storyCommitDiffSummary`，历史段 `<details id="story-history-disclosure">` 用，Task 8）。
 *
 * 一处容易搬错的**实测事实**：三段文本的标签**不是** `t(key)`，而是 `sections` 数组第二项的
 * 英文字面量 `'settings'` / `'relationships'` / `'proposals'`（`:6273-6275`）——它们是被搬运的常量。
 * 只有空态那一支才走 `storyLabel('no_state_changes')`（`:6282`），也就是 `t('story.no_state_changes')`。
 * 注意 `entities` 段的标签写的是 `settings`：与 §2.8 那个命名陷阱同源，**不要顺手改成 entities**。
 *
 * `translate` 的注入理由见 `story-labels.ts` 头注释（domain 零 i18n）。
 * 与那批标签函数不同，本函数**没有**「返回值等于 key 就取原值」的回退包装：旧版就是把
 * `storyLabel()` 的结果原样交出去，缺 key 时界面上露出的正是字面 key（G9 要钉的形态）。
 */
import type { StoryTranslate } from "./story-labels";

/** diff 的单个分段：三段都可能整体缺失，也可能只缺其中一两个数组。 */
export type StoryDiffSection = {
  added?: unknown[];
  removed?: unknown[];
  changed?: unknown[];
};

export type StoryCommitDiff = {
  entities?: StoryDiffSection | null;
  relationships?: StoryDiffSection | null;
  proposals?: StoryDiffSection | null;
};

export function storyCommitDiffSummary(
  translate: StoryTranslate,
  diff: StoryCommitDiff | null | undefined,
): string {
  const sections: Array<[keyof StoryCommitDiff, string]> = [
    ["entities", "settings"],
    ["relationships", "relationships"],
    ["proposals", "proposals"],
  ];
  const changes = sections
    .map(([key, label]) => {
      const section: StoryDiffSection = diff?.[key] || {};
      const count =
        (section.added || []).length + (section.removed || []).length + (section.changed || []).length;
      return count ? `${count} ${label}` : "";
    })
    .filter(Boolean);
  return changes.length ? changes.join(" · ") : translate("story.no_state_changes");
}
