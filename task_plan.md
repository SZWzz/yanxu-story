# StoryIDE V1.1 continuation plan

## 2026-09-06 当前代码核查后的下一阶段规划

最新规划入口：[可信写作闭环与可恢复 Beta / Luna 交接](docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md)。本轮仅核查和规划，未实施产品修复。

当前代码仍存在审查门槛可绕过、非 fact 提案虚假 accepted、版本恢复未恢复完整正典状态等 P0 缺口，已用临时项目复现。因此下方历史“V1 closeout complete / 剩余仅环境门槛”不能作为当前完整产品完成声明。按新计划 L00—L08 推进；现有 RAG/Worker 功能不重复开发。

## 2026-09-06 V1 closeout final

目标：以当前 RAG 闭环为基础完成 V1 发布候选，不再扩展未经验证的新功能。所有阶段继续遵守本地优先、作者可控、失败可见、项目隔离和 Provider secret 不落盘的边界。

### P0 — 发布链路闭环

- [x] 建立真实 RAG E2E：设置 → Embedding 测试 → `rag.index.rebuild` Job → Worker → 索引激活 → 向量检索 → Reranker → deterministic fallback。
- [x] 增加本地 HTTP Provider Stub，验证 Embedding/Reranker 请求模型、维度、usage、失败映射和 Key 不进入数据库/备份。
- [x] 验证 Web 与 Tauri 的 Job 查询、事件游标、取消、重试、刷新恢复和旧索引保留行为；Tauri route contract 已覆盖，原生编译受环境限制。
- [x] 整理计划与验收文档，把历史阶段记录与当前 V1 门槛分离，消除已完成项仍显示未完成的问题。

P0 exit criteria：真实 Provider Stub 链路通过；取消、失败、重试、unknown outcome 均有明确状态；全量 Python、前端、浏览器和可用的 Tauri/Docker 检查通过。

### P1 — 设置体验与索引性能

- [x] 设置页增加索引 Job 的取消按钮、阶段、片段进度、失败原因和重试入口。
- [x] 刷新设置页后恢复正在运行的重建任务；Web/Demo/Tauri 状态和文案保持一致。
- [x] 将 Reranker 测试入口接入 Web、Demo、Tauri，不只保留后端接口。
- [x] 将索引写入改为批量事务，按 `content_sha256` 增量重建未变化章节，并缓存 workspace revision 对应的索引状态。
- [x] 增加 1,000 chunk 的索引批处理回归，10,000 chunk 留作真实大书基准环境的后续扩展。

### P2 — 检索质量与 V1.1 后续

- [x] 建立固定查询、预期章节和允许误差的 RAG evaluation fixtures。
- [x] 冻结当前 lexical/vector/reranker 分层顺序、候选可见性、`top_n` 和字符预算边界，并以固定查询集回归；细调权重列为 V1.1 质量迭代。
- [x] 评估自动 stale-trigger、厂商专用本地模型和项目级持久化设置，明确它们不阻塞 V1 发布。

### Scope guard

- P0 未完成前不引入新的 RAG Provider 类型或新的 UI 大改。
- AI 结果仍必须停留在可审阅、可取消、可重试的阶段，不直接写入正典。
- 当前工作树已有用户修改，V1 收尾继续在现有工作树上进行，不做破坏性清理。

