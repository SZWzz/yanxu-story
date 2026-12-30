# 上游可商用来源只读基线核对（2026-12-30）

- 执行：DeepSeek 4.1 Flash（会话内只读克隆），供 WP-09 / WP-14 / WP-15 消费。
- 方法：在 `/tmp` 下 `git clone --depth 1`，**不**把任何第三方 `.git` 目录、源码、提示词原文或示例小说正文拷入本仓；本简报只记录事实摘要、结构分类与许可证指向。
- 约束：只有 MIT / Apache-2.0 仓被核对；无许可证仓与 CC BY-NC-SA 仓见 `docs/clean-room/RESTRICTED_SOURCES.md`，本轮未克隆、未接触。

## 核对结果总表

| # | 仓库 | HEAD（只读克隆） | 许可证（LICENSE 原文所在） | 登记文件数 | 结论 |
|---|---|---|---|---|---|
| #03 | `zenstory-ai/oh-story` | `31cd89101807a036b8be303f51dc300ccdab4cbc` | MIT（`LICENSE` 首行 `MIT License`，sha256 `52c71355258924a967927780245f70677b38ff7d073c03f9096df33888f34653`） | 762 | 可参考，保留 LICENSE |
| #01 | `PenglongHuang/chinese-novelist-skill` | `aa53f1fbc74bcb857f0e9995ca69469ed28626d4` | MIT（`LICENSE` 首行 `MIT License`，sha256 `27315737dd6b5dd75d99eb148fa32fc3cafdeb1e51ea0b8b6242e88acf9a2117`） | 78 | 可参考，保留 LICENSE |
| #11 | `haowjy/creative-writing-skills` | `520439501531244da3d44d7902623d148be40bbd` | Apache-2.0（`LICENSE` 首行为 Apache License 2.0 标题，sha256 `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4`）；克隆内**没有** `NOTICE` 文件（`git ls-files \| grep -i notice` 为空） | 945 | 可参考，保留 LICENSE；上游无 NOTICE 可保留，本仓 `docs/licenses/reader-sim-NOTICE.md` 为本地说明 |
| #15 | `tance-mang/chinese-webnovel-skills` | `d5fceef87c8b8b3a3aaeddbbcbca0ef0e2e4971d` | MIT（`LICENSE` 首行 `MIT License`，sha256 `44f4448d284e105c468157dec0ebd4991dd925dfd75d7d9d841705a5b0fe3036`） | 233 | WP-14 示例包来源，包根保留 LICENSE 原文与 NOTICE |
| #16 | `LanyXiaosheng/bookflow-skill` | `eb56fb5c66ace4e0dd98027291c6912a2062c079` | MIT（`LICENSE` 首行 `MIT License`，sha256 `44b86b87c41729aa8bc6e54e8d81303a0e725ca5bb291bde28e8c492285d8597`） | 77 | WP-15 示例包来源，包根保留 LICENSE 原文与 NOTICE |
| #18 | `xindoo/sumeru` | `ac32d4a5d68bb30583f34867cb972da415e6badc` | MIT（`LICENSE` 首行 `MIT License`，sha256 `a8c56459f1dba2aed3f872119bf247eecc583a88e3130d8853044eadd5ae89ad`） | 44 | 仅记录目录结构，供后续仙侠包；不在本轮实现 |

## 1. `zenstory-ai/oh-story`

- 顶层目录：`skills/`、`scripts/`、`tests/`、`docs/`、`marketplace.json`、`reasonix-plugin.json`、`package.json` 等。
- `skills/` 下含长短篇写作与去味相关技能；`check-degeneration.js` 与 `normalize-punctuation.js` 在 `skills/story-long-write/scripts/`、`skills/story-deslop/scripts/`、`skills/story-short-write/scripts/` 各有一份（long-write 与 deslop 两份逐字节相同）。
- `check-degeneration.js`（572 行）的结构摘要（只读事实，未复制源码）：
  - 阅读前先做 `scanDocument` 文档扫描，剥离 YAML frontmatter 与引号内对话片段（`maskQuotedSpans` / `stripQuoted`），所以对话中的复读与系统流 AI 台词不会被直接判死。
  - 复读检测：长句出现频次 ≥3、相邻整行重复、近距近似重复；短句、弹幕、对话刷屏豁免。
  - 截断检测（终稿无收尾标点）、Markdown 粗体/分隔线残留、占位/拒绝/元信息泄漏（如括号省略、未完成标记、英文 AI 腔）、审查拼音替代残片（`review_required`）、开篇 500 字内作者元声明、工程词泄漏（`tier1` 硬判、`tier2` 章节结构歧义词仅提示）。
  - 严重度三档：`blocking` / `review_required` / `advisory`；CLI 仅报告，不改稿。
- `normalize-punctuation.js`（529 行）的结构摘要：统一省略号与破折号、保留标准对话与叙述用法、支持 `--quote-mode keep|curly|ascii|yan`（默认保留引号风格）、去掉 Markdown 分隔线、保护 `.deslop-whitelist` 局部白名单与 HTML 注释/YAML frontmatter。
- 与 WP-09 的对应：本仓 `backend/story_style_compiler.py` 的 `punctuation.mixed_quotes_or_ellipsis` 与 `degeneration.repeated_openings` 是独立实现的确定性信号，不复制上游 JS 源文本。

