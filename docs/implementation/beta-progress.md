# StoryIDE Beta progress

This is the authoritative implementation status for the Luna next-stage plan:
[`docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md`](../superpowers/plans/2026-09-06-next-stage-luna-plan.md).
Older progress and findings files remain historical evidence; this table records
what is verified for the current working tree.

## Baseline (L00)

- Repository: `/Volumes/etx/coding/StoryIDE`
- Baseline HEAD: `5cee9e88afa2fefad7bb0522e1ca01c92c236cf4`
- Evaluation target: baseline HEAD plus the pre-existing uncommitted working tree.
- No commit was created for this checkpoint. Existing user changes and untracked
  files are intentionally preserved.
- Python: `/Users/shenzhiwei/.pyenv/shims/python`, Python 3.12.13,
  pytest 9.0.3.
- Node: v22.23.1; npm: 10.9.8.
- Current collection counts: V1 Python 100, full Python 154, frontend Node 23,
  browser 26.

### Existing working-tree changes captured at L00

Tracked changes:

```text
M docs/implementation/v0.1.1-acceptance.md
M findings.md
M frontend/app.js
M frontend/browser-tests/settings.spec.mjs
M frontend/browser-tests/workspace.spec.mjs
M frontend/index.html
M frontend/narrative-director.test.js
M frontend/src-tauri/src/bridge.rs
M frontend/styles.css
M progress.md
M storyos/ai/provider.py
M storyos/api/http.py
M storyos/context/__init__.py
M storyos/context/embeddings.py
M storyos/context/rag.py
M storyos/jobs/__init__.py
M storyos/jobs/service.py
M storyos/jobs/worker.py
M storyos/storage/db.py
M task_plan.md
M tests/v1/test_embedding_provider.py
```

Untracked files:

```text
docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md
frontend/browser-tests/visual.spec.mjs
storyos/context/evaluation.py
storyos/context/reranker.py
storyos/context/secrets.py
storyos/context/settings.py
tests/v1/fixtures/rag_queries.json
tests/v1/test_configured_provider_worker.py
tests/v1/test_rag_evaluation.py
tests/v1/test_rag_provider_e2e.py
tests/v1/test_rag_reranker.py
tests/v1/test_rag_retrieval.py
tests/v1/test_rag_settings.py
```

### L00 verification evidence

| Gate | Command | Result | Evidence / limitation |
|---|---|---|---|
| V1 Python | `pytest tests/v1 -q` | PASS | 100 collected at baseline |
| Full Python | `pytest -q` | PASS | 154 collected at baseline |
| Frontend | `npm --prefix frontend test` | PASS | 23 tests |
| Frontend syntax/build | `npm --prefix frontend run typecheck && npm --prefix frontend run build` | PASS | `typecheck` is Node syntax checking, not TypeScript type checking |
| Browser | `STORYOS_PYTHON="$(command -v python)" npm --prefix frontend run test:browser` | PASS | 26 browser tests |
| Visual static scan | `node /Users/shenzhiwei/.agents/skills/impeccable/scripts/detect.mjs --json frontend/index.html frontend/styles.css` | PASS | no findings |
| Rust | `cargo fmt --check` | BLOCKED | `zsh: command not found: cargo` |
| Docker | `docker compose config --quiet` | BLOCKED | `zsh: command not found: docker` |
| Diff hygiene | `git diff --check` | PASS | no whitespace errors |

The Rust and Docker rows are environment blockers, not product-pass claims.
No real provider was called and no user work was uploaded.

## Architecture and storage notes

- The required local engine is the standard-library HTTP runtime. The optional
  FastAPI path must not be treated as a second product unless it has worker,
  query-string, artifact, and error-state parity.
- The shipped UI is plain browser JavaScript in a Tauri shell, not React or
  TypeScript. The current `typecheck` script is therefore a syntax gate.
- RAG and generation nonsecret settings are project-scoped in SQLite. Their
  provider secrets use separate named OS secret slots when available, with an
  explicit process/session-only fallback; secrets are not included in project
  backups. Copy isolation follows the database path, not only `project_id`.
- The stdlib runtime is the required delivery path. The optional FastAPI path
  now has worker, query-string, artifact-download, and auth parity at the
  transport boundary, but Docker still runs stdlib runtime in this package.

## Package status