V1 closeout verification: `pytest -q`、`npm --prefix frontend test`、`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`STORYOS_PYTHON="$(command -v python)" npm --prefix frontend run test:browser` 和 `git diff --check` 均通过；`cargo` 与 `docker` 当前环境不可用，已记录为环境门槛。

下方内容是历史阶段记录，保留用于追溯；本节是当前 V1 状态的权威入口。

## 2026-09-06 V1.1 quality and release-hardening checkpoint

- [x] RAG evaluation：新增标准化 `evaluate_retrieval()`，固定查询集扩展到 20 条，覆盖 Recall@1、Recall@k、MRR 和逐条排名详情。
- [x] Index lifecycle：stale 状态增加 `rebuild_recommended` 明确标记；章节变化只提示重建，不自动上传、自动替换或自动入正典。
- [x] Large-book baseline：完成 10,000 chunk / 256 batch 回归，当前本机实测约 0.61 秒；后续只在真实模型环境补内存与端到端延迟数据。
- [x] Durable settings：非敏感 RAG 配置写入项目 `project_meta.rag_settings_json`；API Key 使用 macOS Keychain/freedesktop Secret Service，缺失时显式退回进程内存，绝不写入项目数据库或备份。
- [ ] Release environment gate：Cargo 原生 Tauri 编译和 Docker compose 校验仍待具备对应工具的 CI/主机执行。

V1.1 当前可继续的质量工作是模型真实数据集上的权重调优；功能面不再扩大，仍保持作者确认、手动重建和失败可见边界。

## 2026-09-06 RAG continuation checkpoint

Status: RAG settings, task-aware Embedding, vector recall, Reranker fallback, and durable asynchronous index rebuild are complete for V1.1. Remaining release work is limited to environment-gated desktop/browser matrix checks and future provider-specific optimizations.

- [x] RAG settings model: process-local/project-scoped values, profile defaults, validation, environment fallback, explicit disabled state.
- [x] RAG settings API: redacted GET/PUT, saved-key preservation/clear, real embedding connection test, explicit provider error mapping.
- [x] RAG settings surfaces: Web/Demo/Tauri route parity, settings UI, local-first privacy copy, browser coverage.
- [x] Embedding index lifecycle: content hashes, model/dimension/chunker generation, rebuild/status, stale-index handling, no vector mixing.
- [x] Retrieval integration: vector recall after visibility filtering, deterministic lexical fallback, and provider mismatch/unavailable fallback.
- [x] Provider contract: query/document task prefixes, usage/input hashes/model revision metadata, and incompatible-batch rejection.
- [x] Reranker adapter: explicit `POST /rerank` contract, `reranker_model` wiring, connection-test path, and deterministic fallback on failure.
- [x] Durable index rebuild jobs: `rag.index.rebuild` Job/JobEvent task with progress, cancellation-safe activation, retry support, and asynchronous API/UI polling.

Next implementation slice: no remaining RAG closure item; keep provider-specific adapters and automatic stale-trigger policy as post-V1.1 improvements.

## 2026-09-06 0.1.1 Luna remediation execution

Status: in progress. Branch: `codex/v0.1.1-ui-interaction-fixes`. Baseline: `bad7c99c303730b48a617616e2fa6957fa6bf7a8`.

The authoritative implementation order is `docs/superpowers/plans/2026-09-06-v0.1.1-luna-remediation.md`: tasks 1 through 7, with RED/GREEN evidence for each behavior change. Historical V1.1 continuation entries below are preserved.

- [x] Task 1 — Browser regression infrastructure and RED evidence
- [ ] Task 2 — Save coordination and navigation protection (R1)
- [ ] Task 3 — Draft review/apply boundary (R2)
- [ ] Task 4 — Rails, breakpoints, focus, and keyboard (R3/R4/R5)
- [ ] Task 5 — Director workspace and Liquid Glass UI (R6/R7)
- [ ] Task 6 — End-to-end and desktop release-candidate acceptance
- [ ] Task 7 — Independent review, records, and handoff

### 0.1.1 errors encountered

| Error | Attempt | Resolution |
|---|---:|---|
| Git worktree creation was denied by the default sandbox while locking `.git/refs` | 1 | Re-ran the user-approved `git worktree add` with elevated Git metadata permission; isolated branch created successfully |
| System `python` is not on PATH | 1 | Confirmed bundled Python 3.12.14 at `C:\Users\shenz\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe`; use it for verification |

Goal: resume the paused implementation checkpoint by integrating the typed narrative tasks with the persistent worker, then verify the safe failure/recovery behavior without weakening author control.

## Phases

- [x] Phase 1 — Reorient and establish the failing baseline
  - Inspect the narrative task contracts, Job/JobEvent service, worker, Provider contract, and focused tests.
  - Confirm the available Python/runtime constraints and record exact failures.
- [x] Phase 2 — Integrate typed narrative tasks into the persistent worker
  - Route the four narrative task types through the existing durable job lifecycle.
  - Preserve typed text/JSON validation, provider accounting, cancellation, retry, and restart semantics.
- [x] Phase 3 — Add focused integration coverage
  - Cover provider unavailable, timeout, invalid output, retry, cancellation, and restart recovery.
  - Run the strongest available verification and distinguish environment blockers from product failures.
- [x] Phase 4 — Implement safe narrative draft application
  - Queue direction/outline/draft/audit jobs through the shared API.
  - Apply staged draft output as a new immutable revision with idempotency and stale checks.
- [x] Phase 5 — Handoff
  - Update implementation progress and session log.
  - Report changed files, verification evidence, and remaining release blockers.

## Constraints / decisions

- Do not silently mutate canon or committed manuscript content from AI work.
- Keep provider-unavailable and unknown-outcome behavior explicit; never fabricate AI success.
- Preserve existing user changes and avoid destructive Git operations.

## 2026-09-06 verification handoff

- Bundled Python is available at `C:\Users\shenz\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe` and reports Python 3.12.14; `python` remains absent from PATH and `py -0p` still reports no registered runtimes.
- Installed pytest 8.4.2 into the bundled runtime and ran the focused narrative/job suite: 18 passed.
- Full pytest ran to completion with 2 unrelated existing failures in `tests/v1/test_legacy_import.py` and `tests/v1/test_restore.py`; neither their production files nor their assertions are part of this continuation diff.
- Fixed deterministic queue selection for same-second jobs by using SQLite insertion order as the tie-breaker, and corrected the narrative worker fixture so artifact tests do not leave an unrelated direction job queued.

## Errors encountered

| Error | Attempt | Resolution |
|---|---:|---|
| `AGENTS.md` and `RTK.md` are absent from the workspace | 1 | Follow the instructions included in the user message and repository docs |
| Initial PowerShell plan-file listing used an invalid `${variable}:` interpolation | 1 | Corrected the interpolation before reading the files |
| Bundled Python lacks the standard library `encodings` module; system Python/pytest unavailable per prior log | prior session | Re-check during Phase 1; do not treat as a product failure |
| `python -m pytest tests/v1/test_narrative_worker.py -q` cannot start because `python` is not on PATH | 1 | Checked `py -0p`; no installed Python runtimes are registered. Continue with test-first artifacts and static checks until a runtime is available |
| Requested `tests/v1/test_commits.py` while inspecting neighboring tests, but that file does not exist | 1 | Use the repository's actual `test_commit_invariants.py` and related test files |

## 2026-09-06 V1.1 Task 5/6 continuation

- [x] Task 5 Lite 叙事导演面板：抽卡、三路方向、节拍锁定、大纲、草稿只读预览、连续性审计与作者控制的应用入口。
- [x] Task 5 DemoAdapter/HostAdapter parity：Demo 模式可走完整演示闭环，真实模式映射共享 `/api/v1` narrative/job routes。
- [x] Task 5 frontend delivery checks：unit tests, syntax checks, typecheck, build and local HTTP smoke check pass.
- [~] Task 5 browser click-through：blocked by the CUA runtime failing to initialize its kernel assets; no browser pass is claimed.
- [x] Task 6 Tauri fixed IPC routes：narrative/card/job operations are whitelisted and mapped to fixed project routes; job event cursors now forward as `after` query parameters.
- [~] Task 6 Rust transport tests：`cargo fmt --check` passes, but `cargo test` is blocked before compilation by crates.io Schannel TLS credentials; offline mode also lacks `tauri-plugin-single-instance`.

## V1.1 follow-up: Liquid Glass UI/UX improvement research

Goal: 在现有 Lite 工作台与叙事导演功能之上，建立面向 macOS/Tauri 的 Liquid Glass 视觉层，同时重构界面交互逻辑，让写作内容、AI 任务状态和作者确认边界清晰可控。此阶段先做审计、设计和验收标准，不立即改实现。

### Design decisions

- 以 macOS/Tauri 桌面窗口为主目标，Docker Web 与桌面继续共享同一套 DOM、状态机和交互语义。
- Liquid Glass 只用于导航、工具栏、侧栏、检查器和临时浮层等功能层；中心正文编辑区使用稳定的标准材质，避免透明、模糊和动效干扰长文本阅读。
- 采用“编辑内容层 / 工作台功能层 / 临时反馈层”三层结构。普通玻璃用于有大量文字的侧栏和检查器，clear 玻璃只用于有丰富背景的临时控件或图谱浮层。
- 视觉变化必须有不透明/提高对比度/减少透明度的降级方案；颜色、边框、阴影和图标不能只靠颜色表达状态。
- 交互以作者控制为中心：AI 结果先是预览或 pending，staging 不等于保存，apply 不等于提交正典；所有 stale、取消、未知结果和冲突都提供恢复路径。

### UI/UX work packages

- [ ] UX-01 建立信息架构与状态地图：梳理章节、正文、契约、叙事导演、图谱、伏笔、审计、设置和底部操作的优先级；定义每个页面状态的唯一反馈位置。
- [ ] UX-02 建立 Liquid Glass token 层：材质厚度、背景模糊、边缘高光、分隔线、活动色、阴影、圆角、字号和间距；为普通窗口、暗色背景、减少透明度和高对比度分别定义 fallback。
- [ ] UX-03 重做桌面工作台 shell：顶部工具栏、左侧章节/故事导航、中央正文、右侧上下文检查器改成可折叠/可收起的浮层结构；保留正文最大阅读宽度和稳定滚动位置。
- [ ] UX-04 改造叙事导演交互状态机：明确 idle → cards → directions → outline → draft → audit → review/apply；上游修改时使下游结果显式 stale，步骤按钮显示不可用原因，并支持返回、重选、重生成和重新审计。
- [ ] UX-05 统一异步任务体验：任务按钮进入 running 后防重复提交；显示阶段/耗时/取消；区分 retry（同一输入）与 regenerate（新输入）；刷新后按事件序号恢复；outcome_unknown 只提供人工确认和安全重试入口。
- [ ] UX-06 统一正文与 AI 结果边界：草稿采用“只读预览 → 放入编辑器待审 → 作者编辑/保存 → 安全 apply → 单独提交正典”；覆盖未保存内容、覆盖前确认、revision 冲突、重复 apply 和回滚后的恢复路径。
- [ ] UX-07 重做侧栏密度与导航：章节树、搜索、正典、图谱、伏笔和问题面板采用可折叠 section；记住展开状态；当前上下文固定显示章节与 revision；避免右侧长页面把高优先级 AI 状态推到屏幕下方。
- [ ] UX-08 完善错误、空态和反馈：每个空态都给下一步动作；错误显示原因、影响和恢复按钮；全局 status 仅报告跨区域事件，局部面板负责局部错误，避免同一事件在多个位置出现相互矛盾的文案。
- [ ] UX-09 完成键盘、可访问性和响应式行为：可见 focus ring、合理 tab 顺序、Esc 关闭浮层、Enter/方向键操作 stepper、aria-live 只播报必要状态、reduced-motion/reduced-transparency 支持；窄窗口把侧栏变成抽屉，不把三栏全部堆叠成长页面。
- [ ] UX-10 建立验收与回归：桌面宽度、窄窗口、刷新恢复、模型未配置、超时、取消、stale、重复点击、未保存编辑和正典提交分别有行为测试；补充 Liquid Glass 与 fallback 的视觉截图检查。

### Acceptance gates

- [ ] 正文在默认、窄窗口、减少透明度和高对比度模式下都保持可读，玻璃效果不覆盖正文内容层。
- [ ] 所有 AI 操作均可观察、可取消或可恢复；重复点击不会产生重复任务或重复 revision。
- [ ] 作者能明确区分预览、工作版本、应用 revision 和正典提交；发生 revision 冲突时正文和草稿均不丢失。
- [ ] Web 与 Tauri 的同一操作拥有相同状态、文案和恢复逻辑，仅传输层不同。
- [ ] 浏览器行为测试与 Tauri route tests 可运行后，才将 UI/UX 阶段标记完成；仅通过静态构建不算完成。

### 2026-09-06 implementation slice

- [x] UX-01 已完成第一版信息架构/状态审计，并形成上述交互边界与验收标准。
- [x] UX-02 已落地基础 Liquid Glass token、普通材质 fallback、focus ring 和 reduced-transparency fallback。
- [~] UX-03 已落地顶部导航、左/右栏收起和专注模式；右侧各功能 section 的渐进披露与窄窗口抽屉仍待实现。
- [~] UX-09 已有基础响应式收起和键盘 focus 支持；完整快捷键、焦点顺序、移动抽屉和视觉验收仍待实现。

### 2026-09-06 continuation slices A and B

- [x] UX-04/UX-05 第一段: narrative downstream invalidation, active-task duplicate protection, persisted job recovery, cancel/retry/unknown-result actions, and refresh recovery hints.
- [x] UX-08 第一段: global and narrative status regions now use explicit `role=status` and `aria-live=polite`; local recovery actions remain adjacent to the affected task.
- [x] UX-09 第二段: narrative stepper arrow/Home/End navigation, Escape-to-close narrow drawers, mobile scrim click-to-close, reduced-motion/transparency fallbacks, and persisted inspector disclosure state.
- [x] Windows verification cleanup: preserve source line endings, serialize portable snapshot paths, and keep POSIX-only permission checks platform-aware.

### 2026-09-06 review hardening

- [x] Async narrative continuations are context-scoped; late results cannot overwrite a newly opened chapter/session.
- [x] Card drawing and all revision-affecting narrative actions have busy/duplicate protection; recovery failures preserve storage.
- [x] Mobile scrim focus semantics and live-region granularity are corrected; frontend contract coverage is now 15 tests.

### V1.1 completion-gate status (2026-09-06)

- [x] Backend full test suite and frontend contract/build checks are green in the bundled runtime.
- [~] Browser click-through and visual Liquid Glass acceptance remain blocked by the CUA kernel initialization failure; no interactive browser pass is claimed.
- [~] Rust transport tests remain blocked before compilation by crates.io Schannel TLS credentials; `cargo fmt --check` remains green.

- [x] UX-03/UX-07 第一段：右侧图谱、关系洞察、伏笔和问题面板改为原生 details disclosure，展开状态可持久化。
- [x] UX-09 第一段：窄窗口侧栏改为左右滑入式抽屉；移动端打开一侧时自动关闭另一侧，避免双栏重叠。
- [x] 为检查器状态和移动抽屉规则补充 3 个前端契约测试；前端测试从 7 个增加到 10 个。

## Authoritative V1.1 gate audit (2026-09-06)

The earlier blocked entries are historical snapshots from before the restored Python runtime and Cargo mirror were available. This final section is the authoritative status for the V1.1 handoff.

- [x] Liquid Glass shell, stable manuscript content layer, rail/drawer behavior, progressive disclosure, focus states, reduced-transparency fallback, and responsive interaction rules.
- [x] Narrative Director lifecycle, duplicate-action guards, persisted recovery, stale-result isolation, cancel/retry/unknown-result paths, safe draft apply, and explicit canon commit boundary.
- [x] Browser click-through in local Chrome via CDP: desktop rail toggles, narrow drawer exclusivity, scrim close, Escape close, and desktop visual screenshot review.
- [x] Frontend verification: 15 contract tests, syntax checks, typecheck, build, and local HTTP smoke.
- [x] Backend verification: full pytest suite passes in the bundled Python runtime.
- [x] Tauri verification: cargo fmt --check, locked Rust tests (2 passed), PyInstaller sidecar build, and Windows NSIS bundle.
- [x] Release hygiene: generated build directories and sidecar binaries are ignored; the reproducible Cargo lockfile and application icons are tracked.

## 2026-09-06 final V1.1 implementation pass

- [x] Async narrative recovery isolation: detached jobs are stored per chapter and session, and stale or cross-session results are rejected before mutation.
- [x] Final verification: bundled Python full suite, frontend tests, syntax, typecheck, build, HTTP smoke, and Rust formatting all pass.
- [~] External release gates: interactive browser click-through remains blocked by CUA kernel initialization; Rust compilation remains blocked by crates.io Schannel TLS credentials.

## 2026-09-06 authoritative 0.1.1 Luna remediation execution

- [x] Task 1: Playwright browser harness, initial RED rail regression, Chrome-channel fallback, and acceptance record.
- [x] Task 2 / R1: versioned serialized editor saves, navigation flush protection, delayed-engine browser regression, and failure/late-callback unit coverage.
- [x] Task 3 / R2: read-only draft comparison, dirty/saving/stale/duplicate/apply-busy guards, local apply feedback, and browser coverage.
- [x] Task 4 / R3–R5: independent rail tracks, inert hidden surfaces, exact focus-mode restoration, narrow exclusive drawers, scrim/Escape/focus return, and browser geometry coverage.
- [x] Task 5 / R6–R7: single native director dialog, compact launcher, author-controlled five-step workspace, cold light/system dark tokens, manuscript fallback, and reviewed 1440×900 screenshot.
- [~] Task 6: Demo and delayed real-engine browser loops pass; PyInstaller, Rust, NSIS build/install and installed sidecar health pass. Real-provider DB loop and interactive installed GUI relaunch/exit remain unverified.
- [~] Task 7: acceptance, progress, findings, and README records updated; independent review for this branch is still pending.

Final browser regression: `npm.cmd --prefix frontend run test:browser` → 15 passed after resolving the independent review findings. The first parallel run timed out because `display:block` made the closed native dialog intercept pointer events; that earlier fix and the new nested-dialog, narrow-layout, save-label, and icon tests all pass.

## 2026-09-06 independent-review remediation

- [x] P1 nested director/drawer keyboard ownership: modal Tab/Shift+Tab/Escape and launcher/drawer focus restoration.
- [x] P1 narrow director layout: mobile overrides now follow desktop dialog rules; cards/directions/draft comparison are single-column and `scrollWidth` stays within 390px.
- [x] P2 saved chapter metadata feedback: active navigation title/status chip updates after a successful save without rebuilding the workspace.
- [x] P2 icon quality and web branding: cleaned RGBA master, seven-size ICO, web favicon/topbar mark, and build-copy coverage.
- [x] Task 6 fail-fast packaging: PowerShell and POSIX scripts check external exit codes, fresh sidecar source, and copied hash; contract and failure-injection checks pass.
- [~] Remaining release gates: deterministic Provider/database browser loop, installed GUI relaunch/exit, complete visual matrix, and follow-up independent review.

## 2026-09-06 follow-up review remediation

Status: implementation complete for F1–F8; release integration remains conditional on the documented provider/database, installed-GUI lifecycle, and visual-matrix gates.

- [x] F1: PowerShell 7-safe build variable and normal bundled-runtime/NSIS build verification.
- [x] F2: truthful process-local settings scope without project plaintext credential storage.
- [x] F3/F4: effective settings resolution for saved/environment Keys, blank preservation, replacement, and explicit clear; redacted API responses.
- [x] F5: settings/editor surface mutual exclusion after save.
- [x] F6: explicit Demo versus unconfigured/local/configured/available/failed model status.
- [x] F7: real read-only health endpoint and shared Web/Tauri mapping.
- [x] F8: authenticated Web download and Tauri native save delivery for manuscript artifacts.
- [x] Verification records updated; remaining release gates are explicitly retained rather than treated as passed.

## 2026-09-06 configured Provider persistence continuation

- [x] Deterministic Provider-to-database loop: local OpenAI-compatible HTTP response, durable narrative job, artifact persistence, usage accounting, and selected-model verification.
- [x] Corrected configured-model routing and `model_calls.model` accounting without changing the logical narrative task contract.
- [x] Browser-level regression was restored by installing the locked Playwright dependency and setting `STORYOS_PYTHON` to the local Python 3.12 runtime; all 20 tests passed, including real-engine settings/health/export flows. The backend loop remains independently covered by `tests/v1/test_configured_provider_worker.py`.

## 2026-09-06 Liquid Glass visual acceptance continuation

- [x] Added repeatable light/dark/narrow reduced-motion/forced-colors browser matrix coverage with screenshot output.
- [x] Removed the narrative director side stripe and added opaque system-color fallbacks for high-contrast and reduced-transparency surfaces.
- [x] Full frontend verification passes: 22 unit tests, typecheck, build, and 25 browser tests.