## 2. `PenglongHuang/chinese-novelist-skill`

- 顶层：`SKILL.md`、`references/flows/`、`scripts/`、`assets/` 等。
- 三层递进问法结构摘要（供 WP-09 `question-map.md` 三层问法参考，无原文复制）：
  - 第一层「核心定位」（必答 3 问）：题材与创意概要 → 主角类型/性格/内在驱动力（合并提问）→ 核心冲突；每问 ≤4 选项，Other 自由输入作为补充，支持随机/跳过与偏好换入。
  - 第二层「深度定制与规格」（2 次合并提问）：第一轮世界观/叙事视角/基调/核心主题；第二轮目标读者/篇幅与规模/其他规模偏好 → 配置确认。
  - 第三层「标题生成」：基于创意元素生成候选标题，作者选择或自定义。
- 后续阶段（只记录结构）：规划 + 二次确认 → 写作模式选择（串行/并行/Teams）→ 逐章创作 → 自动校验与修复（最多 3 轮，失败记 `needs_attention`）。

## 3. `haowjy/creative-writing-skills`

- 顶层：`agents/`、`skills/`、`plugin/`、`docs/`、`scripts/`、`LICENSE`、`README.md` 等；无 `NOTICE`。
- `agents/reader-sim.md` 与 `skills/reader-sim-skill/SKILL.md` 的边界摘要：
  - 盲读只接收「读者人设 + 待测作品干净副本 + 已声明的知识边界 + 可选读者记忆」；不给作者意图、草稿说明、内心疑虑、评审历史、聊天记录；测正文时也不给大纲/节拍表。
  - 若上下文已含作者意图或草稿说明则必须重启干净会话，否则报告须标 `non-blind`。
  - 输出以文本定位（场景/段落/短引用）为主，不做 craft 修正建议（那属于 `critic`）。
- `skills/reader-sim-skill/resources/fiction.md` 的五种读者奖励通道（阅读体验视角，供 WP-08 五通道盲读的抽象对照；本仓人物通道为原创命名）：
  - Transportation（沉浸/世界可信度）、Aesthetic（句子愉悦与节奏）、Social simulation（人物动机与内在）、Curiosity / prediction（悬念与预测）、Flow（阅读流与节奏阻滞）。

## 4. `tance-mang/chinese-webnovel-skills`

- 顶层：`skills/`（47 个技能目录）、`references/`（含 `creative-knowledge/`）、`templates/`、`exports/`、`cli/`、`web/`、`LICENSE`、`README.md`。
- 与 WP-14 相关的目录/技能类别（只记类别名，不复制其提示词/正文）：
  - 系统流/升级/爽点/金手指：`goldfinger`、`shuangdian`、`genre-style`、`draft`、`expand`。
  - 悬疑/反转/伏笔/逻辑：`mystery`、`plot-twist`、`hook`、`narrative-logic`、`continuity`、`factcheck`。
  - 工具/润色/评审：`human`、`annotate`、`review`、`proofread`、`deslop`、`title`、`spark`、`idea`。
  - `references/creative-knowledge/` 下有 `sources/sources.yaml`、`INDEX.md`、`cards/` 等分类目录。
- 结论：MIT 许可已核对；WP-14 包内保留 LICENSE 原文并在 NOTICE 标注来源与「方法论思路参考、文本为原创」的事实。

## 5. `LanyXiaosheng/bookflow-skill`

- 顶层：`SKILL.md`、`README.md`、`agents/openai.yaml`、`references/bookflow-prompts/`（18 个提示词文件）、`references/factory/`（选题/对标/资产库/项目生产/发布/复盘等子目录）、`LICENSE`。
- 结构摘要（不复制原文）：
  - 从选题 → 对标拆解 → 角色/大纲/节拍 → 正文 → 配套素材 → QA → 发布 → 复盘，每一步有输入、输出与人工确认点。
  - `references/factory/02-资产库/` 有标题模板库、开头钩子模板、简介模板、结尾反转模板、冲突模板库、人物关系模板等按「赛道-」组织的分类目录。
  - 设计原则：作者控制题材、人物、方向与发布决定；不把平台门槛/流量/收益写成永久保证；发布前保留原稿与可回滚版本。
- 结论：MIT 许可已核对；WP-15 包内保留 LICENSE 原文并在 NOTICE 标注来源与原创文本边界。

## 6. `xindoo/sumeru`（仅结构记录）

- 顶层：`skills/`（8 个技能：`sumeru-worldbuilder`、`sumeru-topic`、`sumeru-deconstruct`、`sumeru-outline`、`sumeru-write`、`sumeru-review`、`sumeru-polish`、`sumeru-finalize`）、`tests/`、`LICENSE`。
- 每个技能下有 `scripts/` 与（部分）`references/`；MIT 已记录给后续 `WP-16` 仙侠包使用，本会话不实施。

## 未闭合/环境说明

- 读取许可证与目录清单均在临时目录完成，本仓仅落盘本简报与下文新建示例包内的 LICENSE/NOTICE。
- 本次 `hm` 时间点为 2026-12-30；后续上游若更新，维护者应重跑只读核对并刷新 commit 指针。
