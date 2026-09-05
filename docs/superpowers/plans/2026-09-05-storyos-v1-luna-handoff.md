# StoryOS V1 实施交接计划

> **For agentic workers:** 使用 executing-plans 按任务执行；本计划默认单个实施 Agent，不要求创建子 Agent。步骤用复选框跟踪。本计划现已进入实施，当前工作区由主 Agent 继续推进。

**Goal:** 在现有 Lite 仓库中交付可用于真实中文小说的单人本地 StoryOS V1。

**Architecture:** 新增 `storyos_v1` 和 `frontend`，逐片迁移。每书 SQLite 是正文及领域状态唯一事实源；通过版本化 API、持久 AI 任务与显式作者确认完成写作闭环。旧文件项目保持只读迁移来源。

**Tech Stack:** Tauri 2、Rust 最小宿主、PyInstaller onedir、跨平台安装器与 Docker Compose；Python 3.12、FastAPI、Pydantic 2、SQLAlchemy 2、Alembic、SQLite、httpx；React、TypeScript、Vite、CodeMirror 6、TanStack Query、Zustand、Cytoscape.js；pytest、Vitest、Playwright。

交付补充：[双形态交付规格](../specs/2026-09-05-storyos-distribution.md)，必须与本计划共同实施。

设计基线：[最终方案](../specs/2026-09-05-storyos-v1-final-design.md)。研究记录：[findings](../../research/storyos-v1/findings.md)。

## 0. 给 Luna 的执行规则

1. 先读取最终方案，再执行 T00。默认执行到 V1 验收完成；不要只完成脚手架就宣布结束。
2. 一次只执行一个编号任务；任务内可以分数次代码变更。每次报告改动、验证结果和未解决风险，再推进依赖已满足的下一项。
3. 不把两个参考仓库拉入运行依赖，不复制 PlotPilot 源码/Prompt/资源，不改成 Go、Vue 或自动连写产品。
4. 不删除、覆盖 `my-novel` 或任意真实项目；所有测试使用临时/合成项目。迁移写新目录。
5. 不同时维护文件和 SQLite 两套可写主库。旧 HTTP 服务与新服务不能同时写同一项目。
6. 不给 UI 伪造 AI 成功结果；演示模式明确显示。未实现的入口隐藏，不能用“待接入”页面充数。
7. 不为了通过旧测试保留错误语义：全量提升 proposed 等行为只保留在 legacy 测试基线；V1 测试必须要求显式选择。
8. 按实际文件状态调整定位；模块名/公开契约若必须改变，同步更新本计划和所有调用方。
9. 本地缺失 RTK.md 已记录。若实施环境能找到用户指定的文件则读取，找不到不臆造其规则。
10. 网络依赖版本在 T00 锁定并记录，后续不使用无上限依赖；不为这次升级顺手添加云端、收费或社交功能。

## 1. 全局契约

### 1.1 项目运行方式

开发者直接运行引擎的调试入口（不作为用户启动方式）：

```powershell
.venv\Scripts\python.exe -m storyos_v1 --project "E:\books\sample-v1" --port 8766
```

该命令是待实现的开发入口。桌面用户安装 StoryOS 后双击 App；Docker 用户用随版本发布的 Compose 启动并在浏览器访问。桌面 Tauri 宿主从原生对话框取得项目目录，每个子进程只打开一个项目；书架由宿主维护，切书先保存草稿并处理任务，再重启对应引擎。Docker 书架由服务器维护，进程内使用以 project_id 隔离的 ProjectSession，允许不同标签分别访问不同书；API 携带 `X-StoryOS-Project` 注册 ID，不能用全局 root 切书。普通业务 API 不接受任意读写路径。

桌面开发入口：`npm --prefix frontend run tauri:dev`；`npm --prefix frontend run dev` 仅用于 UI 调试。App 静态资源由 Tauri 打包加载；Docker 静态资源由 FastAPI 同源托管。两者用同一代码构建，通过 HostAdapter/Transport 分离平台能力，业务组件不调用裸 fetch 或 Tauri invoke。旧 `server.py` 只供迁移前基线使用，不作为新 App 的用户启动入口。

### 1.2 公开数据形状

以下是实现契约，不是本轮新增产品代码。

