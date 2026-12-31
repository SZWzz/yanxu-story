# Yanxu Story agent instructions

## Repository scope

Yanxu Story is a local-first narrative writing workspace. The current rebuild base is
`backend/` behind the single `backend.main:app` entry point; the single `/` browser
workspace is the Vite bundle in `frontend/dist` (sources live in `frontend/src`);
`tests/` contains the current regression suites.
Remote `storyos/`, `storyos_legacy/`, `web/` and deleted design files are capability
references only and must not be restored as parallel runtimes.

## Working agreements

- Preserve existing user changes and do not use destructive Git commands such as `git reset --hard` or `git checkout --` without explicit authorization.
- For feature or behavior changes, write a focused failing test first, verify the failure, then implement the smallest change and rerun the relevant suite.
- Keep AI operations author-controlled: generated directions, outlines, drafts, audits, and canon changes must remain staged/reviewable until the author explicitly commits them.
- Keep project data isolated by `project_id`; never leak data across projects or persist provider secrets in project databases/backups.
- Treat provider-unavailable, timeout, invalid-output, cancellation, and unknown-outcome states as explicit states. Never fabricate model success.
- Prefer standard-library runtime code for the distributable engine unless an existing dependency is already part of the supported package.
- Update the relevant progress/findings files after each implementation phase, and record verification commands and environment blockers.

## Verification commands

- Python interpreter: use the project venv, `.venv/bin/python` (3.12). A bare `python` on PATH is not the project environment.
- Python focused suite: `.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py`
- Bootstrap/UI-serving gate: `.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py`
- Full Python suite: `.venv/bin/python -m pytest -q`
  The suite carries a **known-red ratchet** (`tests/known_failures.txt`, applied by
  `tests/conftest.py`): entries are marked `xfail(strict=True)`, so listed failures keep the
  suite green while **a listed test that starts passing fails the run** (XPASS) until its line
  is deleted in the same change. Only shrink the list; a new entry needs a date, a task id and
  why it is not fixed now. `STORYIDE_IGNORE_KNOWN_RED=1` disables the marker to see the raw red
  set. 2026-12-02 baseline was 26; after P0 the list is **empty** (the mechanism stays so a future
  regression can be quarantined with a date and a task id instead of being silently tolerated).
- Real-vault guard (opt-in): `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` — run it whenever a change touches app startup, `main.config`, or anything that builds a `TestClient`. It blocks audited access to `data/.storyide/` in pytest and Python children that inherit the guard. A separate running server does not trigger it. Use throwaway vaults for native programs and isolated interpreters as well.
- Frontend install: `npm --prefix frontend ci`
- Frontend typecheck/build: `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`
- Frontend tests: `npm --prefix frontend test`
- Offline browser libraries (public share page and print preview need them): `python scripts/vendor_assets.py && npm --prefix frontend run build`
- Frontend browser gate: `npm --prefix frontend run test:browser` (boots its own uvicorn on a throwaway vault; requires `npm --prefix frontend run build` first)
- Docker configuration: `docker compose config --quiet`
- Desktop shell tests: `npm --prefix desktop test` (node:test; pure modules + a real sidecar child process).
- Desktop sidecar build + smoke: `python -m pip install -r desktop/requirements-sidecar.txt`,
  `python desktop/scripts/build-sidecar.py --clean`, `python desktop/scripts/smoke-sidecar.py`
  (runs the frozen binary from a temp cwd outside the repo, checks `/health`, `/`, `/static/vendor/MANIFEST.json`,
  `/api/config` and that `.storyide` lands in the chosen vault). PyInstaller cannot cross-compile, so the interpreter
  you run it with decides the architecture; `desktop/forge.config.js#hooks.packageAfterCopy` refuses a mismatched sidecar.
- Desktop installers: `npm --prefix frontend run build && npm --prefix desktop run make -- --arch=arm64|x64`.
  DMG only on macOS (custom drag-to-Applications layout); Windows ships an assisted NSIS installer
  (`desktop/out/make/Yanxu-Story-<version>-win32-<arch>-Setup.exe`, built by `electron-forge-maker-nsis`, which
  downloads its own `makensis` and therefore also runs on macOS/Linux). The unpacked
  `desktop/out/Yanxu Story-win32-x64/Yanxu Story.exe` is an intermediate, never the deliverable. The plan's
  cross-platform matrix lives in `.github/workflows/desktop-installers.yml`. Every artifact is an unsigned / ad-hoc
  test build unless `MAC_CODESIGN_IDENTITY` (plus notarization credentials) is supplied.
- Tauri/Rust: not part of this build. `frontend/src-tauri` does not exist, so there is no `cargo fmt --check` gate to run;
  the Tauri ADR is superseded by `docs/architecture/adr-0.6.0-electron-desktop-shell.md`.

### 0.6.0 instruments (all local, none wired into CI yet)

