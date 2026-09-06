# StoryOS V1 实施进度

更新时间：2026-09-05

当前在 `main` 工作区实施，因为沙箱对 `.git` 目录只读，创建 `codex/storyos-v1` 分支和 linked worktree 均被 Git 拒绝。现有 Lite 代码、`my-novel` 和方案文档未删除或覆盖。

## T00：进行中

已完成：

- 新增 `storyos_v1.storage`：SQLite WAL、外键、busy timeout、FULL synchronous、显式 `ProjectSession` 和事务回滚。
- 新增 Lite 导入器：目标新目录、正文规范化与哈希、实体/事实/关系/知识导入、来源问题报告、幂等导入、忽略设置和密钥内容。
- 新增 Python 引擎开发入口和最小健康/鉴权 API。
- 运行时可托管编译后的工作台静态资源，首页注入短期进程 token；API 通过 Bearer 鉴权。
- 新增 Dockerfile、Compose、`.dockerignore` 和 Docker 持久卷配置骨架。
- 新增 Tauri 2 宿主、权限骨架、PyInstaller onedir 规格和 Windows/Unix 构建脚本骨架。
- 新增 T00 存储/迁移测试（待 pytest 环境可用时运行）。

验证证据：

- bundled Python 3.12.14 / SQLite 3.53.1：事务失败后章节行数保持 0；WAL、外键和工程会话身份检查通过。
- 临时 Lite 项目导入、敏感设置排除、第二次相同清单导入幂等通过。
- 引擎 `health`、未授权 401、Bearer 授权的 `/api/v1/project` 通过。

阻塞/未完成：

- bundled Python 无 pytest；pip 访问 PyPI 被沙箱网络策略拒绝，因此 `pytest tests/v1` 尚未执行。
- Node 静态检查、前端 build/typecheck/test 和 Docker Compose 配置校验已在当前工作区通过；浏览器 E2E 尚未配置。
- `.git` 只读，无法切分支或提交；不影响工作区新增文件，但后续提交需由具备 Git 写权限的环境完成。
- Tauri、PyInstaller 和 Docker 尚未在目标平台真实打包；当前是 T00 纵切骨架，不能称 V1 完成。

## T02：定向实现已通过

- 章节正文使用不可变 revision 和乐观锁；旧 revision 保存返回 `revision_conflict`。
- commit 仅提升显式选择的 proposal；审计指纹过期、幂等键重复载荷和事务注入失败均有断言。
- restore 先保留当前章节指针为 checkpoint，再创建新的恢复 commit；目标历史仍可追溯。

验证证据：bundled Python 的 T02 定向断言通过（审计过期、选中提案、幂等、回滚、恢复）。

## T03：写作垂直切片进行中

- `storyos_v1.api.http.api_request` 已提供 project、chapters GET/POST、chapter GET/PUT；旧 revision 返回 409。
- stdlib runtime 已转发这些 API，并提供静态工作台、800ms 自动保存、Ctrl/Cmd+S、中文 composition 保护和专注模式。
- `storyos_v1.app:create_app` 提供可选 FastAPI 同一 API 传输；Docker 当前使用依赖更少的 stdlib 入口，便于先启动。

验证证据：T03 API core、runtime API、静态首页 token 注入和 Python compileall 通过；前端 app/build 脚本 Node 语法检查通过。

## T04：基础能力已落地

- TXT/Markdown preview 支持 BOM UTF-8、UTF-8、显式 GB18030，统一换行、章节标题拆分并保留问题列表。
- SourceRef 绑定 chapter/revision/Unicode 区间/quote hash，解析结果区分 exact、stale、missing。
- author/POV 检索按 project 和章节时序隔离；POV scope 不读取目标章节之后或其他 POV 的正文。

## T05：任务与 Provider 骨架已落地

- ModelRequest 严格区分 text/json；FakeProvider 只用于测试，未配置 Provider 明确返回 provider_unavailable。
- Job/JobEvent 记录持久化，支持幂等创建、queued/running 租约、heartbeat、取消、完成、事件回放和手动 retry；outcome_unknown 不自动重试。
- Worker 只写入真实 Provider 结果或有类型的失败，不伪造 AI 成功。

## T09：备份核心已落地

- 使用 SQLite online backup 生成含 manifest/schema/hash 的完整 ZIP，包含正文、历史 revision、正典、候选、审计、任务和成本元数据。
- 恢复严格拒绝额外 ZIP 成员、越界数据库大小、校验和错误和非空目标，并验证 project identity 与关键表计数。
- 版本 API 可读取 commit/checkpoint 历史；导出 API 登记受控 manuscript/backup artifact，服务端不接受客户端任意路径。

