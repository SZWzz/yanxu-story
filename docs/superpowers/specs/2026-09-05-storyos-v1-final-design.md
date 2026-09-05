# StoryOS V1 最终立项方案

日期：2026-09-05。交付对象：项目负责人、后续实施的 5.6 Luna。

**双形态最终修订版：V1 同时交付 Docker 网页服务与 Release 完整跨平台 App。** 用户自行选择安装形态，两者共用工作台、业务引擎和数据格式。部署、桌面生命周期和发布验收见 [双形态交付规格](2026-09-05-storyos-distribution.md)，与本文共同作为实施基线。

本文是本次调研后的推荐决策基线，不表示功能已经实现。用户提供的两份历史文档作为产品输入；其中面向 Hermes 的执行约束、旧环境路径和历史完成声明不作为本轮指令。实施拆分见 [Luna 实施交接](../plans/2026-09-05-storyos-v1-luna-handoff.md)，代码证据见 [调研记录](../../research/storyos-v1/findings.md)。

## 1. 最终建议

正式启动 StoryOS，在现有仓库逐步演进。产品面向中文长篇作者，核心交付是：**作者能持续写作，系统能给出有来源的连续性问题，作者能安全确认故事状态并恢复历史版本。**

保留 Lite 的故事骨架、章节契约、三张候选卡、作者确认、局部图谱。正式版采用共享 React/TypeScript 工作台、Python/FastAPI 模块化单体、每书 SQLite 数据库和可恢复 AI 任务；提供 Docker 同源网页服务，以及 Tauri 2 内置 Python 引擎的独立跨平台 App。借鉴 denova 的工作台与上下文可解释体验，借鉴 PlotPilot 的叙事状态和运行治理思路，独立实现 StoryOS 的领域模型。

正式版 V1 定义为“可连续用于真实作品的单人自部署/桌面产品”。Docker 覆盖 Linux amd64/arm64；App 覆盖 Windows x64、macOS Apple Silicon/Intel、Linux x64，验收系统与包格式见交付规格。V1.1 再做受控批量修订和备用剧情线；V2 才评估剧情推演和工作室协作。

### 三条路线的取舍

| 路线 | 好处 | 代价 | 决策 |
|---|---|---|---|
| 继续零依赖 Lite | 上手快，现有功能最容易保留 | 手写 API、单文件前端、文件事务和任务恢复会不断堆积复杂度 | 保留为迁移前基线，不作为长期架构 |
| 在 Lite 领域闭环上演进 | 保住已验证交互，逐片替换，数据契约由自己掌握 | 要完成存储迁移和新工作台 | **采用** |
| 直接 fork denova 或 PlotPilot 为主产品 | 快速获得大量现成功能 | Go 或复杂 Python 内核迁移、产品方向偏移、PlotPilot 授权限制 | 不采用；作为研究参考 |

### 立项成功条件

1. 一个作者能完成旧稿导入、连续写三章、审查、确认设定、导出恢复的完整循环。
2. 没有“审核旧稿、提交新稿”“自动把模型猜测当正典”“恢复过程丢正文”的路径。
3. 3—5 位设计伙伴连续使用 4 周，至少 3 位完成三个章节循环，并能指出有效发现与误报。
4. 任何“更聪明”的功能，都能解释其证据、适用范围和不确定性。

上述是建议验收目标，不是已验证的市场需求或现有性能。

## 2. 本次调研结论

研究范围锁定用户指定的两个 fork，而非拿上游最新功能混写。抽样阅读源码和测试，不等同于完整安全审计或运行验收。

| 项目 | 本次 commit | 核心构成 | 最值得借鉴 |
|---|---|---|---|
| SZWzz/denova | `19576bc435d3813cceaf1140a37a31ac0bb6f181`，2026-06-30 | README 产品名 Nova；Go/Hertz/Eino、React、go-git | 写作桌面、多标签、引用/选区注入、上下文来源记录、版本差异、运行可观测性 |
| SZWzz/PlotPilot | `1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0`，2026-06-09 | Python/FastAPI、Vue、SQLite、剧情运行管线、Tauri | 分层上下文预算、统一模型调用、章后状态处理、检查点、故事线与伏笔 |

### denova：吸收体验和运行记录，不移植通用 Agent 平台

- `internal/agent/chat_context.go` 对文件引用、资料引用、选区和样式规则分别处理。StoryOS 应展示“本次使用了哪些设定和片段、哪些因预算未包含”。
- `internal/book/versions/create.go` 提供版本、差异与来源。StoryOS 应区分自动保存、候选采用和作者确认，不能用同一个“保存”按钮混淆。
- `internal/agent/checkpoint_store.go` 持久化 Agent 检查点；其中使用直接文件写入。可借鉴检查点概念，不能由此推断已经具备断电原子性。
- `internal/agent/post_run_verifier.go` 有工具写入后的验证机制。StoryOS 要把输出校验和最终写入校验放到服务端。
- 不引入游戏模式、图片生成、自动化平台、Shell 工具、可任意写文件的 Agent 和可配置子 Agent 市场。

