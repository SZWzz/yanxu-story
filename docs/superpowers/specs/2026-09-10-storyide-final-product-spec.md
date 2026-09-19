# StoryIDE 最终产品与技术 Spec

状态：本轮最终 Spec

> 历史文档：2026-09-16 起不再作为新增实现基线。当前以 [`0.3.2 → 0.4.0 迭代计划`](../plans/2026-09-15-storyide-0.3.2-to-0.4.0-iteration-plan.md)、[`Agent-first spec`](2026-09-10-storyide-agent-first-spec.md) 和 [`Agent-first 设计清理计划`](../plans/2026-09-16-agent-first-design-cleanup-plan.md) 为准。本文中的固定卡组、独立 Director 和统一 Review Queue 只保留历史背景与兼容要求。

日期：2026-09-10

适用运行时：`backend.main:app` + `frontend/index.html`/`app.js` + 当前项目目录与
`.storyide/story.sqlite3`

## 1. 产品定义

StoryIDE 是一个 local-first 的长篇小说创作工作台。它把作者可读的 Markdown 正文和
资料，与项目隔离的结构化故事状态、AI 候选、章节 revision、审阅记录和交付快照连接
起来。

目标用户是单人长篇作者。作者可能没有配置模型，也必须能够完成手动设定、写作、搜索、
检查、版本和备份。配置模型后，AI 只能加速选择和起草，不能替代作者确认。

核心价值不是“自动生成最多文字”，而是让作者在长篇写作中始终知道：

- 当前故事是什么；
- 本章可以往哪里发展；
- AI 使用了哪些资料和版本；
- 哪些内容还只是候选；
- 哪些问题需要作者决定；
- 最终交付包含哪些章节和 revision。

## 2. 产品范围

### 2.1 本轮必须交付

```text
项目 → 故事设定 → 章节规划 → 卡片选择 → 方向/大纲/草稿
→ 审阅与修订 → 章节排序 → 全书预检 → Markdown/HTML 交付
```

包括：

- 项目创建、打开、切换和隔离；
- Markdown 资料和章节编辑、预览、搜索、标签、链接和附件；
- 世界、人物、组织、地点、关系、事实和故事线；
- 章节状态、POV、参与者、契约和 revision；
- Story Commit、ChangeSet、checkpoint、diff、backup 和 restore-as-new-node；
- Provider、模型设置、离线模式、durable jobs、事件回放、取消、重试和 unknown outcome；
- AI 设定候选、章节卡片、方向、大纲、草稿、连续性审查和待审阅提案；
- 章节顺序、全书预览、交付预检、Markdown/HTML 和 delivery manifest；
- Web 版本及现有 PWA、主题、locale 和本地 vendor 资源。

### 2.2 明确不做

- 自动生成或自动发布整本小说；
- 自动接受正典或正文修改；
- 隐藏 Agent 记忆；
- 多 Agent 协作和 Agent swarm；
- 实时协作、账号、订阅、云端项目和同步；
- 模型市场、插件市场、新的媒体生产链；
- Tauri 桌面发行和跨平台签名；
- 为本轮强行增加 PDF、DOCX 或电子书出版格式。

Markdown 和 HTML 是本轮交付格式；PDF/DOCX 以后只有在真实用户需求明确后再评估。

## 3. 不可违背的产品原则

### 3.1 作者控制

模型不能静默修改正文、正典、版本头或项目设置。AI 产物必须是以下之一：

```text
candidate / card / direction / outline / draft / finding / proposal
```

作者确认前，产物只保存在工作流层。应用草稿创建新章节 revision；应用正典 proposal
必须经过显式 review/commit。

### 3.2 项目隔离

所有章节、实体、关系、事实、线程、卡组、生成运行、任务、索引、缓存、交付物和恢复
操作绑定 `project_id`。任何项目切换都必须重新加载上下文，并丢弃过期请求的响应。

Provider 密钥不进入 SQLite、正文、revision、Story snapshot、ZIP 备份、浏览器持久化
或日志。

### 3.3 Markdown 与结构化状态分工

- Markdown 是正文和资料的作者可读来源。
- SQLite 是章节 metadata、revision、正典、工作流、审阅、版本和交付元数据的权威来源。
- 普通笔记不会因为出现同名文本而自动成为正典对象。
- 文件路径不是实体稳定身份；移动文件不能改变实体 ID。
- 现有普通笔记导出与工作区 archive 不等于 Story snapshot 或小说交付物。