## T06/T07：候选与确认闭环基础已落地

- Candidate batch 固定 chapter revision、契约 revision 和 head fingerprint，最多三张卡；采用只创建正文新 revision，并用幂等键防止重复应用。
- Proposal 默认 pending；reject 保留历史；audit 记录输入指纹；commit API 只接受审计对应版本和显式 selected proposal，未选提案保持 pending。
- ContextRequest 提供 author/POV 可见性和硬字符预算；图谱查询限制 hops/节点数，伏笔线程支持持久列表与创建。
- Findings/waivers API 已绑定 audit 输入 revision；豁免带范围与理由，不修改正文或正典。

最近验证：`npm.cmd --prefix frontend run typecheck`、`npm.cmd --prefix frontend test`（当前无前端测试文件）和 `npm.cmd --prefix frontend run build` 通过；`docker compose config --quiet`、`cargo fmt --check` 通过。Docker daemon 未启动，无法在本机构建镜像；Cargo 依赖下载被网络凭证错误阻断；Python 运行时当前缺少标准库/pytest，后端测试需在完整 3.12 环境复跑。

## Lite 工作台迁移：已恢复

- `frontend/index.html` 和 `frontend/styles.css` 已恢复 Lite 原有的信息架构：故事骨架向导、章节/检索/正典左栏、章节契约与摘要/候选卡、局部关系图谱、图谱问答、伏笔追踪、问题面板、设置和提交/回滚/导出入口。
- `frontend/app.js` 已加入 DemoAdapter，`?demo=1` 下上述入口使用一套完整的雾港来信演示数据，可新建/保存章节、搜索、加实体和关系、抽卡、审查、提交和导出。
- 同一前端通过 HostAdapter 将核心章节、图谱、线程、检索和导出请求映射到 `/api/v1`；未接入模型 worker 的能力会明确返回空候选或待接入状态，不伪造 AI 成功。
- 预览服务继续使用 `http://127.0.0.1:4173/?demo=1`，构建后刷新页面即可看到迁移后的 Lite 工作台。

## D03/D05：桌面引擎与模型配置纵切已推进

- Tauri sidecar 通过 `--handshake` 启动：Rust 生成进程内会话令牌，经 stdin 发送受控项目路径，等待 Python 单行 ready；窗口关闭或父管道 EOF 会回收引擎。
- Rust IPC 只接受固定 operation 名并映射到白名单 `/api/v1` 路由，包含章节、契约、检索、图谱、线程、候选、审查、提交、版本、导出和任务；不暴露任意 URL、token 或文件路径代理。
- 新增 `/api/v1/settings/model` 和 `/api/v1/settings/model/test`；配置默认为进程内存/环境变量，API 只返回脱敏 Key 提示。OpenAI 兼容 Provider 支持 text/json 严格校验、超时与 typed provider 错误。
- HTTP runtime 启动持久任务 worker；任务结果写回 `jobs/job_events`，无模型配置时记录 `provider_unavailable`，不会伪造成功。
- Candidate 支持显式 reject；实体 references API 返回事实、关系和知识来源，保留项目隔离。
- 版本 API 增加受限正文 unified diff；artifact 下载在 HTTP runtime 侧校验路径、大小和 SHA-256 后才返回文件，Rust IPC 使用独立 metadata 路由。

Next: run the full Python test suite when a complete Python 3.12 environment is available, then validate Docker dual-architecture builds and Tauri release packaging on target runners.

## V1 continuation (2026-09-05)

- Added persisted Lite story-skeleton setup in SQLite (project_meta.setup_json) with GET/PUT /api/v1/setup.
- Setup completion materializes character entities and declared relations in one transaction; repeated completion is idempotent.
- Added `/api/v1/templates` and wired web/Desktop HostAdapter state, templates, and setup writes to the shared API.
- Entity reference queries now honor an optional chapter_revision_id filter and preserve evidence sources.
- Remaining release blockers are environment validation: Python dependency installation, Docker daemon image build, and four-target Tauri/PyInstaller packaging runs.

### V1 continuation addendum

