# StoryIDE agent instructions

@RTK.md

## Repository scope

StoryIDE is a local-first narrative writing workspace. The Python package under `storyos/` is the current engine and HTTP/runtime boundary; `storyos_legacy/` is the Lite compatibility package; `frontend/` contains the Tauri desktop shell and browser UI; `web/` is the lightweight legacy surface; `tests/` contains the regression suites.

## Working agreements

- Read `RTK.md` before making repository changes.
- Preserve existing user changes and do not use destructive Git commands such as `git reset --hard` or `git checkout --` without explicit authorization.
- For feature or behavior changes, write a focused failing test first, verify the failure, then implement the smallest change and rerun the relevant suite.
- Keep AI operations author-controlled: generated directions, outlines, drafts, audits, and canon changes must remain staged/reviewable until the author explicitly commits them.
- Keep project data isolated by `project_id`; never leak data across projects or persist provider secrets in project databases/backups.
- Treat provider-unavailable, timeout, invalid-output, cancellation, and unknown-outcome states as explicit states. Never fabricate model success.
- Prefer standard-library runtime code for the distributable engine unless an existing dependency is already part of the supported package.
- Update the relevant progress/findings files after each implementation phase, and record verification commands and environment blockers.

## Verification commands

- Python focused suite: `pytest tests/v1 -q`
- Full Python suite: `pytest -q`
- Frontend typecheck/build: `npm.cmd --prefix frontend run typecheck`, `npm.cmd --prefix frontend run build`
- Frontend tests: `npm.cmd --prefix frontend test`
- Docker configuration: `docker compose config --quiet`
- Rust formatting: `cargo fmt --check` from `frontend/src-tauri`

If a command is unavailable in the current environment, record the exact error and continue with the strongest available static or focused verification.
