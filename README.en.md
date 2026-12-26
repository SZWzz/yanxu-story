<p align="center">
  <img src="./frontend/public/logo.svg" alt="Yanxu Story" width="96" />
</p>

<h1 align="center">Yanxu Story</h1>
<p align="center"><strong>A local-first workspace for long-form narrative writing</strong></p>
<p align="center">Manuscripts, story materials, blueprints, deliveries and an Agent in one workspace — the author sets the direction, authorizes every write, and can always look back at the history.</p>
<p align="center"><sub>砚叙故事台 · 本地优先的长篇故事创作工作台</sub></p>

<p align="center"><a href="README.md">简体中文</a> | English</p>

<p align="center">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--or--later-17556b?style=flat-square" alt="AGPL-3.0-or-later" /></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 19" />
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <a href="https://github.com/SZWzz/yanxu-harness"><img src="https://img.shields.io/badge/Agent%20Harness-yanxu--harness-7C3AED?style=flat-square" alt="Yanxu Harness" /></a>
  <a href="docs/guide/plugins.md"><img src="https://img.shields.io/badge/Plugins-.yxplugin-0EA5E9?style=flat-square" alt="Plugins" /></a>
  <img src="https://img.shields.io/badge/SQLite-local-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Local--first-no%20telemetry-17556b?style=flat-square" alt="Local-first" />
</p>

<p align="center">
  <a href="#quick-start"><strong>🚀 Quick start</strong></a> ·
  <a href="#feature-preview">Feature preview</a> ·
  <a href="#our-own-agent-harness">Harness</a> ·
  <a href="#plugin-and-extension-capabilities">Plugins</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#contributing">Contributing</a> ·
  <a href="https://github.com/SZWzz/yanxu-story">GitHub</a>
</p>

---

Yanxu Story is built for authors working on long-form fiction. Markdown manuscripts stay readable and editable as the source of truth, while characters, places, world rules, relationships, facts, story threads and events live in inspectable, recoverable structured story state. The Agent can research, plan, draft, review and revise with you, but generated text stays in the conversation or in reviewable candidates until you explicitly authorize a write to the manuscript or canon.

**Running from source and Docker Compose are the most direct out-of-the-box entry points; the desktop app provides a cross-platform Electron shell and installers for macOS, Windows and Linux. The `0.6.3` stable release is available from [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases); desktop builds remain unsigned / ad-hoc signed (code signing and notarization are not enabled yet).** The default configuration is local-first and sign-in free, with no account service or plugin market required; models use your own configuration, and retrieval and local models are optional.

