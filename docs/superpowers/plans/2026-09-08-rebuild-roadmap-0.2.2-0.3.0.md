# StoryIDE 0.2.2 → 0.3.0 重建版直接迭代计划

- 日期：2026-09-08
- 执行分支：`rebuild/0.2.1`
- 远端功能基线：`origin/0.3.0`，提交 `c37ce609802f67924d87c718e00bd71a66914a46`
- 当前状态：0.2.1 品牌清理和中文化进行中；本文件负责规划后续缺失能力
- 目标：以当前笔记基座为唯一运行基线，逐版吸收远端 0.3.0 的能力，而不是恢复远端目录结构
- 详细 Spec：[`0.2.2 → 0.3.0 重建版产品与技术 Spec`](../specs/2026-09-08-rebuild-0.2.2-0.3.0-spec.md)

## 1. 执行结论

当前本地提交与远端 `origin/0.3.0` 一致，但工作区已经进入以现有笔记底座为核心的
重建状态：运行时是 `backend/`，唯一 UI 入口是 `frontend/index.html`，扩展边界是
`mcp_server/`，数据以当前项目目录和 `.storyide/` 为中心。远端的 `storyos/`、
`storyos_legacy/`、模块化前端、Tauri、完整测试和发布工程只用于盘点能力，不是要
原样搬回来的实现基线。

文件数量不能直接等同于功能数量，因此本路线图按能力边界重新盘点：

| 远端能力域 | 当前工作区 | 计划补齐版本 |
| --- | --- | --- |
| StoryOS 级运行时、SQLite 存储、迁移、统一 API | 当前 `backend` 已有运行时和 Story state，但缺少完整契约 | 0.2.2 |
| 章节、修订、章节契约、导入、正典对象 | 部分缺失 | 0.2.3 |
| 关系、事实、线程、图谱、引用和搜索 | 部分实现，缺少完整 V1 契约 | 0.2.3 |
| Provider、模型设置、密钥隔离、durable jobs | 缺失 | 0.2.4 |
| RAG、Embedding、Reranker、上下文构建 | 缺失 | 0.2.4 |
| 方向、提纲、草稿、审查、卡牌和候选 | 缺失 | 0.2.5 |
| 审计、提案、豁免、Story Commit 和服务端门禁 | 仅有简化版 | 0.2.5 |
| 完整快照、diff、备份、恢复、导出和 artifacts | 仅有笔记层能力 | 0.2.5 |
| 模块化 Web 前端、npm 构建、浏览器测试 | 当前只有精简浏览器壳 | 0.2.6 |
| Tauri、Rust、Docker、CI 和发布工程 | 缺失或不可验证 | 0.2.6 |
| Story Language Service、符号索引、导航和安全重构 | 缺失；当前只有低干扰基础 | 0.3.0 |

### 当前基座的硬边界

- 后端入口保持当前 `backend.main:app` 和现有 FastAPI 生命周期；新增能力必须接入
  现有 app factory/路由/依赖注入边界，不新起 StoryOS HTTP 进程。
- 前端入口保持当前 `frontend/index.html` + `frontend/app.js` + vendor/PWA 资源；
  故事设定、章节、导演和编辑器都在同一个 `/` 工作区内，不新增第二个 SPA。
- 数据继续落在当前项目目录和 `.storyide/`，以现有 `project_id` 隔离；任何新表或
  新索引必须能从当前底座启动、迁移、备份和恢复。
- `backend/story_state.py` 是当前故事状态的实际落点。后续可以按边界拆出模块，
  但只能逐步迁移并保持读写兼容，不能同时保留一套 `storyos/` 数据库。
- 当前 `mcp_server/`、主题、分享、导出、插件和本地化资源继续作为现有产品边界；
  新能力要复用它们的项目上下文、品牌和错误处理。

远端目录名只代表能力来源。例如远端 `storyos/canon` 的能力可以落到当前
`backend/story_state.py` 或后续 `backend/services/canon.py`，具体物理路径以当前
基座的依赖方向和运行方式为准。验收看 API、数据契约和用户流程，不看是否复制了
远端文件名。

## 2. 重建规则