- Mutation battery: `.venv/bin/python scripts/p02_mutation_proof.py` (full run) or `... MX71 MX72` (named entries) —
  it **rewrites production files one hunk at a time** and restores from an in-memory snapshot, so run it only when no
  other **reader or test process** shares the tree — a suite run or a read-only audit concurrent with a battery pass reads
  mid-mutation code and reports phantom failures (round 53 lost a whole audit cycle that way); never interrupt it mid-run. The read-only anchor preflight is now enforced by the
  runner (it refuses a full or named run with exit 2 and writes nothing when an anchor or target node is stale),
  because "run `--check-anchors` first" lived only in this file and one full run was wasted on rotted anchors.
  Two traps when adding entries: an anchor in **this script's own file** must span a newline (a single-line anchor also
  matches the literal that stores it, so `count` is 2 and the patch hits `MUTATIONS` instead of the code); and a
  mutation survives when the test asserts a value another path also produces — assert the tier/label instead.
  Prefer `> /tmp/battery.log 2>&1` over a pipe: the verdict line is the evidence. The runner restores mtimes along
  with bytes, so a run never *fabricates* new ones — but the stamp it restores is inherited from whenever the tree was
  last bulk-rewritten (26 `backend/*.py` files share one minute), so `find … -newermt T` answers "did this run change
  anything", never "has this file been edited since T". To show runtime code was untouched, cite the runner's sha256
  restore self-check plus the round's change list, not mtimes. Same warning for any other tool that rewrites in place.
- Doc-anchor check: `.venv/bin/python scripts/docs_anchor_check.py` (exit 1 = 文件不存在 / 越界 / 行号已漂移 /
  符号不存在 / 符号多处定义). Cite code as `path#symbol` or `path::symbol` — those resolve live instead of rotting.
  `--show-unverifiable` prints the cause partition of the 无从判断 bucket; 无从判断 is not a pass.
- Cross-tree contract differential: `scripts/p10_engine_contract_probe.py` (`--out`, `--compare old.json new.json`).
  Both sides must come from byte-identical probe copies; a `--only` partial report is refused as a gate input. Needs a
  worktree of the pre-P10 commit; a full two-tree collection costs ~13 minutes.
- Other standing gates: `scripts/p10_legacy_vault_proof.py` (old-data recovery, cross-tree),
  `scripts/p10_core_only_demo.py` (§8-2 core-only multi-turn task), `scripts/p10_install_start_proof.py`
  (installed-layout import), `scripts/p01_vendor_reference.py --verify` (vendored upstream bytes match the pinned commit).
- Commit-able evidence copies: raw collection output lands in `docs/implementation/fixtures/`, which is **not**
  committed (one-off lease tokens + absolute machine paths). `scripts/prepare_commit_fixtures.py` derives
  `docs/implementation/fixtures-for-commit/`; `--check` needs the originals, `--verify-pinned` does not.
  The anchor is `tests/test_commit_fixture_integrity.py#PINNED_CLEANED_SHA256` — a digest table that lives
  *outside* the tree it verifies, because a manifest sitting next to the samples can be rewritten together
  with them. **Any test default must point at the committed copy**: pointing one at `fixtures/` reads green
  locally and `FileNotFoundError` in a clean checkout (measured in round 57 that way).
- `scripts/p06_perf_stream_baseline.py` runs two kinds of windows and they must not be mixed: the §3.2 budgets
  need `P06_STUB_DELAY=0`, while the generation→delivery metric needs `P06_STUB_DELAY ≥ 200 ms` as a
  precondition (`P06_SHAPES=short` keeps that window affordable; it is recorded in `conditions.shapes_run`).
- Real-provider canary: `STORYIDE_PROVIDER_CANARY=1 .venv/bin/python scripts/p10_provider_canary.py` — author-gated,
  must stay unrun without explicit authorization; credential/network shortage is recorded as an environment blocker,
  never substituted with a fake provider. Its report is `docs/implementation/canary/p10-provider-canary.json` —
  deliberately **outside** `fixtures/`, because the commit-fixture sweep treats any stray file there as a defect.
- Text encoding of the measurement layer is declared, never inherited: tests spawn Python children through
  `tests/child_process.py` (only entry allowed to use `sys.executable`, and it pins `PYTHONIOENCODING` child-side
  plus `encoding="utf-8"` parent-side — *not* `PYTHONUTF8`, which would also change the child's filesystem
  encoding and so edit the behaviour under test), instruments that print non-ASCII pin their own stdout, and
  file I/O in `tests/`/`scripts/` names `encoding=`. `tests/test_release_paths.py` guards all three; a stray
  locale-decoded child reads back as `TypeError: … NoneType is not iterable`, which looks like a product bug.
- Byte-exact evidence stays LF on every platform: `.gitattributes` pins `eol=lf` for
  `docs/implementation/fixtures-for-commit/**`, because the digests in
  `tests/test_commit_fixture_integrity.py#PINNED_CLEANED_SHA256` are the *blob* bytes and Git for Windows ships
  `core.autocrlf=true` in its system config (without that pin line a Windows checkout fails all 48 files).
  Relative paths that become keys or provenance strings go through `as_posix()`.

If a command is unavailable in the current environment, record the exact error and continue with the strongest available static or focused verification.