[Status](#status) · [What it can do](#what-it-can-do) · [The author stays in control](#the-author-stays-in-control) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Feature preview](#feature-preview) · [Documentation](#documentation) · [Contributing](#contributing)

## Status

The current repository version is **`0.6.4a1`** (open-source development build; still pre-1.0, so back up your vault before upgrading). The latest public stable release is **`0.6.3`**, available on [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) (verify the published SHA-256). Desktop packages cover macOS (`arm64` / `x64`, `.dmg` + `.zip`), Windows (`x64` NSIS installer + `.zip`) and Linux (`x64` portable `.zip`); they are unsigned / ad-hoc signed. Running from source and Docker Compose remain reproducible entry points.

Recent progress:

- **Desktop shell polish & cross-platform packaging** (2026-12-25): localized macOS application menu (with workspace switching, reveal in Finder, restart local engine; DevTools and default Electron links removed in packaged builds), hidden default menu bar on Windows/Linux, native editor context menu with spell suggestions, macOS boot page drag strip and NotificationCenter traffic-light clearance; `win32metadata`, `Info.plist` (`LSMinimumSystemVersion: 12.0`, `CFBundleLocalizations: ['zh_CN', 'en']`), Windows `AppUserModelId` and `CREATE_NO_WINDOW` for plugin subprocesses; custom drag-to-Applications DMG layout (`640x400` + Retina `@2x`), versioned Windows NSIS installer names (`Yanxu-Story-<version>-win32-<arch>-Setup.exe`), and env-gated macOS Developer ID inside-out signing and notarization scaffolding (defaults to ad-hoc signing when no certificate is supplied).
- **Long-form writing features** (2026-12-25): story-thread payoff windows, entity resource ledger, style compiler, analysis leak guard, chapter beats and blueprint branch sandbox.
- **UI polish & open-source compliance** (2026-12-25): settings modernization (waves 1–3) and frontend polish; complete runtime third-party license notices (`docs/licenses/`); and tighter packaging hygiene (excluding local `plugins/`, `direct_url.json`, dev docs and build digests from sidecar, `app.asar` and Docker images).
- **Agent runtime upgrade**: the pinned [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) distribution in `vendor/harness/` and `pyproject.toml` is now **`0.8.0a1`**.
- **Local-first defaults** (2026-12-16): `identity.url` and `marketplace.url` are empty and `authentication.enabled: false`, so a fresh checkout opens directly into local writing. When no plugin market is configured, `.yxplugin` packages can be installed manually.
- **Local generation model preset** (2026-12-16): **Local model (OpenAI-compatible)** (`local-openai`) defaults to `http://127.0.0.1:11434/v1` and `qwen2.5:14b`, with no API key required. Start a local OpenAI-compatible server first.
- **License switched to AGPL-3.0-or-later** (2026-12-16): the root `LICENSE`, package metadata, Docker image, desktop sidecar and Settings → About page were updated together; third-party notices continue to ship with the package.
- **Plugin platform** (2026-12-14): signed `.yxplugin` packages, an isolated child-process sandbox, a permission manifest, and install/upgrade/uninstall in Settings. The plugin market is not configured by default.

## What it can do

| What you want to do | How the workspace helps | Learn more |
| --- | --- | --- |
| Write and revise chapters | Markdown editing, preview, save, autosave, chapters and revisions; chapter tasks and review reports keep goals, people, references and draft state together | [User guide: Manuscripts and chapters](docs/guide/manuscripts.md) |
| Maintain story materials | Characters, places, organizations, world rules, objects, terms, relationships, facts, story threads and payoff windows, entity resource ledger, events, profiles, timelines, graph and material library; materials and manuscript evidence can locate each other | [User guide: Story materials](docs/guide/story-materials.md) |
| Plan the book and chapters | Book/chapter blueprints, chapter beats, style compiler, branch sandbox, analysis leak guard, versions, AI proposals and author adoption; adoption is separate from manuscript writes, and proposals never become canon automatically | [User guide: Blueprints](docs/guide/blueprints.md) |
| Deliver a finished manuscript | Markdown, HTML, EPUB and DOCX; preflight checks, delivery history and issue navigation | [User guide: Delivery](docs/guide/delivery.md) |
| Create with an Agent | Sessions, streaming events, cancel/retry/resume, context preview, tool calls, plans, subtasks, long tasks, memory, goals, skills, MCP and local retrieval | [User guide: Agent and authorization](docs/guide/agent.md) |
| Our own Agent runtime | Independent MIT project Yanxu Harness: durable execution, tool approvals, recovery backed by operation evidence, context budgets, skills, MCP, goals and extension packs; pinned distribution in this repo | [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) |
| Control the Agent's write boundary | Request approval / Approve for me / Full access; high-risk operations keep a separate confirmation; canon changes create Story Commits, and generated text stays in the conversation or candidates | [The author stays in control](#the-author-stays-in-control) |
| Retrieve story material | Lexical/hybrid retrieval, built-in local embedding and reranking, optional Qwen3 local advanced models, optional `sqlite-vec` acceleration, remote APIs | [User guide: Retrieval and local models](docs/guide/retrieval.md) |
| Extend the workspace | Signed `.yxplugin` plugins, isolated child-process sandbox, permission manifest; extend Agent tools, pages, settings, composer readouts, structured story reads / proposals and provider credential access; **Settings → Agent skills** installs ZIP skill packages and manages project-level skills; click a card for details and uninstall project skills; a built-in writing skill and project-level skill directories | [User guide: Plugins and skills](docs/guide/plugins.md) |
| Write on the desktop | Electron shell, workspace picker, Python sidecar lifecycle, localized macOS menu / native editing context menu, drag-to-Applications DMG layout and versioned NSIS installers; unsigned / ad-hoc signed by default | [User guide: Desktop](docs/guide/desktop.md) |
| Back up, upgrade and restore | Project ZIP backup and restore; `diagnose` / `preflight` / `upgrade` produce a new vault and a pre-upgrade SQLite snapshot while leaving the source vault untouched | [User guide: Backup, upgrade and restore](docs/guide/backup-upgrade.md) |

## The author stays in control

> AI can draft, organize, check and propose changes, but it does not make decisions for the author.

- **Three authorization modes**: `Request approval` confirms each mutating operation; `Approve for me` authorizes routine project work for the session; `Full access` allows registered tools while still enforcing server-side safety rules and separate high-risk confirmations.
- **Generated text is reviewed first**: chapter drafts, directions, review reports and candidate revisions stay in the conversation or candidates until the author explicitly authorizes a write to the manuscript or canon.
- **Canon changes are recorded**: writes to structured story data create Story Commits with diffs, provenance and history; high-risk operations such as deletion and field definitions keep their own confirmation.
- **No silent edits**: the Agent does not quietly change Markdown prose, canon, project settings or history in the background. Save conflicts, lost connections and unknown outcomes are shown explicitly and are never reported as success.
- **Traceable evidence**: chapter reviews, story-thread evidence and material citations show their source and freshness; stale evidence is not used to jump into changed text.

## How it works

One frontend, one backend, one vault:

```mermaid
flowchart LR
    subgraph Client[Browser / desktop shell]
        UI[React + Vite workspace]
    end

    subgraph Engine[Local engine]
        API[FastAPI / backend.main:app]
        AGENT[Agent runtime]
        RAG[Retrieval and index]
        PLUGIN[Plugin child process]
    end

    subgraph Vault[Project vault]
        MD[Markdown manuscripts]
        STORY[(story.sqlite3)]
        AG[agent.sqlite3]
        KNOW[(knowledge.sqlite3)]
        AUTH[(auth.sqlite3)]
        DEL[deliveries/]
        BAK[backups/]
    end

    UI -->|same-origin HTTP / SSE| API
    API --> AGENT
    API --> RAG
    API --> PLUGIN
    API --> MD
    API --> STORY
    API --> AG
    API --> KNOW
    API --> AUTH
    API --> DEL
    API --> BAK
```

- **Frontend**: React 19 + Vite + TypeScript; the built bundle is served same-origin by FastAPI. Browser, Docker and desktop builds share one API contract.
- **Backend**: FastAPI + SQLite behind a single `backend.main:app` entry point. The Agent loop, messages, streams, queues and cancellation come from the independent MIT project [Yanxu Harness](https://github.com/SZWzz/yanxu-harness); this repository pins the distribution through `vendor/harness/`.
- **Data**: project data is isolated by `project_id`; provider keys live in the user configuration directory and never enter project databases, project backups or exports.
- **Desktop**: Electron only handles workspace selection, sidecar lifecycle and the window; it does not duplicate the frontend or backend.

## Our own Agent Harness

The Agent runtime is not a black box hidden in `backend/`; it is the independent MIT project [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) (`yanxu-harness`). It is built for embedding an Agent in an existing Python application, with:

- **Durable execution and recovery**: an explicit execution state machine, one Runner, versioned snapshots and commit boundaries; tool calls settle individually, and an unknown outcome waits for evidence instead of being reported as success.
- **Tool approvals and operation evidence**: approvals bind arguments, target versions, policy and expiry; pause/resume across processes; model output and skill text cannot grant authority.
- **Managed context**: the full transcript and the model request view are separate; history is selected by dependency, with budgets, output references and optional bounded summaries.
- **Skills, plans and tasks**: on-demand skills; approved plans/DAGs; durable task orchestration, parent/child tasks, shared budgets and step context.
- **Optional MCP and extension packs**: stdio / Streamable HTTP MCP clients; explicitly bound tool/skill/MCP extension packs; read-only diagnostics and offline task evaluation.
- **Zero third-party runtime dependencies in the base package**: Python 3.10+, pinned to `0.8.0a1` alpha in this repository; optional adapters are installed on demand.

This repository pins the distribution through `vendor/harness/` (`pyproject.toml` pins `yanxu-harness==0.8.0a1`), and `packages/agent-harness/` keeps a reference source copy with its MIT license. The host (Yanxu Story) owns identity, permissions, business data, approvals and Story Commit boundaries; the Harness owns the loop, messages, streams, queues, cancellation and recovery. See [Agent and authorization](docs/guide/README.en.md#agent-and-authorization) for usage and the [Agent Core contract](docs/architecture/agent-core-contract.md) for the development boundary.

> To use it standalone or embed it in your own Python application: <https://github.com/SZWzz/yanxu-harness>

## Plugin and extension capabilities

Plugins are not just settings tweaks: they open the workspace to external extensions. Signed `.yxplugin` packages run in an isolated child-process sandbox, are authorized by their manifest, and can extend Agent tools, pages, settings, composer readouts, structured story reads / proposals and provider credential access.

### What can be extended

| Extension point | What it can do | Permission / boundary |
| --- | --- | --- |
| Agent tools | Register read-only tools for the Agent; they go through the existing tool gateway, approvals, audit, result limits and timeouts | `agent:tools`; first version accepts only `access: read` / `risk: low` |
| Pages | Declarative pages (`markdown` / `list` / `dashboard`) or sandbox iframe pages | `ui:pages`; iframe has no `allow-same-origin`, so it cannot read the host DOM / cookie / storage |
| Settings | JSON Schema settings form stored in the plugin's private directory; changing settings restarts the plugin process | `ui:pages`; host validates against the schema |
| Host slots | `composer.dock` readout under the composer; `settings.section` block in Settings | `ui:pages`; closed allowlist, relative routes only |
| Structured story | Read characters, chapters, relationships, etc.; submit pending proposals, never commit | `story:read` / `story:propose`; proposals go through Story ChangeSet and only become canon after author adoption |
| Provider credentials | Read the API key of a whitelisted provider (currently `command-code`) | `provider:read`; clearly marked at install time; the key is returned only over stdio RPC, never in HTTP / logs |
| Note hooks / routes | Note lifecycle hooks, plugin routes `/api/plugins/<id>/…`, private storage, network, logs | `notes:read` / `notes:write` / `network` / `storage` / `log` |

### Security and boundaries

- Only signed `.yxplugin` packages are accepted; the first install shows the publisher and public-key fingerprint, and a changed fingerprint is refused.
- Unknown permissions are refused; without `notes:read` a plugin cannot receive prose, and without `notes:write` it cannot change prose.
- Plugins cannot directly modify SQLite / canon or bypass Story Commit; writes go through the staged / commit boundary.
- Plugins run in an isolated child-process sandbox; macOS uses `sandbox-exec`, Linux uses `bwrap`; Windows AppContainer support is not complete, so plugins currently refuse to run on Windows.
- The plugin market is not configured by default; **Settings → Plugins** installs `.yxplugin` manually. Market and manual installs share the same signature, trust and permission flow.
- Reference implementations and signed packages live in `plugins/contrib/`; see [Plugins](docs/PLUGINS.md) and the [Plugins and skills](docs/guide/plugins.md) guide.

> Only install publishers you trust. A plugin runs in a child process, but it is still a real program.

### Agent skills

**Settings → Agent skills** installs ZIP skill packages, lists project and built-in Skills, shows `SKILL.md`, and previews/applies create, update and uninstall for project Skills. The list is a full-width two-column card grid; clicking a card opens a detail view with `SKILL.md`, skill information and routing cues. Project cards can be uninstalled after an inline confirmation, moving the skill to the recoverable `.storyide/trash/skills/` trash. Installation uploads a `.zip` with `SKILL.md` at its root or in one top-level folder; after confirming the category and use/avoid cues it copies the package to `.storyide/skills/<name>/`, and refuses an existing name. Built-in Skills are read-only; a project Skill with the same name overrides them. Skill text cannot grant tool authority or bypass the active authorization mode.

## Quick start

### Requirements

| Item | Requirement |
| --- | --- |
| Python | 3.11+ (development uses 3.12) |
| Node.js | 22+ (frontend and desktop builds) |
| Database | Local SQLite; nothing to install separately |
| Model | Optional; you can edit, organize materials and deliver without a model, but Agent generation needs one |

### Run from source

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/> (matching `server.port` in `config.yaml`). The default configuration is local-first and sign-in free: `identity.url` and `marketplace.url` are empty and `authentication.enabled` is `false`, so a fresh checkout opens directly into local writing.

> You can also run `run.py` to start the app and prepare offline vendor assets; `python scripts/vendor_assets.py` builds the offline libraries used by the share page and print preview.

### Docker Compose

```bash
docker compose up --build
```

Docker Compose publishes host port `${STORYIDE_PORT:-8765}` to container port `8000`. That publish port differs from the `config.yaml` default `8000` used by `python -m backend.cli` / direct `uvicorn`: the compose URL is `127.0.0.1:${STORYIDE_PORT:-8765}`, with the vault mounted at `/data`. Before exposing it beyond loopback, configure authentication, CORS and a reverse proxy explicitly; the default bind is loopback.

### Local generation model (OpenAI-compatible)

In **Settings → Model connection**, choose **Local model (OpenAI-compatible)** (`local-openai`) to point the Agent at a local generation server. The preset defaults to:

- URL: `http://127.0.0.1:11434/v1` (Ollama's OpenAI-compatible endpoint; change it for LM Studio, `llama.cpp`, etc.)
- Model: `qwen2.5:14b`
- API key: not required

Start the local server first, then test the connection in Settings; a clear failure is shown when the server is not running. This preset is separate from the built-in retrieval models (embedding/reranker), which use their own local runtime.

### Optional native retrieval acceleration

Retrieval works with the base install: the index uses ordinary SQLite tables and the built-in Python fallback. To let retrieval use the optional `sqlite-vec` distance function, install the extra on the same interpreter:

```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

Without the extra — or with `STORYIDE_RAG_BACKEND=python` — the same plain tables are scored by the Python fallback, and Settings shows the basic mode with a reason instead of claiming native acceleration. `sqlite-vec` is pinned to `0.1.9`.

### Desktop builds and packaging

The desktop shell runs the same workspace and the same `backend.main:app`, adding a workspace picker, Python sidecar lifecycle and installers. Electron dependencies live in `desktop/` and never enter `frontend/package.json`.

- The `0.6.3` stable desktop builds are published on [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3); they are currently unsigned / ad-hoc signed.
- On first launch it asks for **one global workspace root** (default `~/Documents/Yanxu Story`) before creating any directory or starting the backend. Cancelling leaves the app on the boot page and does not fall back to `./data`. Choosing an existing folder with `.storyide` opens that vault as-is; changing the location later only switches workspaces and never moves, copies or deletes old data.
- The cross-platform CI matrix lives in [.github/workflows/desktop-installers.yml](.github/workflows/desktop-installers.yml) (manual `workflow_dispatch`, supporting `artifact` and `draft_release` pre-release upload modes): macOS `arm64` / `x64` (`.dmg` + `.zip`), Windows `x64` (assisted NSIS installer + `.zip`), and Linux `x64` (portable `.zip`).

```bash
npm --prefix desktop install
npm --prefix desktop test          # shell unit + sidecar lifecycle + packaging contract tests
npm --prefix desktop start         # development mode (uses .venv/bin/python)

python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py
npm --prefix desktop run make      # macOS .dmg/.zip; Windows NSIS Yanxu-Story-<version>-win32-<arch>-Setup.exe
```

Default builds are not formally signed (macOS uses `ad-hoc` signing for bundle integrity; Gatekeeper and Windows SmartScreen will warn). For macOS Developer ID signing and notarization, provide `MAC_CODESIGN_IDENTITY` plus complete notarization credentials (`APPLE_API_KEY` + `APPLE_API_KEY_ID`, Apple ID, or `APPLE_KEYCHAIN_PROFILE`); packaging automatically switches to inside-out `@electron/osx-sign` (no `--deep`) and `@electron/notarize`. See [Desktop](docs/guide/desktop.md) for usage; historical records and unverified items are in [desktop progress](docs/implementation/electron-desktop-progress.md).

## Feature preview

The screenshots below come from the repository's UI verification records and use synthetic sample data; the interface may differ slightly from the current release build.

| Home and creation entry | Manuscript editing |
| --- | --- |
| ![Home: creation entry and chapter activity](docs/images/readme/home-light.png) | ![Manuscript: Markdown editing and chapter tabs](docs/images/readme/manuscript-light.png) |
| Start from a creative goal, or open manuscripts, materials, graph, blueprint and deliveries directly. | Markdown editing, preview, save and chapter switching. |

| Story materials | Graph |
| --- | --- |
| ![Story materials: characters, places, organizations and objects](docs/images/readme/materials-dark.png) | ![Graph: material and chapter relationships](docs/images/readme/graph-dark.png) |
| Characters, places, organizations, objects and their manuscript evidence. | Materials, chapters and relationships in one graph. |

| Blueprint | Delivery |
| --- | --- |
| ![Blueprint: book and chapter planning](docs/images/readme/blueprint-light.png) | ![Delivery: preflight and delivery history](docs/images/readme/delivery-light.png) |
| Book/chapter blueprints, versions, proposals and adoption. | Preflight checks, issue navigation and history. |

## Data and privacy

- **Local-first**: the default bind is `127.0.0.1` and no account service is required; `identity.url` and `marketplace.url` are empty and `authentication.enabled: false`. Account sign-in, local passwords, trusted proxies and the plugin market are explicit deployment choices.
- **Vault layout**: project data lives under `<vault>/.storyide/`, including `story.sqlite3`, `agent.sqlite3`, `knowledge.sqlite3`, `auth.sqlite3`, `deliveries/` and `backups/`. Markdown manuscripts stay in the vault and can be read and backed up directly.
- **Keys stay out of project data**: provider keys live in the user configuration directory and are never written to project databases, project backups, Story Commits or exports. Identity-mode refresh tokens also live outside the vault in the user configuration directory.
- **No telemetry**: the repository currently has no telemetry, analytics, Sentry, PostHog or Mixpanel reporting. Data leaves the machine only when you configure and call an external provider, a remote retrieval API, an account service, a plugin with network permission, or an MCP server.
- **Backup and upgrade**: `yanxu-story diagnose` / `preflight` / `upgrade` inspect a vault and produce a new vault plus a pre-upgrade SQLite snapshot; `restore` restores a project ZIP into a new directory. Upgrades never replace the source vault; keep the original vault as the whole-vault rollback copy.
- **Exposing the service**: LAN or hosted deployments must set `STORYIDE_HOST`, enable authentication, provide `AUTHENTICATION_SECRET_KEY` plus a password/API key, and replace the default `server.allowed_origins`. With authentication on, the engine also enforces `Secure` cookies, login throttling, CSRF checks and closes detailed health/OpenAPI exposure.

## Documentation

The full documentation index is [docs/README.md](docs/README.md).

### User guide

Detailed module guides are currently in Chinese; the English overview is [docs/guide/README.en.md](docs/guide/README.en.md).

| What you want to know | Start here |
| --- | --- |
| How features work and where to find them | [User guide (Chinese)](docs/guide/README.md) · [English overview](docs/guide/README.en.md) |
| Installation and startup | [Installation and startup (Chinese)](docs/guide/installation.md) |
| FAQ | [FAQ (Chinese)](docs/guide/faq.md) |
| Troubleshooting | [Troubleshooting (Chinese)](docs/guide/troubleshooting.md) |
| License and third-party components | [LICENSE](LICENSE) · [Third-party license index](docs/licenses/README.md) · [Harness third-party notices](vendor/harness/THIRD_PARTY_NOTICES.md) |

### Development and implementation

| What you want to know | Start here |
| --- | --- |
| Product positioning, users and design principles | [PRODUCT.md](PRODUCT.md) · [Project plan](docs/PROJECT_PLAN.md) · [Future work](docs/FUTURE_WORK.md) |
| Development facts, decisions and open issues | [Development record](docs/DEVELOPMENT.md) · [AGENTS.md](AGENTS.md) · [Plan index](docs/superpowers/plans/README.md) |
| Current implementation progress and verification | [Rebuild progress](docs/implementation/rebuild-progress.md) · [Project scorecard](docs/implementation/reviews/2026-12-02-project-scorecard.md) |
| Agent behavior contract and architecture decisions | [Agent core contract](docs/architecture/agent-core-contract.md) · [Plugin ADR](docs/architecture/adr-plugin-packages-and-sandbox.md) · [Electron ADR](docs/architecture/adr-0.6.0-electron-desktop-shell.md) |
| Agent runtime (Harness) | [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) · [Agent core contract](docs/architecture/agent-core-contract.md) · [Harness third-party notices](vendor/harness/THIRD_PARTY_NOTICES.md) |
| Plugin and skill implementation | [Plugins](docs/PLUGINS.md) · [Plugin system handoff](docs/implementation/plugin-system-handoff-2026-12-14.md) · [Agent skills](docs/agent-skills.md) |
| Desktop implementation and packaging | [Desktop progress](docs/implementation/electron-desktop-progress.md) · [Three-platform packaging record](docs/implementation/desktop-alpha-2026-11-04.md) |
| Retrieval implementation and research | [Local advanced retrieval models](docs/implementation/local-rag-models.md) · [Vector retrieval research](docs/implementation/2026-10-04-vector-retrieval-research.md) · [sqlite-vec evaluation](docs/implementation/2026-10-04-sqlite-vec-benefit-evaluation.md) |
| Materials, blueprint and author workflow acceptance | [Materials acceptance](docs/implementation/author-materials-acceptance.md) · [Blueprint acceptance](docs/implementation/blueprint-acceptance.md) · [Author workflow acceptance](docs/implementation/agent-author-workflow-acceptance.md) |
| Brand and UI assets | [Brand guidelines](docs/brand-guidelines.md) · [About page record](docs/implementation/about-settings-2026-10-20.md) |

## Development and tests

```bash
# Focused Python suite
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py

# Full Python suite
.venv/bin/python -m pytest -q

# Real-vault guard (optional; a running service may trip it, use as needed)
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard

# Frontend
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
npm --prefix frontend run test:browser   # build first

# Documentation anchors
.venv/bin/python scripts/docs_anchor_check.py

# Desktop
npm --prefix desktop test
```

More commands, environment variables and known limits are in [AGENTS.md](AGENTS.md) and the [development record](docs/DEVELOPMENT.md). Test and verification records reflect actual command results in the repository; real provider calls require author authorization and are not part of the default test suite.

## Related projects

- [Yanxu Harness](https://github.com/SZWzz/yanxu-harness): the independent MIT Agent runtime used by this project; it can be embedded in other Python applications and provides durable execution, tool approvals, recovery backed by operation evidence, context budgets, skills, MCP, goals and extension packs.

## Contributing

Please use [Issues](https://github.com/SZWzz/yanxu-story/issues) for bug reports or submit a Pull Request. Include the version, how you ran it (source / Docker / desktop), steps to reproduce, expected and actual results, and logs you can share publicly. Do not paste provider keys, real vault contents or unpublished manuscript text.

- Contribution workflow and local checks: [CONTRIBUTING.md](CONTRIBUTING.md)
- Security vulnerabilities and private reports: [SECURITY.md](SECURITY.md)
- Community code of conduct: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- Before submitting, make sure no keys, real vaults, build outputs or unauthorized material enter the repository.

## License

Yanxu Story is released under the **GNU Affero General Public License, version 3 or (at your option) any later version** (`AGPL-3.0-or-later`). The full license text is in [LICENSE](LICENSE). If you modify the software and let users interact with it over a network, section 13 of the license requires you to offer them the corresponding source code; the project source is published at <https://github.com/SZWzz/yanxu-story>.

Third-party components keep their own licenses — see [docs/licenses/](docs/licenses/) and [vendor/harness/THIRD_PARTY_NOTICES.md](vendor/harness/THIRD_PARTY_NOTICES.md). The Agent runtime is provided by the independent MIT project [Yanxu Harness](https://github.com/SZWzz/yanxu-harness); `packages/agent-harness/` and `vendor/harness/` keep their MIT license and notices and are not changed by this repository's AGPL license.

## Known limitations

- This is a pre-1.0 release (`0.6.4a1`); APIs, data shapes and UI may still change. Back up the vault before upgrading.
- Desktop builds are not formally code-signed or notarized (macOS uses ad-hoc signing until Developer ID credentials are supplied); macOS and Windows will warn about an unidentified developer. Download from GitHub Releases and verify the SHA-256.
- Windows AppContainer sandboxing for plugin subprocesses is not complete yet, so plugins currently refuse to run on Windows.
- Linux currently ships as a portable `.zip` only (`.deb` / AppImage are not configured yet).
- Agent output quality depends on the configured model and service. Without a model you can still edit, organize materials and deliver, but no model-generated content is produced.
- The local runtime is designed for a single Uvicorn worker; queue limits are 200 globally, 50 per project and 32 per Agent session, and execution payloads are capped at 512 KiB. Full queues return `429 capacity_exceeded`; oversized payloads return `413 payload_too_large`.
- The account service, plugin market, authentication and remote retrieval are optional deployment choices; the default configuration does not enable them.