```typescript
type SourceRef = {
  kind: 'chapter' | 'author_assertion' | 'legacy';
  chapterId?: string;
  revisionId?: string;
  start?: number; // Unicode code point，含 start 不含 end
  end?: number;
  quote?: string;
  quoteSha256?: string;
  note?: string;
};

type VersionRef = {
  workspaceRevision: number;
  chapterRevisionId: string;
  contractRevisionId: string | null;
  headCommitId: string | null;
};

type ApiError = {
  error: {
    code: string;
    message: string;
    requestId: string;
    details?: Record<string, unknown>;
  };
};
```

HTTP JSON 使用 snake_case；前端生成客户端经桌面 Rust IPC 或网页同源 HTTP 传输，在边界统一转换为 camelCase，不在组件里交替拼字段。Pydantic/OpenAPI 是唯一 API schema 来源，T00 提供生成与差异检查命令。

### 1.3 HTTP API

以下是共享 HTTP API；Docker 浏览器凭会话直接访问，App 则由 Rust 宿主转发，WebView 不直接访问内部 loopback。统一前缀 `/api/v1`，省略的 GET 列表分页采用 `limit/cursor`，默认 50、上限 200。

| 方法/路径 | 关键请求 | 结果/不变量 |
|---|---|---|
| GET `/project` | 无 | 当前项目、workspace_revision、schema_version |
| GET/POST `/chapters` | 创建含 title、pov、volume_id | 稳定 chapter_id |
| GET `/chapters/{id}` | 无 | 当前正文和 revision |
| PUT `/chapters/{id}` | expected_revision_id、body、title、pov | 新 revision；旧 revision 返回 409 |
| PUT `/chapters/{id}/contract` | expected_contract_revision_id、contract | 新不可变契约 revision |
| POST `/imports/preview` | 上传 TXT/MD 或受控旧项目标识 | 拆分预览/问题列表；不改目标正文 |
| POST `/imports/{id}/apply` | 选择和确认信息、idempotency_key | 导入结果和 migration_report |
| GET `/entities/{id}/references` | chapter_revision_id 可选 | 证据来源/失效标记 |
| GET `/search` | q、chapter_id、scope | scope=author 或 pov；写作任务不直接调用 author scope |
| GET `/graph` | chapter_id、focus_id、hops、limit | 节点/边/来源/是否截断 |
| POST `/jobs` | task、chapter_id、version_ref、options、idempotency_key | 202 job_id |
| GET `/jobs/{id}` | 无 | 状态、阶段、result_ref、usage |
| GET `/jobs/{id}/events` | Last-Event-ID | 可回放 SSE |
| POST `/jobs/{id}/cancel` | 无 | 幂等取消请求 |
| POST `/jobs/{id}/retry` | 确认重试、idempotency_key | 新 attempt；outcome_unknown 不能自动进入 |
| GET `/candidates` | chapter_id | 同一 batch 绑定相同输入 |
| POST `/candidates/{id}/apply` | expected_revision_id、selection、idempotency_key | 仅产生正文新 revision |
| POST `/candidates/{id}/reject` | reason 可选 | 候选操作记录 |
| GET/POST `/proposals` | 读取或作者手工提案 | AI 仅能创建 pending；不能通过该路由确认正典 |
| POST `/proposals/{id}/reject` | reason | 拒绝但保留历史 |
| POST `/audits` | version_ref、selected_proposal_ids、use_llm | 202，规则和可选 LLM 审查任务 |
| GET `/audits/{id}` | 无 | 指纹、覆盖、问题、版本 |
| POST `/findings/{id}/waivers` | scope、reason | 新豁免；更新后报告需重新绑定版本 |
| POST `/commits` | version_ref、audit_id、selected_proposal_ids、idempotency_key | 单事务确认或 409/422 |
| GET `/versions` | cursor | checkpoint/commit 历史 |
| GET `/versions/{id}/diff` | against=current 或 version_id | 正文和领域状态差异 |
| POST `/versions/{id}/restore` | expected_workspace_revision、idempotency_key | 先保草稿再事务恢复 |
| POST `/exports` | kind=manuscript/backup | 202，下载 artifact_id |
| GET `/artifacts/{id}` | 已登记 ID | 受控下载，无任意路径 |
| GET/PUT `/settings/model` | 无/配置 patch | 只返回脱敏字段 |
| POST `/settings/model/test` | 候选配置 | 最小真实调用、显示实际结果 |