1. `rebuild/0.2.1` 从当前本地工作区切出，已有未提交改动不回滚、不覆盖、不清理。
2. 远端 `origin/0.3.0` 是功能盘点和契约来源；任何能力先映射到当前 `backend/`、
   当前 SQLite 和当前 `/` 工作区，再决定是否需要新模块，不直接覆盖品牌、中文化和项目隔离改动。
3. 当前基座的运行时和数据存储只有一套。`backend/story_state.py` 在迁移完成前是
   权威实现，不把远端 `storyos/` 原样并行引入；拆分只能通过兼容适配器逐步完成。
4. 当前 `/api/*` 和 `/api/story/*` 是现有 transport 入口。需要版本化契约时，在同一
   FastAPI app 内增加 facade/alias，并复用同一 service；禁止另起 `/api/v1` 服务或
   复制业务规则。
5. 每个版本按 RED → GREEN → 回归 → 文档更新推进。先写能证明缺失能力的 focused test，再实现最小垂直切片。
6. 所有 AI 产物先进入 session、candidate、finding 或 pending proposal；作者确认前不得改正文、正典或版本头。
7. 所有章节、任务、索引、缓存、插件、备份和密钥都绑定 `project_id`；Provider 密钥不得进入 SQLite、快照、导出或日志。
8. 中文路径、中文长文本、别名、重名、CJK 检索和 IME 是每个涉及文本的版本的验收项。

## 3. 版本总表

| 版本 | 版本主题 | 主要交付 | 版本出口 |
| --- | --- | --- | --- |
| 0.2.1 | 品牌与中文化 | StoryIDE 品牌、locale、PWA/MCP 兼容和迁移说明 | 用户侧不再出现 NoteDiscovery 产品痕迹；现有项目可继续打开 |
| 0.2.2 | 基座契约与存储补齐 | 当前 `backend` 内的 ProjectContext、SQLite schema、迁移、统一 API、运行入口 | 新旧项目均可用当前底座启动、迁移、隔离和健康检查 |
| 0.2.3 | 写作与故事正典 | 章节修订/契约、实体、事实、关系、线程、导入、搜索和图谱 | 作者可完成“建项目 → 写章节 → 建设定 → 建关系 → 查引用” |
| 0.2.4 | AI、RAG 与任务 | Provider、设置/密钥、durable jobs、RAG、方向/提纲/草稿任务契约 | 无模型仍可写作；模型失败、取消、超时和未知结果真实可见 |
| 0.2.5 | 审阅、版本与恢复 | Finding、audit、proposal、commit gate、快照、diff、备份、恢复和安全应用 | 作者可审阅并提交，任意故事状态可恢复为新历史节点 |
| 0.2.6 | Web/桌面交付补齐 | 在当前 Web/PWA 基座上补构建、浏览器验收、Tauri 适配、Docker、CI、发布清单 | Web 是完整可交付版本；桌面和容器证据分开记录 |
| 0.3.0 | 语义编辑器 | SLS、Symbol Index、Resolver、token、诊断、导航、重构和分支工作区 | 中文正文可安全完成“识别 → 跳转 → 查引用 → 诊断 → 重构预览” |

版本之间有硬依赖：0.2.2 未完成时不接入新的 AI 任务，0.2.3 未稳定时不做正文语义引用，
0.2.5 未完成时不允许 0.3.0 的重构直接写入正文，0.2.6 未恢复前不把前端通过静态文件
浏览器检查误报为发布完成。

## 4. 0.2.2：当前基座的运行时与存储契约补齐

### 范围

- 在当前 `backend/` 内补齐 ProjectContext/应用服务/领域错误边界；notes root、SQLite、索引、插件和任务边界都从当前项目上下文取得。
- 以当前 `backend/story_state.py` 的实体、关系、提案和 checkpoint 为迁移输入；先做 schema 版本、dry-run、备份和失败不发布，再逐步拆服务。
- 补齐统一事务、幂等写入、项目创建/打开/复制、重启恢复和健康握手，不改变当前 `backend.main:app` 启动方式。
- 在同一 FastAPI app 内整理稳定 DTO 和版本化 facade；现有 `/api/story/*` 保持可用，新增路径只复用当前 service，不复制业务规则。
- 仅在当前运行链需要时补回 `pyproject.toml`、`run.py`、打包、Compose/CI 入口；这些是当前基座的交付适配，不以恢复 `storyos/` 目录为目标。
- 建立远端 `storage/runtime/projects/api` 能力与当前 `backend` 实现的映射表，明确每项迁移完成后才能删除的兼容代码。

