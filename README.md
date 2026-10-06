# StoryIDE

StoryIDE is a local-first narrative writing workspace for long-form authors.

The current rebuild is `0.6.0`. Markdown documents stay in the center, the resource navigation stays on the left, and Story context is an optional collapsible rail on the right. Story entities and relationships are stored in the local vault at `.storyide/story.sqlite3` and are scoped by `project_id`.

## Run locally

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765/>.

### Optional native retrieval acceleration

Retrieval works with the base install: the rebuildable index uses ordinary SQLite tables and the
built-in Python fallback. To let it score with the optional `sqlite-vec` distance function, install
the extra on the same interpreter:

```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

Without the extra — or with `STORYIDE_RAG_BACKEND=python` — the same plain tables are scored by the
Python fallback, and the retrieval settings show the basic mode with a reason instead of claiming
native acceleration. `sqlite-vec` is pinned to the verified `0.1.9`; upgrading it means re-verifying
vector format, filtering and restore.

## Write and organize a project

- Use the left navigation to open Story resources and Deliveries. The document tree and **Open document** action stay available as before.
- Story resources use the same find, create, view, edit, save, and cancel flow for people, places, organizations, world rules, objects, terms, relationships, and events. Related facts, character knowledge, history, and story-line evidence remain in their own sections.
- Long result lists are split into pages. Each page keeps at most 50 result cards mounted; use the page controls to continue browsing. A missing item may be on another page or excluded by the current search/filter.
- Chapter tasks show the current chapter goal, people, references, and draft state when opened. You can still edit and save the manuscript yourself when no model is configured or reachable.
- Chapter review reports show evidence and freshness. Select the issues you want revised, confirm the request, and review the resulting candidate. A candidate stays separate from the manuscript until you explicitly apply it through the author-controlled write flow.
- Story-line evidence identifies manuscript chapter and story time separately. Open evidence only when its source revision is current; stale evidence is not used to jump to changed text.
- If a save or AI request loses its connection, keep the displayed recovery state and reconcile it before retrying. A possible successful write is not reported as a definite failure.

## Vault maintenance

The installed `storyide` command can inspect or simulate a vault upgrade without changing it. Stop StoryIDE before making a migrated copy so its Markdown files and database come from the same point in time:

```bash
storyide diagnose --vault /path/to/vault
storyide preflight --vault /path/to/vault
storyide upgrade --vault /path/to/vault \
  --target /path/to/vault-upgraded \
  --backup /path/to/recovery/pre-upgrade.sqlite3
storyide restore /path/to/project-backup.zip --target /path/to/restored-vault
```

`upgrade` writes a new vault directory and a standalone pre-upgrade SQLite snapshot; it leaves the source vault in place. `restore` accepts a StoryIDE project ZIP and writes to a new or empty directory. Keep the original vault as the whole-vault rollback copy. See [N09 upgrade proof](docs/implementation/n-upgrade-proof.md) for statuses, limitations, and verification evidence.

## Execution capacity

The local runtime admits one active model execution reservation across the vault. The
default queue limits are 200 queued executions globally, 50 per project, and 32 per
Agent session. A compact execution JSON payload is limited to 512 KiB measured as
UTF-8 bytes. Full queues return `429 capacity_exceeded`; oversized payloads return
`413 payload_too_large`. Accepted work stays in the local Story database. A narrative
job started as part of an Agent tool call shares that Agent attempt's reservation.

Run one StoryIDE application process with one Uvicorn worker. SQLite leases protect
claims across processes, but complete multi-worker scheduling is not supported.

The local launcher and `config.yaml` bind to `127.0.0.1` by default. To make a deliberate
LAN or hosted deployment, set `STORYIDE_HOST`, enable authentication, provide
`AUTHENTICATION_SECRET_KEY` plus a password or API key, and replace the local
`server.allowed_origins` list with explicit browser origins. StoryIDE refuses to
start an authenticated deployment with a default secret, wildcard CORS, or no
configured credential.

Focused StoryIDE checks:

```bash
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
```

The authoritative product and implementation direction is in [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md). Agent mutations use a session-scoped authorization boundary (`Request approval`, `Approve for me`, or `Full access`); canonical changes create Story Commits, while generated chapter text stays in the conversation until an authorized write and never silently modifies Markdown or story canon.
