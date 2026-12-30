# 受限来源登记台账（Clean Room）

- 快照日期：**2026-12-30**
- 登记依据：`implementation_plan.md` 第二节 Muse 18 仓处置矩阵（本仓 `0.6.4a2` / `cab9f79` 现网代码核对）。
- 许可证状态为登记时从 `implementation_plan.md` 处置矩阵引用；本仓未在本地克隆这些受限来源，
  如后续维护者对某仓许可证有新的核实结论，应在此处更新并记录复核人。

## 登记列表（5 个无许可证 + 2 个 CC BY-NC-SA 4.0）

| 编号 | 仓库 | 许可证状态 | 处置 | 允许参考的抽象需求（思路层级） | 严禁复制的受保护表达 |
| --- | --- | --- | --- | --- | --- |
| #04 | `Tomsawyerhu/Chinese-WebNovel-Skill` | **无许可证** | 净室仅看思路 | 「首章独立重写」这一抽象工作流需求；若立项先由维护者产出 `SPEC-first-chapter-rewrite.md` | 全部原始提示词、规则编号、评分细则、模板、示例正文与脚本 |
| #07 | `leenbj/novel-creator-skill` | **无许可证** | 净室/已有覆盖，仅登记 | 「改纲后下游受牵动分析」已由本仓 `StoryEngineImpactService` 与 `seam.predecessor_stale` 覆盖；不重复立项 | 全部技能文案、提示词、规则清单与示例 |
| #08 | `zy-zmc/tianming-skill` | **CC BY-NC-SA 4.0（禁商用、相同方式共享）** | 严禁复制，净室仅看思路 | 「五份建档清单」「卷末归档」的抽象信息组织思路 | 清单原文、表格逐格内容、提示词、示例文本、任何脚本 |
| #09 | `jwynia/agent-skills` | **无许可证** | 净室仅看思路 | 「开局先诊断卡点再选动作」的抽象流程（本仓 `story-brainstorm`/`story-review` 已覆盖） | 状态编号体系、诊断树原文、评分细则、所有提示词与示例 |
| #10 | `manhai934/novel-harness` | **CC BY-NC-SA 4.0（禁商用、相同方式共享）** | 严禁复制，仅竞品观察 | 「知识包市场形态」的抽象产品观察 | 知识包文本、代码、提示词、任何可分发资产 |
| #13 | `dama-cyber/Distilled-Novel-Toolbox` | **无许可证** | 净室仅看思路 | 「断章钩子」「节奏检查」的抽象检查维度；未来若做走独立净室 SPEC 或题材插件 | 39 条规则原话、提示词、检查脚本、示例 |
| #14 | `lornshrimp/Lorn.NovelWriteSkills` | **无许可证** | 远期净室题材包 | 「言情双轨关系（对外/私下）」的抽象设定需求；Phase 4 之后先由维护者产出 `SPEC-romance-dual-track.md` | 任何提示词、脚本、模板、规则编号与示例 |

## 可商用许可来源（供对照，不在受限台账内）

以下来源在 `implementation_plan.md` 中列为 MIT / Apache-2.0 可修改来源，允许在**保留许可证与
NOTICE** 的前提下改编进主仓（**绝不进入 MIT 的 `packages/agent-harness/`**）：

| 编号 | 仓库 | 许可证 | 落地去向 |
| --- | --- | --- | --- |
| #01 | `PenglongHuang/chinese-novelist-skill` | MIT | 开书三层问答微调（`skills/story-brainstorm/references/question-map.md`） |
| #03 | `zenstory-ai/oh-story` | MIT（已基线消化，仅补增量） | 去味/标点纯规则（`backend/story_style_compiler.py`） |
| #11 | `haowjy/creative-writing-skills` | Apache-2.0 | 盲读审稿、正文清洗器、角色声音卡（保留 NOTICE，不进 harness） |
| #12 | `danjdewhurst/story-skills` | MIT | 实场出场/死亡校验、伏笔子类与时序校验 |
| #15 | `tance-mang/chinese-webnovel-skills` | MIT | 示例题材包 #1（`plugins/packages-src/genre_male_system_mystery/`） |
| #16 | `LanyXiaosheng/bookflow-skill` | MIT | 示例题材包 #2（`plugins/packages-src/genre_short_commercial/`） |

## 使用约束

1. 上述受限来源的仓库**不得**被克隆进本仓目录树，也不得作为测试夹具、构建输入或运行时依赖。
2. 任何受限来源若需要落地为功能：先有 `SPEC-<feature>.md`（按 `SPEC_TEMPLATE.md`），
   再由洁净会话实现，并在该 SPEC 追加查重结论后经复核者签署。
3. 闸门 R3（`WP-01` 上游核对）之外的本次实施（`0.6.4a3`）不接触上述受限来源；
   本轮 `WP-09` 仅使用已确认 MIT 的上游摘要文档（若维护者尚未提供 `upstream-audit-2026-12-30.md`，
   则只做不依赖该快照的独立确定性实现，并在进度记录里标注该依赖未闭合）。
