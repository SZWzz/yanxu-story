# 两个参考项目的小说模板复用调研

日期：2026-09-05

## 结论先行

两个项目都没有被核验为“按热门小说书名打包、可以直接套用”的成品模板库。

PlotPilot 有一套可以迁移的模板基础设施：`config/genre_packs` 题材包目录、生成配置、策略包，以及 `infrastructure/ai/prompt_packages` 下的目录化提示词节点。它们定义的是题材规则、叙事节奏、上下文槽位和生成/审查流程，不是某本畅销小说的全文模仿模板。

Denova 更偏工作台和 Agent Skill。公开目录中能确认 `novel-lite` 与 `novel-standard` 两种写作流程，另有资料库和叙事风格预设，但没有看到与 PlotPilot 同等的题材包目录，也没有核验到按热门小说命名的小说模板。

因此 StoryOS 应复用“类型结构模板”和“生成任务模板”，不要把产品设计成热门 IP 或具体作者文风的复制器。热门小说可以作为作者自行提供且有授权的参考资料，经脱敏后用于建立风格基线；不应把受版权保护的正文、角色设定或可识别文风随仓库发布。

## 核验范围和证据边界

本次按之前锁定的两个 fork 基线调研：Lite 调研记录中记录了 `SZWzz/denova` 的 `19576bc...` 和 `SZWzz/PlotPilot` 的 `1c481237...`。GitHub 当前公开可检索页面主要展示对应父仓库/公开 lineage，精确 fork 的文件级迁移仍应在导入前固定 commit、计算清单和检查许可证。不能把父仓库最新分支的新增内容无条件当成用户 fork 已具备的内容。

