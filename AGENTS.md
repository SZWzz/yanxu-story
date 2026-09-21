# StoryIDE agent instructions

## Repository scope

StoryIDE is a local-first narrative writing workspace. The current rebuild base is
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
- Real-vault guard (opt-in): `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` — fails if any test opens or mutates `data/.storyide/`. Not autouse because a running StoryIDE server would trip it legitimately; run it whenever a change touches app startup, `main.config`, or anything that builds a `TestClient`.
- Frontend install: `npm --prefix frontend ci`
- Frontend typecheck/build: `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`
- Frontend tests: `npm --prefix frontend test`
- Offline browser libraries (public share page and print preview need them): `python scripts/vendor_assets.py && npm --prefix frontend run build`
- Frontend browser gate: `npm --prefix frontend run test:browser` (boots its own uvicorn on a throwaway vault; requires `npm --prefix frontend run build` first)
- Docker configuration: `docker compose config --quiet`
- Tauri/Rust: not part of this build. `frontend/src-tauri` does not exist, so there is no `cargo fmt --check` gate to run.

If a command is unavailable in the current environment, record the exact error and continue with the strongest available static or focused verification.
