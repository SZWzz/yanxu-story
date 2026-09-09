# StoryIDE agent instructions

## Repository scope

StoryIDE is a local-first narrative writing workspace. The current rebuild base is
`backend/` behind the single `backend.main:app` entry point; `frontend/` is the
single `/` browser workspace; `tests/` contains the current regression suites.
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

- Python focused suite: `python -m pytest -q tests/test_story_state.py tests/test_story_api.py`
- Full Python suite: `python -m pytest -q`
- Frontend typecheck/build: `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`
- Frontend tests: `npm --prefix frontend test`
- Frontend browser gate: `npm --prefix frontend run test:browser`
- Docker configuration: `docker compose config --quiet`
- Rust formatting: `cargo fmt --check` from `frontend/src-tauri`

If a command is unavailable in the current environment, record the exact error and continue with the strongest available static or focused verification.