### RED → GREEN 验收

- RED：两个项目并存时实体、文件、索引和设置不能互读；损坏/半迁移数据库不能被发布。
- GREEN：`test_package_layout`、`test_engine_handshake`、`test_health_api`、`test_storage`、`test_setup_api` 和当前 Story state 隔离测试通过。
- 必须证明：重启后项目仍可打开，迁移报告包含冲突/重名/悬空引用，Provider 密钥不在数据库和备份中。

### 不在本版

本版不接真实 Provider、复杂 RAG、语义高亮或桌面 UI；先把当前底座的运行时、数据所有权和迁移方式固定下来。

## 5. 0.2.3：在当前底座补齐写作、章节和故事正典

### 范围

- 在当前 `backend/story_state.py` 和项目文件服务之上补齐章节服务：章节创建/读取/更新、Markdown 修订、expected revision、脏状态、冲突、锚点、POV、参与者和章节契约。
- 在当前 SQLite/项目隔离模型上补齐正典目录：character、faction/organization、location、item、event、thread、world-rule/term 等类型、稳定 ID、别名、定义、状态和可见性。
- 补齐事实、关系、来源引用、时间有效性、对称/有向语义、关系线程和图谱查询，并沿用当前 `project_id`、错误响应和前端状态模式。
- 在当前笔记导入、搜索和图谱能力上增加预览/应用、旧项目迁移、引用结果和章节触达，不替换现有笔记功能。
- 将当前 `story-entity-picker.js` 扩展为唯一实体选择器；远端 `entity-picker.js` 只作为行为参考，不能再创建第二个控件。
- 按当前 `app.js` 的增量方式拆出文档/会话/工作区模块；模块必须由当前 `/` 入口加载，并共享现有编辑器、主题、locale 和保存状态。

### 关键 API 域

`/api/v1/project`、`/api/v1/setup`、`/api/v1/chapters`、`/api/v1/entities`、
`/api/v1/entity-types`、`/api/v1/relations`、`/api/v1/facts`、`/api/v1/imports`、
`/api/v1/search`、`/api/v1/graph` 和 `/api/v1/threads`。

### RED → GREEN 验收

- RED：保存冲突、跨项目实体、悬空关系、重名关联、中文路径和中文长文本必须先能被测试稳定复现。
- GREEN：章节/正典/导入/搜索/图谱 focused tests 与 EntityPicker unit/browser tests 通过。
- 作者流程出口：创建项目，写三章中文正文，创建人物/地点/组织，建立带章节证据的关系，切换项目后仍只看到本项目对象。

## 6. 0.2.4：在当前底座补齐 Provider、durable jobs 与 RAG

### 范围

- 在当前 `backend` 运行时内增加 Provider、模型设置、脱敏响应和明确的离线模式；不引入第二个 AI server。
- 按当前 app lifespan 和项目上下文增加 jobs service/worker：队列、租约、事件序号、刷新/重启恢复、取消、重试、失败和 `outcome_unknown`。
- 在当前 note index/search 之上增加上下文构建、词法检索、可选 Embedding、RAG、Reranker、评估和 CJK bigram 基线；词法核心不能依赖向量 Provider。
- 模型/RAG 非敏感配置按项目持久化；密钥使用独立 secret slot，OS 存储不可用时显式标记为 process-memory/session-only。
- 在当前任务/工作区状态上补齐方向、提纲、草稿、审查任务的 typed contract 和输入 fingerprint；任何章节、契约、正典或模型变化都能使旧结果 stale。
- 在当前 Task Dock/Story UI 上补齐 `card-sets` 的锁定/替换/放弃语义，默认手动模式，不在本版引入多 Agent。

### RED → GREEN 验收

- RED：Provider 不可用、超时、取消、无效 JSON、断线和章节变化不能伪装成成功。
- GREEN：provider、settings、secrets、jobs、worker、RAG retrieval/reranker/evaluation 和 narrative task tests 通过。
- 手动流程在未配置模型时完整可用；配置 fake/OpenAI-compatible stub 后可生成可审阅方向、提纲和草稿，但不能直接写正典。

