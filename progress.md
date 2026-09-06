# Progress log

当前完成度与后续实施以 [2026-09-06 Beta 核查与 Luna 规划](docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md) 为准；本文件末尾记录本轮证据。下方 V1 closeout 是 RAG 阶段历史记录，不代表完整产品已完成。

## 2026-09-06 V1 closeout final

- V1 收尾目标已确定为“发布链路稳定化”，而不是继续扩展 RAG 功能。
- P0 先验证真实 Provider Stub 的完整链路：RAG 设置、Embedding、异步重建 Job、索引激活、向量检索、Reranker 和 deterministic fallback，并覆盖 Web/Tauri 的取消、重试、事件回放和刷新恢复。
- P1 再收口设置页任务体验和索引性能，包括取消按钮、进度、重试、批量事务、增量索引、状态缓存和大书规模回归。
- P2 建立检索质量评估集，自动 stale-trigger、厂商专用模型和项目级持久化设置列为不阻塞 V1 的后续项。

### Final result

- P0 已闭环：本地 HTTP Provider Stub 覆盖设置、Embedding、异步索引 Job、向量检索、Reranker、失败/取消/重试、事件回放、secret 隔离与备份隔离；Web/Demo/Tauri 使用同一固定操作契约。
- P1 已闭环：设置页现在支持进度、取消、刷新恢复、失败原因和重试；索引采用批量事务、内容哈希增量复用，并按 workspace revision 缓存状态；1000 chunk 批处理回归通过。
- P2 已闭环为 V1 基线：固定查询夹具与 recall@1 回归通过，lexical → vector → reranker 的顺序、可见性过滤和字符预算边界已冻结；权重细调保留给 V1.1。
- 最终验证：Python 全量通过；前端 23/23、typecheck、build 通过；浏览器 26/26 通过；视觉 detector 返回 `[]`；`git diff --check` 通过。
- 环境记录：当前机器没有 `cargo` 和 `docker`，因此未声称原生 Tauri 编译或 Docker compose 已验证。

## 2026-09-06 V1.1 quality and release hardening

- 新增 `storyos_v1.context.evaluation.evaluate_retrieval()`，输出 Recall@1、Recall@k、MRR 和逐查询排名详情；固定夹具扩展为 20 条，基线全通过。
- 索引生命周期现在显式返回 `rebuild_recommended`。章节内容变化只让活动索引进入 stale，不会后台自动上传、自动替换或自动写入正典，作者仍需点击重建。
- 10,000 chunk / batch 256 回归通过，本机实测约 0.61 秒；真实本地模型的内存和网络延迟仍需专用基准机补测。
- RAG 非敏感配置已持久化到 `project_meta.rag_settings_json`；API Key 通过 OS Keychain/Secret Service 适配器保存，缺失时仅进程内存回退，项目数据库和备份不含 secret。
- 发布环境门禁仍未完成：当前环境没有 Cargo/Docker；产品代码、Python、前端和浏览器回归均保持绿色。

## 2026-09-06 Reranker and durable index rebuild closure

- Added a provider-neutral `RerankRequest`/`RerankBatch` contract and an explicit HTTP `POST /rerank` adapter. Retrieval passes only post-visibility-filter documents, applies returned scores, and preserves deterministic order when the provider is absent, malformed, unavailable, or fails.
- Wired `reranker_model` into project-scoped RAG settings and retrieval. Added a one-shot reranker connection-test route without persisting provider secrets.
- Converted `POST /api/v1/rag/index/rebuild` into a durable `rag.index.rebuild` job. The worker emits replayable progress events, heartbeats its lease, resolves the configured embedding provider at execution time, and retains the previous active generation until the new generation is fully ready.
- Cancellation marks only the building generation as canceled; failed or canceled builds never become active. Existing job retry semantics now cover embedding failures and cancellation, while the frontend waits for the job before reporting success.
- Test-first verification: Reranker contract/fallback, HTTP transport, async route, progress events, and cancellation preservation passed; full Python suite remains green.

## 2026-09-06 task-aware Embedding Provider contract