- Text/Markdown import now persists a reviewable preview in `legacy_imports` and returns a stable `import_id` from `POST /api/v1/imports/preview`.
- `GET /api/v1/imports/{id}` reopens a persisted preview and exposes its applied status/result for restart-safe review.
- `POST /api/v1/imports/{id}/apply` validates selected ordinals, creates immutable chapter revisions in one transaction, and records idempotency results. Reusing a key with a different selection or applying the same import with a different selection returns `revision_conflict`.
- Web and desktop HostAdapter routes expose import preview/apply through the shared API; Tauri keeps both operations behind the fixed IPC whitelist.
- Manual canonical writes now cover entity, relation, and fact creation through `/api/v1/entities`, `/api/v1/relations`, and `/api/v1/facts`; the migrated Lite actions use these routes and no longer write demo-only JSON in web/Desktop mode.
- Graph responses now retain entity definitions/aliases and relation evidence metadata (`source_refs`, `evidence_count`, `evidence_status`) for the migrated inspector and SVG graph.
- Version-bound review, commit, snapshot listing, and restore are wired from the Lite actions to the shared API. When model rules are unavailable, review and candidate generation report an explicit pending/provider status instead of a fabricated AI result.

## 下一阶段：AI 叙事导演（已纳入计划，待 V1 发布门槛后实施）

设计规格：[AI 叙事导演下一阶段设计](../superpowers/specs/2026-09-05-ai-narrative-director-design.md)。

这一阶段把当前“候选卡”升级为作者可控的叙事决策闭环：抽卡/锁卡 → 生成三条本章剧情方向 → 选择或合并 → 生成大纲 → 生成正文草稿 → 连续性审计 → 提案确认。它复用现有 ContextRequest、Provider gateway、Job/JobEvent、chapter revision、proposal、audit 和 commit，不允许 AI 静默修改正典。

阶段交付边界：

- 持久化五类创作卡及卡组/随机种子/锁定状态；
- `chapter.direction.generate`、`chapter.outline.generate`、`chapter.draft.generate`、`chapter.continuity.audit` 四类类型化任务；
- 整书脉络的故事状态感知混合 RAG：全书地图、情节线/伏笔账本、章节记忆、实体状态和原文证据分层检索；LLM 只做已过滤候选的查询扩展、重排和压缩，Embedding 保持可插拔；
- 向量模型 profile 已确定：独立 App/Docker 默认 `Qwen3-Embedding-0.6B`，GPU 质量档为 4B，`BAAI/bge-m3` 用于 dense+sparse+multi-vector；云端保留阿里百炼 `text-embedding-v4` 和 OpenAI `text-embedding-3-large` 的 OpenAI-compatible 适配器，切换模型必须重建独立索引；
- 方向比较、整条选择、节拍锁定、方向合并和局部重生成；
- 大纲确认、正文写入草稿/候选区、断线恢复、过期指纹拒写；
- 人物、关系、事实、伏笔变化进入 pending proposal，沿用现有审计与确认事务。

不纳入本阶段：自动连写整本书、多 Agent 产品平台、自动确认正典、多人协作和云端长任务编排。

## V1.1 implementation checkpoint (2026-09-05)

- Task 1 card domain is implemented in `storyos_v1/writing/cards.py` with five first-party card types (event, conflict, revelation, cost, image), deterministic seeded draws, immutable card-set input fingerprints, lock/unlock, replacement, and chapter-revision stale checks.
- Added `card_sets` and `story_cards` SQLite tables with project-scoped foreign keys.
- Added transport-neutral routes: `POST/GET /api/v1/card-sets`, card lock, and card replacement. Invalid counts/card ids return an explicit API error; stale chapter revisions return `409 card_stale`.
- Added focused tests in `tests/v1/test_story_cards.py` for deterministic replay, locked-card preservation, stale rejection, invalid count, and project isolation.
- Focused pytest execution is still pending because the available bundled Python executable does not include its standard library (`encodings`); the system Python launcher reports no installed Python.

### V1.1 RAG checkpoint (2026-09-05)

- Added persistent `story_memories`, `memory_chunks`, and `embedding_indexes` projections. Book/chapter memory builders preserve source revision ids and deterministic fingerprints.
- Added `retrieve_story_context` with project, chapter order, POV, and requested thread filters applied before deterministic ranking; the result carries sources, omitted sources, and a stable context fingerprint.
- Added bounded optional reranking through the existing Provider contract. Invalid or failed reranker output falls back to deterministic scores and never expands the filtered candidate set.
- Added local lazy Sentence Transformers and OpenAI-compatible cloud embedding adapters. The default profiles cover Qwen3-Embedding-0.6B, BAAI/bge-m3, Alibaba text-embedding-v4, and OpenAI text-embedding-3-large; model/dimension/index-generation metadata is stored separately.
- Added focused RAG and embedding tests. Python execution remains pending because the available bundled executable has no standard library.