PlotPilot 的 README 明确把自身定位为长篇叙事引擎内核，而不是聊天助手或一组提示词模板；它把世界观、人物、故事线和伏笔保存为结构化状态，并从状态快照组装章节上下文。[PlotPilot README](https://github.com/shenminglinyi/PlotPilot/blob/master/README.md#这是什么)

## PlotPilot：可以复用什么

### 1. 题材和生成配置骨架

公开 `config` 目录能确认以下入口：

- `genre_packs/`
- `generation_profiles.yaml`
- `performance.yaml`
- `policy_packs.yaml`

这说明项目预留了“题材包、生成档案、策略包”三种配置层，但当前 GitHub 缓存无法展开 `genre_packs` 子目录的每一个文件。因此目前只能确认目录和扩展点存在，不能诚实地宣称其中已经有多少个成熟题材，或把某个具体包称为“热门小说模板”。[PlotPilot config 目录](https://github.com/shenminglinyi/PlotPilot/tree/master/config)

### 2. 目录化提示词包

PlotPilot 的提示词包使用如下结构：

```text
prompt_packages/
├── bundle_meta.yaml
├── nodes/<node_key>/
│   ├── package.yaml
│   ├── system.md
│   ├── user.md
│   └── extras.json        # 可选扩展字段
└── fragments/             # 预留可复用片段
```

`package.yaml` 保存节点元数据、标签和变量；Markdown 文件保存 system/user 模板；包版本变化后由种子逻辑增量同步到 SQLite。这个结构很适合转换成 StoryOS 的“可版本化模板包”，但应使用 StoryOS 自己的变量契约和运行入口。[PlotPilot prompt package 说明](https://github.com/shenminglinyi/PlotPilot/tree/master/infrastructure/ai/prompt_packages)

### 3. 已确认的任务模板类型

节点目录中能看到完整的叙事任务族，而不是只有一个写作 Prompt：

- 立项和规划：`macro-planning`、`planning-main-plot-option`、`planning-act`、`planning-chapter-preplan`、`outline-beat-partition`
- 设定和人物：`bible-all`、`bible-characters`、`bible-locations`、`bible-worldbuilding`、`bible-style-convention`
- 场景和正文：`scene-director`、`scene-generation`、`script-generation`、`prose-from-script`、`chapter-generation-main`、`chapter-aftermath`
- 记忆和伏笔：`context-memory`、`context-foreshadow`、`memory-extraction`、`foreshadow-check`、`chapter-state-extraction`
- 审查和质量：`review-character-consistency`、`review-storyline-consistency`、`review-timeline-consistency`、`review-foreshadowing-usage`、`tension-scoring`、`style-analysis`、`cliche-scan`
- 语音和防漂移：`voice-baseline-analysis`、`voice-drift`、`voice-rewrite`

完整节点清单可在仓库目录中核对。[PlotPilot prompt nodes](https://github.com/shenminglinyi/PlotPilot/tree/master/infrastructure/ai/prompt_packages/nodes)

这些节点可以直接映射到 StoryOS 的四类阶段任务：剧情方向、章节大纲、正文草稿、连续性审计；也可以为人物、伏笔、风格基线建立独立的可选任务。它们不是一套应当全部照搬的自动连写管线。

### 4. 模板复用的运行时风险

PlotPilot 曾出现提示词广场修改后没有进入实际章节生成流程的问题：Issue #146 记录了 `PromptManager`、`PromptLoader` 和核心生成服务存在双轨路径，34 个已注册模板中当时只有 `tension-scoring` 被确认真正接入，很多模板只是界面展示或被硬编码路径绕过。[PlotPilot Issue #146](https://github.com/shenminglinyi/PlotPilot/issues/146)

这对 StoryOS 的要求是：导入一个模板不能只验证文件存在，必须用调用追踪或测试确认“激活的版本确实到达 Provider”。模板状态至少要有 `source_commit`、`package_version`、`schema_version`、`runtime_verified` 和 `verified_at`。

### 5. 不能从公开材料确认的内容

目前没有可核验证据表明 PlotPilot 内置了以具体畅销书、网文作者或 IP 名称命名的完整模板。README 和节点列表描述了题材扩展、提示词包、风格锚点、节拍约束和质量监控，但没有给出一份可直接复制的“某热门小说模板”目录。把 `genre_packs` 目录的存在解释成“已经有热门小说模板”是不严谨的。

## Denova：可以复用什么

### 1. `novel-lite` 和 `novel-standard` 是流程技能

Denova 的公开 `skills` 目录包含 `novel-lite` 和 `novel-standard`。前者是快速续写、探索性草稿、主 Agent 直接输出；后者是主 Agent 起草、通用 SubAgent 审阅、主 Agent 修订的标准写作流程。[Denova novel-lite Skill](https://github.com/alfredxw/denova/blob/master/skills/novel-lite/SKILL.md)、[Denova novel-standard Skill](https://github.com/alfredxw/denova/blob/master/skills/novel-standard/SKILL.md)

它们对 StoryOS 有参考价值：可以借鉴“轻量草稿”和“标准审阅”两种运行档位、写作前读取哪些上下文、写作后更新哪些状态。但它们没有定义玄幻、都市、悬疑等题材的卷章结构，也不是热门小说模板。

### 2. Denova 的“方案预设”更像资料和风格设置

Denova README 将资料库和方案预设描述为统一管理角色、地点、势力、世界规则和叙事风格，并与写作和游戏流程共享；同时列出多文档编辑、Agent 引用项目文件、版本差异和恢复等能力。[Denova README](https://github.com/alfredxw/denova)

这些能力适合迁移到 StoryOS 的工作台体验和模板编辑界面，尤其是上下文来源展示、引用片段、版本差异和撤销。当前公开目录没有显示一个可直接导入的热门小说题材包。

### 3. Denova 不应作为模板源码来源

Denova 的配置目录主要是 Agent 合同、Prompt、Skill、模型配置和设置代码，而不是题材模板文件。[Denova config 目录](https://github.com/alfredxw/denova/tree/master/config)

因此 Denova 的复用重点应是：

1. 模板/Skill 的启用、停用和工作流档位；
2. 文件引用和上下文来源的可解释展示；
3. 版本差异、检查点和恢复；
4. 作者对 Agent 修改的审阅边界。

不要把 Denova 的 Agent 平台、游戏模式或任意文件写入能力一并带入 StoryOS 的小说模板层。

## StoryOS 的最终复用定义

用户想要的“热门小说模板”，在产品中落成下面四个可组合层，而不是一份整本小说 Prompt：

| 层 | 解决的问题 | 示例字段 | 来源处理 |
|---|---|---|---|
| 类型包 Genre Pack | 读者承诺和市场常见结构 | 题材、读者、卖点、禁区、节奏 | 参考 PlotPilot `genre_packs`，由 StoryOS 重写 |
| 结构包 Structure Pack | 如何组织卷、幕、章节和节拍 | 黄金开篇、卷目标、章末钩子、高潮间隔 | 只保留抽象结构，不复制具体作品 |
| 角色/伏笔规则 Character & Foreshadow Pack | 如何推进人物弧和线索 | 目标、代价、秘密、埋设—强化—误导—回收 | 结合 Lite 的人物/伏笔数据模型 |
| 任务提示包 Prompt Task Pack | AI 每一步具体做什么 | 方向、大纲、正文、审计、重写 | 参考 PlotPilot nodes，必须接入 StoryOS Provider gateway |

推荐的 StoryOS 类型包最小字段：

```yaml
id: urban_mystery_v1
name: 都市悬疑·原创结构包
language: zh-CN
source:
  kind: original_or_licensed
  source_commit: null
  license: CC0-or-project-license
reader_promise:
  premise: ""
  audience: ""
  selling_points: []
structure:
  opening_chapters: []
  volumes: {min: 3, max: 6}
  beats: []
  chapter_word_range: [1800, 3500]
pacing:
  hook_interval: 2
  reveal_interval: 5
  major_turn_interval: 12
characters:
  required_roles: []
  arc_constraints: []
foreshadowing:
  lifecycle: [seed, reinforce, misdirect, payoff]
  max_dangling_threads: 8
prompt_refs: []
validation:
  runtime_verified: false
```

字段只是 StoryOS 的迁移目标，不代表 PlotPilot 已经按这个 YAML 结构提供。

## 建议首批内置包

第一批不要追求“覆盖所有热门网文”，先做可验证的结构包：

1. 都市成长/职业逆袭
2. 悬疑推理/规则谜案
3. 玄幻或仙侠升级
4. 历史权谋/经营
5. 末日科幻/基地建设
6. 现实情感/群像成长

每个包都应有短版和长版节奏参数，而不是另写两套正文 Prompt。用户可以在新书向导中选择一个包，再调整节奏、感情线、爽点密度、揭秘速度和章长；调整后的包保存为项目私有副本。

## 迁移实施顺序

### T11-A：固定来源并生成清单

锁定用户 fork 的 commit，导出 PlotPilot 的 `config/genre_packs`、`generation_profiles.yaml`、`policy_packs.yaml` 和 `prompt_packages` 文件清单；对 Denova 的 `skills/novel-*`、Prompt 和相关配置做同样清单。每项记录路径、哈希、许可证、来源 commit 和是否含示例正文。

### T11-B：分类，不直接复制

把来源文件分成 `genre_profile`、`structure_rule`、`prompt_node`、`policy`、`workflow_skill`、`example_fixture`、`runtime_only`。只有前五类进入转换器；示例正文默认不进发行包，除非来源明确允许。

### T11-C：转换成 StoryOS 契约

优先转换以下节点：

```text
planning-main-plot-option
planning-chapter-preplan
chapter-generation-main
prose-from-script
chapter-aftermath
context-memory
context-foreshadow
foreshadow-check
review-character-consistency
review-storyline-consistency
review-timeline-consistency
```

变量统一由 Pydantic schema 声明；未知变量、缺少证据引用、过期 revision 和不允许的正典写入都要在运行前拒绝。

### T11-D：运行时验收

每个模板包至少通过：

- 同一输入快照可重放，Prompt fingerprint 不变；
- 生成调用日志能看到激活模板的 `node_key` 和版本；
- 方向/大纲/正文/审计分别符合 JSON 或纯文本协议；
- 结果中的人物、事实、关系和伏笔都能回到 StoryOS 正典或证据片段；
- 章节 revision 变化后旧结果自动标记 stale；
- 无模型时模板仍可查看、编辑和手工写作，不阻塞工作台。

### T11-E：工作台交互

模板库显示：名称、题材、适用阶段、来源、许可证、版本、运行验证状态和风险。用户点击“应用”时复制到项目私有版本；“恢复默认”只恢复模板，不覆盖正文、正典和历史版本。AI 叙事导演面板继续沿用“抽卡 → 方向 → 大纲 → 正文 → 审计”的作者确认流程。

## 许可证和产品边界

之前固定版本记录显示 Denova 是 Apache-2.0；PlotPilot 的公开 README 明确为 Apache-2.0 加 Commons Clause，允许学习、修改和非商业内部部署，但限制将其封装为收费 SaaS、打包售卖源码或作为收费产品增值服务。[PlotPilot 许可证说明](https://github.com/shenminglinyi/PlotPilot#许可证)、[Denova LICENSE](https://github.com/alfredxw/denova/blob/master/LICENSE)

因此 StoryOS 的默认方案是：

- 复用两个项目的公开架构思想和任务分类，自己实现数据模型、Prompt 和运行时；
- 不把 Denova 或 PlotPilot 的源码、原始提示词包、Skill 内容或未确认授权的示例资料直接打进任何 Release；
- 来源清单只用于研究溯源、许可证核对和架构映射，不作为复制文件的授权依据；
- 对“热门小说”只存抽象结构、作者自有素材或已获授权素材，不存未授权正文和可识别仿写样本。

## 给 5.6 Luna 的实施结论

把“复用热门小说模板”拆成一个独立任务 `T11 Template Audit & Migration`。第一交付物不是直接上线模板，而是：

1. 两个 fork 的固定 commit 文件清单；
2. PlotPilot 题材包和提示词节点的可运行性报告；
3. StoryOS `GenrePack` / `PromptTaskPack` schema；
4. 六个原创结构包的空壳和一套完整示例；
5. 模板激活、版本、来源和运行验证测试。

这样既能复用两个项目真正有价值的叙事工程资产，也不会把“目录里有模板”误当成“模板已接入生成流程”，更不会把 StoryOS 绑定到具体热门 IP。
