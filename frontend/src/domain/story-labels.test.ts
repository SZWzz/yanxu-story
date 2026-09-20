import { beforeEach, describe, expect, it } from "vitest";
import { applyTranslations, t } from "@app/i18n";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import {
  storyConfidenceLabel,
  storyDiagnosticLabel,
  storyDiagnosticSeverityLabel,
  storyKindLabel,
  storyRelationshipMeta,
  storyRelationStatusLabel,
  storyVisibilityLabel,
} from "./story-labels";

/**
 * 标签函数的单测。三条纪律：
 *
 * 1. **不 import 词表文件**（G9）：单测读不到仓根 `locales/`（计划 2 §5.1），所以一律用
 *    `installSentinelDictionary` / `applyTranslations` 现装字典，断言**来自 `t()`**而非手抄文案。
 * 2. **回退是三档**（设计 §4.3 第 2 条，实测 `src/i18n/index.ts:27-33`）：
 *    当前 locale → en-US 兜底 → 才露出字面 key。每个 key 先确定它缺在哪一层再断言：
 *    - `story.kind_character`、`story.relation_status_active`、`story.visibility_public`、
 *      `story.no_state_changes` 两语俱在 → 用哨兵，永不走回退；
 *    - `story.diagnostic_orphan_entity`、`story.confidence_high`、`story.severity_high`
 *      **两语都缺**（实测：`confidence_confirmed/probable/uncertain` 在、`severity_*` 一个都没有）
 *      → 对任何 locale 都露出原值，断言形态是「返回传入值本身」；
 *    - 「只在 en-US 有、当前 locale 没有」这一档用第 3 条里的 `only-fallback` 合成 key 钉住
 *      （真实故事键里也有这一档，但那是中文值，写进断言就成了手抄文案）。
 * 3. `translate` 一律**注入**：domain 不 import i18n（设计 §4.1 的既有约定），
 *    这里传真实的 `t`，同时验「注入的形状就是 `t`」。
 */
const emptyDictionary = () => applyTranslations({ locale: {}, fallback: {} });

beforeEach(() => {
  emptyDictionary();
});

describe("storyKindLabel（app.js:1701-1704）", () => {
  it("装了 key 时取词表值：结果来自 t()，不是硬编码", () => {
    installSentinelDictionary(["story.kind_character"]);
    expect(storyKindLabel(t, "character")).toBe(sentinel("story.kind_character"));
  });

  it("两语都缺时回退成**传入值本身**（G9：钉回退形态，不抄文案）", () => {
    emptyDictionary();
    expect(storyKindLabel(t, "world_rule_x")).toBe("world_rule_x");
  });

  it("key 前缀是 story.kind_，不多叠一层：装在 story 之外或不带 story. 的键都不命中", () => {
    // 词表里放的是形状相近但前缀错误的键（顶层 kind_character），
    // 实现若把前缀写成 `kind_` 或叠成 `story.story.kind_`，这里就拿不到值而回退——
    // 于是「回退成原值」与「命中词表值」两种实现能被区分开。
    applyTranslations({ locale: { kind_character: sentinel("kind_character") }, fallback: {} });
    expect(storyKindLabel(t, "character")).toBe("character");
    installSentinelDictionary(["story.kind_character"]);
    expect(storyKindLabel(t, "character")).toBe(sentinel("story.kind_character"));
  });
});

describe("storyDiagnosticLabel（app.js:2356-2359）", () => {
  it("已装的诊断码走词表", () => {
    installSentinelDictionary(["story.diagnostic_invalid_time_range"]);
    expect(storyDiagnosticLabel(t, "invalid_time_range")).toBe(
      sentinel("story.diagnostic_invalid_time_range"),
    );
  });

  it("story.diagnostic_orphan_entity 两语都没有 → 回退分支真实可达，故意不装这个 key", () => {
    emptyDictionary();
    expect(storyDiagnosticLabel(t, "orphan_entity")).toBe("orphan_entity");
  });
});

