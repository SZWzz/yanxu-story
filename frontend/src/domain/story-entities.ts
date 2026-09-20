/**
 * 实体的噪音判定、展示分组与统计。搬运自 `frontend/app.js:6386-6428`（五个符号），
 * **只搬运不重构**：
 *
 * | 符号 | app.js |
 * | --- | --- |
 * | `storyEntityHasEvidence` | `:6386-6392` |
 * | `storyEntityIsImportNoise` | `:6394-6402` |
 * | `storyEntityDisplayKey` | `:6404-6406` |
 * | `storyEntityDisplayScore` | `:6408-6415` |
 * | `storyEntityDisplayStats` | `:6417-6428` |
 *
 * 唯一被授权的形态改动：`storyEntityDisplayStats` 旧版读 `this.storyEntities`（`:6418`、`:6425`），
 * 本文件把它改成**入参**——domain 不 import store（见 `story-labels.ts` 头注释的同一约定）。
 *
 * **旧版死逻辑，照搬不修**（设计 §4.3「与旧版同形并登记」，`BC-0127` 候选）：
 * `storyEntityIsImportNoise` 的 `:6400`（`if (hasEvidence) return false`）与 `:6401`
 * （fallthrough `return false`）**返回值相同**，所以 `storyEntityHasEvidence` 在这个函数里
 * 不改变任何结果——一篇名叫 `ab` 的实体哪怕带完整 summary / 别名 / 规则来源，仍然被判成导入噪音
 * （`isLowerAsciiToken` 的 `return true` 在 `:6399` 就先发生了）。而 `storyEntityHasEvidence`
 * 全仓**只有这一个调用点**（实测 `app.js:6400`），于是它今天是一个「算了但没人听」的函数。
 * 本文件保留这个形状，测试钉住它；把它「修好」成 `return !hasEvidence` 时那条断言必须红。
 *
 * 同一函数体里还有第二处冗余：`isLowerAsciiToken` 的 `&& name === name.toLowerCase()`（`:6397`）
 * 在前半条 `/^[a-z]{2,4}$/` 成立时必然为真。也照搬，测试以「AB 不算噪音」的形式钉住大小写敏感。
 */

/** 参与噪音/计分/统计的字段；后端返回的实体还有一堆别的字段，本文件不关心。 */
export type StoryEntity = {
  name?: string | null;
  summary?: string | null;
  aliases?: unknown;
  kind?: string | null;
  metadata?: { story_rule_source?: string | null } | null;
} & Record<string, unknown>;

export function storyEntityHasEvidence(entity: StoryEntity | null | undefined): boolean {
  return Boolean(
    String(entity?.summary || "").trim() ||
      (Array.isArray(entity?.aliases) &&
        (entity.aliases as unknown[]).some((alias) => String(alias || "").trim())) ||
      entity?.metadata?.story_rule_source,
  );
}

export function storyEntityIsImportNoise(entity: StoryEntity | null | undefined): boolean {
  const name = String(entity?.name || "").trim();
  if (!name) return true;
  const isLowerAsciiToken = /^[a-z]{2,4}$/.test(name) && name === name.toLowerCase();
  const isMixedTransliteration = /[\u3400-\u9fff]/.test(name) && /[a-z]{2,}/.test(name);
  if (isLowerAsciiToken || isMixedTransliteration) return true;
  if (storyEntityHasEvidence(entity)) return false;
  return false;
}

export function storyEntityDisplayKey(entity: StoryEntity | null | undefined): string {
  return String(entity?.name || "")
    .trim()
    .replace(/\s+/g, " ")
    .toLocaleLowerCase();
}

export function storyEntityDisplayScore(entity: StoryEntity | null | undefined): number {
  return (
    (String(entity?.summary || "").trim() ? 4 : 0) +
    ((Array.isArray(entity?.aliases) ? entity.aliases : []).filter(
      (alias: unknown) => String(alias || "").trim(),
    ).length *
      2) +
    (entity?.metadata?.story_rule_source ? 3 : 0) +
    (entity?.kind ? 1 : 0)
  );
}

export type StoryEntityDisplayStats = {
  /** 被判成导入噪音、因而不进列表的条数（`storyShowHiddenEntities` 的开关面归 Task 6）。 */
  hiddenCount: number;
  /** 同一 displayKey 多出来的条数：每组 `size - 1` 之和。 */
  duplicateCount: number;
};

/**
 * 入参 `entities` 对应旧版的 `this.storyEntities`。
 * 两条口径差异都是旧版事实（测试各钉一条）：`named` 只过滤**空白名**再分组，
 * 而 `hiddenCount` 是对**全部**实体跑 `…IsImportNoise`——空白名本身就是噪音，
 * 所以它计入 hidden、却不进分组。
 */
export function storyEntityDisplayStats(
  entities: StoryEntity[],
): StoryEntityDisplayStats {
  const named = entities.filter((entity) => String(entity?.name || "").trim());
  const groups = new Map<string, number>();
  named.forEach((entity) => {
    const key = storyEntityDisplayKey(entity);
    groups.set(key, (groups.get(key) || 0) + 1);
  });
  return {
    hiddenCount: entities.filter((entity) => storyEntityIsImportNoise(entity)).length,
    duplicateCount: [...groups.values()].reduce((count, size) => count + Math.max(0, size - 1), 0),
  };
}
