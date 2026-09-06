# Findings

最新核查见 [可信闭环与恢复 Beta 规划](docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md) 和本文件末尾补充；已复现审查、提案与恢复 P0，历史“仅剩环境门槛”不适用于当前完整产品。

## 2026-09-06 V1 closeout final

- 当前最重要的风险不再是 RAG 功能缺失，而是真实 Provider、异步 Job、Web/Tauri 传输和作者可见恢复路径尚未通过同一条发布级 E2E 链路。
- 因此 V1 收尾应先冻结功能面，使用本地 HTTP Provider Stub 验证设置、索引、检索、Reranker、失败、取消、重试和 secret 隔离，再处理索引性能。
- P1 的性能重点是批量事务、按内容哈希增量重建和状态缓存；P2 的质量重点是固定查询集与检索评估，不应在 P0 之前引入新的 Provider 形态。

### 收口结论

- RAG V1 已完成发布级功能闭环：真实 Provider Stub、设置/索引/检索/Reranker、异步 Job、取消/失败/重试/unknown outcome、事件回放和 deterministic fallback 均有覆盖。
- 设置页的索引任务现在是可恢复的作者操作：活动任务保存 job id，刷新后继续查询；取消只取消 building generation，失败或取消不会替换旧索引；失败任务可手动重试。
- 增量重建仅复用 provider、model、dimensions、model revision、chunker、source identity 与 content hash 全部匹配的向量，避免跨模型或跨项目混用。
- `tests/v1/fixtures/rag_queries.json` 作为固定质量基线；当前 V1 冻结 lexical/vector/reranker 分层与字符预算，权重细调和自动 stale 调度明确推迟到 V1.1。
- 发布门槛仅剩环境验证：本机缺少 Cargo 与 Docker；Python、前端、浏览器和 diff hygiene 已通过。

## 2026-09-06 V1.1 quality hardening findings

- 固定 20 条查询集已经足以检测当前 lexical 基线的 Recall@1/MRR；`evaluate_retrieval()` 不调用外部评估依赖，也不修改项目状态，适合作为 CI 门槛。
- stale 策略保持手动确认：自动标记、手动重建、完整生成后切换；这样不会在作者编辑过程中静默上传正文或替换可用索引。
- 非敏感设置与 secret 已拆分：项目数据库只保存 provider/profile/model/dimensions/base URL/model path/reranker 等配置，Key 由系统安全存储管理；没有安全存储时会明确暴露 process-memory 回退。
- 10k chunk 当前瓶颈仍不是 SQLite 批量写入，而是真实 Embedding provider 的模型加载、内存和网络延迟；下一轮质量优化应先基于真实数据集调权重，再决定是否引入并行或独立向量存储。

## 2026-09-06 RAG Reranker and rebuild-job closure

- The Reranker transport is intentionally explicit: `POST /rerank` receives `{model, query, documents, top_n}` and returns `{results: [{id, score}], usage?}`. This avoids assuming that all reranker vendors expose chat-completions semantics.
- Reranking is a second-stage enhancement after hard visibility filters and vector/lexical scoring. Invalid IDs, duplicates, missing results, provider errors, and unavailable endpoints all fall back to deterministic ranking without mutating source candidates.
- Index rebuilds now use `Job`/`JobEvent`: partial generations remain `building`, progress is replayable, cancellation/failure leaves the prior ready generation active, and only a complete generation is activated.
- The job intentionally resolves process-local RAG settings when executed; API job input contains no provider secret. A settings change before execution therefore uses the latest author-selected provider rather than persisting credentials into the project database.

## 2026-09-06 task-aware provider contract

- Query and document embeddings are now distinct at the adapter boundary, so a Provider can apply model-specific instructions without changing retrieval callers.
- Index metadata records the batch model revision, while query-time checks prevent a revision or dimension mismatch from being compared against the active index.
- Input hashes and usage are returned by all built-in adapters. The remaining provider limitation is the absence of a standardized reranker transport, so `reranker_model` is still configuration-only until an endpoint contract is chosen.

## 2026-09-06 RAG index and recall closure audit