事实/实体/关系/知识/伏笔的作者编辑统一先成为 author proposal，再通过当前章节确认事务应用；新书初始化允许单独 `setup` 事务写作者确认的初始状态并生成 initial commit，无 AI 提案自动入库。不要另开绕过确认的 canon CRUD 后门。

### 1.4 错误码

`revision_conflict`、`audit_stale`、`candidate_stale`、`proposal_stale`、`invalid_source`、`unresolved_errors`、`context_budget_exceeded`、`provider_unavailable`、`invalid_model_output`、`outcome_unknown`、`budget_exceeded`、`migration_incomplete`、`backup_invalid`。

404 表示对象不存在；409 表示版本/幂等冲突；422 表示载荷或领域规则不能满足；503 表示可重试服务不可用。用户文案不能泄露密钥或完整原始请求。

## 2. 每个任务的固定执行循环

- [ ] 阅读列出的现有文件和所需设计章节，记录实际差异。
- [ ] 先写指定行为的失败测试并确认失败原因，不以 import 错误替代行为验证。
- [ ] 实现本任务最小垂直路径，不提前搭后续平台。
- [ ] 运行本任务目标测试；前端变更跑 build/typecheck 和相关组件测试。
- [ ] 验证本任务负例、错误状态和恢复路径。
- [ ] 更新本文件复选框与实施进度，保存可审查的独立变更；按仓库工作流提交，不混入真实小说数据。

下文测试是必须落实的具体场景，文件和命令是计划目标；不是已经存在或已经通过的测试。

## T00：建立可复现基线与工具链

**依赖：** 无。**参考：** `README.md`、`package.json`、`tests/`、`scripts/acceptance.py`。

**文件：** 新建 `pyproject.toml`、Python 锁文件、`frontend/package.json`、`frontend/package-lock.json`、`scripts/dev.ps1`、`docs/implementation/v1-progress.md`；修改根 `.gitignore` 与 README 的开发说明。暂不迁移业务代码。

**产出：** Python/Node/Rust 固定版本与锁文件；可执行测试；OpenAPI/IPC 客户端生成；Docker 与 Windows/macOS/Linux 安装包纵切。新增 `frontend/src-tauri/{Cargo.toml,tauri.conf.json,capabilities/main.json,src/lib.rs,src/engine.rs,src/bridge.rs}`、`packaging/storyos-engine.spec`、`scripts/build-desktop.ps1`、`scripts/build-desktop.sh`、`Dockerfile`、`compose.yaml`。Docker 必须启动并持久化测试数据，桌面 App 必须启动打包引擎、完成鉴权健康检查、退出无残留进程，再进入 T01。

**当前执行状态（2026-09-05）：** 已完成 SQLite/迁移核心、引擎健康/鉴权烟测、共享 API 核心、章节并发保存、双形态配置骨架、Lite 工作台界面迁移，以及桌面 sidecar 握手/白名单 IPC 和进程内模型 Provider 纵切；T00/T03/T05 仍在进行。pytest 安装因沙箱无法访问 PyPI，桌面/Docker 真实构建仍需在正常 CI/开发环境完成。详见 `docs/implementation/v1-progress.md`。

- [ ] 按双形态规格 D01—D03 建立 Tauri 主窗口、PyInstaller onedir、随机端口握手与最小 IPC，在无开发环境的目标系统验证安装/运行；同时建立 Docker amd64/arm64 构建和持久卷健康检查。代码纵切已落地，目标平台实测仍待完成。
- [ ] 找到/准备项目 `.venv`，固定 Python 3.12；记录 SQLite runtime version，检查所选构建与官方已知问题/修复版本兼容。
- [ ] 安装锁定依赖，运行所有旧测试，保存完整基线。先报告 Windows 路径差异等旧问题，不能伪称升级引入。
- [ ] `.gitignore` 覆盖 `.venv`、数据库、作品目录、密钥、导出、日志、前端依赖和构建产物。
- [ ] 以独立临时项目运行旧 acceptance 脚本，确认是否真的能通过；不用 `my-novel`。
- [ ] 记录本次调研发现的四项可复现缺陷，供 T02/T05 回归；禁止把历史 README 成绩当新成绩。

