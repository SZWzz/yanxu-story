<p align="center">
  <img src="./frontend/public/logo.svg" alt="Yanxu Story" width="96" />
</p>

<h1 align="center">Yanxu Story</h1>
<p align="center"><strong>Write your novel, track the details and keep your manuscript on your computer.</strong></p>
<p align="center"><sub>砚叙故事台 · 长篇故事创作工作台</sub></p>

<p align="center"><a href="README.md">简体中文</a> | English</p>

<p align="center">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--or--later-17556b?style=flat-square" alt="AGPL-3.0-or-later" /></a>
  <a href="docs/guide/plugins.md"><img src="https://img.shields.io/badge/Plugins-.yxplugin-0EA5E9?style=flat-square" alt="Plugins" /></a>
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

In chapter seventeen, the guards close the city gates. But did your protagonist sign her real name when she returned that ferry ticket in chapter three? Who could have seen the ledger?

With **Yanxu Story**, you can find the passage, check what each character knows and follow the thread back to your current chapter. Try two versions of the next scene on a plot map before writing either one.

**Write, organize your story notes and export a finished book offline.** No account is required. Your chapters live on your computer as ordinary Markdown files. If you want a second opinion, connect an AI assistant to find earlier scenes, draft alternatives or flag continuity issues.

[Download 0.6.4 (stable)](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.4) · [Back up before upgrading](docs/guide/backup-upgrade.md) · [Start a book](docs/guide/README.en.md) · [Import a manuscript](docs/guide/manuscripts.md)

**Highlights in 0.6.4** · [Walk through a chapter →](docs/guide/chapter-workflow.md)

- **Turn an idea into a draft.** Take a line from a conversation into your [outline](docs/guide/blueprints.md), then try a few paths on the [plot map](docs/guide/chapter-plot.md). Pick a route and request a draft. Compare it with the original in the right pane and decide which changes to apply.
- **Check what readers can guess.** Run a blind review of the last one to five chapters to find confusing passages. The review draws on the prose alone. In chat, you can also ask the [reader experience specialist](docs/guide/agent.md) for impressions up to the current chapter.
- **Try another ending.** [Restore a project backup as a new copy](docs/guide/backup-upgrade.md) to experiment while keeping your original project and its exported files intact.

## Feature preview

> Screenshots show a sample project. Some controls vary by release.

| Home | Manuscript editor |
| --- | --- |
| ![Home with recent chapters](docs/images/readme/home-light.png) | ![Markdown editing and chapter tabs](docs/images/readme/manuscript-light.png) |
| See where you left off and open the latest chapter. | Switch between chapters, preview formatting and check the save status. |

| Story notes | Relationship map |
| --- | --- |
| ![Characters, places, organizations and objects](docs/images/readme/materials-dark.png) | ![Story notes linked to chapters](docs/images/readme/graph-dark.png) |
| Follow a note back to the original passage. | Find the chapters where characters meet. |

| Book and chapter outlines | Export |
| --- | --- |
| ![Book and chapter planning](docs/images/readme/blueprint-light.png) | ![Export checks and download history](docs/images/readme/delivery-light.png) |
| Compare different outlines before drafting. | Check chapter order and download current or previous exports. |

| Alternate routes on the plot map | Draft comparison |
| --- | --- |
| ![Two alternatives branching from the same scene and rejoining the main plot](docs/images/creative-planning/plot-alternatives-1440.png) | ![A suggested rewrite next to the original sentence](docs/images/creative-planning/draft-review.png) |
| Does he slip the letter under the bowl or simply offer more rice? See how each choice leads into the next scene. | Review the exact lines that would change before accepting a revision. |

## What it can do