### 3.4 版本绑定

生成、审查、提案、重构和交付必须记录：

```text
project_id
chapter_id（如适用）
chapter_revision_id（如适用）
contract_revision_id（如适用）
story_commit_id（如适用）
context_fingerprint
input_fingerprint
```

其中任一硬输入变化，旧结果转为 `stale`，不能继续应用。

### 3.5 失败真实可见

后台任务和叙事运行必须区分：

```text
queued | running | succeeded | failed | canceled | outcome_unknown | stale
```

Provider 不可用、超时、断线、无效 JSON、取消和未知结果不能显示为成功，也不能未经
作者确认自动重发。

## 4. 统一作者工作区

### 4.1 一级信息架构

当前 `/` 工作区保留为唯一产品入口，一级导航固定为：

1. 总览
2. 故事设定
3. 章节
4. AI 导演
5. 小说交付

审阅、任务、版本和问题作为 AI 导演及底部 Task Dock 的状态，不再单独扩展成更多一级
入口。RAG、Graph、Provider、Backup 和原始 JSON 保留在高级工具区。

### 4.2 三个空间的职责

```text
左侧资源栏：项目、文件夹、章节、资料和故事入口
中央文档区：正文、章节、设定详情、卡片、草稿 diff、预览和交付
右侧上下文栏：来源、实体、关系、诊断、提案和当前任务摘要
底部 Task Dock：任务、输出、问题、版本和交付状态
```

中央始终是作者的工作位置。右栏不能强制作者跳到另一个页面；Task Dock 默认收起，
不把右栏变成长列表。

### 4.3 空状态

空项目按顺序提供行动：

```text
定义故事种子 → 添加核心人物 → 添加世界锚点 → 建立关系
→ 创建首章契约 → 生成第一组卡片
```

空状态必须显示下一步操作和原因，不展示空的技术字段、内部 ID 或伪造数量。

### 4.4 响应式和可访问性

- 桌面端右栏宽度约 300–340px，关闭后正文完全获得空间。
- 低于 960px 时，左右栏变为 drawer；同一时间只允许打开一个。
- drawer 打开时显示 scrim，Escape 和点击 scrim 可关闭，焦点限制在 drawer 内。
- 移动端 drawer 使用接近全屏宽度，不保留无意义的底层内容条带。
- 折叠按钮有 `aria-expanded` 和 `aria-controls`。
- 编辑器有明确的 accessible name；图标按钮不能只依赖 `title`。
- 主要控件触控区域不小于 44×44px。
- 状态不能只用颜色表达，必须有文字、图标或可读标签。
- 支持键盘完成项目切换、卡片选择、草稿审阅、保存和交付预览。
- 支持 `prefers-reduced-motion`、`prefers-reduced-transparency` 和高对比度。

## 5. 核心用户流程

### 5.1 建立故事

```text
新建项目 → 故事种子 → 人物 → 世界锚点 → 关系 → 首章契约
```

模型未配置时，作者可以全部手动完成。AI 生成设定时，结果进入候选区，并展示来源、
置信度、影响范围和风险。作者逐项确认后才进入正典；确认后仍可通过既有设定编辑器
调整，并由 Story Commit 留痕。

### 5.2 章节卡片

入口可以来自总览、章节列表或当前章节，但最终打开同一个 `director:<chapter_id>`
工作流。

```text
选择章节 → 读取当前 revision 和故事上下文 → 生成 3 张卡片
→ 锁定/替换/编辑 → 选择一张 → 生成方向
```

卡片至少展示：

- 类型；
- 标题和核心 premise；
- 事件/冲突/揭示/代价/意象内容；
- 参与人物和受影响关系/线程；
- 与当前正典的连接；
- 连续性风险；
- 来源和上下文版本；
- 锁定、替换、编辑、选择和放弃操作。

作者选择后，卡组不能再被无提示地替换；章节 revision 变化时必须先提示卡组过期。

### 5.3 方向、大纲和草稿

```text
selected card → direction → outline → draft
```

每一步都作为可恢复的 narrative run 和 job。作者可以重新生成当前步骤，不会覆盖旧
结果。下一步默认使用上一环节作者确认的结果，而不是重新要求作者手写 Prompt。

草稿页面显示：

