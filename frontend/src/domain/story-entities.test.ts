import { describe, expect, it } from "vitest";
import {
  storyEntityDisplayKey,
  storyEntityDisplayScore,
  storyEntityDisplayStats,
  storyEntityHasEvidence,
  storyEntityIsImportNoise,
  type StoryEntity,
} from "./story-entities";

/**
 * 实体噪音/计分/统计（`app.js:6386-6428`）的单测。
 *
 * 两条纪律：
 * 1. **旧版死逻辑照搬不修**（设计 §4.3 第二批第 3 条 → `BC-0127` 候选）：
 *    `:6400`（有证据就 `return false`）与 `:6401`（fallthrough `return false`）返回值相同，
 *    所以 `storyEntityHasEvidence` 在噪音判定里**不改变任何结果**。下面用一条专门的用例钉住它，
 *    并在注释里写明「把它修好时这条必须红」。
 * 2. **G8**：中文只作为**被判定对象**出现在噪音正则的用例里（`[\u3400-\u9fff]` 的正/反例），
 *    它不参与任何比较键；本文件唯一的排序/分组键（`displayKey`、`stats` 的分组）全是 ASCII 名称。
 */

describe("storyEntityHasEvidence（app.js:6386-6392）", () => {
  it("三种证据来源任一即真：summary 非空白 / aliases 有非空白项 / metadata.story_rule_source", () => {
    expect(storyEntityHasEvidence({ summary: "一段描述" })).toBe(true);
    expect(storyEntityHasEvidence({ aliases: ["别名"] })).toBe(true);
    expect(storyEntityHasEvidence({ metadata: { story_rule_source: "世界.md" } })).toBe(true);
  });

  it("空壳、纯空白、aliases 非数组、空数组都不算证据", () => {
    expect(storyEntityHasEvidence({})).toBe(false);
    expect(storyEntityHasEvidence(null)).toBe(false);
    expect(storyEntityHasEvidence({ summary: "   " })).toBe(false);
    expect(storyEntityHasEvidence({ aliases: ["", "  "] })).toBe(false);
    expect(storyEntityHasEvidence({ aliases: [] })).toBe(false);
    expect(storyEntityHasEvidence({ metadata: {} })).toBe(false);
  });

  it("aliases 不是数组时不走 .some（Array.isArray 守卫），只认 null 占位", () => {
    expect(storyEntityHasEvidence({ aliases: "x" as unknown as string[] })).toBe(false);
  });
});

describe("storyEntityIsImportNoise（app.js:6394-6402）", () => {
  it("名称为空（含只有空白）→ 噪音；先 trim 再判", () => {
    expect(storyEntityIsImportNoise({ name: "" })).toBe(true);
    expect(storyEntityIsImportNoise({ name: "   " })).toBe(true);
    expect(storyEntityIsImportNoise({})).toBe(true);
    expect(storyEntityIsImportNoise(null)).toBe(true);
  });

  it("2~4 个小写字母是噪音，5 个不是（/^[a-z]{2,4}$/ 的边界）", () => {
    expect(storyEntityIsImportNoise({ name: "ab" })).toBe(true);
    expect(storyEntityIsImportNoise({ name: "abcd" })).toBe(true);
    expect(storyEntityIsImportNoise({ name: "abcde" })).toBe(false);
    expect(storyEntityIsImportNoise({ name: "a" })).toBe(false);
    // 带空白的外壳在 trim 之后仍然命中
    expect(storyEntityIsImportNoise({ name: " ab " })).toBe(true);
  });

  it("正则只认小写：`name === name.toLowerCase()` 那半边其实是冗余的（同一支里的第二处死逻辑）", () => {
    // `/^[a-z]{2,4}$/` 成立时 name 必然已是小写，所以第二个条件恒真。
    // 这条用例的意义：把「AB 不算噪音」钉成事实，将来谁改成大小写不敏感就会红。
    expect(storyEntityIsImportNoise({ name: "AB" })).toBe(false);
    expect(storyEntityIsImportNoise({ name: "Ab" })).toBe(false);
  });

  it("混排音译：CJK(\\u3400-\\u9fff) + 两个以上小写字母 → 噪音；缺任一半都不算（中文是被判定对象，不是排序键）", () => {
    expect(storyEntityIsImportNoise({ name: "雪华ab" })).toBe(true);
    expect(storyEntityIsImportNoise({ name: "雪华abcd" })).toBe(true);
    // 反例一：只有 CJK，没有拉丁串
    expect(storyEntityIsImportNoise({ name: "雪华" })).toBe(false);
    // 反例二：有 CJK，但拉丁只有单字母，[a-z]{2,} 不成立
    expect(storyEntityIsImportNoise({ name: "雪华a" })).toBe(false);
    // 反例三：有大写字母，[a-z]{2,} 需要连续两个小写
    expect(storyEntityIsImportNoise({ name: "雪华aB" })).toBe(false);
  });

  it("带音译形状的混排名先返回 true，**证据也救不回来**（:6399 早于 :6400）", () => {
    expect(
      storyEntityIsImportNoise({
        name: "雪华ab",
        summary: "有证据",
        aliases: ["别名"],
        metadata: { story_rule_source: "世界.md" },
      }),
    ).toBe(true);
  });

  it("BC-0127 雏形：证据字段不改变噪音判定（把它「修好」成 return !hasEvidence 时这条必须红）", () => {
    expect(storyEntityHasEvidence({ name: "ab", summary: "有证据" })).toBe(true);
    // ↓ 旧版死逻辑：带完整证据的 ab 仍然被判成噪音。修好它就等着这条红。
    expect(storyEntityIsImportNoise({ name: "ab", summary: "有证据" })).toBe(true);
    expect(
      storyEntityIsImportNoise({
        name: "ab",
        summary: "有证据",
        aliases: ["别名"],
        metadata: { story_rule_source: "世界.md" },
      }),
    ).toBe(true);
    // 对照组：正常名称无论有无证据都不是噪音（:6400 与 :6401 都是 false，所以两行同结果）。
    expect(storyEntityIsImportNoise({ name: "Seraphine" })).toBe(false);
    expect(storyEntityIsImportNoise({ name: "Seraphine", summary: "有证据" })).toBe(false);
  });
});

