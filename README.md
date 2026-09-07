# StoryIDE

StoryIDE is a local-first narrative writing workspace for long-form fiction. It combines a focused manuscript editor with story structure, canon management, relationship context, and continuity review so authors can make better decisions without leaving the writing flow.

The engine is developed under the internal `StoryOS` name. `StoryOS Lite` refers to the earlier browser-oriented baseline that remains available for compatibility and migration.

## Why StoryIDE

StoryIDE treats a novel as more than a collection of chapters. A project can contain:

- manuscript revisions and chapter contracts;
- characters, facts, relationships, aliases, and knowledge boundaries;
- plot threads, evidence, findings, and continuity waivers;
- reviewable AI directions, outlines, drafts, and audits;
- durable jobs, event history, snapshots, backups, and restore points.

AI is an author-controlled collaborator. Generated content is validated and kept as a staged or pending result until the author reviews and explicitly applies it. Canon changes and final commits always require an explicit author action.

## Current status

The current worktree is the 0.2.0 Beta line. Story Settings now provides
stable entity IDs, searchable EntityPicker references, typed relationships,
chapter POV/participant references, deterministic checks, and durable AI
analysis records that never write canon directly. The verified local scope is
the Python suite, frontend suite/build, browser acceptance, Rust tests, the
macOS arm64 desktop package, and Docker arm64 start/health smoke. Cross-platform
packaging, authorized online model quality, and external author trials remain
explicitly unverified; this is a candidate, not a published release.

The current UI direction is a quiet glass writing desk: translucent materials are reserved for navigation and functional surfaces, while the manuscript remains a stable, readable content layer. See the [0.2.0 implementation progress](docs/implementation/v0.2.0-progress.md), [findings log](findings.md), and [release roadmap](docs/superpowers/plans/2026-09-07-release-roadmap-0.2.0-0.3.0.md) for the detailed status and rationale.

The 0.3.0 editor track has now started from that baseline. Each chapter keeps its
own `DocumentRef` draft and selection/scroll state; the native editor is wrapped by
an `EditorDocumentStore`/adapter, and the first non-destructive Story Language
Service layer resolves explicit `[[type/object]]` links against the real current
project entity catalog. Full semantic highlighting, navigation, references, and
safe refactoring remain in progress; ordinary matching text is never silently
bound to canon.

## Run locally

### Requirements

- Python 3.12 (the supported range is `>=3.12,<3.13`)
- Node.js for the frontend build and preview scripts
- Docker, optionally, for the containerized web service
- Rust, Tauri CLI, and PyInstaller, optionally, for desktop packaging

### Python engine

Create an environment, install the project, and start a local project runtime:

```bash
python -m venv .venv

# macOS/Linux
source .venv/bin/activate

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

python -m pip install -e ".[dev]"
python -m storyos --project ./dev-project --port 8766
```

Open `http://127.0.0.1:8766` after the frontend has been built. The runtime serves the compiled workspace and exposes the V1 HTTP API on the same local origin.

### Docker web service

Docker uses the same engine and persists project data in a named volume mounted at `/data`:

```bash
docker compose up -d --build
```

Open `http://127.0.0.1:8765`. To use another port, set `STORYOS_PORT` before starting Compose.
The image defaults to the Tsinghua PyPI mirror for container dependency
installation; override it with `docker compose build --build-arg PIP_INDEX_URL=https://pypi.org/simple` when needed.

### Lite demo preview

The frontend can be previewed without starting Python. This path is useful for UI work and deterministic demonstrations:

```bash
cd frontend
npm install
npm run build
cd ..
node scripts/preview.mjs --port 4173
```

Open `http://127.0.0.1:4173/?demo=1`.

### Desktop packaging

The desktop shell embeds the Python engine as a sidecar process. The release script requires the Rust toolchain, Tauri CLI, PyInstaller, and Node.js:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build-desktop.ps1
```

## Model configuration

StoryIDE supports OpenAI-compatible model endpoints. Project settings take precedence over environment variables:

```bash
export STORYOS_BASE_URL="https://api.moonshot.cn/v1"
export STORYOS_API_KEY="sk-..."
export STORYOS_MODEL="kimi-k2-0905-preview"
```

The generation-model panel persists the nonsecret base URL, model, and explicit
clear state in the current project's SQLite metadata. The API key is never
written to the project database, canon snapshots, ZIP exports, browser
storage, or logs: it uses a separate StoryOS model secret slot in the OS
credential store when available, with an explicit session-only fallback when
the store cannot be used. RAG settings follow the same project/nonsecret and
external-secret boundary, but use a separate RAG secret slot. Copying a project
directory does not silently reuse the source project's secret.

When no provider is configured, the workspace remains usable in demo mode. It must report provider-unavailable and other uncertain outcomes explicitly rather than fabricating a successful model result.

## Test and verification commands

Run the focused V1 suite first, followed by the full Python suite when the supported Python environment is available:

```bash
python -m pytest tests/v1 -q
python -m pytest -q
```

Frontend and packaging checks:

```bash
npm --prefix frontend test
npm --prefix frontend run typecheck
npm --prefix frontend run build
docker compose config --quiet
cargo fmt --check
cargo test --manifest-path frontend/src-tauri/Cargo.toml --locked
```

The detailed 0.2.0 evidence record, including desktop and Docker smoke results,
is kept in [`docs/implementation/v0.2.0-progress.md`](docs/implementation/v0.2.0-progress.md).

## Architecture

```text
storyos/             current engine, SQLite storage, HTTP API, jobs, workers, AI contracts
frontend/            browser workspace and Tauri desktop shell
storyos_legacy/      Lite compatibility engine and migration baseline
tests/               regression and acceptance coverage
scripts/              preview, acceptance, and desktop build helpers
docs/                product design, distribution, and implementation records
```

The main boundaries are deliberately small:

- `storyos/storage` owns project-local SQLite state and transactions;
- `storyos/api` defines the transport-neutral request boundary;
- `storyos/jobs` persists work, leases, events, cancellation, retries, and unknown outcomes;
- `storyos/ai` defines provider-neutral requests, typed narrative tasks, and validation;
- `frontend` presents author-controlled review and commit flows.

Every operation is scoped by `project_id`. Provider secrets are not persisted in project databases or backups, and AI operations cannot silently mutate canon.

## Project principles

1. Writing first: assistance should support the current chapter rather than compete with it.
2. Evidence first: graph and continuity findings should point to chapters, sources, or understandable reasons.
3. Progressive disclosure: show the useful conclusion first and reveal detail on demand.
4. Author in control: models propose; authors decide what becomes canon.
5. Recoverable by default: revisions, snapshots, exports, and restore points make project history inspectable.

## License and repository

The repository is currently private and is maintained as an active product prototype. Licensing and public distribution terms will be documented before a public release.
