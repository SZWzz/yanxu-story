# StoryIDE 重建项目规划

> 2026-10-05 当前排期：蓝图 B00–B14 已完成验收交接并合入 main（见 [开发档案 DEV-20261005-002](DEVELOPMENT.md#dev-20261005-002)），后续进入 [SQLite + sqlite-vec SV00–SV09](superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md)。检索批次预计 10–12 个工作日：D1–D2 合同与普通表、D3 原生加速/回退、D4–D6 文件增量与显式任务、D7–D8 设置/生命周期/安装、D9 生产路径验收，D10–D12 缓冲。sqlite-vec 全部待实施；D1 为蓝图交接且环境就绪后的首个工作日，不预设日历日期。实际结果以[开发档案](DEVELOPMENT.md)为准，未确定额外版本号。

> 2026-10-01 阶段更新：N01–N10 已验收关闭；TODO-001～013 已按 [M01–M07 详细实施计划](superpowers/plans/2026-09-30-todo-implementation-plan.md)实施（DEV-20261001-099 至 DEV-20261001-117）。M07 完成 DOM/JSON 预算及整体验收；合并前复核补齐审稿提交预算；前端与生产 Browser 门通过，Python 全量及 wheel/性能差分等限制见 [M 验收](implementation/m-acceptance.md)。新版 M 承接原保存/历史/交付/连接等收尾义务，并覆盖统一资料卡、上下文及审稿修稿能力。M04-C 确认回执为五字段 bounded projection。当前事实见[开发档案](DEVELOPMENT.md)，[M 计划编制时初始状态快照](implementation/m-todo-progress.md)仅作历史。

> 2026-10-01 当前接续：R 已收口，N01–N10 已交付并验收（N07：DEV-20260930-094；N08：DEV-20260930-095；N09：DEV-20260930-096；N10：DEV-20261001-098）。N 详细方案见 [N01–N10 计划](superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md)、[合同台账](implementation/n-contracts.md)、[隔离基线](implementation/n-baseline.md)、[升级证明](implementation/n-upgrade-proof.md)和[确定性评测报告](implementation/n-evaluation.md)。主线 R → N → M；旧兼容能力与证据继续保留，按 [RET 专项实施期](superpowers/plans/2026-09-29-legacy-retirement-plan.md)独立盘点、迁移和有条件退役。下文历史 M0–M7 不等于后续 M01–M07。

> 2026-09-22 分层排期澄清：[旧 L 任务处置与当前交接](superpowers/plans/2026-09-21-storyide-0.6.0-backend-layering-qwen-plan.md)。必要 Agent 分层归 P01–P10；全局应用/API/文档/故事分层延后，P10 后重估，版本未定。不并行执行 L 任务或 B05。

> 2026-09-22 排期裁定（作者）：**0.4.0 已收口并入库（`fb2e21e`），下一阶段直接执行 0.6.0 对照 pi-agent-core 重写 Python Harness；0.5.0 的 B05-01…05 延后，暂不实施**。执行 [Python 移植与宿主接入计划](superpowers/plans/2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md)，包含 P01–P10、固定源码版本、TS/Python 语义映射、Provider、工具、持久审批与历史迁移门禁。原 0.6.0 全局分层改为本次必需的局部边界整理；原 0.7.0 Node sidecar / TypeScript 插件原样兼容路线撤销。当前已进入分阶段实施，生产切换与完成状态以专项进度为准；旧方案保留为历史参考。
>
> 上一版排期写的是「0.4.0–0.5.0 当前任务继续 → 0.6.0」，其中 0.5.0 半边在 2026-09-22 被作者撤下：B05 五条从未开工（其专用进度文件 `backend-0.4.0-0.5.0-progress.md` 因此不存在），B04-01…09 已由 0.4.0 的 T01–T20 吸收。B05 延后不等于作废，重开须作者另行排期；0.6.0 期间不得把 B05-04 的局部清理夹带进 P 任务。

> 2026-09-22 前端接续排期（作者）：当前后端 Python core 改进与发布收口之后，执行 [前端工作区改进 F01–F07](superpowers/plans/2026-09-22-frontend-workspace-polish-plan.md)。参考深色低干扰工作区，优先修复空态布局、模型摘要、待处理状态，再统一输入区、侧栏、对话和文稿体验。版本未定；B05/全局分层仍延期待排。本轮仅审查与规划，未启动前端实现。

> 2026-09-22 故事知识接续排期（作者）：前端 F01–F07 收口之后执行 [故事知识与任务上下文 K01–K10](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)，包含作者功能收敛、知识身份/层级、事件与关系阶段、人物认知与披露、任务上下文和来源失效、树/时间线/局部图谱。供后续 Qwen 分阶段实施；版本未定，本轮仅规划。

> 2026-09-24 收口与抬版（作者）：0.6.0 已入库推送（`284c325` + 评审三条 `49b0f82`），`VERSION` 由作者核准从 `0.4.0` 抬到 **`0.6.0`**（wheel 名随单一权威跟着走）。`main` 上 CI 第一次真跑到即三族红，已逐条复现收口，见 [专项进度 §67](implementation/v0.6.0-python-pi-agent-core-progress.md)；推送后的 CI 复验与 §8-4 真实 Provider canary（#69）仍是记名发布条件，不算已完成。B05/全局分层继续延后。

## 历史规划汇编（以下“当前/待实施/下一阶段”均指原日期）

下列段落不再用于决定任务顺序。活动入口、产品基线、延期和撤销项统一见 [计划索引](superpowers/plans/README.md)。

> 后端专项（2026-09-20）：[0.4.0–0.5.0 后端完善计划](superpowers/plans/2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md)，以 [本轮实测审计](implementation/backend-0.4.0-0.5.0-audit.md) 为依据。0.4.0 先关闭启动、文件一致性、备份隔离、SSE 与恢复风险并支撑新前端；0.5.0 再完善长任务、小说检索与运维。计划已建立，修复尚未实施。

> **2026-09-20 当前执行入口**：[0.4.0 小说 Agent 主工作区与右侧文稿工作区开发计划](superpowers/plans/2026-09-20-storyide-0.4.0-agent-workspace-plan.md)。按作者本轮要求，将原拟 0.7.0 的产品方向提前到新的 0.4.0，使用 beautiful-ui 与 react-bits 重建前端并增量补齐后端。旧 `frontend/` 已在 `1299b42` 移除；旧 React 重写已归档，详见 [归档说明](archive/react-rewrite-2026-09/README.md)。新计划尚未实施，当前不能沿用历史 Web/测试通过结论。下文保留为历史产品与能力记录；布局、前端迁移方式、后端冻结约束及版本排期以新计划为准。

状态：新的权威规划（Agent-first 清理后）

日期：2026-09-08

本项目以现有纯笔记底座为基础重新开发。旧 StoryIDE 融合代码、旧实现状态和旧交接记录不再作为实现基线；本文件只保留已经确认的产品方向、底座改造边界、架构原则和实施顺序。原始规划文件仍保留在 [`superpowers/plans/`](superpowers/plans/) 中，作为需求来源和历史决策记录。

## 当前实施状态

当前版本标记为 `0.4.0`，本地重建已完成 M0-M6 的 Web 核心闭环，并完成 0.3.1 基座/设置改造、0.3.2 品牌系统收口和 0.4.0 UI/安全发布收口；M7 及之后的 Tauri、协作、多 Agent、云端能力冻结，平台发布门槛仍按 Web、Docker、Tauri 和真实 Provider 分开记录。原始能力路线见 [`StoryIDE 0.3.2 → 0.4.0 迭代计划`](superpowers/plans/2026-09-15-storyide-0.3.2-to-0.4.0-iteration-plan.md)，当前执行基线改为 [`StoryIDE 0.4.0 现状重排与发布迭代计划`](superpowers/plans/2026-09-18-storyide-0.4.0-realignment-plan.md)。历史执行分支记录为 `rebuild/0.2.1`，当前实施以工作区实际分支和本文件的退出条件为准。远端能力补齐计划见 [`0.2.2 → 0.3.0 重建版直接迭代计划`](superpowers/plans/2026-09-08-rebuild-roadmap-0.2.2-0.3.0.md)，产品与技术边界见 [`0.2.2 → 0.3.0 重建版产品与技术 Spec`](superpowers/specs/2026-09-08-rebuild-0.2.2-0.3.0-spec.md)。早期最终实施计划和最终产品 Spec 保留为历史需求与兼容记录，不再作为新增功能的执行基线。已完成第一条基座垂直切片：

2026-09-16 起，能力边界以 [`0.3.2 → 0.4.0 迭代计划`](superpowers/plans/2026-09-15-storyide-0.3.2-to-0.4.0-iteration-plan.md)、[`Agent-first spec`](superpowers/specs/2026-09-10-storyide-agent-first-spec.md) 和 [`Agent-first 设计清理计划`](superpowers/plans/2026-09-16-agent-first-design-cleanup-plan.md) 为准；2026-09-18 起，新增实现和发布门禁以 [`0.4.0 现状重排与发布迭代计划`](superpowers/plans/2026-09-18-storyide-0.4.0-realignment-plan.md) 为准。早期“最终产品与技术 Spec”和“最终稳定化计划”只作为历史需求与兼容依据，不再指导新增的卡组/导演 UI。它们将 M5/M6 定义为当前已承诺范围，将 M7 及之后的桌面、协作、多 Agent 和云端能力冻结。

2026-09-16 的 Agent 写作边界调整：章节生成不再进入独立的 `draft_candidates` 用户流程。Agent 在读取当前 revision 后，只有在作者明确要求写入且通过当前会话授权时，才能调用 `write_chapter`；该调用直接生成章节 revision 和 Story Commit。历史 `draft_candidates` 表、API 和备份字段保留为兼容数据，不再由模型工具或当前 UI 创建、展示新的章节候选草稿。

- 现有底座的运行时、前端壳、主题、PWA 和本地 vendor 资源已复制并可启动。
- Story state 已落在 `<notes_dir>/.storyide/story.sqlite3`，按 `project_id` 隔离实体、关系和提案。
- 故事实体、固定关系词表、关系端点校验和暂存候选/提案已有 API 与 focused tests；Agent 的会话授权不再依赖第二个待审阅队列。
- 实体查询契约已提供稳定 ID options、名称/别名/定义搜索、状态过滤和类型列表；关系 API 会校验允许的端点类型。
- 关系端点已接入原生控件实现的 `story-entity-picker`，搜索结果只回填稳定实体 ID；后续关联字段继续复用此组件。
- 关系证据已收敛为结构化来源引用：每条引用必须有 `source`，并可记录 `locator`、`quote` 和 `revision_id`；后端会在写入前统一清理空白。
- 项目目录已支持列出、创建和打开项目；Story 请求显式携带 `project_id`，切换项目时会重新加载实体、关系、诊断、提案和 checkpoint，避免继续固定在 `default`。
- EntityPicker 的搜索请求也会携带当前 `project_id`，避免项目切换后候选查询回落到 default；服务端仍会再次校验实体所属项目和关系端点类型。
- EntityPicker 在项目上下文绑定前不会发无项目查询，避免初始化阶段短暂读取 default 候选。
- 底部 Task Dock 已接入中央文档区，默认收起，只汇总暂存候选、确定性检查和 Story checkpoint，不把右侧栏变成长列表；Agent 授权请求直接在对话内处理。
- 关系已支持带 `expected_revision_id` 的完整字段更新；旧 revision 会返回冲突，不覆盖新状态。
- 中央实体编辑器提交时携带 `expected_updated_at`，并发旧表单不会覆盖较新的设定。
- 确定性关系诊断已落地为独立 API，并接入中央故事设置区和右侧上下文栏；诊断不会调用模型，也不会修改正典。
- 提案创建现在强制携带 `source_revision`；历史方向/大纲类提案仍可暂存，结构化正典变更在 Agent 授权后直接提交并生成 Story Commit，不再等待第二个审阅页面。
- Story Control 已提供故事状态 checkpoint、列表和恢复为新历史节点的 API，并在中央工作区提供入口；它承担 Git-like 的正典历史、比较和恢复，不再承担一次额外的审阅提交门禁。
- Story Control 现在还提供只读 checkpoint diff，可比较当前故事状态中的实体、关系和暂存候选变化；恢复仍是作者明确操作，旧审阅 API/数据仅保留兼容。
- 中央仍是 现有文档区，左侧资源栏保持原交互，右侧 Story context 作为可折叠栏按需打开；窄屏转为 drawer。
- 左侧 现有底座 图标栏已增加故事设定入口，点击后打开中央工作区；不会另起 SPA，也不会丢失当前文档状态。
- 中央故事工作区现在支持过滤并打开设定对象；关系证据在中央和右侧都显示来源、定位符与摘录，当前文档的修改时间可作为默认证据 revision。
- 项目文档根目录已完成隔离：当前项目复用配置的文档根目录，新建项目使用 `.storyide/projects/<project_id>/notes`；文档、附件、文件夹、模板、搜索、标签、反向链接、图谱、导出和分享入口都会携带当前 `project_id`。
- 现有底座的内存派生索引已按文档根目录分片，避免不同项目的同名笔记串入搜索、标签、反向链接或图谱；分享链接会带上项目上下文以便公共查看页回到正确根目录。

当前 transport 使用现有底座的 `/api/story/*` 路径，没有新增第二套 SPA 或 `/story` 工作台。0.2.2 → 0.3.0 的核心垂直切片已经落地：章节 adapter、CJK 检索、durable jobs/worker、Agent 授权直写、审阅兼容 API、ZIP 恢复、Web browser gate 和语义编辑器均已接入；平台发布、真实 Provider 和 Tauri 原生构建仍按环境证据单独记录。

验证记录：`python -m compileall -q backend && python -m pytest -q`（49 passed，FastAPI/httpx 仅有既有弃用警告）；`npm ci --prefix frontend`、`npm --prefix frontend run typecheck`、`npm --prefix frontend test`（3 passed）、`npm --prefix frontend run build` 和 `npm --prefix frontend run test:browser`（1 passed）；`docker compose config --quiet`；品牌、中文路径、项目隔离、章节 revision、审阅恢复和语义重构均有 focused tests。Docker daemon、Tauri 源码工程和真实 Provider 的未验证项见 [`rebuild-progress.md`](implementation/rebuild-progress.md)。

## 1. 产品定义

StoryIDE 是一个 local-first 的长篇写作工作台：作者在 Markdown 文档中写正文和资料，同时用结构化故事模型维护人物、设定、关系、伏笔、章节状态和版本。

产品只有一个工作台：

- 左侧是项目资源树，包含章节、资料、人物、设定和工具入口。
- 中央是文档区，正文、笔记、图谱和版本都以文档或面板打开；Agent 是随当前编辑上下文展开的任务入口。
- 右侧是当前文档的上下文、诊断、提案和来源。
- AI 只提供可处理的方向、草稿文本、诊断和结构化变更；章节草稿文本先留在 Agent 对话中，作者明确要求写入后才通过 `write_chapter` 进入正文并记录 Story Commit。

第一目标不是“自动写完整本书”，而是让作者能够可靠完成：

```text
建立故事 → 写章节 → 查阅设定 → 发现问题 → 选择修改 → 提交版本 → 可恢复地继续写
```

## 2. 不可违背的原则

### 作者控制

模型永远不能静默改正文、正典、版本头或项目设置。结构化正典变更仍需带来源、输入版本和风险；章节生成结果只在 Agent 对话中暂存，进入正文必须经过 `write_chapter` 的 revision 校验和当前授权边界。

### 项目隔离

每本书都有明确的 `project_id` 和独立的项目上下文。请求、数据库、文件、索引、任务、插件、缓存和恢复区不得跨项目共享可变状态。

### Markdown 与结构化状态分工

- Markdown 是正文和资料的可读来源。
- SQLite 或等价存储保存章节修订、正典、任务、审查、版本和索引元数据。
- 普通笔记不会自动升级为正典。
- 文件路径不是长期身份；移动或重命名不能改变资料身份。

### 版本绑定

生成、审查、提案和恢复都必须绑定项目、章节修订、契约修订、工作区版本和上下文指纹。输入变化后旧结果只能标记 stale，不能继续应用。

### 失败真实可见

任务必须区分 queued、running、succeeded、failed、canceled、outcome_unknown 和 stale。超时、取消、Provider 不可用、无效输出和未知结果不得显示为成功，也不得未经确认自动重试。

### 先做窄闭环

每个里程碑只解决一个可验收的垂直闭环。禁止同时重写存储、UI、Provider、桌面壳和插件系统。

## 3. 第一版范围

### 必须交付

1. 项目创建、打开和故事骨架向导。
2. Markdown 资料和章节编辑、预览、搜索、标签、链接与附件。
3. 章节修订、章节契约、脏状态、冲突保护和保存恢复。
4. 人物、组织、地点、事实、关系和伏笔等正典对象。
5. 统一的实体选择、来源引用、关系图和基础 Story Test/诊断。
6. Story Commit、差异查看、检查点、备份和非破坏性恢复。
7. 模型设置、连接测试、脱敏和明确的离线模式。
8. Agent 辅助叙事：读取章节 → 必要时询问故事走向 → 在对话中生成正文 → 作者按授权模式确认是否写入章节正典。
9. 一个可独立运行的 Web 版本，支持本地写作和受控导出。

### 后置范围

- Tauri 桌面安装包和跨平台发布矩阵。
- 受控多 Agent 叙事运行。
- 多人协作、账号、订阅、云端项目和同步。
- 自动训练作者风格、全书自动连写和模型市场。
- 视频分镜或本地视频生成工作流。

后置能力可以保留接口设计，但不能阻塞第一版写作闭环。

## 4. 总体架构

```text
Web UI
  ↓ 稳定的应用 API
Application services
  ↓ 明确的 domain contracts
Story domain ── Storage ports ── SQLite / files
            ├─ Provider ports ── local / OpenAI-compatible / fake
            ├─ Index ports ───── lexical first, vector optional
            └─ Job ports ─────── durable queue and event log
```

### 后端边界

后端先采用一个进程、一个应用服务、一个项目上下文。领域服务不读取模块级可变全局；HTTP、CLI 和未来桌面桥接只是适配器。

在当前重建分支中，下面是逻辑边界，不要求复制成远端同名目录。第一版物理实现继续
挂在当前 `backend/` 和 `frontend/` 下：

```text
backend/
  main.py       # 当前唯一 FastAPI/runtime 入口
  story_state.py # 当前故事状态权威实现，按版本逐步拆分
  services/     # 应用服务、正典、章节、AI、任务和版本边界
  storage/      # 需要时从当前 SQLite/文件服务增量抽出
  routes/       # 在现有 app 内拆分 HTTP facade，不复制业务规则
frontend/
  index.html    # 当前唯一 UI 入口
  app.js        # 当前兼容层，逐步抽出工作区/文档/故事模块
  story-*.js    # 在现有工作区中增量增加故事能力
```

远端 `storyos/`、`storyos_legacy/` 目录只作为缺失能力和契约参考，不作为当前重建的
物理基线。目录只是边界提示，不提前拆成几十个包。每增加一个模块，必须说明它拥有
的状态、输入、输出和测试，且必须由当前 `backend.main:app` 和 `/` 工作区加载。

### 存储分层

项目最小状态包括：

| 层 | 内容 | 可否被模型直接写入 |
| --- | --- | --- |
| 文档 | Markdown 正文、资料、附件 | 否 |
| 故事状态 | 章节、契约、实体、事实、关系、伏笔 | 否 |
| 工作流 | 方向、结构化变更、提案、任务事件 | Agent 只能在会话授权边界内执行受控变更；章节正文通过授权写入，不能静默落盘 |
| 历史 | commit、diff、checkpoint、backup manifest | 否 |
| 设置 | 应用/vault 全局的非敏感 Provider/RAG 配置 | 由作者保存 |
| 凭据 | API Key、主密钥、会话密钥 | 不进入正文数据库和备份 |

### 宿主策略

先交付 Web。桌面版本复用同一应用 API 和引擎，等 Web 的项目隔离、任务恢复和备份契约稳定后再接入 Tauri。不能为了提前支持桌面而维护第二套业务逻辑。

### 现有工作区现状

当前仓库已经复制 现有底座的运行底座，第一阶段只承诺以下现有能力：

| 现有组件 | 继续复用 | StoryIDE 改造方向 |
| --- | --- | --- |
| `backend/main.py` | FastAPI 路由、认证、静态文件、分享和主题入口 | 保留为 transport shell；拆出 app factory、项目上下文和路由模块，禁止继续扩大单文件 |
| `backend/utils.py` | Markdown 读写、路径安全、附件、文件夹、导出辅助 | 收拢为 `NoteService` 与 `FileRepository`，保留原子写入和路径校验 |
| `backend/note_index.py` | 标签、链接、反向链接、基础搜索和图谱数据 | 收拢为项目级 `IndexService`；索引只能是派生物，不能成为正典来源 |
| `backend/plugins.py` | 插件包发现、Hook 分发和 HTTP 代理 | 插件在独立子进程中运行；正文经宿主 RPC 传递，权限清单决定读/写/网络（见 `docs/PLUGINS.md`） |
| `backend/share.py` / `export.py` / `themes.py` | 分享、导出、主题 | 继续作为 现有底座 能力，增加 StoryIDE 数据脱敏边界 |
| `frontend/index.html` + `frontend/app.js` | Markdown 编辑、预览、搜索、标签、反向链接、媒体、主题、国际化 | 不再复制第二个编辑器；逐步抽出工作区、文档、保存和检索模块 |
| `frontend/vendor` 与 PWA 资源 | 无 CDN 的浏览器运行和缓存机制 | 继续复用，StoryIDE 新资源进入同一构建和版本缓存链 |
| 远端 `storyos/`、`storyos_legacy/` 能力 | 当前底座中不存在的功能清单 | 按 [`0.2.2 → 0.3.0 重建版直接迭代计划`](superpowers/plans/2026-09-08-rebuild-roadmap-0.2.2-0.3.0.md) 增量落到 `backend/` 和当前前端，不原样拷贝目录 |

现有底座的 `/` 是唯一 UI 入口。不能把 StoryIDE 再挂成 `/story` 第二个产品，也不能保留现有工作台、StoryIDE 工作台两套状态树。

### 基座上的目标分层

```text
现有前端壳
  ├─ existing note editor / search / media / sharing
  ├─ WorkspaceDocumentStore
  ├─ ChapterDocumentAdapter
  └─ ContextInspector + TaskDock
          ↓ one stable API client
现有传输层
  ├─ NoteService / MaterialService / IndexService / PluginService
  └─ StoryIDE ProjectContext
          ↓ domain contracts
当前 backend 内的 Story domain services
  ├─ chapters / revisions / contracts
  ├─ canon / relations / threads
  ├─ jobs / provider / Agent orchestration
  └─ commits / audit / backup / restore
```

当前底座负责“文件和网页应用体验”，其中的 Story domain services 负责“故事状态和作者确认事务”；两者只能通过明确的 DTO、revision 和 project context 连接，不新起第二套运行时。

## 4.1 基座改造蓝图

### 后端：保留路由能力，替换全局状态

第一阶段不重写 现有底座的所有 endpoint，而是在其边界上做可测试的拆分：

1. 新增 `backend/project_context.py`，持有当前项目的 notes root、`.storyide/` 数据根、配置、索引、插件和 worker。
2. 新增 `backend/services/notes.py`、`materials.py`、`index.py`、`plugins.py`，把 `utils.py` 和旧模块的函数包成窄服务；先保持 API 兼容，再逐步迁移路由。
3. `backend/app_factory.py` 创建独立 FastAPI 实例；请求从 `request.app.state.project_context` 取依赖，禁止用环境变量重配已运行的 app。
4. 将 `backend/main.py` 拆成 `auth_routes.py`、`note_routes.py`、`media_routes.py`、`share_routes.py`、`system_routes.py` 和 `story_routes.py`；原 endpoint 行为先由 contract tests 固定。
5. 在当前 FastAPI app 内新增 Story API facade，只负责将 HTTP DTO 映射到领域用例；领域层不依赖 FastAPI、Request 或前端字段名。
6. worker、索引预热、插件 startup/shutdown 都由项目 lifespan 管理；不同项目不得共享线程、缓存或任务租约。

后端迁移顺序是：`app factory → ProjectContext → NoteService → Story API facade → 路由拆分`。不要先改数据库或先接 Provider。

### 前端：在原编辑器上增量抽离，不建立第二套 SPA

现有底座当前的 `frontend/app.js` 是大 Alpine store。它先作为兼容层保留，按以下顺序抽离：

| 新模块 | 责任 | 来源/复用 |
| --- | --- | --- |
| `frontend/workspace-documents.js` | 文档 ID、标签、active/dirty/view state 和关闭确认 | 从现有 note 导航状态抽离 |
| `frontend/document-adapters.js` | `NoteDocumentAdapter`、`ChapterDocumentAdapter`、`MediaDocumentAdapter` | 共享同一编辑/预览组件，不复制 textarea 和 Markdown 渲染 |
| `frontend/workspace-shell.js` | 顶栏、左侧可折叠资源栏、中心文档区、右侧可折叠上下文栏 | 复用 现有底座的导航、主题、编辑器和 PWA 壳 |
| `frontend/story-api.js` | `/api/v1` 的 typed request、错误和 revision 处理 | 新增；不让 app.js 拼接 StoryOS 响应 |
| `frontend/context-inspector.js` | 当前文档上下文、实体、关系、来源、诊断和提案 | 新增右侧折叠栏 |
| `frontend/task-dock.js` | 任务、输出、问题、版本和导出状态 | 新增底部 Dock，避免右栏无限变长 |
| `frontend/agent-story-workflow.js` | Agent 方向问题、候选、草稿和提案投影 | 复用当前会话，不再做独立导演页面 |
| `frontend/editor-session.js` | 保存序列、revision、冲突和崩溃恢复 | 从 现有底座 保存逻辑抽离并扩展到章节 |

`frontend/app.js` 最终只保留启动、依赖注入和兼容桥接；新功能不得继续直接往其中增加跨领域状态。

### 文档统一模型

所有可打开内容都使用统一 descriptor：

```text
surface:overview
chapter:<chapter_id>
note:<relative_path>
entity:<entity_id>
graph:knowledge
control:history
  agent:<session_id>
```

章节不是第二种编辑器，而是带 StoryOS revision adapter 的 Markdown 文档。普通笔记不因被章节引用就自动进入正典；实体和关系必须由作者确认。

## 4.2 现有工作区与左右折叠栏布局决策

结论：**UI 直接沿用 现有底座的基座；只增加左右两个可折叠栏，不再另起一套 StoryIDE、Obsidian 或 IDE 视觉系统。**

左栏承载资源和导航，右栏承载当前文档上下文；中央始终是 现有工作区风格的文档区、编辑器和预览区。两栏是同级能力，都能隐藏，右栏也不承担所有工作流。默认写作状态可以保留左栏、关闭右栏，让正文获得最大空间。

```text
┌ topbar: project / search / save / toggle left / toggle right ┐
├ left resource rail ┬ center 现有底座 documents ┬ right context rail ┤
│     collapsible     │       editor / preview          │    collapsible    │
│                     │                                │  <details> groups │
└─────────────────────┴────────────────────────────────┴───────────────────┘
                         bottom Task Dock (optional)
```

### 桌面行为

- 左侧资源栏保留为主导航，默认打开；内容、章节、资料、标签和搜索结果都沿用 现有底座的资源组织方式。
- 中间文档区始终保留最小可写宽度；右栏打开时使用约 300–340px，关闭时完全释放给正文。
- 顶栏同时提供左栏和右栏的开关；实体、诊断、提案或 Agent 动作需要上下文时可以打开右栏，但不能强制跳页。
- 右栏使用原生 `<details>/<summary>` 分组：当前文档、来源/实体、关系与伏笔、连续性问题、正典变更。章节写入授权直接在 Agent 对话中完成。每组独立展开状态。
- 任务、运行输出、问题列表、版本操作和备份放到底部 Task Dock；Dock 可收起、可切换 tab，不与右栏争夺垂直空间。
- 专注模式同时隐藏左栏、右栏和 Dock，但不改变 active document 或编辑内容。

### 不继承旧的 UI 概念

- 不再实现旧的 UI 概念图、独立视觉 token 系统、第二套导航、第二个工作台或 `/story` 页面。
- 现有底座的 HTML、Alpine 状态、CSS、Markdown 渲染、主题、PWA 和现有交互是默认基线；StoryIDE 只在确有功能需要时新增小范围样式和组件。
- 新组件必须能嵌入中央文档区、左右折叠栏或底部 Task Dock；不能通过另起 SPA、另起编辑器或全局浮层绕开基座。
- 旧的 Obsidian/IDE 风格设计文档和概念图已从规划库移出，后续实现只以本节为 UI 约束。

### 窄窗口行为

- 低于约 960px 时，左栏和右栏变为临时 drawer，不再把三个栏纵向堆成长页面。
- 同一时间只允许一个 drawer 打开；打开右栏时左栏自动关闭。
- drawer 打开时显示 scrim，Escape 或点击 scrim 关闭；焦点限制在当前 drawer 内。
- 中心编辑器保持可写，切换资源或检查器不会丢失草稿。

### 状态和可访问性

- `leftOpen`、`rightOpen`、`focusMode`、`inspectorSections` 和 `dockTab` 是独立状态，按窗口持久化，不把正文写进 localStorage。
- 所有折叠按钮有 `aria-expanded` 和 `aria-controls`；状态不能只用颜色表达。
- 右栏的打开原因和任务状态进入统一 live region，但轮询不能重复朗读整个面板。
- reduced-motion、reduced-transparency、高对比度和键盘导航必须在 M1 就纳入验收。

## 5. 核心用户流程

### 5.1 建立故事

```text
新建项目 → 选择轻量模板 → 故事种子 → 核心人物 → 世界锚点
→ 关系 → 首章契约 → 创建首章草稿
```

向导支持保存、继续和跳过；不要求模型配置，不自动生成长文本。完成条件是项目标题、故事种子、至少一个人物、首章标题和首章目标。

### 5.2 日常写作

作者打开章节或资料，在同一个文档区编辑；保存时携带期望修订号。冲突时保留本地草稿并显示差异，不能覆盖服务器的新版本。

### 5.3 故事设定与图谱

实体和关系必须可追溯到来源章节或资料。确定性检查先于模型分析；模型分析仍只能产生带证据的候选。经 Agent 工具授权的结构化变更直接写入正典并生成 Story Commit，非正典方向和大纲才保留为候选。图谱同时服务于浏览、关系变化、伏笔触达和诊断，不成为另一个孤立的数据系统。

### 5.4 Agent 辅助叙事

```text
读取当前章节和故事上下文 → Agent 生成一个走向问题和 2–4 个选项
→ 作者选择或自由回答 → Agent 继续生成方向/大纲/正文
→ 作者在对话内按授权模式确认 `write_chapter` → 生成章节 revision 和 Story Commit
```

每一步都可取消、重试、恢复和查看输入快照。章节和结构化正典写入都会创建 Story Commit；Story Control 只负责查看差异、历史和恢复，旧提案 API 继续兼容。

### 5.5 版本与恢复

Story Commit 记录正文、契约、正典和相关提案的完整状态。恢复创建新的历史节点，不删除后续历史；恢复前的未提交正文进入受控恢复区。ZIP 备份恢复到新目录时，原项目保持不变。

## 6. 分阶段路线

### M0：干净基础与开发契约

目标：建立不会继续长成全局状态泥潭的最小骨架。

- 确定 Python、SQLite、Web UI 和测试工具链。
- 定义 `ProjectContext`、应用服务、存储端口和错误码。
- 实现单项目创建、健康检查、数据库迁移和最小 HTTP API。
- 建立 fake Provider、测试数据目录和最小 CI 命令。
- 明确所有运行时状态的所有者，不允许模块级项目配置。

退出条件：两个项目可在同一进程同时打开，所有请求和数据库读写都能证明隔离；无正文和 AI 功能也不影响测试。

### M1：写作垂直切片

目标：作者可以创建项目、建立首章、编辑 Markdown 并可靠保存。

- 故事骨架向导。
- 文档树、章节和资料文档。
- 编辑/预览、搜索、标签、链接和附件。
- 章节修订、期望版本、脏状态和冲突保护。
- 最小导入导出，不做批量智能迁移。

退出条件：新项目从创建到保存三章正文可完成；刷新、重开、并发保存和冲突场景不丢稿。

### M2：故事状态与设定工作区

目标：把人物、设定和关系变成可查询、可引用、可审查的结构化状态。

- 统一实体模型和类型词表。
- 关系、事实、别名、来源和时间有效性。
- 通用实体选择器和关联查询。
- 图谱基础视图、章节触达和确定性关系规则。
- AI 关系分析只创建候选，不直接写正典。

退出条件：从正文或资料可以引用实体；关系变化有来源；未配置模型仍能完成全部手动设定流程。

### M3：Story Control 与恢复

目标：任何重要修改都可查看、提交、撤销和恢复。

- Story Commit、ChangeSet、Diff 和 checkpoint。
- 正文、契约、正典和提案的完整快照。
- 原子提交、幂等操作和恢复预览。
- ZIP 备份、校验清单、恢复到新目录。
- 任务和本地恢复缓冲的生命周期。

退出条件：恢复早期状态不会残留后续正典；失败恢复不会留下混合状态；备份不含凭据。

### M4：搜索、图谱和语义编辑基础

目标：作者能在长篇项目中快速理解“定义、引用、变化和问题”。

- 统一 `SearchHit` 和来源信息。
- 资料链接与正典关系使用同一展示模型但保持来源类型区分。
- 词法检索优先；向量和重排作为可插拔增强。
- Symbol Model、解析状态、引用导航和基础诊断。
- 图谱洞察：证据覆盖、关系变化、未触达伏笔和冲突提示。

退出条件：搜索、跳转、图谱和诊断都携带项目与版本指纹；未配置向量模型时核心功能完整可用。

### M5：Agent 辅助叙事（基础闭环已完成）

目标：完成作者可控的生成闭环，而不是做自动连写系统。

- Agent 根据当前章节生成故事走向问题；历史静态卡组 API 仅作为兼容数据保留，不再进入默认模型工具集。
- AI 设定候选：人物、世界、关系和事实进入 staged candidate，作者确认后才写入 Story 状态。
- 分层上下文：全书地图、情节线/伏笔账本、章节记忆、实体状态和原文证据。
- 方向、大纲、正文、审计任务的类型化输入输出；所有非正典结果显式标记为候选。
- durable jobs、事件回放、取消、重试和 unknown outcome。
- stale 检测、证据引用、候选应用和服务器端提交门槛。

退出条件：无模型时手写流程完整；Provider 失败、超时、取消、无效 JSON、断线和章节变化都能真实恢复；AI 不能越过作者确认。

### M6：Web Beta 与发布基础（Web 核心已完成）

目标：让作者可以长时间使用和恢复项目。

- Web 单项目运行、认证和受控项目目录。
- Docker 镜像、持久卷、健康检查和宿主端口 smoke。
- 性能基线：冷启动、保存、切换文档、搜索、备份。
- 三章原创中文写作循环和故障矩阵。
- Markdown/HTML 小说交付、全书预检、章节顺序和 delivery manifest。
- 用户指南、迁移说明、备份说明和发布清单。

退出条件：Web 运行时的启动/恢复/导出流程可复现；Docker daemon、真实 Provider 和
Tauri 原生发布另按环境证据验收，没有把单元测试绿灯冒充真实运行时验收。

### M7：桌面与长期路线

目标：在 Web 契约稳定后提供桌面宿主和高级协作能力。

- Tauri 宿主、固定 IPC 白名单、内置引擎和原生文件对话框。
- Windows、macOS、Linux 安装包和未签名/已签名状态分开记录。
- 受控多 Agent 运行分支和选择性应用。
- 用户模式、独立服务端、账号和云端项目。

退出条件：桌面不复制领域逻辑、不改变任务状态语义；平台或凭据环境缺失时明确标为未验证。

## 7. AI 与 Agent 的版本边界

### 0.x：单 Agent 任务运行

单个 Agent 可以调用多个类型化任务，但所有任务共享一个服务器端会话、一个输入指纹和一套作者授权门槛。故事方向通过 `ask_story_direction` 进入可恢复的问题交互，不再依赖固定卡组或独立 Director 表面。

### 之后：受控多 Agent

多 Agent 只有在单 Agent 的任务协议、证据、成本、取消和恢复稳定后进入独立版本。Agent 只能在沙盒运行分支中产生 ChangeSet，不能直接写主分支。

### 明确不做

不做没有预算上限的全书自动运行、不做隐藏的 Agent 记忆、不做自动接受提案、不做把模型输出伪装成确定性正典。

## 8. 设置、密钥和运行方式

- 非敏感模型与 RAG 配置按应用/vault 全局保存；RAG 的笔记、结构化故事数据和检索结果仍按项目隔离。
- API Key 使用独立 secret slot；优先系统密钥库，其次明确的会话内存或环境注入。
- 空 Key 表示保留；显式清除才删除。
- GET 接口只返回配置状态和掩码，不回显密钥。
- 密钥不进入 SQLite 正文、版本快照、ZIP 备份、浏览器持久存储或日志。
- 离线模式下，编辑、搜索、图谱、规则检查、版本和备份仍可使用。

## 9. 质量门槛

每个实施包固定遵循：

1. 先写 focused RED test。
2. 运行并记录失败。
3. 实现最小改动。
4. 运行 focused GREEN，再运行相关回归。
5. 手工检查用户流程和错误状态。
6. 更新本文件的里程碑状态和已知限制。

发布前必须覆盖：

- 项目 A/B 并存及跨请求隔离。
- 章节保存冲突和崩溃恢复。
- AI 失败、取消、未知结果和 stale 结果。
- 审查未运行、阻断问题、提案选择和原子提交。
- 完整状态恢复、损坏备份、非空目标和路径安全。
- 中文文件名、长文本、附件和大项目搜索。
- Web 与桌面（若已进入 M7）的同一 API 契约。

## 10. 明确不继承的旧路线

以下内容不再作为重建初期的硬承诺：

- 旧代码的目录和模块名称。
- 旧版本的“已完成”声明、测试数量和实现进度。
- 同时维护 Lite、V1、FastAPI、标准库和 Tauri 多套业务运行时。
- 在核心数据契约稳定前继续堆叠 UI 视觉、插件市场和平台功能。
- 为了兼容旧实现而保留无法解释的全局变量或隐式迁移。

## 11. 原始规划来源

以下文件保留为原始规划输入；如果与本文件冲突，以本文件的范围、顺序和退出条件为准：

- [V1 实施交接](superpowers/plans/2026-09-05-storyos-v1-luna-handoff.md)
- [产品优化路线图](superpowers/plans/2026-09-03-product-optimization-roadmap.md)
- [故事骨架向导](superpowers/plans/2026-09-03-story-skeleton-onboarding.md)
- [模型设置](superpowers/plans/2026-09-03-model-settings.md)
- [故事设定与关系智能](superpowers/plans/2026-09-07-story-settings-relationship-intelligence-plan.md)
- [智能关系图谱](superpowers/plans/2026-09-03-smart-relationship-graph.md)
- [Story Control 版本路线](superpowers/plans/2026-09-07-story-control-versioning-roadmap.md)
- [Agent-first 设计清理计划](superpowers/plans/2026-09-16-agent-first-design-cleanup-plan.md)
- [AI 叙事协作路线](superpowers/plans/2026-09-07-ai-narrative-collaboration-roadmap.md)
- [语义故事编辑器](superpowers/plans/2026-09-07-semantic-story-editor-next-next-version-plan.md)
- [0.2/0.3 发布路线](superpowers/plans/2026-09-07-release-roadmap-0.2.0-0.3.0.md)
- [用户模式与服务端长期路线](superpowers/plans/2026-09-07-user-mode-server-platform-long-term-roadmap.md)
- [下一阶段可靠性计划](superpowers/plans/2026-09-06-next-stage-luna-plan.md)

这些来源中的实现进度不再代表新仓库状态；它们只用于保留原始想法、约束和取舍依据。