**验证：** `.venv\Scripts\python.exe -m pytest tests -q`。如果旧测试失败，记录原因和基线，后续不能新增无说明失败；涉及 V1 的不变量必须有新的通过测试。

## T01：SQLite 项目存储与无损 Lite 导入

**依赖：** T00。**参考：** `storyos/project_store.py`、`storyos/story_index.py`、`storyos/settings.py`。

**文件：** 新建 `storyos_v1/storage/{db,models}.py`、`storyos_v1/storage/migrations/`、`storyos_v1/projects/{schemas,service,legacy_import}.py`、`tests/v1/test_legacy_import.py`、`tests/v1/test_storage.py`。

**接口：** `import_legacy(source: Path, destination: Path) -> MigrationReport`；`open_project(path: Path) -> ProjectSession`。ProjectSession 显式携带数据库和项目标识，不写全局 current root。

- [ ] 创建第一版 schema：Project、Chapter/Revision、ContractRevision、各领域记录、Checkpoint、遗留 ID 映射。所有外键开启约束。
- [ ] 迁移写新目录：先导入、校验，再标 ready；失败目标标 incomplete，不影响源目录。
- [ ] 导入全部既有内容和每个快照，原始未知字段保存在 legacy 数据；明确不完整历史，来源缺失不填假值。
- [ ] 原始材料存档使用白名单，剔除 settings、密钥、运行日志与导出 ZIP；测试恶意 symlink/path traversal。
- [ ] 实现数据库迁移版本、幂等导入、导入报告与统一正文规范化。

**必测：** 中文标题/冒号/空行/emoji/CRLF；两个人同名；缺失实体引用；三次导入不重复；源文件哈希前后相同；所有章正文规范化哈希一致；缺失历史字段保留 incomplete；源密钥不出现在目标任何导入存档里。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_legacy_import.py tests/v1/test_storage.py -q`。

## T02：版本一致的确认、草稿保存与恢复

**依赖：** T01。**参考：** `storyos/commits.py`、`storyos/cards.py`、`storyos/auditor.py`。

**文件：** 新建 `storyos_v1/manuscript/{schemas,service}.py`、`storyos_v1/canon/{proposals,commit_service,fingerprint}.py`、`storyos_v1/versions/{service,schemas}.py`、`tests/v1/test_commit_invariants.py`、`tests/v1/test_restore.py`。

**接口：** `save_chapter(chapter_id, expected_revision_id, content) -> ChapterRevision`；`commit_chapter(request: CommitRequest) -> CanonCommit`；`restore_checkpoint(checkpoint_id, expected_workspace_revision, idempotency_key) -> RestoreResult`。CommitRequest 与全局 `/commits` 一致，不能额外接收客户端自行计算的可信哈希。

- [ ] 先实现 canonical JSON/正文哈希、不可变 revision、乐观锁与幂等键存储。
- [ ] 实现只提升 selected_proposal_ids 的事务，未选和 stale proposal 不改变。
- [ ] 报告依赖尚未接入 UI 时使用测试构造的合法 AuditReport，不开放生产 bypass。
- [ ] 单事务保存 checkpoint、领域状态和 head；在每个写步骤注入失败，数据库必须完整回滚。
- [ ] 恢复前自动保存当前草稿 checkpoint；恢复事务不回滚成本和系统设置。

**必须固化的测试向量：**

```json
[
  {"case":"audit_A_commit_B", "expected":"audit_stale"},
  {"case":"audit_ch1_commit_ch2", "expected":"audit_stale"},
  {"case":"select_p1_leave_p2", "expected":"p1_accepted_p2_pending"},
  {"case":"same_key_same_payload", "expected":"same_commit_id"},
  {"case":"same_key_changed_payload", "expected":"revision_conflict"},
  {"case":"two_tabs_same_base", "expected":"one_save_one_conflict"},
  {"case":"fail_after_fact_update", "expected":"entire_transaction_unchanged"},
  {"case":"restore_with_dirty_draft", "expected":"draft_checkpoint_retained"}
]
```

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_commit_invariants.py tests/v1/test_restore.py -q`。未通过不能推进 AI 写入路径。

## T03：新工作台的写作垂直切片