- Extended `EmbeddingProvider.embed()` with `task="document" | "query"`; index writes use document inputs and retrieval queries use query inputs with distinct prefixes.
- `EmbeddingBatch` now carries input hashes, usage, and model revision metadata. OpenAI-compatible responses preserve server-reported model/usage when provided, and configured dimensions continue to be sent in the request.
- Vector recall rejects query batches with mismatched dimensions or model revisions, preserving deterministic fallback instead of mixing incompatible vectors.
- Test-first verification: the new task/metadata tests were RED before the contract change and now pass with the RAG focused suite. Full Python and frontend verification remains green from the previous phase.
- Remaining RAG work is now narrowed to a real configured Reranker adapter and moving rebuilds into durable cancellable jobs.

## 2026-09-06 RAG index lifecycle and vector recall

- Extended the SQLite projection with index content hash, model revision, chunker version, status, activation, and chunk content hash metadata, including additive compatibility migration for existing projects.
- Added atomic `rebuild_embedding_index()` and `get_embedding_index_status()` paths plus `GET /api/v1/rag/index` and `POST /api/v1/rag/index/rebuild`. Rebuild activates one ready generation only after all chunks are written.
- Integrated optional cosine vector scoring into `retrieve_story_context()` after hard chapter/POV visibility filtering. Stale indexes, provider/model/dimension mismatches, unavailable providers, and malformed vectors fall back to the existing deterministic ranking.
- Fixed the OpenAI-compatible embedding adapter to send the configured `dimensions` field, not only validate the returned vector width.
- Added test-first coverage for generation activation, metadata, stale protection, vector ordering, project-scoped rebuild/status, and route behavior. Final verification: full `pytest -q`, frontend tests 23/23, typecheck, build, and browser tests 26/26 passed.
- RAG still has an open provider-contract slice: query/document task prefixes, usage/model revision metadata from providers, and the configured reranker model are not yet wired end to end.

## 2026-09-06 RAG settings contract and UI

- Added process-local, project-scoped RAG settings with `auto`/`local`/`cloud` modes, local-lite/local-quality/local-hybrid/cloud-cn/cloud-global profiles, model/dimension/base URL/model path/reranker fields, environment fallback, and explicit disabled/unconfigured states.
- Added `GET/PUT /api/v1/settings/rag` and `POST /api/v1/settings/rag/test`. API responses redact keys, blank keys preserve the effective saved key, explicit clear removes it, and provider failures remain visible as 422/502/503 states.
- Added the Web, Tauri fixed-route, and DemoAdapter settings mappings plus a settings-page RAG panel. The UI states that auto mode is local-first and that keyword/entity/graph/thread retrieval remains available when vector retrieval is disabled.
- Test-first evidence: `tests/v1/test_rag_settings.py` was RED before the routes existed, then GREEN after implementation. Final verification: full `pytest -q` passed; frontend Node tests 23/23, typecheck, build, and browser tests 26/26 passed.
- RAG is not fully closed yet: `retrieve_story_context()` still uses deterministic lexical/thread scoring, and index generation/rebuild/status plus vector/hybrid recall remain the next implementation phase.

## 2026-09-06 Liquid Glass visual acceptance matrix

- Added `frontend/browser-tests/visual.spec.mjs` with desktop light/dark, narrow reduced-motion, and narrow forced-colors high-contrast coverage. The tests assert manuscript readability, no horizontal overflow, reduced-motion timing, and removal of blur/shadow in high-contrast mode, and save review screenshots under Playwright output.
- Replaced the narrative director's 2px side stripe with a restrained top rule and converted the exit-state callout to a full bordered surface.
- Added a forced-colors fallback using system colors and opaque functional surfaces; expanded reduced-transparency fallback to the director dialog and backdrop.
- Visual review of the generated matrix screenshots passed. Verification: frontend unit tests 22/22, typecheck, build, and browser tests 25/25.

## 2026-09-06 configured Provider persistence loop