### V1.1 narrative-session checkpoint (2026-09-05)

- Added revision-bound `generation_sessions`, `direction_options`, `direction_decisions`, and `draft_runs` tables.
- Added `create_generation_session` and restart-safe reads carrying chapter revision, contract/head snapshots, card-set fingerprint, context manifest/fingerprint, workspace revision, and input fingerprint.
- Added direction option persistence (one to three distinct titled options) and idempotent decision recording. Decisions re-check chapter/contract/canon snapshots and mark the session `stale` with `generation_stale` on any mismatch.
- Added `/api/v1/narrative/sessions`, `/directions`, and `/decision` routes with project isolation and explicit stale/validation errors.
- Added focused narrative session tests. Backend pytest remains pending until a complete Python 3.12 runtime is available.

### V1.1 typed narrative-task checkpoint (2026-09-05)

- Added typed request builders for `chapter.direction.generate`, `chapter.outline.generate`, `chapter.draft.generate`, and `chapter.continuity.audit`.
- Direction JSON validation enforces one to three distinct options with beats, impact, risk, proposal, and hook fields; entity/thread references use explicit StoryIDE id shapes.
- Outline and audit remain structured JSON tasks; draft generation is a separate plain-text contract and rejects empty or non-text results.
- Added focused tests for three-way direction output, plain-text drafts, and invalid references.

### V1.1 narrative-worker checkpoint (2026-09-06)

- Wired `chapter.direction.generate`, `chapter.outline.generate`, `chapter.draft.generate`, and `chapter.continuity.audit` into the persistent one-shot worker while preserving the existing generic `ModelRequest` job path.
- Direction results now validate and persist into `direction_options`; outlines and drafts persist as restart-safe `draft_runs`; audit results persist into `audit_reports`, active findings, and pending proposals without mutating canon.
- Added model-call accounting with provider/model/status/usage/duration and artifact links. Typed provider failures, timeouts, invalid outputs, stale generation sessions, cancellation, manual retry, and unexpected unknown outcomes remain explicit.
- Expired worker leases are recovered as replayable `outcome_unknown` events and are not automatically replayed, preventing an unknown provider side effect from being duplicated.
- Added `tests/v1/test_narrative_worker.py` covering all four task handlers, failure classification, retry, cancellation, model-call accounting, and lease recovery.
- Added shared API enqueue routes for direction, outline, draft, and continuity audit jobs. Staged draft application now uses one optimistic transaction to create a new immutable chapter revision, mark the draft applied, preserve pending proposals, and record idempotency.
- Added `tests/v1/test_narrative_apply.py` covering idempotent queueing, safe draft application, pending proposal preservation, and stale-generation rejection.
- Verification in the current environment: frontend typecheck/tests/build, Docker Compose config, Rust formatting, and `git diff --check` pass. Backend pytest is still blocked because no Python runtime is installed/registered on this machine.

## Pause point and unfinished work (2026-09-05)

The repository is intentionally paused at a reviewable backend checkpoint. The following work remains before calling V1.1 complete:

- Restore a complete Python 3.12 environment with standard library and pytest, then run the full `tests/` and `tests/v1/` suites. The current bundled executable stops at startup because `encodings` is missing.
- The typed narrative tasks are now wired into the persistent Job/JobEvent worker and Provider model-call accounting; their focused integration tests are present but require a complete Python 3.12 runtime to execute.
- The safe narrative enqueue/apply API slice is implemented; the remaining follow-up is broader outline/draft/audit API contract coverage, Lite panel integration, and release-level validation.
- Implement the safe narrative apply flow: outline confirmation, draft/candidate staging, continuity audit, pending character/relation/fact/thread proposals, stale fingerprint rejection, and explicit author commit.
- Add the Lite narrative-director panel for card draw, three-way direction comparison, beat locks, merge/regenerate actions, outline confirmation, draft staging, audit findings, and stale-session recovery. Keep DemoAdapter and real HostAdapter behavior aligned.
- Finish the independent-app delivery path: Tauri IPC parity for new narrative routes, sidecar lifecycle validation, PyInstaller builds, Docker image builds, and release artifacts for Windows/macOS/Linux. The target installation forms remain Docker web service or complete cross-platform release app.
- Add release-level E2E and backup/restore coverage, including embedding index isolation when switching models or dimensions. Validate local model cache handling and cloud embedding settings without persisting secrets.
- Review all templates and prompts against the reuse policy: retain only architecture ideas and task taxonomy from Denova/PlotPilot; do not ship their source, original prompt packs, or unauthorized novel materials.