| Package | Status | Verified scope | Open evidence / risk |
|---|---|---|---|
| L00 | COMPLETE | Baseline and evidence table recorded | None |
| L01 | COMPLETE | `tests/v1/test_audit_commit_gate.py` (5 passed) | Native Cargo/Docker gates remain external |
| L02 | COMPLETE | `tests/v1/test_typed_proposals.py` (4 passed), frontend 24 passed | Full installed-app review remains external |
| L03 | COMPLETE | `tests/v1/test_full_state_restore.py`, restore/diff suite (4 passed) | Legacy body-only commits remain explicitly limited |
| L04 | COMPLETE | `tests/v1/test_backup.py` (6 passed) | Restore is controlled registered-artifact/new-directory flow |
| L05 | COMPLETE | model/RAG settings suite (15 passed) | Real Windows keychain and Docker secret injection unverified here |
| L06 | COMPLETE | runtime entry test (2 passed), FastAPI parity code, CI workflow | `cargo`/`docker` unavailable on this host |
| L07 | COMPLETE | `test_writing_journey.py`, real browser journey, Chinese benchmark | Online model quality and 100-chapter benchmark not run |
| L08 | COMPLETE | independent review, docs and final verification below | Author trial and target-platform installs remain unverified |

## Update protocol

Every package adds its changed files, RED/GREEN commands, current test counts,
environment blockers, and remaining risks here before moving to the next package.
"Complete" means the relevant code and reverse tests are green; missing Cargo,
Docker, installed-app, or author-trial evidence remains explicitly unverified.

## Luna package evidence

### L01 — server-authoritative review gate

- RED tests reproduced both bypasses: `manual_record` and an unwaived error
  finding could previously create a commit.
- GREEN: `run_chapter_review()` persists `server_rules`/`completed` reports,
  binds project/chapter/revision/contract/canon/proposal fingerprints, and the
  commit transaction rejects unverified, stale, blocked, duplicate, and
  non-waived error states. LLM status is explicit `not_executed`.
- Verification: `pytest -q tests/v1/test_audit_commit_gate.py` → 5 passed;
  existing canon/diagnostic/commit tests also pass.

### L02 — typed proposals and author review

- Only `fact` and `relation` are accepted proposal types. Relation application
  resolves same-project entities and writes the relation atomically; invalid
  or unselected proposals remain pending.
- Web review loads real pending proposals and sends the selected IDs through
  the server review/commit path. Empty or unverified audit records no longer
  present a false “no findings” success state.
- Verification: `pytest -q tests/v1/test_typed_proposals.py` → 4 passed;
  `npm --prefix frontend test` → 24 passed.

### L03 — complete state snapshots

- Formal commits store a versioned `story-state-v1` snapshot covering project,
  chapters, contracts, canon, knowledge, threads, narrative artifacts,
  findings, waivers, and proposal state. Derived memory chunks/indexes are
  invalidated on restore.
- Restore creates a checkpoint and a new history node, is idempotent, and
  restores atomically. Legacy commits without snapshots are labeled
  `chapter_only_legacy`, never upgraded by inference.
- Verification: `pytest -q tests/v1/test_full_state_restore.py tests/v1/test_restore.py tests/v1/test_versions_diff.py` → 4 passed.

### L04 — controlled backup recovery

- ZIP restoration extracts into a hidden sibling staging directory, verifies
  schema, identity, checksum, SQLite readability and counts, then publishes
  once. Interrupted/corrupt restores leave the target untouched.
- The API only accepts a registered backup artifact ID and a single child
  directory name under `restored-projects`. Queued/running jobs in the copy
  become `recovery_required`; no provider request is replayed automatically.
- Verification: `pytest -q tests/v1/test_backup.py` → 6 passed. Browser/Tauri
  file-dialog installation evidence is still a release limitation.

### L05 — unified settings and secrets

- Model settings now persist base URL/model/clear state in `model_settings_json`;
  RAG settings use `rag_settings_json`. Generation and RAG use separate
  service names, redacted responses, blank-key preservation and explicit clear.
- macOS/Linux command adapters remain available; Windows Credential Manager is
  implemented with stdlib `ctypes`. If the OS store cannot be opened, the API
  reports session-only `process-memory` semantics or a structured 503 on a
  failed durable write.
- Verification: `pytest -q tests/v1/test_model_settings_persistence.py tests/v1/test_settings_api.py tests/v1/test_rag_settings.py` → 15 passed; no test uses a real user credential.

### L06 — host and delivery baseline

- `storyos --host` defaults to `127.0.0.1`; Docker explicitly binds the
  container to `0.0.0.0`, while Compose keeps the host port on `127.0.0.1`.