- Added `tests/v1/test_configured_provider_worker.py`, using a local OpenAI-compatible HTTP server to exercise settings, narrative job enqueueing, the configured worker, SQLite artifact persistence, authorization, usage accounting, and `model_calls`.
- Fixed `OpenAICompatibleProvider` to send the configured model rather than the logical narrative task name (`narrative-director`, etc.); worker model-call accounting now records the effective configured model while retaining logical task metadata in the request.
- Test-first verification: the new test initially failed because the request sent `narrative-director`; after the fix, the focused provider/worker tests and the full Python suite pass.
- Current verification: Python full suite passed; frontend 22 tests, typecheck, build, and `git diff --check` passed. With `STORYOS_PYTHON` pointed at the local Python 3.12 runtime, the complete browser regression passed 20/20, including real-engine settings, health, and export flows.

## 2026-09-06 0.1.1 Luna remediation

- User approved an isolated branch. Created worktree `E:\coding\storyos-lite\.worktrees\codex-v0.1.1-ui-interaction-fixes` on `codex/v0.1.1-ui-interaction-fixes` from `bad7c99`.
- Read `AGENTS.md`, `RTK.md`, the 0.1.1 implementation plan, and required process/design skills.
- Recorded baseline runtimes and confirmed the bundled Python runtime exists; browser infrastructure and RED reproduction are next.
- Installed `@playwright/test`; the required Chromium download stalled, so Playwright was configured to use the installed system Chrome channel.
- Added the browser test harness and first real RED test. Build passed; the test failed for the expected old-layout reason (`editor.x - workspace.x = 250`) after closing both rails.

## 2026-09-06

- Resumed from the 2026-09-05 pause point.
- Read the repository progress checkpoint and recent Git history.
- Created this continuation plan and persistent findings log.
- Inspected the narrative task, job, worker, provider, and focused test seams.
- Confirmed the committed narrative design/plan is the source of truth for this continuation.
- Confirmed `draft_runs` and `model_calls` are schema-only seams today; the worker still handles every task as a generic `ModelRequest`.
- Phase 1 is complete; Phase 2 is next. The first RED test will assert durable execution of a direction generation job and its model-call accounting.
- Added `tests/v1/test_narrative_worker.py` as the first RED test for direction-job persistence and model-call accounting.
- Test execution is currently blocked by the environment: `python` is not on PATH and `py -0p` reports no installed Python runtimes. The test command therefore did not reach collection or product code.
- Confirmed the existing schema can support the first slice: `direction_options.model_call_id`, `draft_runs`, `audit_reports`, and `model_calls` are present, while no worker persistence helpers exist yet.
- Implemented the worker integration slice: narrative request dispatch, strict audit validation, durable outline/draft/audit persistence, model-call lifecycle accounting, typed provider errors, cancellation-safe result handling, and expired lease conversion to manual `outcome_unknown`.
- Added focused coverage for all four narrative task types, provider unavailable/timeout/invalid output, manual retry, cancellation, and restart/lease recovery. Runtime execution remains pending until Python 3.12 is installed.
- Static review confirms the implementation keeps provider calls outside DB transactions and preserves the existing generic `ModelRequest` job path. `git diff --check`, frontend typecheck, frontend tests, and frontend build pass; backend tests remain unexecuted due the missing Python runtime.
- Added the first safe-apply RED tests in `tests/v1/test_narrative_apply.py` for idempotent enqueueing, staged draft application, pending proposal preservation, and stale-generation rejection.
- Implemented `writing/narrative_apply.py` plus the shared API routes for direction/outline/draft/audit queueing and draft application. Phase 4 remains in progress pending runtime verification.
- Updated `docs/implementation/v1-progress.md` with the worker and safe-apply checkpoints. No commit was created; all changes remain visible in the working tree for review.
- Final fresh verification: frontend typecheck exit 0; frontend test exit 0 (0 tests discovered); frontend build exit 0; Docker Compose config exit 0 with a read-only Docker config warning; Rust `cargo fmt --check` exit 0; `git diff --check` exit 0.
- Backend verification remains blocked, not passed: `python -m pytest tests/v1/test_narrative_worker.py tests/v1/test_narrative_apply.py -q` cannot start because `python` is not installed/on PATH, and `py -0p` reports no installed runtimes.

## 2026-09-06 runtime recovery and verification