describe("storyDiagnosticSeverityLabel（app.js:2361-2365，执行期更正第 2 条）", () => {
  it("自带 value === key ? severity : value 的回退口径：key 前缀已含 story.，不叠两层", () => {
    installSentinelDictionary(["story.severity_error"]);
    expect(storyDiagnosticSeverityLabel(t, "error")).toBe(sentinel("story.severity_error"));
  });

  it("story.severity_* 两语一个都没有（实测 12 个 locale 全缺）→ 恒回退原值", () => {
    emptyDictionary();
    expect(storyDiagnosticSeverityLabel(t, "high")).toBe("high");
  });

  it("中间档：当前 locale 缺、兜底 locale 有时取**兜底值**，不露 key", () => {
    applyTranslations({
      locale: {},
      fallback: { story: { severity_medium: "FALLBACK_ONLY_VALUE" } },
    });
    expect(storyDiagnosticSeverityLabel(t, "medium")).toBe("FALLBACK_ONLY_VALUE");
  });
});

describe("storyRelationStatusLabel / storyConfidenceLabel（:2318-2321 / :2333-2336）", () => {
  it("relation_status 走词表", () => {
    installSentinelDictionary(["story.relation_status_active"]);
    expect(storyRelationStatusLabel(t, "active")).toBe(sentinel("story.relation_status_active"));
  });

  it("confidence_high 两语都缺（只有 confirmed/probable/uncertain 三个）→ 回退原值", () => {
    emptyDictionary();
    expect(storyConfidenceLabel(t, "high")).toBe("high");
    installSentinelDictionary(["story.confidence_confirmed"]);
    expect(storyConfidenceLabel(t, "confirmed")).toBe(sentinel("story.confidence_confirmed"));
  });
});

describe("storyVisibilityLabel（:2323-2326）与近邻 storySourceLabel（:2328-2331）的差异", () => {
  /**
   * 一处**真实的行为差异**，照抄不统一：`storyVisibilityLabel` 用 `replace('-','_')`（只换
   * **第一个**连字符），而它的近邻 `storySourceLabel` 用 `replaceAll`。
   * 下面两条用例把这条差异钉成双向可判别：装对形状的 key 才命中。
   */
  it("只换第一个连字符：story.visibility_foo_bar-baz 命中", () => {
    installSentinelDictionary(["story.visibility_foo_bar-baz"]);
    expect(storyVisibilityLabel(t, "foo-bar-baz")).toBe(sentinel("story.visibility_foo_bar-baz"));
  });

  it("换成全替换（storySourceLabel 的形状）就不再命中 → 回退原值，这条就是「不许顺手统一」的证据", () => {
    installSentinelDictionary(["story.visibility_foo_bar_baz"]);
    expect(storyVisibilityLabel(t, "foo-bar-baz")).toBe("foo-bar-baz");
  });

  it("单个连字符的形状（与 replaceAll 无从区分）仍然正常命中", () => {
    installSentinelDictionary(["story.visibility_public_draft"]);
    expect(storyVisibilityLabel(t, "public-draft")).toBe(sentinel("story.visibility_public_draft"));
  });

  it("两语都缺的可见性取值回退成原值", () => {
    emptyDictionary();
    expect(storyVisibilityLabel(t, "unlisted")).toBe("unlisted");
  });
});

describe("storyRelationshipMeta（app.js:2374-2382）", () => {
  it("四段拼接，分隔符是 ' · '；第三段 confidence 缺 key → 回退原值", () => {
    installSentinelDictionary(["story.relation_status_active", "story.visibility_public"]);
    expect(
      storyRelationshipMeta(t, {
        status: "active",
        visibility: "public",
        confidence: "high",
        revision_id: "r1",
      }),
    ).toBe(`${sentinel("story.relation_status_active")} · ${sentinel("story.visibility_public")} · high · r1`);
  });

  it("漏掉任一段都会改变段数（分隔符与段数一起钉）", () => {
    installSentinelDictionary(["story.relation_status_active", "story.visibility_public"]);
    expect(
      storyRelationshipMeta(t, { status: "active", visibility: "public", confidence: "high" }),
    ).toBe(`${sentinel("story.relation_status_active")} · ${sentinel("story.visibility_public")} · high`);
    expect(storyRelationshipMeta(t, { status: "active" })).toBe(
      sentinel("story.relation_status_active"),
    );
  });

  it("空串字段被 filter(Boolean) 丢掉，不是留下空段", () => {
    installSentinelDictionary(["story.relation_status_active"]);
    expect(
      storyRelationshipMeta(t, { status: "active", visibility: "", confidence: "", revision_id: "" }),
    ).toBe(sentinel("story.relation_status_active"));
  });

  it("null / undefined → 空串（:2375 的守卫）", () => {
    expect(storyRelationshipMeta(t, null)).toBe("");
    expect(storyRelationshipMeta(t, undefined)).toBe("");
  });
});