- Index generations are now isolated by generation metadata and only one generation is active. Rebuild writes the complete projection in one transaction, then flips activation, so a failed embedding call cannot leave a partial active index.
- Retrieval keeps the hard visibility boundary first. Vector scoring only touches current, visible chapter/revision sources and only when provider/model/dimension metadata matches the active index.
- A changed current chapter marks the active index stale; retrieval skips the stale vector projection and preserves lexical/thread/entity fallback. This prevents old vectors from being presented as fresh semantic recall.
- Remaining closure items: provider task-aware query/document instructions, stable provider model-revision/usage metadata, and reranker invocation using the configured `reranker_model`. The current reranker is still the existing optional LLM reorder hook.

## 2026-09-06 RAG settings closure audit

- The settings boundary is now explicit and safe: RAG credentials remain process-local, project-scoped in memory, redacted from public responses, and absent from project databases/backups/exports. `auto` selects local provider construction and does not silently upload text.
- RAG connection testing returns provider/model/dimension metadata only after a real embedding call; disabled, unavailable, invalid-response, and validation states remain distinguishable.
- The settings page now exposes the spec-aligned knobs and explains the fallback behavior. Demo, Web, and Tauri paths share the same route shape.
- The remaining closure gap is functional rather than configurational: stored embeddings are not yet used by `retrieve_story_context()`, and there is no durable index lifecycle/status/rebuild contract. Do not call RAG fully shipped until those paths have tests and a deterministic fallback.

## 2026-09-06 Liquid Glass visual acceptance

- The visual detector identified a 2px orange side stripe on the narrative director surface. It was replaced with a top rule, and the green exit-state callout no longer uses a side stripe either.
- The shell now has explicit forced-colors system-token fallback and removes blur/shadow from functional surfaces in high-contrast mode. Reduced-transparency fallback also covers the director dialog and backdrop.
- Visual browser coverage now exercises light, dark, reduced-motion narrow, and forced-colors narrow modes. All 25 browser tests pass, and the generated screenshots were manually reviewed.

## 2026-09-06 configured Provider persistence

- The settings model was previously used for connection testing but narrative task requests sent each logical task name as the remote model, so a configured OpenAI-compatible endpoint could receive `narrative-director` instead of the author's selected model.
- The worker also persisted that logical name in `model_calls.model`, which made usage/accounting records misleading.
- A local HTTP-backed regression now covers the complete configured path: settings → narrative enqueue → real `OpenAICompatibleProvider` request → durable worker result → direction artifact and model-call usage in SQLite.
- The fix sends and records the configured provider model; logical task identity remains available through the request metadata and job task.
- The initial browser command was blocked by a missing local Playwright install. After restoring the locked dependency and setting `STORYOS_PYTHON` to the local Python 3.12 runtime, the complete browser suite passed 20/20, including real-engine settings, health, and export flows. Cargo and Docker remain unavailable in this environment.

## 0.1.1 Luna remediation baseline (2026-09-06)

- Work is isolated on `codex/v0.1.1-ui-interaction-fixes` at baseline `bad7c99c303730b48a617616e2fa6957fa6bf7a8`.
- The main checkout contained three unrelated untracked planning documents; they were not copied or modified in this worktree.
- Runtime versions: Node `v24.16.0`, npm `11.13.0`, bundled Python `3.12.14`. The `python` command is absent from PATH.
- The repository already contains historical V1.1 implementation records claiming earlier UI work; this remediation plan is treated as the newer acceptance authority and must provide fresh browser behavior evidence.
- Known target regressions are R1/R2 save/apply races and R3/R4/R5 layout/focus/breakpoint defects; R6/R7 are information architecture and visual acceptance gaps.
- Playwright's Chromium download stalled, but installed system Chrome can run the real browser test through `channel: "chrome"`.
- The first real browser RED test reaches `/?demo=1`, enables the editor, closes both rails, and fails with a 250px left offset. This confirms R3 is a real geometry defect, not a class/ARIA-only issue.

## 2026-09-06 continuation