Last pushed commit: `d52989f` on `main` (`https://github.com/SZWzz/StoryIDE`).
### V1.1 runtime recovery checkpoint (2026-09-06)

- Bundled workspace Python is usable at Python 3.12.14; pytest 8.4.2 is installed in that runtime.
- Focused narrative/job verification passes: 18 tests passed across worker, safe apply, narrative task/session, and job suites.
- Full pytest completes with two unrelated existing failures in legacy import newline expectations and restore revision setup; those areas were not changed in this continuation.

### V1.1 Lite/Tauri delivery checkpoint (2026-09-06)

- Added the five-step Lite 叙事导演面板: cards, directions, outline, draft preview, and audit. DemoAdapter supports the complete deterministic flow; HostAdapter maps the same flow to the shared narrative/job API.
- Generated text remains a read-only preview until the author stages it into the editor or explicitly applies it as a new working revision. Pending proposals remain pending, and canon submission remains an explicit author action.
- Added fixed Tauri IPC mappings and route tests for narrative/card operations, draft apply, job lifecycle, and incremental job events. `cargo fmt --check` passes.
- Frontend unit tests (3), syntax checks, typecheck, build, local HTTP smoke checks, and the focused Python suite (18) pass. Rust tests remain blocked before compilation by crates.io Schannel TLS credentials; offline mode lacks `tauri-plugin-single-instance`.
- Follow-up hardening aligned DemoAdapter's outline/draft/audit inputs with HostAdapter and made draft staging preview-only until the author edits or explicitly applies it; the frontend regression suite now has 5 passing tests.

## V1.1 后续 UI/UX 调研：macOS Liquid Glass（2026-09-06）

用户已将 UI 风格指定为 macOS Liquid Glass，并明确要求同时改进交互逻辑。本轮完成调研与计划拆分，暂未修改 UI 实现。

- 视觉方向：Liquid Glass 只覆盖导航、工具栏、侧栏、检查器和临时浮层；中心正文使用稳定标准材质，保证长文本阅读和编辑可读性。
- 交互方向：以作者决策状态机为中心，显式区分预览、放入编辑器、保存工作版本、安全 apply 和提交正典；stale、取消、重试、未知结果、重复点击和未保存冲突均需有恢复路径。
- 布局方向：右侧叙事导演、图谱、伏笔和问题面板改为可折叠/可收起上下文工具层；窄窗口使用抽屉或覆盖层，不将所有面板堆成长页面。
- 无障碍方向：统一 focus ring、键盘操作、必要的 aria-live、reduced-motion、reduced-transparency 和高对比度 fallback。
- 验收方向：增加视觉检查与行为测试，覆盖桌面/窄窗口、刷新恢复、模型不可用、异步任务、revision 冲突和 Web/Tauri parity。详细任务已写入根目录 `task_plan.md`。

### V1.1 Liquid Glass shell implementation slice (2026-09-06)

- 已在 Lite 工作台加入可持久化的“导航 / 专注 / 检查器”顶部控制，左栏和右栏可以独立收起，专注模式保留中央正文。
- 已加入 Liquid Glass 基础 token、功能层半透明材质、键盘可见 focus ring、`prefers-reduced-transparency` 和不支持 backdrop blur 时的降级样式。
- 新增 `frontend/workspace-ui.js` 纯状态模块；前端回归测试由 5 项增至 7 项，typecheck、build、语法检查与本地 HTTP 冒烟检查通过。
- 当前仅完成 shell 基础层；右侧 section 渐进披露、窄窗口抽屉、完整快捷键/焦点顺序、截图验收和高对比度验证仍在 V1.1 后续计划中。

### 0.1.1 Luna remediation implementation (2026-09-06)

The follow-up plan is implemented on `codex/v0.1.1-ui-interaction-fixes`. The authoritative acceptance table is in [`docs/implementation/v0.1.1-acceptance.md`](v0.1.1-acceptance.md). The branch has behavior evidence for save races, draft acceptance protection, rail geometry/focus, narrow drawers, and the native director dialog. It also has frontend/browser, backend, PyInstaller, Rust, and NSIS evidence. This is a release candidate only: interactive installed-GUI relaunch/exit, real-provider persistence, the full visual matrix, and independent review are not yet verified.