- Workspace dependency runtime is usable: bundled Python 3.12.14 imports `encodings` and sqlite successfully; system `python`/`py` remain unavailable on PATH/launcher registration.
- Installed pytest 8.4.2 into the bundled runtime after the initial user-site permission error was resolved with the approved elevated install.
- Focused backend verification passed: `tests/v1/test_narrative_worker.py`, `tests/v1/test_narrative_apply.py`, `tests/v1/test_narrative_tasks.py`, `tests/v1/test_narrative_sessions.py`, and `tests/v1/test_jobs.py` — 18 passed.
- Full pytest completed with two unrelated pre-existing failures: the legacy import test compares CRLF after `Path.read_text()` newline normalization, and the restore test uses stale `session.workspace_revision` after chapter creation. No fixes were made to those unrelated areas.
- The same-second job ordering issue found during focused testing is fixed in `storyos_v1/jobs/service.py`; the narrative test fixture now omits its setup direction job when testing outline/draft/audit persistence.
- Installed the declared application packages into the bundled runtime via `pip install -e .`: `fastapi 0.141.1`, `sqlalchemy 2.0.52`, `alembic 1.19.2`, `httpx 0.28.1`, `uvicorn 0.52.4`, plus a `storyos 0.1.0` editable install; imports of all five plus `storyos_v1` verified. The bundled runtime's `Scripts` dir remains off PATH, so console scripts (`uvicorn`, `alembic`, `httpx`) are invoked via `python -m` or full path. Focused v1 suite re-verified 18/18 with a writable `--basetemp` (see note below).

- Note (current session env): running `pytest tests/v1 -q` errors at fixture setup because the default pytest temp base `C:\Users\shenz\AppData\Local\Temp\pytest-of-shenz` and the project `.pytest_cache\v\cache` are not writable from this session (PermissionError WinError 5). Workaround used here: `--basetemp=<writable dir>` plus `-p no:cacheprovider`. No product code or dependency issue; verify whether this affects the interactive terminal or is confined to the sandboxed tool session.
- Added `*.egg-info/` to `.gitignore` to keep the editable-install build metadata out of the working tree.

## 2026-09-06 V1.1 Lite and Tauri continuation

- Implemented the five-step Lite narrative director in `frontend/app.js`, with a dedicated state module in `frontend/narrative-director.js` and the panel mounted in `frontend/index.html`.
- DemoAdapter now supports a deterministic end-to-end author flow: draw/lock cards, generate three directions, choose a direction, generate outline/draft/audit, stage a read-only draft into the editor, and explicitly apply a new working revision.
- HostAdapter and Tauri fixed-operation routing cover card sets, narrative sessions, four durable narrative jobs, job cancellation/retry/events, and safe draft application. AI output remains preview/pending until author action; final canon submission remains the existing explicit bottom action.
- Added frontend unit coverage for the five-step contract/state progression and human-readable provider/stale/unknown status labels. `npm test`, `typecheck`, `build`, Node syntax checks, local HTTP smoke checks, and `cargo fmt --check` pass.
- Added a Tauri route test for narrative operations and event cursor forwarding. The test could not compile in this environment because Cargo cannot establish crates.io TLS with Windows Schannel; offline mode lacks `tauri-plugin-single-instance`.
- Re-ran the focused Python suite with the restored bundled Python 3.12.14 runtime: 18 passed. Full-suite status remains two unrelated pre-existing failures documented above.
- Fixed a DemoAdapter/HostAdapter payload-shape mismatch for outline, draft, and audit generation, and added a regression contract test.
- Fixed staging semantics so putting a generated draft into the editor does not autosave a competing revision; unsaved author edits still prompt before replacement, and subsequent manual edits retain the normal autosave/stale protections.

## 2026-09-06 UI/UX research added to V1.1 follow-up

- Researched the current Lite shell, narrative director, graph/inspector density, focus states, responsive breakpoints, global/local feedback, and async interaction seams.
- Captured the new style requirement as a “quiet glass writing desk”: Liquid Glass belongs to navigation and functional surfaces, while the manuscript remains a stable content layer.
- Expanded the V1.1 follow-up plan to cover UI information architecture, Liquid Glass tokens and fallbacks, collapsible rails/drawers, the narrative state machine, async job recovery, draft/apply/commit boundaries, error/empty states, keyboard/accessibility, responsive behavior, and visual/behavioral acceptance.
- No UI implementation was changed in this research pass; the new work packages remain unstarted until the design is reviewed.

