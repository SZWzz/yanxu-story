# Repository runtime and test knowledge

## Current checkpoint

The repository is on the V1.1 backend checkpoint recorded in `docs/implementation/v1-progress.md`. Card sets, story retrieval, generation sessions, and typed narrative task contracts exist. The next unfinished implementation item is integrating the four typed narrative tasks with the durable Job/JobEvent worker.

## Architecture boundaries

- `storyos_v1/ai/provider.py`: provider-neutral model request/result contract and provider errors.
- `storyos_v1/ai/narrative_tasks.py`: typed request builders and output validators for direction, outline, draft, and continuity audit tasks.
- `storyos_v1/jobs/service.py`: durable jobs, leases, replayable events, cancellation, retry, and unknown-outcome handling.
- `storyos_v1/jobs/worker.py`: one-shot execution boundary for queued jobs.
- `storyos_v1/storage/db.py`: SQLite schema, project sessions, and transactions.
- `storyos_v1/api/http.py`: transport-neutral API routing used by web and desktop adapters.

## Product invariants

- A model call may create reviewable artifacts or pending proposals, but it may not silently mutate canon or committed manuscript content.
- Every result must remain bound to the chapter revision, generation/session fingerprint, and project identity that produced it.
- Structured tasks must pass typed validation; draft generation is plain text and must not be forced through JSON parsing.
- Failed or uncertain provider calls must remain visible and manually actionable.

## Test expectations

When the full Python environment is available, run the focused V1 tests first and then the full suite. Keep environment failures separate from product failures; the last checkpoint reported a bundled Python executable missing `encodings` and no usable system `pytest`.