- 当前章节正文；
- AI 草稿；
- 输入卡片和上下文摘要；
- 来源 manifest 和被省略记录；
- 风险和连续性问题；
- “应用为新 revision”与“放弃草稿”。

应用前必须校验当前 revision 与生成时一致；不一致则返回 `stale_result`。

### 5.4 审阅和正典提交

连续性审查先执行确定性规则，再执行可选模型审查。结果进入 finding/proposal：

```text
查看问题 → 定位章节/来源 → 接受、拒绝或修改提案 → 预检 → Story Commit
```

阻断 finding 未处理时禁止提交。提交必须是原子操作，任何一项失败都不能留下部分写入。

### 5.5 小说交付

```text
读取当前项目章节 → 按 note_path 自然排序 → 运行预检 → 全书预览 → 生成 Markdown/HTML
```

交付预检至少检查：

- 章节存在正文；
- 章节路径排序稳定且无重复或空位；需要调整顺序时修改章节 `note_path`；
- 没有阻断 finding；
- 没有需要作者处理的 stale 生成结果；
- proposal 状态符合交付策略；
- 所有章节属于当前项目；
- 交付快照和 manifest 可复现。

交付失败必须显示具体阻断原因，不生成伪成功文件。

## 6. 领域模型和数据契约

### 6.1 已有模型继续复用

- `projects`
- `chapters`
- `chapter_revisions`
- `entities`
- `facts`
- `threads`
- `relationships`
- `proposals`
- `story_commits`
- durable jobs 与 job events
- audits、findings、waivers
- ZIP backup manifest

现有模型继续使用当前 `project_id` 隔离和 expected revision/timestamp 保护。

### 6.2 卡片集

`card_sets`：

```text
id
project_id
chapter_id
chapter_revision_id
contract_revision_id
story_commit_id?
context_fingerprint
input_fingerprint
seed
count
status: ready | selected | discarded | stale
selected_card_id?
created_at
updated_at
```

`story_cards`：

```text
id
card_set_id
type: event | conflict | reveal | cost | image
title
premise
instruction
beats_json
entity_impacts_json
thread_impacts_json
continuity_risks_json
position
locked
author_notes
status: active | selected | replaced | discarded

锁定状态由 `locked` 布尔字段表达；它不是独立的持久化 `status`，以便锁定后仍能明确
替换或解锁。章节 revision 过期由所属卡片集的 `stale` 状态表达。
created_at
updated_at
```

约束：

- `count` 只能是 1–5，默认 3；
- 卡片集只能读取当前项目的章节；
- 锁定卡片不能被替换；
- 章节 revision 不一致时返回 `card_stale`；
- 同一输入 fingerprint 和 seed 可以重放；
- 复制或替换卡片必须生成新的稳定 ID，不复用旧卡片身份。

### 6.3 叙事运行和草稿候选

`setting_candidates` 是项目设定 AI 输出的作者审核层。它只允许显式确认后创建人物、
世界、关系或事实；生成运行本身不会改变正典。

```text
id
project_id
narrative_run_id
kind: entity | relationship | fact
payload_json
risks_json
context_fingerprint
input_fingerprint
status: staged | applied | rejected | stale
applied_entity_id? / applied_relationship_id? / applied_fact_id?
author_message
created_at
updated_at
```

确认应用时会写入来源为 `ai-proposal` 的结构化记录，并创建普通 Story Commit；失败或
无法解析关系端点时，候选保持 `staged`，不能伪装为已写入。

`narrative_runs`：

```text
id
project_id
chapter_id?（设定运行为空）
card_set_id?
selected_card_id?
kind: setting | direction | outline | draft | review
job_id
input_json
context_manifest_json
result_json
input_fingerprint
context_fingerprint
status: queued | running | succeeded | failed | canceled | outcome_unknown | stale
error_json?
created_at
updated_at
```

`draft_candidates`：

```text
id
project_id
chapter_id
narrative_run_id
base_revision_id
content
title?
risks_json
status: staged | applied | rejected | stale
applied_revision_id?
created_at
updated_at
```

草稿候选不是正文。`applied_revision_id` 只有在作者明确应用后才产生。

### 6.4 小说交付物

`delivery_artifacts`：

```text
id
project_id
source_story_commit_id?
chapter_order_json
included_chapter_ids_json
metadata_json
format: markdown | html
preflight_json
manifest_json
status: generated
artifact_path?
created_at
updated_at
```