- The repository is clean on `main` at commit `46fe269` (`docs: record paused StoryIDE implementation work`).
- `docs/implementation/v1-progress.md` records the unfinished V1.1 work. The first implementation item is worker integration for `chapter.direction.generate`, `chapter.outline.generate`, `chapter.draft.generate`, and `chapter.continuity.audit`.
- Typed task builders and narrative session persistence already exist; the missing seam is their durable Job/JobEvent execution and integration coverage.
- Existing research plan files under `docs/research/storyos-v1/` describe completed research, not the paused implementation work.
- The user-provided `AGENTS.md` reference points at `RTK.md`, but neither file exists at the workspace root.
- `storyos_v1/jobs/worker.py` currently reconstructs every queued input as `ModelRequest` and sends it directly to `provider.generate`; it has no narrative-task dispatch, persistence of typed task artifacts, usage accounting, or special handling for typed validation errors.
- `storyos_v1/jobs/service.py` already provides durable queued/running/final states, lease tokens, event replay, cancellation, manual retry, and an explicit `outcome_unknown` state.
- `storyos_v1/ai/narrative_tasks.py` provides request builders and validators, but the existing focused tests only exercise builders/validators directly; they do not prove worker integration.
- `FakeProvider` returns a validated `ModelResult` but does not expose call accounting or failure scripting, so integration tests will need a small real test provider or an explicit extension of the existing test helper.
- The existing committed AI narrative design explicitly requires the four task types to reuse Provider, Job/JobEvent, cancellation, retry, usage/fee recording, and SSE/IPC transport; generated content must stay in workspace/pending state until author confirmation.
- The existing implementation plan is already past card, RAG, narrative-session, and typed-task phases; the next unfinished phase is worker integration and safe narrative apply/UI work. This continuation focuses only on the worker seam first.
- The existing `draft_runs` table has only `generation_id`, `kind`, `input_fingerprint`, `result_json`, and `status`; there is no service yet for outline/draft/audit persistence.
- `model_calls` exists as an unused table. The current worker records provider/model/usage only inside the job result and does not create a model-call row.
- There are no narrative generation enqueue routes yet; generic `POST /api/v1/jobs` is the only job creation route. The existing narrative routes save directions synchronously when given a completed output payload.
- The plan's Task 3 explicitly calls for worker adapters that validate and persist direction options, outline drafts, plain-text drafts, and audit findings/proposals, while keeping provider calls outside DB transactions.
- Worker execution now creates a `model_calls` row before invoking the provider, finalizes it with status/usage/duration, and links successful narrative artifacts to that call. A provider exception is classified as `failed` for typed errors and `outcome_unknown` for unexpected exceptions.
- Lease expiry is intentionally recovered as `outcome_unknown` plus a replayable event, because the provider side effect cannot be safely replayed automatically. Manual retry remains available only for failed/canceled jobs under the existing job policy.
- The added worker tests use real SQLite sessions and small deterministic providers; they do not mock the persistence layer.
- The existing candidate application flow is the closest safe-write precedent: it checks the captured base revision inside one transaction, writes an immutable chapter revision, bumps the workspace revision, and records idempotency only after success. Narrative draft application should follow that pattern and leave proposals pending.

## Runtime and verification findings (2026-09-06)

- The restored runtime is the bundled workspace dependency Python 3.12.14, not a system Python installation. It has working standard-library encodings and sqlite support.
- pytest was initially absent. Installing `pytest>=8.3,<9` succeeded after allowing the runtime package directory to be written; installed version is 8.4.2.
- Focused narrative/job coverage is green at 18 passed.
- Full suite has two failures outside this continuation's changed files: `tests/v1/test_legacy_import.py::test_import_legacy_preserves_chapters_and_reports_missing_sources` and `tests/v1/test_restore.py::test_restore_creates_new_head_and_preserves_target_history`.
- Queue claims previously used random UUID ordering when jobs shared the same second-level `created_at`; `rowid` is now the deterministic insertion-order tie-breaker.
- The interpreter is usable for stdlib-based tests, but it is not yet a complete application environment: `fastapi`, `sqlalchemy`, `alembic`, and `httpx` are absent from the bundled site-packages.

## V1.1 Lite/Tauri continuation findings (2026-09-06)