**依赖：** T02。

**文件：** 新建 `storyos_v1/{app,__main__,errors}.py`、`storyos_v1/api/{projects,chapters,contracts}.py`、`frontend/src/app/`、`frontend/src/shared/api/`、`frontend/src/features/{workspace,editor,onboarding}/`、`tests/v1/test_manuscript_api.py`、`frontend/src/features/editor/editor.test.tsx`、`frontend/e2e/writing.spec.ts`。

**接口：** 实现 GET/PUT chapter、contract、project；前端只依赖生成客户端。

- [ ] 新服务提供健康检查和统一错误；Tauri 加载本地 UI，Rust IPC 转发白名单业务请求；Docker 托管同一 UI 并启用单用户认证。按 D04 实现书架、文件对话框、退出保存、单实例和引擎崩溃恢复。
- [ ] 迁移故事骨架的模板和逐步保存，允许跳过；确认初始化才建立初始正典 commit。
- [ ] CodeMirror 编辑原始 Markdown；800ms 空闲保存，中文 IME composition 期间不触发破坏选区的内容重置。
- [ ] 本地恢复缓冲存 IndexedDB，key 为 project/chapter/base_revision；服务端成功确认后再清理。切章前保存/提示，409 保留双方内容供合并。
- [ ] 章节树、契约抽屉、专注模式、保存状态；快捷键 Ctrl+S，所有输入可键盘操作。

**必测：** 输入中文候选字时不吞字；快速切章不串稿；离线编辑后重连不覆盖服务端新稿；标签 A/B 保存冲突；刷新恢复未发送正文；emoji 撤销和选区保留。

**验证：** 必须在各平台真实 Tauri WebView 内验证中文输入、快捷键、缩放和退出保存；浏览器 Playwright 不能代替桌面验收。后端目标测试；`npm --prefix frontend test -- --run`；`npm --prefix frontend run build`；`npm --prefix frontend run test:e2e -- writing.spec.ts`。脚本在 T00/T03 实际定义。

## T04：导入预览、证据锚点与增量检索

**依赖：** T03。

**文件：** 新建 `storyos_v1/projects/text_import.py`、`storyos_v1/manuscript/anchors.py`、`storyos_v1/context/{index,search}.py`、`storyos_v1/api/{imports,search,entities}.py`、`frontend/src/features/{import,search,inspector}/`、`tests/v1/test_import_preview.py`、`tests/v1/test_anchors_search.py`。

**接口：** `build_revision_index(revision_id) -> IndexResult`；`resolve_source(ref: SourceRef) -> SourceResolution`。SourceResolution 为 exact/stale/missing，不能返回错误位置当作 exact。

- [ ] TXT/MD 编码检测只做有限可靠路径，UTF-8/带 BOM/用户选 GB18030；无法解码要求用户选择，不静默替换字符。
- [ ] 章节标题规则拆分后展示预览；允许调整标题/合并拆分；确认后事务写入。
- [ ] 切片存 revision、段落位置、bigram 词频和文档长度；改一章只更新该章，删除旧 revision 活跃投影。
- [ ] BM25 + 实体别名精确匹配；结果含来源/版本/片段。检索缓存带 workspace_revision。
- [ ] 实体检查器支持定义、引用、时点状态；点击旧证据打开原 revision，提示历史来源。