## 2026-09-06 Liquid Glass shell implementation slice

- Implemented the first approved UI/UX slice in `frontend/index.html`, `frontend/styles.css`, `frontend/app.js`, and new `frontend/workspace-ui.js`.
- Added persistent topbar controls for story navigation, context inspector, and focus mode. Rail state is reversible, saved in local storage, and exposed through `aria-expanded`/`aria-pressed`.
- Added Liquid Glass foundation tokens, translucent functional surfaces, restrained background inflections, visible `:focus-visible` rings, `prefers-reduced-transparency` fallback, unsupported-backdrop fallback, and narrow-window rail collapse behavior.
- Added 2 workspace-state tests; the frontend suite now passes 7 tests. Typecheck, build, syntax checks, HTTP smoke checks, and `git diff --check` pass.
- UX-01 and the initial UX-02 slice are complete; UX-03 and UX-09 remain in progress because right-side progressive disclosure, full keyboard navigation, and visual browser validation are still pending.

## 2026-09-06 V1.1 continuation slice A

- Converted the right inspector's graph, relationship insights, thread tracker, and findings areas to native `<details>/<summary>` disclosures with explicit labels and keyboard semantics.
- Added persistent inspector-section state and a pure state contract for default/open sections.
- Changed narrow-window rails from stacked page sections to slide-in drawers. Opening one drawer closes the other on narrow viewports, preventing overlapping context surfaces.
- Added 3 frontend contract tests; the frontend suite now passes 10 tests.
- Remaining UX work: async recovery/duplicate-action guards, full keyboard shortcut and focus-order coverage, visual browser acceptance, and final release gates.

## 2026-09-06 V1.1 continuation slice B

- Added persistent narrative-job recovery for refresh/reopen, a single active-task guard, explicit cancel/retry/unknown-result actions, and downstream invalidation when an upstream author choice changes.
- Added keyboard navigation for the narrative stepper (`Arrow` keys, `Home`, `End`), Escape behavior for narrow-window drawers, focus-mode shortcuts, native inspector disclosure state persistence, and global/local `aria-live` status semantics.
- Added a mobile drawer scrim with click-to-close behavior; narrow rails are mutually exclusive and no longer stack into the manuscript scroll.
- Fixed Windows portability defects found by the full suite: exact newline preservation for legacy source files, POSIX paths in snapshot manifests, and a platform-aware POSIX permission assertion.
- Frontend contract suite now passes 14 tests; frontend typecheck, build, syntax checks, and `git diff --check` pass. Full Python suite passes after the portability fixes.

## 2026-09-06 review hardening

- Scoped every narrative async continuation to a chapter/session context version so late results cannot overwrite a newly opened chapter or session.
- Added busy protection to card drawing, direction selection, card locking, draft apply, cancel, retry, and status refresh; failed recovery now preserves session/job storage for a later retry.
- Changed downstream invalidation to happen only after a successful direction decision and persist the updated job snapshot; successful unknown-result refreshes clear stale error state.
- Made the mobile scrim dynamically non-focusable and `aria-hidden` while closed, and removed the polling-heavy full-panel live region in favor of the dedicated status live region.
- Frontend contract suite now passes 15 tests; full Python suite remains green after the final review hardening pass.

## 2026-09-06 final V1.1 release gate