- The bundled runtime was completed with the declared application dependencies via editable install; `fastapi`, `sqlalchemy`, `alembic`, `httpx`, `uvicorn`, and `storyos_v1` import successfully. The earlier missing-dependency note above is historical and superseded.
- The Lite narrative director is intentionally author-controlled: generated draft text is a read-only panel preview, staging only marks the center editor as a dirty working copy, and applying creates a new revision. Canon submission is still separate.
- The DemoAdapter uses deterministic Chinese fixtures so the five-step flow is testable without a provider. The HostAdapter uses the same logical operations against the shared API, and Tauri never accepts arbitrary URLs from the WebView.
- Rust route coverage includes the narrative whitelist and `job.events?after=` forwarding, but Cargo tests cannot run because the environment cannot reach crates.io over Schannel TLS and the offline cache is incomplete.
- Local HTTP checks prove `/?demo=1` and `narrative-director.js` are served with HTTP 200 and contain the expected panel/module content. Interactive browser coverage remains unavailable because the CUA kernel failed to initialize twice.
- A source-level contract check caught and now guards DemoAdapter's outline/draft/audit payload shape against HostAdapter. Draft staging is likewise guarded against silently advancing the chapter revision before the safe apply transaction.

## UI/UX research: macOS Liquid Glass direction (2026-09-06)

### External design guidance

- Apple defines Liquid Glass as a dynamic material for depth, layering, and hierarchy, and specifically places it in the functional layer for controls and navigation such as tab bars and sidebars. Apple advises against using Liquid Glass in the content layer because it can confuse hierarchy; standard materials are preferred for content. Source: https://developer.apple.com/design/human-interface-guidelines/materials
- Apple distinguishes a regular variant for legibility-heavy surfaces such as sidebars, alerts, and popovers from a clear variant for visually rich backgrounds. Apple also calls for testing reduced-transparency and increased-contrast settings. Source: https://developer.apple.com/design/human-interface-guidelines/materials
- Apple describes the broader Liquid Glass direction as adapting to the surrounding content while keeping content in focus, and recommends judicious color, predictable action placement, adaptable window layouts, and standard iconography. Source: https://developer.apple.com/documentation/TechnologyOverviews/liquid-glass

### Internal UI audit

- `frontend/styles.css` currently uses a fixed three-column shell (`250px 1fr 300px`) and, below `820px`, stacks the left rail, editor, and right rail vertically. This is safe as a fallback but makes the graph, threads, findings, and narrative director compete for a single long scroll; the follow-up should use collapsible rails/drawers.
- The right rail currently contains the narrative director plus graph controls, graph Q&A, graph, insights, threads, proposals, and findings. The research plan therefore treats information architecture and progressive disclosure as a first-class task, not a cosmetic CSS pass.
- Current focus styling only changes border color for inputs/selects and removes the SVG node outline while relying on stroke changes. The follow-up must introduce a consistent visible keyboard focus treatment and ensure state is not communicated by color alone.
- `frontend/app.js` has a global `setStatus()` and local panel status, but async actions, save state, narrative job state, and audit state can compete for attention. The follow-up defines one global event channel plus local actionable feedback.
- The narrative flow now has a safe backend boundary, but the UI must make the state machine visible: downstream artifacts become stale when upstream choices change; retry, regenerate, cancel, staging, apply, and commit must remain distinct actions.

### Product direction

The recommended direction is “quiet glass writing desk”: matte, high-legibility center editor; translucent functional rails that float above the workspace; restrained accent color for the active narrative step and author actions; no glass cards over the manuscript itself. The one visual risk is a translucent, context-aware right inspector with a subtle edge highlight that makes the current author decision feel like a tool surface, not another document panel.

The interaction direction is “state before spectacle”: every generated artifact has an explicit lifecycle, every destructive or revision-advancing action explains its effect, and every failure offers a local recovery action. This keeps the Liquid Glass treatment in service of author orientation rather than decoration.

## Liquid Glass shell implementation findings (2026-09-06)

- The first implementation slice keeps the manuscript as a matte content surface and applies translucent blur only to the topbar, navigation rail, inspector rail, and secondary ghost controls.
- Rail visibility is modeled as a small pure state module rather than inferred from DOM classes. This makes left/right toggles and focus mode reversible and testable, while local storage remains an optional preference layer that cannot block writing.
- The current desktop shell can now hide either rail or both rails without changing the center editor. At narrow widths, the same state hides the corresponding stacked section instead of forcing the author to scroll past every tool panel.
- This is intentionally a foundation, not the finished macOS treatment: visual screenshot review, window-size tuning, section-level disclosure, focus-order audit, and high-contrast testing remain open.