**必测：** 20 章拆分无丢字；自定义分隔规则超时/异常被限制；中文全角符号与 emoji offset；正文修改后旧定位 stale；未来章节在 POV scope 不可见；同名实体不自动串联。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_import_preview.py tests/v1/test_anchors_search.py -q`；新增 `frontend/e2e/import.spec.ts` 并执行。

## T05：模型适配与可恢复任务

**依赖：** T04。

**文件：** 新建 `storyos_v1/ai/{schemas,provider,gateway,usage,settings}.py`、`storyos_v1/jobs/{models,service,worker,events}.py`、`storyos_v1/api/{jobs,settings}.py`、`frontend/src/features/{jobs,settings}/`、`tests/v1/test_provider.py`、`tests/v1/test_job_recovery.py`。

**接口：** `Provider.generate(request: ModelRequest) -> ModelResult`，ModelRequest 明确 `output_mode: text|json`；`submit_job(request) -> Job`；`claim_job(worker_id) -> LeasedJob|None`；`append_event(job_id, attempt, event)`。

- [ ] 先用本地 fake HTTP Provider 验证协议，不消耗真实模型额度。
- [ ] 实现 text/json 独立校验，支持无 key 本地端点，显式 demo profile；连接错误不能降级伪装 AI 成功。
- [ ] 持久 Job/JobEvent/ModelCall；领取、心跳、fencing、取消、断线重放和重启 interrupted。App 的 SSE 由 Rust 订阅并经 Tauri Channel 转发；Docker 浏览器经同源 SSE 订阅。界面重载后按序号恢复；鉴权令牌不进入渲染层。
- [ ] 重试受三次总发送/预算约束；超时未知结果单独展示，手工 retry 新 attempt。
- [ ] 桌面 keyring/会话内存/环境变量、Docker secrets/受主密钥保护的配置、脱敏和分项目配置；费用缺失显示 unknown。

**必测：** 纯正文一次成功；无效 JSON 一次修复后仍失败；429 后成功；401 不重复尝试；无 key Ollama-compatible 不进演示；断 SSE 后结果可取；进程重启恢复已验证输出；过期 worker 拒写；取消后迟到数据不应用；密钥不进日志/响应。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_provider.py tests/v1/test_job_recovery.py -q`；前端 settings/jobs 组件测试。

## T06：上下文、知识模型与候选采用

**依赖：** T05。

**文件：** 新建 `storyos_v1/context/{schemas,visibility,builder,budget}.py`、`storyos_v1/canon/knowledge.py`、`storyos_v1/writing/{schemas,service,apply}.py`、`storyos_v1/ai/prompts/`、`storyos_v1/api/candidates.py`、`frontend/src/features/{candidates,context}/`、`tests/v1/test_context_visibility.py`、`tests/v1/test_candidate_apply.py`。

**接口：** `build_context(request: ContextRequest) -> ContextBundle`；ContextBundle 含 manifest、visible_sources、model_input、fingerprint。`apply_candidate(candidate_id, expected_revision_id, selection, idempotency_key) -> ChapterRevision`。

- [ ] 逐角色知识数据与时点过滤，覆盖定义、关系、摘要、搜索、缓存全部入口。
- [ ] author scope 和 pov scope 明确分离；无依据 unknown，误信 believed 不提升世界真相。
- [ ] 上下文硬约束预算溢出直接停止；显示省略来源和 token 估算。
- [ ] 默认生成三张不同走向卡，batch 固定同一 revision/契约/正典；不足三张显示实际数量并可重试，禁止复制凑数。
- [ ] draft/rewrite 进入候选；采用选区检查旧文本哈希，写新 revision 并保留采用记录。

**必测：** 同一秘密 A 已知 B 未知 C 误信；秘密在摘要/别名/检索中仍不泄露；揭密章不自动让 B 获知；基准变化返回 candidate_stale；选区偏移不能覆盖其他段落；三张卡上下文指纹相同；采用不改变正典。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_context_visibility.py tests/v1/test_candidate_apply.py -q`；新增 `frontend/e2e/candidates.spec.ts`。

## T07：审查、提案、豁免和正式确认闭环

**依赖：** T06；调用 T02 提交服务。

**文件：** 新建 `storyos_v1/diagnostics/{schemas,rules,service,waivers,coverage}.py`、`storyos_v1/canon/extraction.py`、`storyos_v1/api/{audits,proposals,commits}.py`、`frontend/src/features/{diagnostics,proposals,commit}/`、`tests/v1/test_audit.py`、`tests/v1/test_audit_commit_flow.py`。

**接口：** `run_audit(version_ref, selected_proposal_ids, use_llm) -> AuditReport`；`extract_proposals(context) -> list[Proposal]`；`add_waiver(finding_id, scope, reason) -> Waiver`。

- [ ] 区分确定性完整性、启发式和 LLM 语义规则；死者名字出现仅为提示。
- [ ] 长章逐块检查、来源去重和全章契约检查；报告记录完整覆盖与跳过阶段。
- [ ] 抽取提案进入 pending，验证来源存在和 quote 哈希；不可信引用不得勾选确认。
- [ ] 作者勾选提案后检查最终变更集；改变勾选/契约/正文/豁免即使旧报告 stale，可自动调度规则重检但不能自动确认。
- [ ] 确认面板显示本次正文、事实变化、未处理问题和未运行的 LLM 检查，再调用事务提交。

**必测：** 左臂/右臂的明确单值冲突；多件持有物不误报；回忆死者不为确定性 error；6000 字之后的问题能覆盖；幻觉引用被拒；一次忽略不永久隐藏；重新编辑后必须重新检查；其他章全局 latest report 无法混用。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_audit.py tests/v1/test_audit_commit_flow.py -q`；新增 `frontend/e2e/chapter-cycle.spec.ts`，必须跑通完整循环。