- Cargo mirror recovery removed the previous Rust dependency blocker. \`cargo fmt --check\` passes and locked Tauri tests pass (\`2 passed, 0 failed\`).
- The PyInstaller spec now resolves its entrypoint from \`SPECPATH\`, so the release build works from the repository root. The Windows sidecar was built successfully and copied into the Tauri input directory during packaging.
- Added the generated Liquid Glass application icon in \`frontend/src-tauri/icons/icon.png\` and \`icon.ico\`; the Windows resource step and NSIS bundle now complete successfully.
- Tauri produced \`frontend/src-tauri/target/release/bundle/nsis/StoryOS_0.1.0_x64-setup.exe\`.
- Full Python tests pass in the bundled runtime; frontend tests pass \`15/15\`, syntax/typecheck/build checks pass, and local HTTP smoke returns \`200\`.
- Local Chrome CDP acceptance passed desktop and narrow-window rail behavior, scrim/Escape close behavior, and screenshot review. The CUA kernel itself remains unavailable, but the browser-level acceptance path is now covered.

## 2026-09-06 final recovery isolation pass

- Added session-bound local snapshots that preserve multiple detached jobs for the same chapter instead of collapsing them into one task slot.
- Legacy snapshots are accepted only when the durable job proves the same generation_id; polling and retry hydration enforce the same check before any result can mutate the active narrative state.
- Final frontend checks pass: 15 contract tests, syntax checks, typecheck, build, HTTP smoke, and cargo fmt --check; the full Python suite passes in the bundled runtime.
- Release acceptance is still externally blocked by the unavailable browser CUA kernel and crates.io Schannel TLS credentials for Cargo compilation.

## 2026-09-06 0.1.1 Luna remediation implementation

- Created branch/worktree `codex/v0.1.1-ui-interaction-fixes` from `bad7c99c303730b48a617616e2fa6957fa6bf7a8`.
- Added editor save coordination and browser coverage for delayed persistence; frontend Node tests now pass 22/22.
- Added safe draft review/apply boundaries and browser coverage for dirty, clean, stale, duplicate, and apply-busy states.
- Added independent rail geometry, responsive drawer/focus behavior, and a single native director dialog with a compact launcher and light/dark glass tokens.
- Final browser regression after the closed-dialog CSS fix: 10/10 passed. Reviewed screenshot: `frontend/test-results/director-workspace-directo-01950-and-restores-focus-on-close/director-1440.png`.
- Release evidence collected: bundled Python full suite, PyInstaller sidecar `/health`, Cargo locked tests (2 passed), Tauri NSIS build, silent install, and installed sidecar `/health` 200. Remaining limits are documented in `docs/implementation/v0.1.1-acceptance.md`.

## 2026-09-06 independent review remediation

- Applied review fixes in commit `0dbe416`: modal/drawer keyboard ownership, narrow director cascade ordering and overflow, post-save chapter navigation feedback, regenerated multi-size ICO plus web branding, and fail-fast desktop build scripts.
- Added five browser regressions and one desktop-script contract test. Full verification now reports frontend 22/22, browser 15/15, script contract 1/1, Python 70/70, Rust 2/2, and successful bundled-runtime desktop build.
- The review probe now reports corrected title/navigation, reachable director controls, `scrollWidth=390`, and one-column 313px cards at 390px.
- Open release gates remain deterministic Provider/database closure, installed GUI relaunch/exit, the full visual mode/size matrix, and follow-up independent review.

## 2026-09-06 follow-up review remediation

- Added test-first regression coverage for PowerShell 7 variable safety, server-side saved-Key reuse, environment-Key preservation, explicit clear, real health output, settings-surface exclusivity, process-local settings copy, model status transitions, and artifact download.
- Changed `storyos_v1/ai/settings.py` to resolve updates from effective settings (including environment fallback), expose truthful process scope/model status, and preserve blank Keys unless explicitly cleared.
- Changed the model test API to merge blank form values with the current effective server-side configuration without returning the secret.
- Added `/api/v1/health` with engine, chapter-record, and current-revision checks; Web and Tauri map the same endpoint instead of fixed success data.
- Fixed settings save view preservation and separated explicit Demo from unconfigured/local/configured/available/failed model status in the frontend.
- Completed artifact delivery: authenticated Web download plus a fixed Tauri `save_artifact` IPC command and native save dialog.
- Verification: PowerShell 7.6.5 normal build/NSIS passed; frontend unit 22 passed; browser 20 passed; full Python suite passed; Rust fmt and 3 locked tests passed; build contract passed. Generated test output directories were removed from the worktree.

## 2026-09-06 Luna L00 baseline freeze

- Added `docs/implementation/beta-progress.md` as the authoritative L00/L01–L08 status table.
- Recorded HEAD `5cee9e88afa2fefad7bb0522e1ca01c92c236cf4`, the complete pre-existing tracked/untracked worktree inventory, Python 3.12.13/pytest 9.0.3, Node v22.23.1/npm 10.9.8, and current collection counts of V1 100, full Python 154, frontend 23, and browser 26.
- Updated `RTK.md` to point at the Luna checkpoint and to distinguish the required standard-library runtime from the optional FastAPI path.
- Corrected `README.md`: generation-model settings are currently process-scoped and not stored in `.storyos/settings.json`; RAG nonsecret settings are project-persistent and RAG secrets use the OS/session-only contract.
- L00 environment evidence: Rust gate remains blocked by `zsh: command not found: cargo`; Docker gate remains blocked by `zsh: command not found: docker`.

## 2026-09-06 Luna L01–L08 closeout

- 完成服务端权威审查门槛、类型化 fact/relation 提案、完整故事状态快照与
  非破坏性恢复、受控 ZIP 备份恢复、生成/RAG 项目设置与外部 secret 隔离、
  stdlib/FastAPI 运行时交付基线，以及三章中文真实 Provider journey。
- FastAPI 与 stdlib runtime 的 artifact metadata/download 分流已对齐；README
  已更新为当前项目持久化与 OS/session secret 语义。新增/更新的用户指南、
  迁移说明、发布清单、视觉矩阵、作者试用表和独立复核见
  `docs/implementation/beta-*.md`。
- 最终本地验证：V1 Python 124/124、全量 Python 180/180、前端 Node 24/24、
  浏览器串行 27/27；中文 benchmark 的 lexical Recall@1/MRR 为 1.0，合成
  vector Recall@1 为 0.909，reranker 明确为未配置，无答案误报率为 1.0。
- `cargo fmt --check` 与 `docker compose config --quiet` 仍因当前环境分别缺少
  `cargo`、`docker` 而阻塞；未将这些环境门槛写成产品通过。Browser 多 worker
  曾出现一次临时 engine `ECONNRESET`，单 worker 最终复验全绿并保留该限制记录。
- Luna 交接状态：代码与本地文档完成，可交付为 Beta candidate；原完整 V1
  中书架/分卷场景、专业编辑器升级、真实作者试用、在线模型质量、安装后 GUI
  重启/升级和签名发布仍明确属于后续/外部 gate。

## 2026-09-06 package namespace cleanup

- 按产品语义完成目录迁移：当前引擎 `storyos_v1/` → `storyos/`，旧 Lite
  包 `storyos/` → `storyos_legacy/`。同步更新 `python -m storyos`、Docker、
  PyInstaller、桌面 sidecar、浏览器测试、脚本、测试和用户文档。
- 新增包布局回归，确认 `storyos.__version__` 与当前 SQLite/API 引擎可导入，
  `storyos_legacy` 仍保留 Lite 兼容边界；旧 `storyos_v1` 目录不再保留。
- 验证：命名聚焦测试 4/4，V1 Python 124/124，全量 Python 180/180，前端
  24/24，浏览器串行 27/27，`compileall storyos storyos_legacy` 通过。
# 2026-09-06 完成度核查与下一阶段规划（最新补充）

- 新增 `docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md`，包含代码完成度矩阵、P0 复现、L00—L08 顺序/依赖/RED/GREEN/验收和 Luna 启动提示。本轮仅修改规划和记录。
- 当前核查基线为 HEAD `5cee9e8` 加原有未提交工作树；未覆盖用户改动，未新建 Luna 任务。
- 本轮重新验证：V1 Python 100 项、全量 Python 154 项、前端 Node 23 项、Chrome Playwright 26 项全部通过；前端语法检查和 build exit 0。测试数以 collect-only/runner 输出核实。
- Cargo formatting 与 Docker compose 均 exit 127，原始错误分别为 `zsh:1: command not found: cargo`、`zsh:1: command not found: docker`；未重新验证原生包或实际容器。
- 四个临时项目探针：manual_record 可提交、未豁免 error 可提交、relation 提案 accepted 但关系表为零、恢复旧提交仍保留后来的正典事实。均已复现，计划要求 Luna 转为正式失败测试后修复。
- 历史完成声明按对应范围保留；当前不能宣称完整 V1 已完成。后续建议先完成可信审查/提交/恢复内核，再补持续使用与跨平台交付。
