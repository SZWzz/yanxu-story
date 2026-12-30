<p align="center">
  <img src="./frontend/public/logo.svg" alt="Yanxu Story" width="96" />
</p>

<h1 align="center">Yanxu Story</h1>
<p align="center"><strong>A local-first workspace for long-form fiction writers</strong></p>
<p align="center">Keep your chapters, story bible, outlines, exports and AI collaborator in one local folder — you set the direction, you approve every edit, and your manuscripts stay yours.</p>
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
  <a href="#feature-preview">Screenshots</a> ·
  <a href="#what-it-can-do">Features</a> ·
  <a href="#plugin-and-extension-capabilities">Plugins & Skills</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="#contributing">Contributing</a>
</p>

---

The hardest part of writing a long novel is rarely the first chapter — it is keeping track of everything 100,000 words in: forgetting character details, dropping foreshadowing threads, updating an outline without catching old chapters, or asking an AI for help only to have it rewrite your voice without permission.

**Yanxu Story** is a local-first writing workspace built for long-form authors. Your chapters remain plain, readable Markdown files on disk, while characters, places, world rules, timelines and plot threads live in a structured, searchable story bible. An integrated AI assistant can look up past scenes, brainstorm branches, draft chapters and flag continuity gaps — but every suggestion stays in chat or in a reviewable proposal until **you explicitly approve it**.

- **No sign-in, no telemetry, 100% local**: open it and write. No cloud lock-in, no tracking, and no AI model required if you just want to write, organize your world and export books.
- **Ready to use**: download the desktop app for macOS, Windows or Linux from [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) (latest stable: **`0.6.3`**), or run from source / Docker. Current repository version: **`0.6.4a3`** — see [CHANGELOG.md](CHANGELOG.md) for what's new.

## Feature preview

> Screenshots below use sample fiction data; the UI continues to evolve between releases.

| Home & writing entry | Focused manuscript editor |
| --- | --- |
| ![Home: creation entry and chapter activity](docs/images/readme/home-light.png) | ![Manuscript: Markdown editing and chapter tabs](docs/images/readme/manuscript-light.png) |
| Pick up right where you left off across manuscripts, materials, outlines and exports. | Distraction-friendly Markdown editing, split preview, autosave and chapter tabs. |

| Story materials | Relationship graph |
| --- | --- |
| ![Story materials: characters, places, organizations and objects](docs/images/readme/materials-dark.png) | ![Graph: material and chapter relationships](docs/images/readme/graph-dark.png) |
| Organize characters, places, factions and items with direct links back to prose evidence. | See how characters, chapters and relationships connect on one interactive canvas. |

| Book & chapter blueprints | Preflight & book delivery |
| --- | --- |
| ![Blueprint: book and chapter planning](docs/images/readme/blueprint-light.png) | ![Delivery: preflight and delivery history](docs/images/readme/delivery-light.png) |
| Plan chapter beats, test what-if branches, and keep drafting aligned with your outline. | Catch missing chapters or continuity issues before exporting, with full delivery history. |

## What it can do