## V1.1 continuation audit (2026-09-06)

- The right inspector is still one long always-open column: narrative director, graph controls, graph view, insights, thread tracker, proposals, and findings compete for the same scroll space.
- The existing topbar rail toggles are reversible, but narrow windows currently hide or stack a full rail instead of behaving like an explicit temporary drawer. Native disclosure sections are a good fit for graph, insight, thread, and finding groups because they provide keyboard and screen-reader semantics without a custom accordion.
- The narrative director persists its session id per chapter and exposes cancel/retry controls, but job polling is local to the current page lifecycle. A refreshed page needs a visible recovery hint when it finds queued or running work, plus a single active-task guard to prevent duplicate generation clicks.
- The existing global status line is shared by editor saves and inspector operations. New UI work should add local busy and feedback states while keeping the global line for cross-surface events.
- Graph nodes and thread rows are keyboard reachable, but SVG graph circles only handle click. Enter/Space activation and a visible focus treatment are still needed for complete keyboard parity.

## V1.1 continuation findings (2026-09-06)

- The right inspector now uses native disclosure sections for graph, insights, threads, and findings; the narrative director remains visible as the high-priority context surface.
- Narrow rails now behave as mutually exclusive temporary drawers with a scrim and Escape/click-to-close behavior. Rail and inspector-section preferences remain reversible and persisted.
- Narrative jobs are persisted per chapter in session storage, recovered from the durable API after refresh, guarded against duplicate starts, and rendered with explicit cancel/retry/manual-confirmation paths. Upstream changes remove downstream artifacts and jobs instead of leaving stale results looking current.
- The global footer status and narrative status are now explicit polite live regions. The graph SVG node implementation already includes Enter/Space activation; the earlier audit note claiming click-only nodes is superseded.
- The full Python suite is green in the restored bundled runtime. Windows-specific fixes preserve caller-provided line endings, normalize snapshot manifest keys to POSIX paths, and avoid asserting POSIX permission bits on Windows where `os.chmod` cannot provide them.
- Release validation still has two external blockers: CUA browser kernel initialization fails before interactive coverage, and Cargo cannot reach crates.io over Windows Schannel credentials; neither blocker is represented as a product-pass claim.

## Code-review hardening (2026-09-06)

- Verified and fixed late async writes by versioning the active chapter/session context and checking it before every narrative result mutation.
- Verified and fixed duplicate card drawing and revision-affecting actions by using a shared busy state; direction invalidation now follows a successful server decision rather than preceding it.
- Recovery keeps session/job storage on transient failures and retains a visible recovery error; terminal refresh clears stale error state.
- Closed mobile scrims are `tabindex=-1` and `aria-hidden`; narrative polling no longer re-announces the entire director panel on every status refresh.
- Reviewer found no Critical issues after the hardening changes; interactive browser and Rust compile coverage remain environment-blocked.

## Final recovery isolation pass (2026-09-06)

- Detached narrative jobs now coexist by taskKey and session_id, so a later session cannot lose its job when an earlier session is still recoverable.
- A legacy job snapshot without session_id is not trusted by itself; restore and polling require the durable job input to identify the active generation_id.
- The remaining acceptance gaps are environmental rather than product failures: browser CUA initialization and Cargo's crates.io Schannel TLS path.

## Final V1.1 packaging and acceptance findings (2026-09-06)