| What you want to do | How Yanxu Story helps | Learn more |
| --- | --- | --- |
| **Pick up an existing manuscript** | Import `.txt`, `.md` or `.docx` and check chapter breaks. Work across tabs, preview formatting, track word counts and review revisions. | [Manuscripts](docs/guide/manuscripts.md) |
| **Remember who knows what** | Keep track of events, character knowledge and the original passages. Follow a clue through your timeline and relationship map. | [Story materials](docs/guide/story-materials.md) |
| **Plan a novel** | Compare outlines, explore alternate branches and check how the end of one chapter leads into the next. | [Blueprints](docs/guide/blueprints.md) |
| **Map a chapter before drafting** | Move or lock scenes, compare routes and ask for alternatives. Confirm a route to request a draft, then review it before applying. | [Plot map](docs/guide/chapter-plot.md) |
| **Get a second opinion** | Pick reviewers or let the lead writer invite them. Ask one to check continuity and another to check character voices. Open each task in chat to see the reply and sources or ask a follow-up. | [Collaboration](docs/guide/agent.md#本轮协作) · [Permissions](docs/guide/agent.md) |
| **Find a scene without remembering the exact words** | Search by keyword, meaning or relationship. Search runs locally by default. | [Search and local models](docs/guide/retrieval.md) |
| **Reuse an editing checklist** | Save your instructions as a writing skill, or add genre reference packs and tools. | [Plugins and skills](docs/guide/plugins.md) |
| **Send a sample to an editor** | Select chapters or export the whole book in Markdown, HTML, TXT, EPUB or DOCX. Revisit earlier exports at any time. | [Export](docs/guide/delivery.md) |
| **Write on another computer** | Install the desktop app on macOS, Windows or Linux and select a workspace folder. | [Desktop app](docs/guide/desktop.md) |
| **Recover an earlier draft** | Download a project ZIP and restore it as a separate project, keeping your current copy. | [Backup and recovery](docs/guide/backup-upgrade.md) |

## The author stays in control

Open **Permissions** next to the message box to choose how the assistant can work. Each book can have its own default assistant and permissions.

- **Request approval** asks you to review changes before saving them.
- **Approve for me** is the default. The assistant can directly save routine updates you request to story notes. It still asks before changing prose, deleting material or running commands.
- **Full access** allows direct use of available tools. The assistant may edit or delete content without asking again. Back up first and reserve this mode for tasks you trust.

For one message, choose **Read only** for feedback or **Suggestions only** to save a proposed revision for review. When drafting from a plot map, confirming a route and applying the draft are separate decisions. If a connection drops, check the current manuscript and change history before retrying.

## Quick start

**Before upgrading**, close the app and [back up the entire workspace](docs/guide/backup-upgrade.md). This release upgrades the story database. Keep the backup in case you need to return to your previous version. [Read the changelog](CHANGELOG.md)

1. Open the [0.6.4 downloads](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.4). Choose `Yanxu-Story-0.6.4-win32-x64-Setup.exe` for Windows x64, the `.dmg` for Apple silicon (arm64) or Intel (x64) on Mac, or the portable ZIP for Linux x64.
2. Check the filename and SHA-256 against the `artifact-manifest-*.json` for your platform on the release page. Windows and Linux builds are unsigned. Mac builds have an ad hoc signature and no Apple notarization. If your system displays a warning, verify the source and read the [desktop guide](docs/guide/desktop.md) first.
3. Choose a folder for your work. To resume an existing project, open the original workspace folder. For a new book, create a project and click **＋** above the manuscript list to start writing or import a file.
4. After your first save, open **Settings → Project and workspace**, back up the project and download the ZIP to a separate location.
5. For AI assistance, open **Settings → Model services**. Add a cloud service or start Ollama, LM Studio or another local service. Choose the local OpenAI-compatible preset for a local model, then test the connection.

<details>
<summary>Run in a browser from source or Docker</summary>

On macOS or Linux, install Python 3.11+ and Node.js 22+. Open a terminal in the repository and run the following commands.

```bash
python3 -m venv .venv
.venv/bin/python scripts/build_harness_wheel.py --dest build/harness-wheelhouse
.venv/bin/python scripts/build_plugin_sdk_wheel.py --dest build/harness-wheelhouse
.venv/bin/python -m pip install --find-links build/harness-wheelhouse -e '.[dev]'
npm --prefix frontend ci
.venv/bin/python scripts/vendor_assets.py
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/>. Your default workspace is `./data`. On future visits, repeat just the last command.

With Docker Compose, run `docker compose up --build` from the repository instead. Visit `http://127.0.0.1:8765/` unless you changed `STORYIDE_PORT`. The `storyide-data` volume holds your work at `/data` inside the container. Back up before removing Docker volumes.

</details>

## Data and privacy

- Read your Markdown chapters in any text editor. Restoring a project ZIP creates a new project with your manuscripts, story notes and exported files. It leaves out past conversations and approvals. To keep chats and group conversations, close the app and copy the entire workspace, including the hidden `.storyide` folder.
- No account or telemetry is required for local use. The desktop app can check for updates online. Cloud models, remote search, web search, external tools and networked plugins may receive the content you share with them. Review attachments and permissions first.
- Model keys and login credentials stay in your computer’s user settings and are excluded from backups and exports. Protect project backups because they can contain unpublished writing and private notes.
- Access is limited to your own computer by default. Set up authentication, allowed addresses and HTTPS before enabling network access. See [network troubleshooting](docs/guide/troubleshooting.md#其他设备无法登录).

## Plugin and extension capabilities

**Save a writing method.** Open **Settings → Skill library** to create instructions or install a ZIP containing `SKILL.md`. Read the preview before confirming. Built-in skills are read-only. You can edit and uninstall your own skills. A skill cannot grant the assistant additional permissions.

**Add tools or pages.** Install a signed `.yxplugin` file under **Settings → Plugins**. Check the publisher, public key fingerprint and requested permissions before each installation or update. On Windows, Python plugins run in AppContainer. You cannot install a standalone `.py` script. Content-only plugins remain available if the system cannot start an isolated process. See the [plugin guide](docs/guide/plugins.md) and [plugin directory](https://github.com/SZWzz/yanxu-story-plugins).

<details>
<summary>What can a plugin do with each permission?</summary>

| Permission | What you allow |
| --- | --- |
| `notes:read` / `notes:write` | Read or change your manuscript. Writing also requires permission to read. |
| `story:read` / `story:propose` | Read story notes or submit changes for you to review. |
| `provider:read` | Read a supported model service’s full API key. Only grant this to trusted plugins. |
| `network` / `storage` / `log` | Connect to the internet, store plugin data or log activity. |
| `agent:tools` / `ui:pages` | Add read-only assistant tools or workspace pages and settings. |

</details>

## Documentation

Start with the [English guide](docs/guide/README.en.md), which includes the Chinese labels on the controls. Detailed guides are in Chinese. See the [full user guide](docs/guide/README.md), [FAQ](docs/guide/faq.md), [troubleshooting](docs/guide/troubleshooting.md) or [documentation index](docs/README.md).

<details>
<summary>Source code, contributor resources and development notes</summary>

| What you want to know | Start here |
| --- | --- |
| Product vision & roadmap | [PRODUCT.md](PRODUCT.md) · [Project plan](docs/PROJECT_PLAN.md) · [Future work](docs/FUTURE_WORK.md) |
| Engineering log & conventions | [Development record](docs/DEVELOPMENT.md) · [AGENTS.md](AGENTS.md) · [Plan index](docs/superpowers/plans/README.md) |
| Architecture & contracts | [Agent core contract](docs/architecture/agent-core-contract.md) · [Plugin ADR](docs/architecture/adr-plugin-packages-and-sandbox.md) · [Electron ADR](docs/architecture/adr-0.6.0-electron-desktop-shell.md) |
| Plugins, skills & desktop builds | [Plugins](docs/PLUGINS.md) · [Agent skills](docs/agent-skills.md) · [Desktop progress](docs/implementation/electron-desktop-progress.md) |
| Build progress & retrieval notes | [Rebuild progress](docs/implementation/rebuild-progress.md) · [Local advanced retrieval models](docs/implementation/local-rag-models.md) |

- [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) is the independent open-source project that powers the assistant.
- For instructions on how to test and package the app, see [Contributing](CONTRIBUTING.md) and the [project commands](AGENTS.md).

</details>

## Contributing

We welcome [bug reports and ideas](https://github.com/SZWzz/yanxu-story/issues) as well as pull requests. Include your version, how you ran the app and the steps that triggered the problem. **Keep API keys and unpublished writing out of reports and screenshots.**

[Contributing](CONTRIBUTING.md) · [Report a security issue privately](SECURITY.md) · [Community guidelines](CODE_OF_CONDUCT.md)

## License

Yanxu Story is licensed under [AGPL-3.0-or-later](LICENSE). [Third-party components](docs/licenses/README.md) retain their own licenses. [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) (`packages/agent-harness/` and `vendor/harness/`) uses the **MIT** license. See also the [third-party notices](vendor/harness/THIRD_PARTY_NOTICES.md).