describe("storyEntityDisplayKey（app.js:6404-6406）", () => {
  it("trim + 连续空白压成一个半角空格 + toLocaleLowerCase", () => {
    expect(storyEntityDisplayKey({ name: "  Neo   Alpha  " })).toBe("neo alpha");
    expect(storyEntityDisplayKey({ name: "SERAPHINE" })).toBe("seraphine");
    expect(storyEntityDisplayKey({ name: "a\t\nb" })).toBe("a b");
  });

  it("空/缺失名称得到空串（与 `!name` 的噪音判定共用同一条 trim 口径）", () => {
    expect(storyEntityDisplayKey({ name: "   " })).toBe("");
    expect(storyEntityDisplayKey(null)).toBe("");
  });

  it("CJK 名称只做小写化，不参与任何比较键（G8：本文件的排序键全是 ASCII）", () => {
    expect(storyEntityDisplayKey({ name: "艾  琳" })).toBe("艾 琳");
  });
});

describe("storyEntityDisplayScore（app.js:6408-6415）", () => {
  it("四档权重逐个加减各验一次：summary 4 / 每个有效别名 2 / 规则来源 3 / kind 1", () => {
    expect(storyEntityDisplayScore({})).toBe(0);
    expect(storyEntityDisplayScore({ summary: "一段描述" })).toBe(4);
    expect(storyEntityDisplayScore({ aliases: ["别名一"] })).toBe(2);
    expect(storyEntityDisplayScore({ metadata: { story_rule_source: "世界.md" } })).toBe(3);
    expect(storyEntityDisplayScore({ kind: "character" })).toBe(1);
    expect(storyEntityDisplayScore({ summary: "一段描述", kind: "character" })).toBe(5);
    expect(storyEntityDisplayScore({ aliases: ["别名一", "别名二"] })).toBe(4);
  });

  it("满配 = 4 + 2*2 + 3 + 1 = 12；空白别名不计分", () => {
    expect(
      storyEntityDisplayScore({
        summary: "  有内容  ",
        aliases: ["别名一", "别名二", "  ", ""],
        metadata: { story_rule_source: "世界.md" },
        kind: "character",
      }),
    ).toBe(12);
  });

  it("空 summary / 空 kind / 空 rule_source 都不计分（真值判定，不是存在判定）", () => {
    expect(storyEntityDisplayScore({ summary: "   ", kind: "", metadata: { story_rule_source: "" } })).toBe(0);
    expect(storyEntityDisplayScore({ aliases: [] })).toBe(0);
    expect(storyEntityDisplayScore(null)).toBe(0);
  });

  it("aliases 缺失时走 (entity?.aliases || []) 的形状：不抛异常", () => {
    expect(() => storyEntityDisplayScore({ name: "Neo" })).not.toThrow();
    expect(storyEntityDisplayScore({ aliases: undefined })).toBe(0);
  });
});

describe("storyEntityDisplayStats（app.js:6417-6428）", () => {
  it("hiddenCount 数噪音、duplicateCount 按 displayKey 分组多出来的条数", () => {
    const entities: StoryEntity[] = [
      { name: "Alpha" },
      { name: "alpha" }, // 同 key（大小写折叠）→ 重复 +1
      { name: "ALPHA  " }, // 同 key 第三条 → 重复再 +1
      { name: "Seraphine" },
      { name: "ab" }, // 噪音 → 隐藏 +1
    ];
    expect(storyEntityDisplayStats(entities)).toEqual({ hiddenCount: 1, duplicateCount: 2 });
  });

  it("2~4 个小写字母的名称本身就是噪音（`alpha` 不是、`neo` 是）", () => {
    const entities: StoryEntity[] = [{ name: "neo" }, { name: "NEO" }, { name: "alpha" }];
    // neo → 噪音；NEO → 非噪音但与 neo 同 key；alpha 7 个字母 → 两不沾
    expect(storyEntityDisplayStats(entities)).toEqual({ hiddenCount: 1, duplicateCount: 1 });
  });

  it("空数组两个计数都是 0", () => {
    expect(storyEntityDisplayStats([])).toEqual({ hiddenCount: 0, duplicateCount: 0 });
  });

  it("无名实体：计入 hiddenCount，但**不进分组**（`named` 过滤只在重复统计那半边生效）", () => {
    const entities: StoryEntity[] = [{ name: "" }, { name: "   " }, { name: "Neo" }, { name: "Neo" }];
    expect(storyEntityDisplayStats(entities)).toEqual({ hiddenCount: 2, duplicateCount: 1 });
  });

  it("噪音与重名可以同时成立（两个计数互不扣除）", () => {
    const entities: StoryEntity[] = [{ name: "ab" }, { name: "AB" }];
    // "ab" 是噪音；"AB" 不是噪音但与 "ab" 同 key → hiddenCount 1、duplicateCount 1
    expect(storyEntityDisplayStats(entities)).toEqual({ hiddenCount: 1, duplicateCount: 1 });
  });
});