- The Cargo mirror is usable. A locked build downloaded the dependency graph, compiled the Tauri host, and passed both bridge route tests.
- PyInstaller initially resolved \`packaging/packaging/engine_entry.py\` when invoked through the spec file. Resolving the project root from \`SPECPATH\` fixed root-invocation packaging.
- Tauri required both a matching sidecar executable and \`icons/icon.ico\`; the sidecar is generated by the release build and ignored, while the application icon is tracked.
- The first NSIS retry hit a non-empty stale cache directory. Removing only the two caches created by that attempt allowed Tauri to download, verify, extract, and run \`makensis\` successfully.
- A running local Chrome/static preview held the generated \`frontend/dist/index.html\` open on Windows, causing a repeat build to return \`EPERM\`. Stopping those test processes before the release build made the build pass; this is an environment/process-lifecycle constraint, not a product build-script defect.
- Browser acceptance is covered through local Chrome CDP after the CUA kernel failed to initialize. The tested DOM behavior and reviewed screenshot confirm the intended Liquid Glass shell interaction.

## 0.1.1 Luna remediation findings (2026-09-06)

- `frontend/editor-session.js` is now the single save coordinator. Captured snapshots carry chapter context and edit versions; late responses, failures, and chapter replacement no longer clear newer dirty state.
- Draft acceptance now requires a clean editor and matching expected revision. The draft stays readable when stale, apply locks editing/navigation, and canon submission remains separate.
- Rail geometry is controlled by independent CSS variables. Focus mode restores the exact desktop combination, while narrow mode uses temporary mutually exclusive drawers with inert background semantics.
- The narrative director moved from the crowded inspector into one native dialog. The right rail now only exposes chapter context, current step/status, and an entry button. The screenshot review found the initial auto-height issue and the final 1440×900 capture has no large empty dialog area.
- A failed full browser run was traced to a CSS mistake (`display:block` on a closed `<dialog>`), not a product save or narrative race. Removing the override restored native closed-state hiding; the full 10-test rerun passed.
- The current verified boundary is implementation and candidate-build quality. Real-provider persistence, interactive installed-GUI relaunch/exit, the full screenshot matrix, and an independent review remain unverified.

## Independent review remediation (2026-09-06)

- The nested native dialog now suppresses the underlying narrow-drawer key handler. Tab and Shift+Tab reach director controls; Escape closes the dialog first, restores the launcher, and only a second Escape closes the drawer.
- The narrow director CSS had a cascade-order defect: the desktop `#director-workspace .director-cards` rule followed the mobile rule. The final override is placed after the desktop rules, and the probe confirms one 313px column plus `scrollWidth=390` at 390px.
- Save feedback now updates only the active chapter list item after a successful flush, preserving focus and avoiding an unrelated full-state rebuild.
- The inherited ICO was regenerated from a clipped RGBA master at 16/24/32/48/64/128/256px. The web build now copies the PNG for the favicon and topbar mark; browser coverage verifies both references.
- Desktop scripts now stop after failed PyInstaller/rustc/npm/Tauri commands and verify fresh sidecar provenance and copy hash. The PowerShell failure injection returns 1 before copy/bundle; normal bundled-runtime execution returns 0.
- The review's initial “not accepted” state is superseded only for these five findings. Provider/database closure, installed GUI relaunch/exit, full visual matrix, and follow-up independent review remain open.

## Follow-up review remediation (2026-09-06)

- F1 was reproduced on PowerShell 7.6.5 and fixed by avoiding the case-insensitive collision with `$IsWindows`; the normal PowerShell 7 build now completes PyInstaller, Tauri compilation, and NSIS packaging.
- F2 is intentionally a truthful session-mode downgrade for 0.1.1: settings are process-local, the UI says they are process-local, and the public API exposes `storage_scope: "process"`. Project databases/backups never receive provider secrets.
- F3 and F4 now use the effective settings as the server-side source for connection tests and first saves. Blank Key preserves saved/env credentials, new Key replaces them, and explicit clear removes them.
- F5–F7 now have behavior coverage: settings save preserves the settings-only surface; local no-Key configuration is not Demo and transitions to connection failure after a real failed test; workspace health reaches `/api/v1/health` and reports actual chapter count/revision integrity.
- F8 now delivers files: the Web path downloads authenticated artifact bytes, and the Tauri path routes a fixed artifact content request through a native save dialog.
- Follow-up verification is green: frontend 22 tests, browser 20 tests, full Python suite, Rust format plus 3 locked tests, build-script contract, and PowerShell 7 normal build. Pre-existing provider persistence, installed-GUI relaunch/exit, and full visual matrix remain release gates.
# 2026-09-06 当前完成度核查（最新补充）

详见 `docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md`。本次证据优先于下方历史“仅剩环境问题”的判断。