证据：[上下文实现](https://github.com/SZWzz/denova/blob/19576bc435d3813cceaf1140a37a31ac0bb6f181/internal/agent/chat_context.go)、[版本服务](https://github.com/SZWzz/denova/blob/19576bc435d3813cceaf1140a37a31ac0bb6f181/internal/book/versions/create.go)、[检查点](https://github.com/SZWzz/denova/blob/19576bc435d3813cceaf1140a37a31ac0bb6f181/internal/agent/checkpoint_store.go)、[执行后验证](https://github.com/SZWzz/denova/blob/19576bc435d3813cceaf1140a37a31ac0bb6f181/internal/agent/post_run_verifier.go)。

### PlotPilot：吸收领域边界，控制系统规模

- `application/engine/services/context_budget_policy.py` 将上下文按槽位、优先级和预算处理。StoryOS 应保留预算与删减记录，但硬性契约不能静默截断；装不下时应停止请求。
- `application/ai_invocation/gateway.py` 集中处理规格、变量、Prompt 快照、尝试和采纳。StoryOS 采用一个调用入口，V1 始终由作者确认写作和正典结果，不复制其自动采纳策略。
- `application/checkpoint/services/unified_checkpoint_service.py` 覆盖检查点和分支相关状态。StoryOS 必须把正文、正典、契约、知识和伏笔一起版本化。
- 抽样 POV 测试围绕 `hidden_profile/reveal_chapter`。这证明有披露时点过滤，但不足以证明所有上下文通道都实现了逐角色知识隔离。StoryOS 的知识状态不能仅用一个全局“第几章揭密”。
- 不引入十步自动连写管线、复杂 DDD 分层、运行守护进程群、多向量后端、评分驱动自动重写和完整 DAG 编辑器。

证据：[预算策略](https://github.com/SZWzz/PlotPilot/blob/1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0/application/engine/services/context_budget_policy.py)、[调用网关](https://github.com/SZWzz/PlotPilot/blob/1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0/application/ai_invocation/gateway.py)、[检查点服务](https://github.com/SZWzz/PlotPilot/blob/1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0/application/checkpoint/services/unified_checkpoint_service.py)、[POV 测试](https://github.com/SZWzz/PlotPilot/blob/1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0/tests/unit/application/services/test_context_builder_pov_firewall.py)。

### 代码复用边界

denova 的固定版本 LICENSE 是 Apache-2.0；PlotPilot 的固定版本 LICENSE 是 Apache-2.0 加 Commons Clause，含销售限制。无论许可证允许范围如何，本项目均不复制两个参考项目的源码、原始提示词包、Skill 内容或资源，也不把其服务作为产品必需依赖。这里只据仓库条款记录研究来源，不推断 fork 拥有额外授权。

**项目负责人已确认的正式决策：StoryOS 不复用 denova 或 PlotPilot 的源码、原始提示词包和未授权小说素材。仅复用架构思想、领域划分、任务分类和可解释的工作流经验；数据模型、Prompt、运行时、类型模板和示例内容全部由 StoryOS 自行实现或使用明确授权/原创素材。**

来源：[denova LICENSE](https://github.com/SZWzz/denova/blob/19576bc435d3813cceaf1140a37a31ac0bb6f181/LICENSE)、[PlotPilot LICENSE](https://github.com/SZWzz/PlotPilot/blob/1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0/LICENSE)。

## 3. Lite 的实际基线和迁移优先级

本地 HEAD：`34a4b97de3495ab6af99e10d0dd2bc4413830c8c`。

| 现有模块 | 已有基础 | 正式版处理 |
|---|---|---|
| `project_store.py`、`templates.py` | 文件项目、章节、可恢复故事骨架向导 | 复用向导内容及行为测试，文件读写转为导入适配器 |
| `cards.py` | 契约、候选卡、状态操作、场景草稿 | 保留产品流程，重写版本绑定与纯文本生成通道 |
| `story_index.py` | 实体、关系、bigram、局部图谱、伏笔洞察 | 拆成正典、检索、图谱查询，升级稳定 ID 和增量索引 |
| `auditor.py` | 规则、LLM 审查、豁免 | 保留规则意图；重新定义证据、知识、严重程度和审核版本 |
| `commits.py` | 目录快照、恢复、ZIP | 作为旧格式读取参考；提交/恢复/备份改用数据库事务 |
| `settings.py`、`llm_client.py` | 模型设置、连接测试、结构输出校验 | 复用表单意图，取消项目间共享的全局运行配置，统一 Provider 网关 |
| `summaries.py`、`health.py`、`graph_assistant.py` | 摘要、健康检查、候选抽取与问答 | 加入版本来源和持久任务，摘要保持派生数据身份 |
| `web/app.js` | 三栏工作流和自动保存 | 按功能逐片迁移到 React；不逐行翻译大文件 |

### 已核验的优先问题

1. **审核漂移**：`server.py` 使用全局 `audits/latest.json`；提交只记录审核计数。临时项目已验证旧稿审核可用于新稿提交。
2. **整批提升事实**：`commit()` 调用全项目 `promote_facts(root)`。已验证提交第 1 章会提升来源第 99 章的 proposed 事实。
3. **事务边界不足**：单文件 `os.replace` 不等于整次读改写事务；回滚逐目录删除/复制，中途失败可能留下混合状态。
4. **生成协议冲突**：场景生成要求纯正文，共用 `run_task()` 却执行 JSON 提取。已验证正常纯正文会被解析器拒绝。
5. **知识语义不足**：`known_by` 与全局 `learned_at` 无法表达 A 已知、B 未知、C 误信；当前判断也可能在时间到达后放行不在名单中的角色。
6. **证据与规则过粗**：死亡角色被“提及”就报警；事实冲突检查主要比较正典事实之间的冲突，不能视为正文语义冲突已经完整实现。
7. **上下文不完整**：LLM 审查正文被截到 6000 字符，提示提及契约却未提供实际契约和完整相关正典。
8. **完整备份缺失**：现有 ZIP 不含候选和快照；“可读导出”不能称为“完整恢复”。
9. **搜索非增量**：每次检索重新读取章节并构建 bigram 倒排表。

本次未修改上述产品代码。环境 PATH 无 Python，bundled Python 无 pytest，未跑全量测试；完成了标准库临时项目定向核验。README 里的历史 16/16 不是本轮测试结果。

## 4. 产品范围与日常交互

### V1 必须交付

- 书架和单书工作区；新书向导可跳过、可继续。
- TXT/Markdown 章节拆分预览、旧 Lite 项目导入；导入正文不自动抽取全书。
- 分卷、章节、场景；Markdown 正文编辑、中文输入法、撤销、可靠自动保存、全文搜索。
- 章节契约：POV、目标、冲突、禁止事项、预期结束状态；不强迫每次填写所有字段。
- 1—3 张候选，默认 3 张；明确差异、后果和风险，支持采用全文或选区。
- 场景级续写、改写；结果进入候选区，作者决定是否合入。
- 人物/地点/道具/势力、事实、关系、秘密知识、伏笔；统一证据和时点。
- 局部关系图、实体定义、正文引用跳转、当前章节状态。
- 连续性审查、作者豁免、选择提案、确认章节、版本差异与恢复。
- 持久任务、取消、重试、费用记录、演示模式和无模型可用路径。
- 可读稿件导出和完整项目备份/恢复；Docker Compose 网页服务及 Windows/macOS/Linux 完整 App，含部署/安装、内置运行依赖、文件导入导出和升级恢复。

### 分阶段后续

| 阶段 | 功能 | 启动条件 |
|---|---|---|
| V1.1 | AI 叙事导演（抽卡后多方向、大纲、正文、审计）、改名/设定修改影响预览、逐项批量应用、备用剧情线、DOCX/EPUB | V1 恢复与版本测试稳定，真实作者明确需要 |
| V1.2 | 可选语义检索、事件因果图、更多故事规则、风格基线 | 关键词召回或规则集的人工评测显示瓶颈 |
| V2 | 剧情沙盘、多角色推演、工作室审批、远程工作区 | 持续使用和付费需求成立，另出专项设计 |

V1 不交付自动写整本书、自动发布、实时协作、计费系统、模型市场、图片视频、插件市场、Neo4j、Redis、Meilisearch、独立 LSP 协议服务。Story Language Service 在 V1 是进程内查询和诊断模块，先提供定义、引用、状态和诊断能力。

### 主工作流

```text
导入/建书 → 打开章节 → 写作或选候选 → 自动保存草稿
                                        ↓
                    审查 + 新事实提案 → 查看证据/修订/豁免
                                        ↓
                          勾选确认的变化 → 确认章节版本
```

保存始终不等于入正典。作者可以只写不调用 AI；正式确认需要对当前版本完成规则检查，LLM 检查可关闭但必须在报告里标注未执行。存在 error 的问题只能修复或带理由豁免，不能无记录绕过。

### 三栏工作台

- 左：章节树、分卷、设定、伏笔、搜索。
- 中：正文；契约折叠显示；候选比较用独立标签页或抽屉，不挤压正文。
- 右：人物检查器、当前上下文、局部图谱；连续性问题在底部可展开面板。
- 顶/底状态：未保存/保存中/已保存/保存冲突，模型模式，任务进度与消耗。
- 默认打开正文，图谱是辅助入口。当前章节局部图默认 2 跳、最多 100 节点；超限提示缩小范围，提供文字关系列表与键盘导航。
- 用户文案使用“检查”“确认设定”“恢复版本”，哈希、revision、lease 等只在诊断详情出现。

## 5. 技术架构及固定决策

```mermaid
flowchart TD
  UI[Tauri 内 React 写作工作台] --> IPC[Rust 类型化 IPC 桥]
  IPC --> API[共享 Python 引擎 /api/v1]
  WEB[Docker 内同一 React 工作台] --> HTTP[同源 HTTP 与 SSE]
  HTTP --> API
  API --> APP[项目 / 写作 / 正典 / 检查 / 版本用例]
  APP --> DB[(每书 SQLite 事实源)]
  APP --> JOB[持久任务执行器]
  JOB --> CTX[版本固定的上下文构建]
  CTX --> LLM[Provider 网关]
  LLM --> RESULT[候选 / 提案 / 检查报告]
  RESULT --> DB
  DB --> IDX[可重建检索与图谱投影]
  DB --> EXPORT[Markdown / JSON / 完整备份]
```

| 层 | V1 决策 | 理由和约束 |
|---|---|---|
| 桌面宿主 | Tauri 2 + 最小 Rust 宿主 | 本地打包 UI、窗口/原生对话框、IPC、引擎生命周期 |
| 前端 | React + TypeScript + Vite | 同一功能组件分别在浏览器或 App WebView 运行，通过 Transport 适配通信 |
| Docker | 多阶段镜像 + Compose，非 root 单进程服务 | FastAPI 同源托管构建资源、HTTP/SSE，/data 持久化，单用户认证 |
| 引擎打包 | PyInstaller onedir + Tauri 安装资源 | 运行时与依赖随安装包分发，用户无需 Python/Node/Rust |
| 编辑器 | CodeMirror 6，Markdown 源文档 | 优先文本无损、选区与诊断定位；富文本 Tiptap 后置，避免同时维护两种正文格式 |
| 前端状态 | TanStack Query 管 API，Zustand 管布局/本地交互 | 已保存正文和正典以 API 为准，不做第二套隐形数据库 |
| 图谱 | Cytoscape.js 一种图引擎 | 局部关系/知识过滤；V1 不再加入 React Flow |
| 后端 | Python 3.12 基线 + FastAPI + Pydantic 2 | 从 Python 业务演进；实施时锁定兼容依赖，不照搬两个参考仓库版本 |
| 数据访问 | SQLAlchemy 2 同步事务 + Alembic | 短事务；网络调用期间不持有事务或写锁 |
| 存储 | 每项目 SQLite，WAL、foreign_keys、busy_timeout、synchronous=FULL | 正文和领域变更一个事务；只允许一个应用进程管理同一本书 |
| AI 请求 | httpx 异步适配 OpenAI-compatible chat API | 单一入口，区分 text/json 输出；不要求 LangChain/LangGraph |
| 任务 | 同进程执行器 + SQLite 任务/事件记录 | 可重启恢复；不是仅用 FastAPI BackgroundTasks 存内存 |
| 搜索 | 段落切片、中文 bigram + 实体别名、BM25 排序 | 增量持久索引；以后以相同接口接入分词/向量 |
| 测试 | pytest、Vitest/Testing Library、Playwright | 核心不变量、界面行为和跨端完整循环 |

SQLite WAL 仍只有一个写者，且不能放到跨机器访问的网络文件系统。Docker 部署在 NAS 时，应让服务和数据库都在 NAS 本机文件系统，浏览器访问受认证服务，不能让 Windows 直接共享打开 SMB 中的数据库。依据：[SQLite WAL](https://www.sqlite.org/wal.html)。持久任务的状态与恢复由本项目定义，不假定框架后台回调自带持久性；参见 [FastAPI Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/)。

### 为什么改变原“SQLite 仅索引”的方案

正文、契约、报告和正典要么一起确认，要么一起不变。Markdown/JSON 与 SQLite 同时作为可写主库，会要求额外实现跨文件事务、恢复日志和冲突仲裁，超出小团队 V1 的合理复杂度。

最终规定：**SQLite 是唯一权威源；Markdown/JSON 是导出、镜像或显式导入材料。**这修订了 Lite 的文件事实源设想，但保留本地、自有数据、可读格式和无平台锁定的目的。

- 自动生成的 Markdown 镜像只读使用，可随时重建；投影失败不回滚已经成功的数据库保存，界面显示镜像待更新。
- 用户在外部修改镜像后，通过“导入外部修改”预览差异；检查导出基准 revision，冲突必须人工合并，不自动覆盖数据库。
- V1 不承诺 Obsidian/Git 实时双向同步；支持显式导入导出。
- 数据库必须能导出为带 schema_version 的完整语义 JSON，再在空项目导入并核验一致性。

### 建议目录

```text
server.py                     # 迁移期旧入口，切换后仅兼容启动参数
storyos/                      # 旧模块留作迁移参考，逐个退役
storyos_v1/
  app.py / config.py / errors.py
  api/                        # 请求校验、路由、错误映射
  projects/                   # 项目、导入、迁移
  manuscript/                 # 章节、场景、revision、锚点
  canon/                      # 实体、事实、知识、提案、提交
  writing/                    # 契约、候选、采用
  context/                    # 检索、可见性、预算、来源
  diagnostics/                # 规则、报告、豁免
  versions/                   # checkpoint、恢复、导出
  ai/                         # Provider、任务规格、usage
  jobs/                       # 领取、租约、事件、恢复
  storage/                    # 数据库、迁移、事务
frontend/src-tauri/            # Rust 宿主、IPC、权限、安装配置
packaging/                    # 各系统 Python 冻结规格和资源清单
Dockerfile / compose.yaml     # 网页服务镜像与持久卷部署
frontend/src/
  app/ shared/ features/      # features 对应工作台功能
tests/v1/ unit/integration/e2e
```

每个业务模块只按需要增加 `schemas.py`、`service.py`、`repository.py`；不一次生成空目录和多层抽象。领域代码不依赖 HTTP 请求或组件状态。自动化任务没有通用文件写入/Shell 权限。

## 6. 数据契约与不可变版本

### 关键表与约束

| 对象 | 核心字段/不变量 |
|---|---|
| Project | UUID、schema_version、head_commit_id、workspace_revision 单调递增 |
| Chapter | 稳定 UUID、legacy_id、volume_id、display_order、current_revision_id；标题/序号不是主键 |
| ChapterRevision | UUID、chapter_id、完整 Markdown、body_sha256、created_at；不可变 |
| Scene | UUID、chapter_revision_id、POV、source_span；正文改变后重新定位/标 stale |
| ContractRevision | UUID、chapter_id、POV、目标/禁止事项等 JSON、contract_sha256；不可变 |
| Entity | UUID、类型、显示名、别名；同名不自动合并 |
| Fact / Relation | 稳定 ID、revision、实体 ID、值/关系类型、生效锚点、失效锚点、来源、状态 |
| KnowledgeAssertion | character_id、fact_id、known/believed/denied/unknown、获知/失效锚点、来源；不使用全局 known_by 推断全员已知 |
| PlotThread | open/advanced/resolved/abandoned、首次/最近推进/预期回收锚点、来源、解决证据 |
| Proposal | 类型、payload、base_commit_id、input_revision、source_refs、pending/accepted/rejected/stale；单独审批 |
| CandidateBatch / Candidate | 固定输入版本、variation_axis、正文/走向、后果风险、来源、操作历史 |
| AuditReport / Finding | input_fingerprint、规则/Prompt 版本、检查覆盖、证据锚点、严重度、置信信息 |
| Waiver | finding 指纹、规则版本、范围、原因、作者决定、适用 revision |
| CanonCommit | parent_commit_id、确认正文/契约 revision、audit_id、选中 proposal_ids、状态快照 ID |
| Checkpoint | project_state JSON、引用的 immutable revisions、用途；不删除历史 |
| Job / JobEvent / ModelCall | 输入指纹、attempt、状态、lease、进度、错误、用量/成本、事件序号 |

UUID 用于身份，排序字段用于目录。V1 允许新增/移动未确认草稿；已确认章节的目录重排暂不开放，避免改变历史时点。时点使用 `(chapter_id, scene_id, offset)` 并在 checkpoint 中保存顺序映射。故事内部时间另存 `story_time`，不能把倒叙当章节时序错误。仅有章节粒度的旧记录保留粒度，不伪造精确场景。

正文统一 UTF-8/LF；`body_sha256` 对规范化后 Markdown 字节计算，不 trim 空白、不移除标点。另保留导入原始字节哈希。API 锚点使用 Unicode code point 的 `[start,end)`；CodeMirror 的 UTF-16 位置由前端转换，必须测试 emoji、组合字符和中文。来源含 revision_id、精确引用片段与片段哈希；旧版来源不强行映射到新稿。

### 版本绑定

```text
input_fingerprint = SHA256(canonical_json({
  chapter_revision_id, body_sha256,
  contract_revision_id, contract_sha256,
  head_commit_id, canon_state_sha256,
  selected_proposal_ids_and_payload_hashes,
  rule_set_version, waiver_set_hash
}))
```

canonical_json：字段排序、UTF-8、紧凑分隔、不进行数字/文本随意转换；schema 固定数据类型。生成任务还绑定 prompt_version、provider_profile_revision、context_manifest_hash。模型原始输出永远不能替代这些服务端字段。

### 作者确认事务

1. 前端发送期望 workspace_revision、chapter_revision_id、contract_revision_id、audit_id、选中 proposal_ids 和 idempotency_key。
2. 服务端重新读取并计算输入指纹；与报告不符返回 `409 audit_stale`。报告来自其他章同样拒绝。
3. 校验 proposal 的基础版本、来源、实体引用；未勾选的提案保持 pending。勾选集改变后需重新运行覆盖该变更集的检查。
4. 校验未豁免 error 为零；LLM 被跳过不假装通过，保留规则检查覆盖和作者决定。
5. 单个事务内写入正典变更、不可变 commit/checkpoint、章节确认状态、更新 head 和 workspace_revision。
6. 事务成功后派生摘要/检索任务；失败可重试，不使正典提交失效。

保存、候选采用、确认均使用乐观并发控制。重复 idempotency_key 加相同载荷返回原结果；同 key 不同载荷返回冲突。所有更新事务检查 expected revision，两个并发编辑请求不能以最后写入者覆盖前一个；V1 桌面单实例、单工作区窗口。

### 恢复

恢复前创建当前草稿 checkpoint；恢复是新的一次 commit，parent 指向恢复前的 head，`restored_from` 指向目标，不删除或改写旧 commit。一个数据库事务恢复正文指针、契约、实体/事实/关系、知识、伏笔与豁免，并把 head 指向新的恢复 commit；workspace_revision 继续递增。运行任务在应用时检查旧版本并进入 stale，不能重新写回旧状态。索引/摘要可重建；恢复不回滚费用账本、模型设置和密钥。

## 7. AI 与知识边界

### 一个网关、六种任务

`plan`、`draft`、`rewrite`、`extract`、`audit`、`summary` 统一走 Provider。`draft/rewrite` 返回 text，其余返回受 Pydantic 校验的 JSON。配置 profile 包含 endpoint、model、auth_mode、上下文上限、输出上限、价格表和 capabilities；不预置会过期的模型名。

V1 支持 OpenAI-compatible 和无鉴权本地兼容端点。是否演示模式由显式配置/有效端点决定，不能仅以 API Key 是否为空判断。Claude/Gemini 原生协议后置，不把它们宣称为已兼容。

### 上下文构建顺序

1. 固定输入 revision、POV 和章节/场景时点。
2. 读取契约、当前场景、显式引用和作者规则。
3. 按角色知识、来源时点、正典版本过滤可见材料，再检索；候选草稿与未来章默认不参与历史召回。
4. 加入角色锚点、相关正典、最近章节摘要、检索到的正文片段。
5. 按预算装配并输出 ContextManifest：来源 ID、版本、选择原因、token 估算、被省略项、估算方式。

初始可配置输入预算 12k token，模型实际窗口减输出保留和安全余量后若更小则使用更小值。优先保留硬约束与当前场景，再分配角色/正典、近章摘要和历史片段。无法容纳硬约束时返回 `context_budget_exceeded`，不静默删契约。tokenizer 不可用时使用保守估算并标 estimated；最终调用仍保留上下文超限错误处理。

### 角色知识的实际定义

- `known`：角色在指定时点知道该命题；`believed`：角色相信但命题可能不真；`denied`：明确不相信；没有获知记录是 unknown，不等于世界中该事实为假。
- 作者设定视角能查看全部世界真相；场景写作视角根据 POV 过滤。检查器能查看世界真相并判断角色是否越界，但报告不自动改变知识状态。
- 未来揭露章不表示所有角色同时获知。对每位角色分别登记获知渠道和时间；传闻用 believed。
- 人物定义、关系文字、摘要、检索片段、模型缓存均需执行同一可见性规则，不能只过滤人物卡。
- 含混合可见性的摘要，不直接截断后送给写作模型：按来源切片或重建 POV 摘要；无法判断则省略并提示上下文不完整。
- 用户显式加入含秘密的正文/契约时提示这是作者输入的越界材料；V1 不宣称能自动识别自然语言里所有隐含泄密。

知识防火墙是信息管理和诊断机制，不是“保证模型绝不泄密”。验收同时测试所有已知结构化通道的隔离与人工标注的自然语言负例。

### 输出治理

提案必须包含可解析来源 ID 和当前材料中的引用片段；找不到证据的输出标为未验证，不能进入确认事务。作者手工创建设定允许来源为 `author_assertion`，附说明，不伪造正文引用。

AI 文本只进候选。采用前比对当前正文 revision，选区还校验原片段哈希；不一致显示 diff，禁止自动套到新稿。局部采用记录具体片段和新 revision。`branched` 在 V1 仅表示保留候选方案，不宣称完成项目分支；真正备用世界线属于 V1.1。

### 费用和失败

记录供应商/model、prompt 版本、input/output/cached tokens（可空）、耗时、请求/attempt ID、状态、价格表版本。缺失 usage 显示未知/估算，不能填零伪装精确。仅在有完整报价时计算金额。

任务设置 token/金额预算，调用前预留上限；未知价格只执行 token 上限，不声称硬金额限额。所有重试单独计数。429/临时 5xx 最多两次指数退避；JSON 修复最多一次；总计最多三次发送，以先到的上限为准。请求已发但响应丢失的情况标 `outcome_unknown`，不自动重试可能重复计费的调用。取消不能保证供应商停止计费。

## 8. 可恢复任务协议

```text
queued → running → succeeded
             ├→ failed
             ├→ cancelled
             ├→ interrupted
             └→ stale
```

模型已经产出但等待作者的结果属于 succeeded job + pending candidate/proposal，不能让 job 永久占用 running 租约。

- 创建任务与冻结输入同事务；API 返回 202/job_id。
- V1 每项目最多一个 AI job 运行；普通写作保存不等待 AI 网络调用。
- 执行器以事务领取 job，记录 worker_id/attempt/lease；每 5 秒心跳，30 秒租约。旧 worker 写结果需 fencing token 匹配，避免过期 worker 覆盖新尝试。
- 阶段结果先落库再发布事件：context_ready、request_started、partial、result_validated、completed。
- 服务重启时过期 running 改 interrupted。已验证的输出直接恢复展示；请求未发送可恢复运行；不确定是否已完成的外部调用要求用户选择重试。
- 取消是持久 cancel_requested，执行器检查并停止继续阶段。迟到输出可作为诊断保留，但不得自动采用或提升正典。
- SSE 是展示通道，JobEvent `(job_id, seq)` 才是事件源；重连按 Last-Event-ID 回放，前端按 seq 去重。不能依赖 WebSocket/SSE 连接存活来代表任务存活。
- 正文变更后任务可以完成，但输出标 stale，只允许查看和人工重新发起。

## 9. 连续性检查与评测

### 三级检查

| 层 | 检查内容 | 如何呈现 |
|---|---|---|
| 确定性完整性 | 引用不存在、契约 POV 无效、失效版本、明确单值属性区间重叠、非法状态转换 | error，可定位到相关记录 |
| 启发式提示 | 已死人物名字出现、秘密关键词、伏笔久未推进、别名疑似不一致 | warning/info，不能直接断言复活或泄密 |
| LLM 语义 | 当前行动与状态冲突、角色对白泄密、契约完成、动机突变 | 带正文片段/正典证据；置信度是模型自报，不是概率保证 |

单值属性需在规则表标明；人物可同时拥有两件道具，不应作为普通 subject/predicate 多值冲突。回忆、梦境、转述、谎言、不可靠叙述应纳入负例和作者有意的豁免。

长章按场景或段落块审查，保留块原始位置、重叠范围和 coverage；另做全章契约汇总。每份报告列明检查过和未覆盖的部分，禁止截前 6000 字符后标“全章完成”。

Finding 至少含 rule_id、rule_version、severity、message、source_span、canon_refs、suggestion、evidence_status。LLM 捏造引用的 finding 不进入可确认报告。

豁免需要原因，范围为当前 occurrence、当前章节 revision 或项目规则。occurrence 指纹包含规则、涉及事实 ID、来源 revision 和片段哈希；正文/规则更新后只保留仍满足适用条件的豁免。“本次忽略”不能变成永久白名单。

### Story Test 的 V1 最小形态

提供配置式规则，不允许用户运行任意代码：实体必须存在、指定单值属性不可冲突、秘密在某角色获知前不应作为其已知状态、伏笔到截止章仍未解决需提示。前两项为确定性数据校验；后两项对自然语言的判断仍可能需要启发式/LLM。编辑器入口叫“故事规则”，不做通用测试 DSL。

### 评测与发布门槛

- 建立 60 个自创/有授权的中文案例：20 知识/状态正例、20 回忆/谎言/别名等负例、10 版本/恢复案例、10 长章/跨章来源案例。
- 规则和数据不变量测试必须全部通过；LLM 评测单列，固定模型配置和 Prompt 版本。
- 语义检查内测目标 precision ≥ 0.80、recall ≥ 0.70；分别报告分母、误报和漏报，不用单一“准确率”掩盖问题。达不到目标的规则降级为实验提示，不阻断写作。
- 初始负载集：100 章、30 万汉字、500 实体；参考机器 4 核/16GB/SSD。热搜索 P95 < 500ms、本地保存 P95 < 500ms、100 节点图谱首屏 < 1s，均不含外部模型耗时。记录实际机器和结果，不当作已达成承诺。
- 长期留存评测独立于模型分数：作者愿不愿意继续写下一章，比增加评分项更重要。

## 10. 迁移、备份与运行边界

### Lite → V1 迁移

1. 在新目录建立目标项目，旧目录只读；记录源清单和 SHA-256。
2. 导入 project、正文、契约、实体/事实/关系/知识、候选、所有报告/豁免、摘要、历史快照。保留 legacy_id → UUID 映射、未知字段和原始文件副本。
3. 同名实体不静默合并；来源不明确、known_by 语义不明确、关系端点缺失进入迁移报告。未解决引用的数据保留为待确认，不伪造正典。
4. 旧快照作为 legacy checkpoint 导入：可用正文/正典可恢复；未记录的知识、豁免等历史内容明确 incomplete，不声称补出了不存在的历史。
5. `.storyos/settings.json` 不写入迁移档案或备份。设置元数据可迁移，密钥由用户重新录入或经明确选择转存本机凭证存储。
6. 核对章数、规范化正文哈希、正典数量、候选状态、历史可读性；出具 migration-report.json 后才切换。
7. 迁移幂等键由源项目标识+清单哈希决定；重复运行不新增副本。源改变则创建新一次导入预览。

### 两种导出必须分开

- **稿件导出**：Markdown/TXT + 可选设定 JSON，方便阅读和发布；不承诺历史恢复。
- **项目备份**：SQLite 一致性备份、附件、所有领域版本、候选、报告、提案、规则、迁移来源和 manifest。使用 SQLite backup API 或停写一致性快照，不复制正在写入的裸 DB 文件。
- 完整备份默认排除 API Key、运行访问令牌、凭证配置；原始模型 trace 默认不保留，若用户开启本地 trace，备份前明确其包含作品文本并提供包含选项。费用与任务元数据保留。
- 恢复到新目录后验证 manifest、数据库完整性与所有对象哈希；ZIP 路径限制在目标目录内，拒绝绝对路径、`..`、符号链接逃逸、异常解压体积。

### 本地与密钥

正式 App 的 UI 由 Tauri 本地资源加载；WebView 仅调用类型化 Rust IPC。Rust 宿主管理 Python 引擎，通过随机 loopback 端口与每次启动的随机令牌访问内部 API；令牌不提供给 WebView，不放 URL、命令行、日志或备份。引擎拒绝未认证请求，不开放 CORS；桌面权限仅授予主窗口所需命令。具体握手、事件和退出协议见双形态交付规格。Docker 模式由 FastAPI 同源托管 UI，使用独立的单用户登录会话、CSRF/Origin 校验；桌面随机令牌机制不用于网页登录。

桌面密钥默认使用本机凭证存储；无 keyring 时可选本次会话内存或环境变量，不能静默降级为项目明文。Docker 使用 secrets/环境变量，网页持久保存需服务器主密钥加密，细节见交付规格。配置 API 仅返回 has_key/masked_key，前端不读取原密钥。多项目设置通过明确参数传递，避免当前全局 root 配置串书。

没有模型仍能编辑、建设定、规则检查、确认和恢复。V1 支持 Docker/NAS 自部署和单用户访问认证；托管云平台、多用户账号/权限、同步与自动发布后置。Release App 内置引擎，无需用户配置开发环境。T00 验证 Docker 和各桌面平台的最小交付纵切，T03 在浏览器和真实 App 内交付同一编辑器，T10 分别验收部署/安装/升级/退出与数据恢复。

## 11. 实施顺序和投入控制

详见实施交接的 T00—T10，每个任务是一段可验收的垂直切片。不能先铺完全部后端再一次性做前端。

| 里程碑 | 包含任务 | 能给用户看的结果 | 粗略投入假设 |
|---|---|---|---|
| M0 双形态纵切与可靠存储 | T00—T02 | Docker 和三平台 App 启动；Lite 导入，确认/恢复测试 | 2—3 人周 |
| M1 每天能写 | T03—T04 | 网页/App 共用编辑、向导、适配导入与证据跳转 | 1—2 人周 |
| M2 AI 闭环 | T05—T07 | 可恢复生成、候选采用、知识上下文、审查和确认 | 2—3 人周 |
| M3 发布内测 | T08—T10 | 完整备份、Docker 更新、三平台安装升级与真实样本验收 | 3—4 人周 |

合计约 8—12 人周，仅作一名开发负责人加 AI 协作的粗排，不是 Luna 自动运行时长承诺。每个里程碑按验收收敛，不以“生成了多少文件”计进度。若 M2 超预算，先缩小 UI 美化、图谱布局和可选任务数，不能砍版本绑定、数据恢复和显式作者确认。

## 12. 最终范围核对

| 原始愿景 | 本方案落点 |
|---|---|
| Story IDE / Language Server | V1 定义、引用、状态、诊断；独立 LSP 协议后置 |
| 图谱驱动 | V1 局部关系与知识检查器；写作区为默认主入口 |
| 角色知识防火墙 | V1 逐角色命题状态和上下文过滤，明示语义局限 |
| 抽卡式创作 | V1 默认三张，同一输入快照，选区安全采用 |
| 正典治理 | V1 显式选中提案、审核版本一致、事务提交/恢复 |
| Story Test | V1 配置式有限规则与中文回归集 |
| Refactor / Branch / Debugger | V1.1 影响分析和备用线，V2 推演 |
| 本地与商业化 | V1 单人本地 BYOK，先验证 3—5 作者；价格/云账单另定 |

建议现在正式启动 M0。产品优势应积累在中文连续性证据、作者反馈和可靠写作流程上，避免把参考项目的功能总表直接变成第一版待办。