## 7. 0.2.5：审阅门禁、Story Control 与恢复

### 范围

- 在当前 diagnostics、proposal 和 checkpoint 实现上补齐 Finding、waiver、audit、typed proposal 和服务端 authoritative commit gate。
- 在当前 SQLite 事务和项目目录之上补齐完整 Story Commit：正文修订、章节契约、正典、知识、线程、叙事产物、finding 和 proposal 状态的版本化快照。
- 扩展当前 checkpoint/diff 为 ChangeSet、restore-as-new-node、幂等恢复和 legacy commit 的明确降级状态。
- 以当前项目目录和备份方式为边界增加 ZIP manifest、校验和、schema/identity/count 预检、受控 staging、恢复到新目录以及 `recovery_required` 任务状态。
- 复用当前导出、分享和 artifacts 入口增加注册/下载/候选应用；草稿应用必须产生新章节 revision，正典应用必须单独经作者提交。
- 将当前简化的 `story` checkpoint/proposal UI 连接到真实 Story Control，不把普通笔记归档冒充完整故事恢复。

### RED → GREEN 验收

- RED：未审计、阻断 finding、stale proposal、跨项目 proposal、重复提交和损坏备份必须被拒绝且不留下半状态。
- GREEN：`test_audit_commit_gate`、`test_typed_proposals`、`test_full_state_restore`、`test_versions_diff`、`test_backup`、`test_restore`、`test_candidates` 和 narrative apply tests 通过。
- 作者流程出口：生成结果 → 审查 → 查看证据/问题 → 选择 proposal → 预览 ChangeSet → 作者确认 → commit → diff/恢复。

## 8. 0.2.6：在当前 Web 基座补齐桌面和发布工程

### 范围

- 在当前 `frontend/index.html` + `app.js` + vendor/PWA 入口上补齐 package/build/Playwright/unit/browser tests 和 production asset pipeline；不更换当前工作区骨架。
- 将当前中文化、StoryIDE 品牌、主题、`story-entity-picker.js` 和 `app.js` 改动抽成可维护模块，清理重复状态和已观察到的 Alpine helper 报错。
- 只有 Web/API 契约稳定后，才把 Tauri 作为当前后端的宿主适配器接回；固定 IPC 白名单、内置引擎、文件对话框和桌面启动契约，桌面不复制业务逻辑。
- 以当前 Dockerfile、运行入口和项目目录为边界补齐 Compose、健康检查、CI quality workflow、桌面构建脚本和发布/迁移清单。
- 完成中文 Light/Dark、窄窗口 drawer、Reduced Motion、High Contrast、空/加载/错误/stale 状态验收。

### 验收门槛

| Gate | 目标 |
| --- | --- |
| Python | `pytest tests/v1 -q` 与 `pytest -q` 通过，旧 0.2.1 focused tests 不退化 |
| Frontend | `npm --prefix frontend test`、typecheck、build 通过 |
| Browser | 单 worker 完成工作区、章节、Story Settings、导演和恢复流程 |
| Rust | `cargo fmt --check`；无 Cargo 环境时记录为 blocker，不冒充通过 |
| Docker | `docker compose config --quiet` 与启动 smoke；无 Docker 环境时记录为 blocker |
| Brand/i18n | 全语言文件解析，用户可见品牌无 NoteDiscovery，中文流程无英文 fallback 泄漏 |

0.2.6 结束时，当前 Web 基座上的完整功能补齐才算完成；Tauri、Docker、签名、安装包和真实作者试用分别
记录“已验证/环境阻塞/待外部验证”，不能用 Python 单测替代。

## 9. 0.3.0：Story Language Service 与语义编辑器

### 范围

以当前原生编辑器和 `app.js` 保存链为底座，再接入 0.2.3 的实体/章节 ID、0.2.5 的
revision/ChangeSet 和 0.2.6 的编辑器会话，按 SLS-00 → SLS-06 实施：