## T08：局部图谱、伏笔与有限故事规则

**依赖：** T07。

**文件：** 新建 `storyos_v1/canon/{graph,threads}.py`、`storyos_v1/diagnostics/story_rules.py`、`storyos_v1/api/{graph,threads,story_rules}.py`、`frontend/src/features/{graph,threads,story-rules}/`、`tests/v1/test_graph_threads.py`。

**接口：** `query_graph(chapter_id, focus_id, hops=2, limit=100) -> GraphResult`；`evaluate_story_rules(version_ref) -> list[Finding]`。规则配置只支持设计规定的有限类型，不执行用户代码。

- [ ] Cytoscape 局部图、时点切换、来源点击、文字列表；服务端过滤和节点预算先于渲染。
- [ ] 候选/正典/历史状态明确区分；未确认关系不能以正典外观混入。
- [ ] 伏笔列表支持首次/推进/预计回收/实际回收和证据；作者手工更新走提案确认。
- [ ] 加入四种有限故事规则，并复用诊断/豁免模块。

**必测：** 两跳边界正确；未来/失效关系不显示；100 节点截断有提示；伏笔解决必须有作者说明或证据；恢复版本后图谱/伏笔随同恢复；键盘也能查看节点信息。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_graph_threads.py -q`；前端图谱交互测试；记录指定负载首屏时间。

## T09：完整备份、恢复预演与版本界面

**依赖：** T08。

**文件：** 新建 `storyos_v1/versions/{backup,export,import_backup,diff}.py`、`storyos_v1/api/{versions,exports,artifacts}.py`、`frontend/src/features/versions/`、`tests/v1/test_backup_roundtrip.py`、`tests/v1/test_backup_security.py`。

**接口：** `create_backup(project_session) -> BackupArtifact`；`restore_backup(artifact, new_directory) -> VerificationReport`；`export_manuscript(format) -> Artifact`。恢复新目录不覆盖当前作品。

- [ ] SQLite 一致性备份、manifest、schema 版本、内容校验；不同于只导正文。App 导入/导出使用原生文件对话框和宿主范围授权；Docker 使用受认证上传/下载，不能把客户端路径当作服务器路径。
- [ ] 完整语义 JSON 导出/导入：对象 ID、状态、revision 引用、历史和费用元数据均可恢复。
- [ ] 版本列表、正文/正典差异和恢复预览，明确将保存当前草稿。
- [ ] 缓存、密钥、令牌排除；解压路径/数量/大小限制；未知未来 schema 不强行降级打开。
- [ ] 自动 Markdown 镜像是单向投影，外部修改只做显式导入差异；镜像失败显示待重建。

**必测：** 有候选/多 commit/豁免/费用的完整项目 round-trip 语义一致；恢复后再确认新章；不泄露 key；数据库写入并发时备份一致；损坏/越界 ZIP 拒绝；镜像冲突不覆盖正文。

**验证：** `.venv\Scripts\python.exe -m pytest tests/v1/test_backup_roundtrip.py tests/v1/test_backup_security.py -q`；新增 `frontend/e2e/restore.spec.ts`。

## T10：内测质量门槛与发布说明

**依赖：** T09。

**文件：** 新建 `tests/fixtures/continuity/`、`scripts/evaluate_continuity.py`、`scripts/benchmark_v1.py`、`scripts/acceptance_v1.py`、`docs/implementation/v1-acceptance.md`、`.github/workflows/test.yml`；更新 README、PRODUCT 和实施进度。

**产出：** Docker 多架构镜像/Compose 与 Windows/macOS/Linux 完整 App Release。必须完成双形态规格 D05—D07 的容器更新、跨平台安装、退出、升级、降级拒绝和卸载数据保留验收；不包含托管 SaaS 和付费功能。

- [ ] 完成 60 个标注案例，正例/负例分开统计；fake Provider 测试与真实模型评测分开报告。
- [ ] 以 100 章/30 万汉字/500 实体执行本地性能基准，记录机器、P50/P95、冷/热差异。
- [ ] CI 跑后端、前端类型/build/组件测试、核心 E2E、Rust 测试、Docker 构建和三平台打包。Windows/Linux 使用 tauri-driver/WebDriver；macOS 按官方自动化支持限制用真实机器人工验收补齐；不把真实 API Key 放入默认 CI。
- [ ] 本地安全用例覆盖 Origin/Host、路径、备份和密钥；测试服务中断/两个标签/磁盘写失败。
- [ ] 按下表实际走完，再更新“已完成”；新工作台达到功能对等前不移除 Lite 入口。

| 验收 | 必须观察的结果 |
|---|---|
| 导入 20+ 章旧稿 | 文本一致，拆分可纠正，不自动调用全书 AI |
| Docker 安装启动 | Compose 启动、认证、刷新/SSE、重启持久化、更新恢复，两个 CPU 架构均验收 |
| 独立安装启动 | 无 Python/Node/Rust 的三平台可安装启动；Windows WebView2 离线安装路径可用，不弹控制台/浏览器 |
| 桌面生命周期 | 连点图标只激活原窗口；退出确认保存，引擎崩溃可恢复，正常退出无遗留进程 |
| 升级与卸载 | 数据先备份再迁移，迁移失败可恢复；卸载默认保留作品和备份 |
| 三章连续写作 | App 内自动保存、切章、重载、重连无静默丢稿 |
| 三候选比较 | 同一输入版本、不同走向、采用只改草稿 |
| 故事错误发现 | 证据能打开、提示等级准确、误报可说明 |
| 选择提案确认 | 未选事实仍待确认，旧审核不能提交 |
| 运行恢复 | SSE 断连可接回，重启不重复应用，未知计费不自动重发 |
| 历史恢复 | 当前草稿被保留，正文/正典/知识/伏笔同版本 |
| 完整备份恢复 | 新目录能继续创作，候选/报告/历史齐全，无凭证 |
| 未配置模型 | 编辑、规则、确认、备份全部可用，演示标识清楚 |

## 3. 发布前统一命令

命令在 T00—T10 建立后执行；现在不要将其误读成现有脚本。

```powershell
.venv\Scripts\python.exe -m pytest tests/v1 -q
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
npm --prefix frontend run test:e2e
cargo test --manifest-path frontend/src-tauri/Cargo.toml
powershell -File scripts/build-desktop.ps1
# macOS/Linux runner：bash scripts/build-desktop.sh
docker compose build
docker compose up -d --wait
.venv\Scripts\python.exe scripts/acceptance_v1.py --temporary-project
.venv\Scripts\python.exe scripts/benchmark_v1.py --chapters 100 --characters 300000 --entities 500
```

全量 legacy 测试另跑并与 T00 基线对比。真实模型评测使用用户已配置的测试 profile 和受控预算，明确发送内容、调用数和预计费用，不把网络失败计作规则通过。

## 4. 直接交给 Luna 的启动提示

> 请实施 `docs/superpowers/specs/2026-09-05-storyos-v1-final-design.md`，按本交接计划 T00—T10 逐项推进。先核验工作区状态和现有测试，再建立可靠存储/迁移/提交内核，然后逐片交付新工作台和 AI 闭环。以本次方案为 V1 范围，不照搬旧大规划中的全部愿景。所有真实作品保持不动，迁移写新目录。默认单 Agent 实施；不复制 PlotPilot 代码或提示词，不引入多 Agent 产品平台、云同步和自动连写。V1 必须同时交付 Docker 网页服务和 Release 完整跨平台 App，遵守双形态规格；T00 验证容器与各系统打包引擎/IPC，不能只提供开发服务器或 Windows 单平台成品。每项提供实际测试证据，出现差异先查代码；可自行解决常规实现选择。优先保证不丢稿、审核版本一致、提案显式确认、任务可恢复和完整导出。完成 T10 验收才称 V1 完成。
