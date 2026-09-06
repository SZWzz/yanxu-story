# Repository runtime and test knowledge

## Current checkpoint

The repository has completed the verified local scope of the Luna next-stage
plan. The authoritative package state and reproducible commands are recorded
in `docs/implementation/beta-progress.md`; the plan is
`docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md`. Card sets, story
retrieval, generation sessions, typed narrative task contracts, server-
authoritative review/commit gates, typed proposals, full-state snapshots,
controlled backup recovery, and the RAG indexing path exist. The delivery
label is Beta candidate: Cargo/Docker, installed-app, external author trial,
and real online model-quality gates remain explicitly unverified or deferred.

## Architecture boundaries

- `storyos/ai/provider.py`: provider-neutral model request/result contract and provider errors.
- `storyos/ai/narrative_tasks.py`: typed request builders and output validators for direction, outline, draft, and continuity audit tasks.
- `storyos/jobs/service.py`: durable jobs, leases, replayable events, cancellation, retry, and unknown-outcome handling.
- `storyos/jobs/worker.py`: one-shot execution boundary for queued jobs.
- `storyos/storage/db.py`: SQLite schema, project sessions, and transactions.
- `storyos/api/http.py`: transport-neutral API routing used by web and desktop adapters.
- `storyos/runtime.py`: required standard-library runtime used by the Web and
  Tauri adapters; the optional FastAPI path is not a separate product contract.

## Product invariants

- A model call may create reviewable artifacts or pending proposals, but it may not silently mutate canon or committed manuscript content.
- Every result must remain bound to the chapter revision, generation/session fingerprint, and project identity that produced it.
- Structured tasks must pass typed validation; draft generation is plain text and must not be forced through JSON parsing.
- Failed or uncertain provider calls must remain visible and manually actionable.
- Project state and provider secrets must remain isolated. RAG and generation
  nonsecret settings are project-persistent, while their credentials use
  separate external secret slots with an explicit process/session-only fallback
  when the OS store is unavailable.

## Test expectations

When the full Python environment is available, run the focused V1 tests first and
then the full suite. Keep environment failures separate from product failures.
At the L00 checkpoint the active environment is Python 3.12.13/pytest 9.0.3;
Cargo and Docker are unavailable and must be recorded as blockers when their
gates are attempted.
