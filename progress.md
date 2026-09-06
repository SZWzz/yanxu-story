# Progress log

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