1. 冻结 `SemanticSnapshot`、StoryLink、token/reference/diagnostic 坐标、revision、canon commit 和 input fingerprint。
2. 由真实项目实体、关系、章节和引用构建项目隔离的增量 Symbol Index 与 Resolver。
3. 在当前 native textarea/editor adapter 上实现低干扰 token overlay、符号识别和 gutter；不替换当前编辑器内核，撤销、滚动、选择和中文 IME 不受破坏。
4. 实现跳转定义、查找引用、hover、过滤、stale 提示和安全的 ChangeSet 重构预览。
5. 将确定性诊断、Story Test 和 AI 候选接入 Problems；候选仍只能进入 Finding/proposal，不能自动改正文/正典。
6. 将历史工作区、剧情分支、归档和导演运行绑定到同一版本/语义快照；复杂三方语义合并留到 0.4.0。

### 0.3.0 完成定义

作者在中文正文中明确写入 StoryLink 后，可以稳定获得识别、高亮、跳转、引用、诊断和
重构预览；修改前能看到 ChangeSet，取消不会改正文，确认后生成新的 revision。普通同名
文本不会自动变成正典引用，项目切换不会污染索引，IME 输入和 0.2.x 的保存恢复路径不退化。

## 10. 缺失能力到版本的追踪矩阵

| 远端目录/能力参考 | 当前基座落点（建议） | 目标版本 | 不能省略的回归 |
| --- | --- | --- | --- |
| `storyos/storage`、`storyos/runtime`、`storyos/projects` | `backend` 项目上下文、SQLite、启动入口 | 0.2.2 | schema、迁移、隔离、runtime entry |
| `storyos/api/http.py` | 当前 FastAPI app 的 service/facade | 0.2.2–0.2.3 | query string、DTO、错误码、artifact 和项目上下文 |
| `storyos/manuscript` | 当前文档服务、文件仓库和保存链 | 0.2.3 | revision、contract、anchor、participants |
| `storyos/canon` | `backend/story_state.py` 后续拆分的 canon service | 0.2.3/0.2.5 | entity、fact、relation、thread、proposal、commit gate |
| `storyos/diagnostics` | 当前 Story diagnostics/Problems service | 0.2.5 | deterministic rules、finding、waiver、stale |
| `storyos/ai`、`storyos/jobs` | 当前 app lifespan 下的 AI/job service | 0.2.4/0.2.5 | provider 状态、事件回放、取消、未知结果、typed tasks |
| `storyos/context` | 当前 note index/search 之上的 context service | 0.2.4 | lexical first、CJK、vector/reranker optional、secrets |
| `storyos/versions` | 当前 checkpoint/导出/项目目录恢复链 | 0.2.5 | snapshot、diff、backup、restore-as-new-node |
| `storyos/writing` | 当前工作区 Task Dock/Story UI 的服务适配 | 0.2.4/0.2.5 | cards、narrative apply、candidates、author review |
| `storyos_legacy` | 当前项目导入/迁移适配器 | 0.2.2–0.2.3 | 旧项目导入和明确兼容边界 |
| `frontend/editor-*`、`workspace-ui.js`、`entity-picker.js` | 当前 `app.js` 的增量模块 | 0.2.3/0.2.6 | 文档会话、冲突、关联、浏览器回归 |
| `frontend/narrative-director.js`、`director-workspace.js` | 当前 `/` 工作区的导演面板/标签 | 0.2.5/0.2.6 | 手动卡牌、审阅、提案、断线恢复 |
| `frontend/story-language-service.js` | 当前 native editor 的 adapter/overlay | 0.3.0 | parser、index、resolver、navigation、refactor |
| `frontend/src-tauri`、Docker、CI、packaging | 当前 Web 运行链的宿主/交付适配 | 0.2.6 | build/format/config/smoke 的真实证据 |

## 11. 每版完成报告格式

每个版本完成时，在对应进度文件记录：

- 版本、分支和基线 commit；
- 本版新增/恢复的领域、API、前端和发布文件；
- RED 命令及失败摘要；
- GREEN、回归和手工浏览器验证命令；
- Cargo、Docker、Provider、签名和作者试用等环境阻塞；
- 迁移风险、已知限制和下一版入口条件。

## 12. 明确不排入 0.2.2–0.3.0

- 多用户实时协作、账号/订阅、云端项目和独立服务端；
- 受控多 Agent（保留到 0.4.0 及以后）；
- 全书自动连写、自动接受提案和隐藏 Agent 记忆；
- 视频分镜到本地视频生成工作流的整体对接；
- 为了追赶文件数量而维护两套 StoryOS/Legacy 业务逻辑。
