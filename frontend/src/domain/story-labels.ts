/**
 * 故事域标签函数。搬运自 `frontend/app.js`（冻结），**只搬运不重构**：
 *
 * | 符号 | app.js |
 * | --- | --- |
 * | `storyKindLabel` | `:1701-1704` |
 * | `storyRelationStatusLabel` | `:2318-2321` |
 * | `storyVisibilityLabel` | `:2323-2326` |
 * | `storyConfidenceLabel` | `:2333-2336` |
 * | `storyDiagnosticLabel` | `:2356-2359` |
 * | `storyDiagnosticSeverityLabel` | `:2361-2365` |
 * | `storyRelationshipMeta` | `:2374-2382` |
 *
 * **为什么 `translate` 是注入的而不是 import 的**：domain 层的既有约定是零 i18n、零 store、
 * 零 service（实测：搬运前 `grep -rn 'from "@app/i18n"' src/domain/` 零命中，非测试文件只 import
 * domain 内部）。这不只是整齐——它让「缺 key 的回退形态」在单测里可控（设计 §4.3 第 2 条、G9）：
 * domain 单测若被迫加载真实词表，就再也钉不住「哪个 key 缺在哪一档」。
 * 组件侧（Task 4 起）传真实的 `t`。
 *
 * `storyLabel`(`:1555-1557`) 本身**不搬**：它就是 `t('story.' + key)`，新版由调用方在传 `translate`
 * 时把前缀拼进去。所以这里的 key 一律是**完整形状**（含 `story.`）。
 *
 * 回退口径照抄：旧版判定是「`t()` 的返回值恰好等于字面 key」⇒ 视为没命中，返回**传入的原值本身**
 * （不是 `String(原值)`）。这个区别是可观察的：`storyRelationshipMeta` 用 `filter(Boolean)` 丢空段，
 * 字段缺失时旧版丢掉这一段，而写成 `String(undefined)` 会留下字面量 `"undefined · …"`。
 * 这条成立的前提是 `t()` 缺 key 时返回 key（`src/i18n/index.ts:31`）；回退实际是**三档**
 * （当前 locale → en-US 兜底 → 才露 key，`src/i18n/index.ts:27-33`），所以「返回原值」只在两档都缺
 * 时发生。本文件涉及的 key 里 `story.confidence_high`、`story.severity_*`、
 * `story.diagnostic_orphan_entity` 两档都缺（实测 12 个 locale）→ 回退分支是真实可达的。
 */

/** 注入的取词函数：形状与 `@app/i18n` 的 `t` 一致（domain 不 import 它）。 */
export type StoryTranslate = (key: string, params?: Record<string, string | number>) => string;

/** 这些标签的入参来自 JSON，可能整体缺失；旧版靠模板字符串把 undefined/null 拼进 key。 */
export type StoryLabelValue = string | number | boolean | null | undefined;

/** 关系条目的可见性、置信度等字段；只有 `storyRelationshipMeta` 用到这四项。 */
export type StoryRelationshipLike = {
  status?: StoryLabelValue;
  visibility?: StoryLabelValue;
  confidence?: StoryLabelValue;
  revision_id?: StoryLabelValue;
};

export function storyKindLabel<T extends StoryLabelValue>(
  translate: StoryTranslate,
  kind: T,
): T | string {
  const key = `story.kind_${kind}`;
  const value = translate(key);
  return value === key ? kind : value;
}

export function storyRelationStatusLabel<T extends StoryLabelValue>(
  translate: StoryTranslate,
  status: T,
): T | string {
  const key = `story.relation_status_${status}`;
  const value = translate(key);
  return value === key ? status : value;
}

/**
 * 注意：这里用的是 `replace('-','_')`，**只换第一个连字符**。
 * 近邻的 `storySourceLabel`（`app.js:2328-2331`）用 `replaceAll`。两处形状不同是旧版事实，
 * **不许顺手统一**——测试把这条差异钉成双向可判别（装对形状的 key 才命中）。
 */
export function storyVisibilityLabel<T extends StoryLabelValue>(
  translate: StoryTranslate,
  visibility: T,
): T | string {
  const key = `story.visibility_${String(visibility).replace("-", "_")}`;
  const value = translate(key);
  return value === key ? visibility : value;
}

export function storyConfidenceLabel<T extends StoryLabelValue>(
  translate: StoryTranslate,
  confidence: T,
): T | string {
  const key = `story.confidence_${confidence}`;
  const value = translate(key);
  return value === key ? confidence : value;
}

export function storyDiagnosticLabel<T extends StoryLabelValue>(
  translate: StoryTranslate,
  code: T,
): T | string {
  const key = `story.diagnostic_${code}`;
  const value = translate(key);
  return value === key ? code : value;
}

/**
 * 诊断严重度。与同族标签的两点差异都是旧版字面量：
 * 1. 它直接调 `t()`（`app.js:2363`）而不是 `storyLabel()`，但 key 自带 `story.` 前缀 → 结果同形；
 * 2. `story.severity_*` 在 **12 个 locale 里一个都没有**（实测）→ 这一支永远回退成原值，
 *    正是 G9「缺 key 的回退形态照抄、测试钉回退形态」的样板（设计执行期更正第 2 条）。
 */
export function storyDiagnosticSeverityLabel<T extends StoryLabelValue>(
  translate: StoryTranslate,
  severity: T,
): T | string {
  const key = `story.severity_${severity}`;
  const value = translate(key);
  return value === key ? severity : value;
}

/** `:2375` 的守卫：空对象直接给空串，不去拼 `[undefined,…]`。 */
export function storyRelationshipMeta(
  translate: StoryTranslate,
  relationship: StoryRelationshipLike | null | undefined,
): string {
  if (!relationship) return "";
  return [
    storyRelationStatusLabel(translate, relationship.status),
    storyVisibilityLabel(translate, relationship.visibility),
    storyConfidenceLabel(translate, relationship.confidence),
    relationship.revision_id,
  ]
    .filter(Boolean)
    .join(" · ");
}