交付物只引用当前项目和明确的章节 revision。它不包含 Provider 密钥，也不替代完整
工作区备份。

预检响应使用 `ready` 或 `blocked`；阻断时不会创建 `delivery_artifacts` 记录。

### 6.5 全局配置

模型和 RAG 非敏感配置按应用/vault 全局保存，符合原产品计划。API Key 使用独立 secret
slot；GET 只返回 provider、model、是否已配置和掩码信息。

离线模式必须继续支持编辑、搜索、图谱、规则检查、版本和备份。

## 7. API 契约

所有路径继续挂在当前 FastAPI app，默认项目通过 query `project_id` 或当前项目上下文
解析。错误响应使用现有 Story 错误结构，并增加稳定 `code`。

### 7.1 卡片集

```text
POST  /api/story/card-sets
GET   /api/story/card-sets?chapter_id=<id>
GET   /api/story/card-sets/<card_set_id>
PATCH /api/story/card-sets/<card_set_id>/cards/<card_id>
POST  /api/story/card-sets/<card_set_id>/cards/<card_id>/replace
POST  /api/story/card-sets/<card_set_id>/select
POST  /api/story/card-sets/<card_set_id>/discard
```

创建请求最少包含：

```json
{
  "chapter_id": "chapter-id",
  "expected_revision_id": "revision-id",
  "count": 3,
  "seed": 7
}
```

锁定、作者备注和卡片选择使用 PATCH/POST 语义，不接受客户端提交任意状态或任意项目
ID。服务端重新读取章节和项目上下文并校验所有关联。

### 7.2 AI 设定候选

```text
POST /api/story/setting-runs
GET  /api/story/setting-runs
POST /api/story/narrative-runs/<run_id>/stage-settings
GET  /api/story/setting-candidates?run_id=<run_id>&status=staged
GET  /api/story/setting-candidates/<candidate_id>
POST /api/story/setting-candidates/<candidate_id>/apply
POST /api/story/setting-candidates/<candidate_id>/reject
```

`setting-runs` 使用 `relationship_analysis`/`project` 上下文默认值，输出必须是
`{"candidates": [...]}`。候选 payload 支持 `entity`、`relationship` 和 `fact`，生成
完成后保持 staged；`apply` 是作者明确动作，会创建结构化记录和 Story Commit。

### 7.3 叙事运行

```text
POST /api/story/narrative-runs
GET  /api/story/narrative-runs/<run_id>
POST /api/story/narrative-runs/<run_id>/retry
POST /api/story/narrative-runs/<run_id>/cancel
POST /api/story/draft-candidates/<draft_id>/apply
POST /api/story/draft-candidates/<draft_id>/reject
```

创建请求必须引用已选择的卡片或上一阶段结果。服务端复用当前 jobs 事件和状态，不
另建一套队列。

应用草稿请求：

```json
{
  "expected_revision_id": "revision-id",
  "author_message": "采用第二版结尾"
}
```

如果 expected revision 不一致，返回 `409 stale_result`，不改正文。

### 7.4 小说交付

```text
POST /api/story/deliveries/preview
GET  /api/story/deliveries/preview?format=markdown|html  （兼容读取入口）
POST /api/story/deliveries
GET  /api/story/deliveries/<delivery_id>
GET  /api/story/deliveries/<delivery_id>/download
```

预览和生成都必须返回：

```json
{
  "project_id": "project-id",
  "status": "blocked|ready|generated",
  "preflight": {"blocking": [], "warnings": []},
  "chapter_order": [],
  "manifest": {},
  "artifact_id": null
}
```

当前 Web 实现同时保留旧的 `issues/chapters/chapter_count` 读取字段，以兼容现有工作区；
`POST /api/story/deliveries` 返回 `status=generated`，下载接口只允许访问当前项目受控
delivery 目录。新增导演接口的错误 `detail` 统一为 `{code, message}`，revision stale 使用
HTTP 409；旧版 `/api/story/jobs/*` 的字符串错误结构保持兼容。

### 7.5 稳定错误码

至少包含：

```text
project_mismatch
chapter_not_found
revision_conflict
card_stale
card_locked
invalid_payload
provider_unavailable
generation_failed
outcome_unknown
stale_result
delivery_blocked
artifact_not_found
setting_candidate_stale
```

错误码必须同时提供作者可读的中文说明和可供测试判断的稳定 code。

## 8. 上下文和 Provider 规则