- FastAPI now forwards query strings, serves registered artifacts, and starts
  the durable worker as an explicitly supported transport. `.github/workflows/quality.yml`
  records Python, frontend, Rust and Compose gates for CI.
- Verification: `pytest -q tests/v1/test_runtime_entry.py` → 3 passed;
  `python -m compileall -q storyos`, frontend syntax/build and
  `git diff --check` pass. `cargo` and `docker` are unavailable (`command not found`),
  so native/compose execution remains BLOCKED.

### L07 — real writing journey and Chinese RAG baseline

- `tests/v1/test_writing_journey.py` imports three Chinese chapters, reaches a
  real local HTTP OpenAI-compatible stub for direction/outline/draft/audit,
  applies a draft, performs server review, commits fact+relation, and restores
  a backup into a new directory.
- `frontend/browser-tests/writing-journey.spec.mjs` drives the same path through
  the browser/runtime/worker/Provider boundary. It passed after fixing missing
  HostAdapter narrative idempotency keys.
- `scripts/benchmark_v1.py` reports lexical/vector/reranker Recall@1,
  Recall@k, MRR, no-answer false-positive rate and p50/p95 timing. The checked
  Chinese fixture currently contains 3 chapters and 12 cases; vector mode is
  deliberately synthetic and explicitly labeled, not model-quality evidence.
  CJK bigram tokenization is covered by `test_rag_evaluation.py`.
- Verification: backend journey passed; browser real journey passed 1/1;
  frontend suite passed 24/24; the serial browser matrix passed 27/27;
  `python scripts/benchmark_v1.py --mode all` produced a report. The current
  11-answerable-case lexical baseline is Recall@1 1.0/MRR 1.0, synthetic
  vector Recall@1 0.909/MRR 0.955, and reranker `not_configured`; the one
  no-answer case has a 1.0 false-positive rate because abstention is not yet
  enabled. Real online model quality and the 100-chapter/30万字 benchmark
  remain unverified.

### L08 — Beta handoff

- Independent review records the repaired invariants and remaining external
  gates in `docs/implementation/beta-review-2026-09-06.md`.
- User operation, migration, release checklist, visual matrix and author trial
  form are in `docs/implementation/beta-user-guide.md`,
  `docs/implementation/beta-migration.md`, `docs/implementation/beta-release-checklist.md`,
  `docs/implementation/beta-visual-matrix.md`, and
  `docs/implementation/beta-author-trial-form.md`.
- Final local evidence is recorded below after the last full suite. “Beta
  candidate” means code/documentation complete; it does not claim installed
  GUI, Docker image, target-platform, or external-author acceptance.

## Final local verification (L08)

| Gate | Result | Notes |
|---|---|---|
| `pytest tests/v1` | PASS | 124 passed in 5.05s |
| `pytest` | PASS | 180 passed in 7.82s |
| `npm --prefix frontend test` | PASS | 24 passed |
| `npm --prefix frontend run typecheck && npm --prefix frontend run build` | PASS | syntax gate + production asset build |
| `STORYOS_PYTHON="$(command -v python)" npm --prefix frontend run test:browser -- --workers=1` | PASS | 27 passed in 16.2s; includes real provider journey 1/1 |
| `cargo fmt --check` | BLOCKED | `zsh: command not found: cargo` |
| `docker compose config --quiet` | BLOCKED | `zsh: command not found: docker` |
| `git diff --check` | PASS | last code verification clean |

The browser matrix was also attempted with five workers. One run exposed an
intermittent temporary-engine `ECONNRESET`; the affected editor test passed
2/2 in isolation and the authoritative final run used one worker to remove
that process-lifecycle interference. This is recorded as a test harness
stability limitation, not hidden as a product pass.

## L08 closeout decision

The Luna implementation and handoff package are complete for the verified
local scope. The repository is a Beta candidate, not a claim that every item
in the original full-V1 design is delivered. The remaining gates are external
or intentionally deferred: Cargo/Docker availability on this host, installed
desktop relaunch/upgrade and signing evidence, real author trials, authorized
online model-quality evaluation, reranker configuration, no-answer abstention
tuning, and the 100-chapter/30万字 performance run.

## Post-L08 package namespace cleanup

The current engine namespace is now `storyos`; the retired Lite compatibility
package is `storyos_legacy`. All executable references, Docker/PyInstaller
inputs, sidecar launch commands, browser fixtures, and tests use the new names.
The focused namespace regression passes 4/4, the V1 suite passes 124/124, the
full Python suite passes 180/180, and the serial browser suite passes 27/27.