- `frontend/app.js::runAudit/commitCanon` 写入 manual_record 空报告；`commit_chapter` 未校验规则执行状态/error/waiver。临时项目实测未审查和未豁免 error 都能创建 commit。
- 任意 proposal_type 可创建，commit 只有 fact 分支真正写入领域数据；relation 提案临时实测 accepted，但 relations 行数为 0。
- `versions/service.py` 的恢复只切目标章节 revision；临时项目第二次提交新增的 canon fact，在恢复第一次提交后仍存在。不能称完整故事状态恢复。
- RAG 工程链路已实现，但普通生成模型设置仍为 process scope；中文长篇质量未被三个英文片段上的 20 条固定查询证明。
- Docker 使用的 `__main__.py` 固定监听容器内部 127.0.0.1；需要真实宿主端口 smoke，不能只验容器 health。本轮无 Docker，此发现为静态核查。
- 全量测试通过证明已有覆盖稳定，不证明上述缺失的不变量成立；下一阶段优先级已据此调整为可信闭环与恢复 Beta。

## Luna L00 baseline findings (2026-09-06)

- The reproducible baseline is HEAD `5cee9e88afa2fefad7bb0522e1ca01c92c236cf4` plus the existing dirty worktree; no user changes were removed or committed.
- The authoritative package tracker is now `docs/implementation/beta-progress.md`. The baseline counts are V1 Python 100, full Python 154, frontend 23, and browser 26.
- The repository uses plain browser JavaScript and a standard-library runtime as the required path; the README and RTK now describe this instead of implying a React/TypeScript or FastAPI parity that is not present.
- Generation settings remain process-scoped at L00. RAG project persistence is a separate, already implemented path and must not be used as evidence that generation settings survive restart.

## Luna L01–L08 closeout findings (2026-09-06)

- The four P0/P1 findings from the handoff plan are now covered by reverse
  tests: client/manual audit records cannot authorize commits, unsupported
  proposal types cannot become falsely accepted, relation application is
  atomic and project-scoped, and new state snapshots restore canon/context
  together instead of only moving one chapter pointer.
- Settings now persist nonsecret model/RAG configuration per project while
  model and RAG credentials use separate external secret slots. Blank values
  preserve an effective credential; explicit clear wins; unavailable secret
  stores report a truthful session-only or structured failure state. Copying a
  database path does not silently reuse the source secret.
- The stdlib runtime remains the required delivery path. The optional FastAPI
  transport now starts its durable worker, preserves query strings, and keeps
  artifact download separate from `/meta`, matching the shared API semantics.
- The real Chinese three-chapter journey reaches a local HTTP OpenAI-compatible
  stub for direction/outline/draft/audit, applies and commits reviewed fact and
  relation proposals, then restores a controlled backup. The benchmark is an
  honest plumbing baseline: lexical is perfect on 11 answerable fixture cases,
  synthetic vector is 0.909 Recall@1, reranker is unconfigured, and the
  no-answer false-positive rate is 1.0.
- Final local gates are green at 124 V1 Python tests, 180 full Python tests,
  24 frontend tests, and 27 serial browser tests. A parallel browser attempt
  saw one temporary-engine `ECONNRESET`; isolation rerun 2/2 and the final
  single-worker matrix passed. Cargo and Docker remain unverified because the
  commands are absent from this host.
- The correct delivery label is **Beta candidate / Luna handoff complete**.
  It is not a claim of full original-V1 completion or external author
  acceptance; those remaining boundaries are listed in the beta release
  checklist and independent review.

## Package namespace cleanup (2026-09-06)

- The previous names expressed an implementation phase rather than product
  ownership: the active engine lived under `storyos_v1`, while the retired Lite
  package occupied `storyos`. The final layout is now unambiguous: `storyos`
  is the active engine and `storyos_legacy` is the migration/compatibility
  boundary.
- This is an intentional import/CLI breaking change for direct integrations;
  migration instructions are recorded in `docs/implementation/beta-migration.md`.
  The repository has no remaining executable references to `storyos_v1`.
- Namespace verification is green: focused package tests 4/4, V1 Python
  124/124, full Python 180/180, frontend 24/24, and browser 27/27.