叙事运行的上下文由当前 ContextBuilder 负责，至少按以下层级组织：

1. 故事种子和全书地图；
2. 当前章节契约、POV、参与者和前后章节连接；
3. 人物、关系、事实、线程和当前状态；
4. 已确认正文和来源证据；
5. 当前卡片与作者选择。

上下文响应必须包含：

```text
source manifest
estimated budget
omitted sources
input fingerprint
context fingerprint
retrieval mode
provider status
```

硬性契约装不下时停止请求并显示原因，不能静默截断。词法/CJK 检索是最低可用基线，
Embedding 和 reranker 是可选增强。

## 9. 前端组件和状态契约

建议在现有前端兼容层之上增量抽出：

```text
story-api.js
narrative-director.js
delivery-workspace.js
task-dock.js
context-inspector.js
```

它们通过统一 API client 访问当前 `/api/story/*`，不直接操作数据库，也不在组件内部
拼接跨项目状态。

### 9.1 导演面板状态

```text
idle
loading_context
generating_cards
cards_ready
card_selected
generating_direction
direction_ready
generating_outline
outline_ready
generating_draft
draft_ready
reviewing
stale
failed
```

每个状态必须有：可见说明、下一步动作、取消/返回路径和失败恢复方式。

### 9.2 卡片组件

卡片不是重复的装饰性卡片网格，而是可比较的创作候选。每张卡片必须突出：

- 类型和标题；
- 核心冲突或变化；
- 对人物/关系/线程的影响；
- 风险；
- 当前状态；
- 作者操作。

默认最多同时突出 3 张，更多内容使用折叠或详情，不将所有 JSON 直接展示给作者。

### 9.3 交付工作区

交付页面由三部分组成：

```text
左：章节顺序和纳入状态
中：全书预览
右：预检、警告、manifest 和生成动作
```

“生成交付物”按钮在 blocking finding 存在时禁用，并明确说明阻断原因。

## 10. 迁移和兼容

- SQLite schema 采用增量迁移，先 dry-run、备份和失败不发布。
- 旧任务保留，可显示为“旧版任务”；不强行伪造为新的 narrative run。
- 旧章节和 Markdown 文档不迁移正文内容，只补充新的章节/交付元数据。
- 现有 `/api/story/jobs`、`/api/export/{note_path}`、`/archive` 保持兼容。
- 新卡片和叙事 API 使用当前 `/api/story/*`，不新增 `/api/v1` 平行服务。
- 恢复失败不能覆盖原项目；新交付物和新运行结果写入明确的项目目录。
- 迁移、恢复和导出日志不得包含 Provider 密钥。

## 11. 测试规格

### 11.1 后端

- 卡片集 deterministic replay；
- 锁定卡片保留；
- 替换和放弃状态；
- stale revision 拒绝；
- narrative run typed contract；
- draft apply 生成新 revision；
- Provider 各失败状态；
- proposal/commit 原子性；
- delivery preflight 和 manifest；
- 项目隔离、迁移、备份和恢复。

### 11.2 前端

- 空项目 onboarding；
- 卡片选择、锁定、替换、放弃；
- 草稿 diff、应用和 stale 提示；
- 任务取消、失败、重试和 unknown；
- 章节排序和交付预检；
- 项目切换不回填旧结果；
- keyboard、focus、aria 和移动 drawer。

### 11.3 发布门禁

```text
python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
```

若不存在 `frontend/src-tauri`，Rust 门禁必须明确记录为环境边界，不得冒充通过。

## 12. Definition of Done

Spec 完成必须同时满足：

1. 作者可以从空项目走到一份整本小说 Markdown/HTML 交付物。
2. 作者不需要理解 job ID、revision ID 或原始 Prompt 才能完成主流程。
3. AI 设定、卡片、方向、大纲、草稿和审查全都可审阅、可取消、可恢复。
4. AI 不会静默改正文或正典。
5. 任何章节或正典变化都能让旧结果进入 stale。
6. 项目切换、刷新、重启、备份和恢复不会泄漏或丢失数据。
7. 交付预检能阻断真实问题，交付 manifest 能重现输出来源。
8. 桌面、窄屏、移动端和键盘流程通过验收。
9. 所有测试门禁通过，真实 Provider、Docker daemon 和 Tauri 的未验证状态单独记录。
10. 本 Spec、最终实施计划和项目进度文档的状态完全一致。