| What you want to do | How Yanxu Story helps | Learn more |
| --- | --- | --- |
| **Write & revise chapters** | Markdown editing, split preview, accurate word counts, multi-tab drafting and autosave; import existing `.txt`, `.md` or `.docx` manuscripts with automatic chapter splitting | [Manuscripts and chapters](docs/guide/manuscripts.md) |
| **Maintain your story bible** | Track characters (including deceased status), places, factions, items, world rules, timelines and resource ledgers; watch foreshadowing payoff windows and jump straight between notes and prose | [Story materials](docs/guide/story-materials.md) |
| **Plan & catch plot holes** | Book and chapter blueprints, scene beats, cross-chapter handoffs, chapter settlements and seam reviews; explore alternate plotlines in a branch sandbox before committing | [Blueprints](docs/guide/blueprints.md) |
| **Export & share finished books** | Export Markdown, HTML, TXT, and publication-ready EPUB / DOCX with cover art and metadata; run preflight checks, print offline HTML, or share locally on your LAN | [Delivery](docs/guide/delivery.md) |
| **Collaborate with an AI** | Research past chapters, brainstorm scenes, draft prose, run continuity reviews and generate batch chapter summaries; proposals open side-by-side without interrupting your chat | [Agent and authorization](docs/guide/agent.md) |
| **Keep full editorial control** | Choose how much freedom the AI gets, require separate confirmation for destructive actions, and inspect or roll back every canon change | [The author stays in control](#the-author-stays-in-control) |
| **Search long manuscripts locally** | Built-in local lexical and semantic search finds scenes and lore without uploading your book; optionally add stronger local models or remote retrieval | [Retrieval and local models](docs/guide/retrieval.md) |
| **Customize for your genre** | Manage built-in and project writing skills in **Settings → Agent skills** (install ZIP packs, edit `SKILL.md`, or uninstall anytime), and extend the workspace with signed `.yxplugin` packages | [Plugins and skills](docs/guide/plugins.md) |
| **Write in a native desktop app** | Cross-platform desktop app for macOS, Windows and Linux with a workspace picker, in-app update checks and automatic local engine management | [Desktop guide](docs/guide/desktop.md) |
| **Back up & upgrade safely** | Export or restore single-project ZIP backups; upgrades always create a fresh copy and snapshot, leaving your original folder untouched | [Backup, upgrade and restore](docs/guide/backup-upgrade.md) |
| **Reliable open-source Agent core** | Powered by our standalone MIT project Yanxu Harness for durable runs, auditable approvals, managed context and clean recovery after disconnects | [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) |

## The author stays in control

> AI can research, outline, check continuity and propose edits — it never decides for you.

- **Three clear permission levels**: `Request approval` asks before every write; `Approve for me` lets routine organizing flow while guarding key changes; `Full access` speeds up batch work while still requiring explicit confirmation for high-risk actions like deletions.
- **Review first, write second**: drafts, plot directions, revision suggestions and lore updates always land in chat or pending proposals first. Nothing touches your manuscript or canon until you accept it.
- **Every canon change is recorded**: updates to structured story data create a versioned history entry with diffs and provenance, so you can always see what changed and undo it.
- **No silent edits, no fake success**: the workspace never rewrites your prose behind your back; save conflicts, dropped connections and uncertain outcomes are surfaced honestly.
- **Fresh, traceable evidence**: review findings and branch simulations track what they were based on — if you edit the chapter or outline, stale simulations are clearly flagged so you never rely on outdated advice.

## Quick start

### Option 1: Download the desktop app (recommended)

No Python, Node or command line required:

1. Download the **`0.6.3`** stable release (or latest pre-release) from [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases):
   - **macOS**: `.dmg` installer (`arm64` for Apple Silicon, `x64` for Intel)
   - **Windows**: `Setup.exe` installer (or portable `.zip`)
   - **Linux**: portable `.zip`
2. On first launch, pick a folder where your writing workspace should live (default: `Documents/Yanxu Story`). Opening an existing workspace folder loads it as-is, and switching folders later never moves or deletes your files.

> **OS security warning**: desktop builds are not yet formally code-signed or notarized, so macOS and Windows will show an unidentified-developer prompt on first launch. Download only from GitHub Releases and verify the SHA-256 checksum. See the [Desktop guide](docs/guide/desktop.md) for platform instructions.

### Option 2: Connect an AI model (optional)

You can write, manage your story bible and export books completely offline without configuring any AI. Whenever you want AI assistance, open **Settings → Model connection**:

- **Cloud models**: add your own API key for OpenAI-compatible, Anthropic or other supported providers.
- **Local models on your machine**: pick the built-in **Local model (OpenAI-compatible)** preset to connect directly to Ollama (default `http://127.0.0.1:11434/v1`), LM Studio or `llama.cpp` — no API key needed.

### Option 3: Run from source or Docker

Ideal for developers, self-hosters, or anyone trying the latest development branch (`0.6.4a3`).

**Run from source** (requires Python 3.11+ and Node.js 22+; uses built-in local SQLite):

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000/> in your browser (you can also launch via `run.py`, or run `python scripts/vendor_assets.py` to bundle offline assets for print preview and local sharing).

**Run with Docker Compose**:

```bash
docker compose up --build
```

Open `127.0.0.1:8765` (customize via `STORYIDE_PORT`), with your workspace stored under `/data`. Before exposing a self-hosted instance beyond localhost, configure authentication and a reverse proxy as described in the [Installation guide](docs/guide/installation.md).

## Data and privacy

- **Your words stay plain files**: manuscripts are stored as standard Markdown inside your chosen folder — readable and editable with any tool, forever.
- **No account required, no telemetry**: the app binds to localhost by default and sends zero analytics, crash reports or tracking data. Text leaves your machine only when you explicitly call an external AI provider, remote retrieval API, or networked plugin.
- **API keys stay out of your projects**: provider secrets live in your local user config directory and are never included in project databases, backups or exported books.
- **Safe backups and non-destructive upgrades**: export or restore any project as a `.zip` archive; vault upgrade tools always write to a new directory with a pre-upgrade snapshot so your original work stays untouched.

## Plugin and extension capabilities

Yanxu Story can be tailored to your genre and workflow in two ways:

### Agent skills (no coding required)

The app includes a built-in writing craft skill, and **Settings → Agent skills** lets you browse built-in and project-level skills as visual cards, read or edit `SKILL.md`, upload `.zip` skill packages (with a preview before installing), and uninstall project skills anytime (safely moved to a recoverable trash folder). A project skill with the same name overrides a built-in one, and skill text can never grant extra write permissions to the AI.

### Signed plugins (`.yxplugin`)

For deeper workflows, signed `.yxplugin` packages run inside an isolated child-process sandbox and request explicit permissions at install time:

| Extension point | What it can do | Permission & boundary |
| --- | --- | --- |
| **Agent tools** | Add read-only research or analysis tools for the AI, governed by approvals and timeouts | `agent:tools` (read-only, low risk) |
| **Custom pages & settings** | Add declarative views, dashboards, plugin settings, composer readouts or settings sections | `ui:pages` (isolated UI, no access to host cookies/DOM) |
| **Story bible access** | Read characters, chapters and relationships, or submit pending proposals for author review | `story:read` / `story:propose` (can never auto-commit) |
| **Manuscript hooks & utilities** | React to note events, expose plugin routes, or use private storage and network access | `notes:read` / `notes:write` / `network` / `storage` / `log` |
| **Scoped model credentials** | Read an allowlisted provider's API key when explicitly approved during install | `provider:read` (local RPC only, never logged) |

- **Security model**: only signed `.yxplugin` packages are accepted; first-time installation displays the publisher and public-key fingerprint, and unknown permissions are rejected. Plugins cannot touch SQLite directly or bypass author approval. Install manually in **Settings → Plugins** (examples in `plugins/contrib/`, developer guide in [docs/PLUGINS.md](docs/PLUGINS.md)).
- **Platform note**: macOS and Linux enforce OS-level subprocess sandboxing; Windows AppContainer sandboxing is still in progress, so code plugins currently refuse to run on Windows (zero-permission, process-free declarative plugins work on all platforms).

## Documentation

Full index: [docs/README.md](docs/README.md). Detailed module guides are currently written in Chinese, with an English overview in [docs/guide/README.en.md](docs/guide/README.en.md).

### User guide

| What you want to know | Start here |
| --- | --- |
| Feature walkthrough | [English overview](docs/guide/README.en.md) · [Full user guide (Chinese)](docs/guide/README.md) |
| Installation & setup | [Installation and startup (Chinese)](docs/guide/installation.md) |
| Common questions | [FAQ (Chinese)](docs/guide/faq.md) |
| Troubleshooting | [Troubleshooting (Chinese)](docs/guide/troubleshooting.md) |
| What changed in each version | [CHANGELOG.md](CHANGELOG.md) |
| Licenses & third-party notices | [LICENSE](LICENSE) · [Third-party license index](docs/licenses/README.md) · [Harness notices](vendor/harness/THIRD_PARTY_NOTICES.md) |

### Development and implementation

| What you want to know | Start here |
| --- | --- |
| Product vision & roadmap | [PRODUCT.md](PRODUCT.md) · [Project plan](docs/PROJECT_PLAN.md) · [Future work](docs/FUTURE_WORK.md) |
| Engineering log & conventions | [Development record](docs/DEVELOPMENT.md) · [AGENTS.md](AGENTS.md) · [Plan index](docs/superpowers/plans/README.md) |
| Architecture & contracts | [Agent core contract](docs/architecture/agent-core-contract.md) · [Plugin ADR](docs/architecture/adr-plugin-packages-and-sandbox.md) · [Electron ADR](docs/architecture/adr-0.6.0-electron-desktop-shell.md) |
| Plugins, skills & desktop builds | [Plugins](docs/PLUGINS.md) · [Agent skills](docs/agent-skills.md) · [Desktop progress](docs/implementation/electron-desktop-progress.md) |
| Build progress & retrieval notes | [Rebuild progress](docs/implementation/rebuild-progress.md) · [Local advanced retrieval models](docs/implementation/local-rag-models.md) |

## For developers

### Architecture at a glance

Browser, Docker and desktop builds all share the same React frontend and single FastAPI + SQLite local engine. Electron only provides the desktop window, workspace picker and local sidecar lifecycle.

```mermaid
flowchart LR
    subgraph Client[Browser / desktop app]
        UI[React + Vite workspace]
    end

    subgraph Engine[Local engine]
        API[FastAPI app entry]
        AGENT[Agent runtime]
        RAG[Local search & index]
        PLUGIN[Sandboxed plugin process]
    end

    subgraph Vault[Local workspace folder]
        MD[Markdown chapters]
        DB[(Story / session / index SQLite)]
        OUT[Exports & backups]
    end

    UI -->|same-origin HTTP / SSE| API
    API --> AGENT
    API --> RAG
    API --> PLUGIN
    API --> MD
    API --> DB
    API --> OUT
```

### Our own Agent Harness

The Agent execution engine is not a hidden black box — it is the standalone MIT open-source project **[Yanxu Harness](https://github.com/SZWzz/yanxu-harness)**, pinned in `vendor/harness/` with a reference source copy and MIT license in `packages/agent-harness/`. Yanxu Story owns your writing data, permissions and canon commit rules; the Harness handles durable execution, tool approval bindings, managed context budgets, skills, MCP and crash/disconnect recovery.

> Want to embed the Agent runtime in your own Python project? Visit <https://github.com/SZWzz/yanxu-harness>.

### Common development, build and test commands

<details>
<summary>Expand for optional retrieval acceleration, test suites and desktop packaging</summary>

**Optional native vector search acceleration** (built-in Python search works without it):
```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

**Regression suites**:
```bash
# Focused and full Python tests
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q

# Frontend typecheck, build and tests
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
npm --prefix frontend run test:browser   # build first

# Docs anchors & desktop shell tests
.venv/bin/python scripts/docs_anchor_check.py
npm --prefix desktop test
```

**Build desktop installers locally**:
```bash
npm --prefix desktop install
python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py
npm --prefix desktop run make
```

See [AGENTS.md](AGENTS.md) and the [development record](docs/DEVELOPMENT.md) for full verification details.
</details>

## Related projects

- [Yanxu Harness](https://github.com/SZWzz/yanxu-harness): standalone MIT Agent runtime with zero third-party base dependencies, built for durable execution, auditable tool approvals, managed context, skills and MCP.

## Contributing

Bug reports, feature ideas and Pull Requests are welcome via [Issues](https://github.com/SZWzz/yanxu-story/issues). When reporting a bug, include the version, how you ran it (desktop / source / Docker) and reproduction steps — and **never paste API keys or unpublished manuscript text**.

- Contribution workflow: [CONTRIBUTING.md](CONTRIBUTING.md)
- Private security reports: [SECURITY.md](SECURITY.md)
- Community guidelines: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)

## License

Yanxu Story is licensed under **AGPL-3.0-or-later** — see [LICENSE](LICENSE). Third-party components keep their own licenses ([docs/licenses/](docs/licenses/)). The Agent runtime [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) (`packages/agent-harness/` and `vendor/harness/`) remains under the **MIT** license.

## Known limitations

- **Pre-1.0 development**: this repository (`0.6.4a3`) is actively evolving; UI and data formats may still change, so back up your workspace before upgrading.
- **Unsigned desktop installers**: macOS and Windows builds are not yet formally signed/notarized and will prompt on first launch.
- **Platform gaps**: plugins are currently disabled on Windows until AppContainer sandboxing is complete; Linux ships as a portable `.zip` archive.
- **AI output depends on your model**: editing, worldbuilding and exporting work completely offline; AI quality depends on the model you configure.
- **Built for local solo writing**: defaults to single-user local execution; enable authentication and a reverse proxy before exposing it on a network.
