# User guide

This guide is for authors using Yanxu Story. It explains what each area does, where to find it, and the boundaries. For development and implementation details, see [Documentation](../README.md) and the [development record](../DEVELOPMENT.md).

Detailed module guides are currently in Chinese: [docs/guide/README.md](README.md). This page is an English overview.

## Workspace and projects

- On first launch, choose a workspace root (desktop) or use the default `./data` (source / Docker).
- One workspace can contain multiple projects; project data is isolated by `project_id`.
- The project selector on the left switches projects; manuscripts, story materials, graph, blueprint, delivery and Agent sessions all follow the current project.
- The default configuration is local-first and sign-in free; the account service, plugin market, authentication and remote retrieval are optional deployment choices.

## Manuscripts and chapters

- The manuscript workspace supports Markdown editing, preview, save, autosave, chapter tabs, the chapter tree, revisions and word-count targets.
- Chapter tasks keep the current chapter goal, people, references and draft state together; you can still edit and save manually when no model is configured.
- Review reports show evidence and freshness; select the issues to revise, confirm the request, then review the candidate. A candidate does not enter the manuscript until you explicitly apply it.
- Story-thread evidence distinguishes the manuscript chapter from story time; stale evidence is not used to jump into changed text.
- If a save or AI request loses its connection, the UI keeps the recovery state; a possibly successful write is not reported as a definite failure.

## Story materials

- Supports characters, places, organizations, world rules, objects, terms, relationships, facts, story threads, events, profiles, timelines, graph and the material library.
- Materials and manuscript evidence can locate each other; long lists are paginated, with at most 50 result cards per page.
- Relationships, facts, character knowledge, history and story-thread evidence live in their own sections; after a material is deleted, related references show as missing rather than being replaced by name.
- The graph shows materials, chapters and relationships; the current view shows at most 100 nodes and 200 edges.

## Blueprints

- Book / chapter blueprints, versions, AI proposals and author adoption.
- Adoption is separate from manuscript writes; proposals never become canon automatically.
- Blueprint editing, proposal comparison, adoption history and recovery live in the blueprint workspace; proposals are marked stale when their source changes.

## Delivery

- Supports Markdown, HTML, EPUB and DOCX.
- Preflight runs before delivery; issues are listed and linked to the relevant manuscript / blueprint; delivery history keeps generated files.
- Delivery files are stored under `deliveries/` in the vault; downloads and history are isolated by project.

## Agent and authorization

- Agent sessions support streaming events, cancel / retry / resume, context preview, tool calls, plans, subtasks, long tasks, memory, goals, skills, MCP and local retrieval.
- Three authorization modes: `Request approval` (confirm each mutating operation), `Approve for me` (authorize routine project work for the session), and `Full access` (allow registered tools while still enforcing server-side safety rules and separate high-risk confirmations).
- Generated text stays in the conversation or candidates until the author explicitly authorizes a write to the manuscript or canon.
- Writes to structured story data create Story Commits; high-risk operations such as deletion and field definitions keep their own confirmation.
- No silent edits: save conflicts, lost connections and unknown outcomes are shown explicitly.

## Retrieval and local models

- Retrieval supports lexical / hybrid retrieval, built-in local embedding and reranking, optional Qwen3 local advanced models, optional `sqlite-vec` acceleration and remote APIs.
- Settings → Knowledge retrieval: embedding and reranking each choose "Default / Local / API"; local advanced models must be downloaded manually, weights are not shipped with the installer, and downloads are verified by SHA-256.
- Local advanced models need `llama-server` (source mode) or the runtime provided by the Docker image; without a runtime you can still download weights, but Settings explains that the local service is unavailable.
- Retrieval works with the base install; `sqlite-vec` is an optional extra pinned to `0.1.9`; `STORYIDE_RAG_BACKEND=python` forces the Python fallback.
- The local generation model (`local-openai`) is separate from retrieval models: Settings → Model connection, default `http://127.0.0.1:11434/v1` / `qwen2.5:14b`, no API key required; start a local OpenAI-compatible server first.

## Plugins and skills

- Plugins are signed `.yxplugin` packages that run in an isolated child-process sandbox; Settings → Plugins installs / upgrades / uninstalls them.
- The first install shows the publisher and public-key fingerprint; unknown permissions are refused; the plugin market is not configured by default, and packages can be installed manually.
- Plugin permissions include `notes:read`, `notes:write`, `network`, `storage`, `log`, `agent:tools`, `ui:pages`, `story:read`, `story:propose` and `provider:read`; without `notes:read` a plugin cannot receive prose, and without `notes:write` it cannot change prose.
- Skills use the Agent Skills directory format; project-level directories `.storyide/skills/`, `.agents/skills/`, `.claude/skills/` and `skills/` are scanned in order, and the first match shadows later copies.
- Settings → Agent skills installs ZIP skill packages, lists project and built-in Skills in a two-column card grid, and opens a detail view with `SKILL.md`, skill information and routing cues when a card is clicked. Project cards can be uninstalled after an inline confirmation; built-in Skills are read-only. Installation uploads a `.zip` with `SKILL.md` at its root or in one top-level folder and requires confirming a preview.
- Built-in skills are grouped by stage: `story` (navigation and writing preparation), `story-brainstorm` (talking through an unformed idea or a new arc before anything is written), `story-plan`, `story-write`, `story-review`, `story-analyze`, `story-research`, `story-import`, `story-cover` and `webnovel-corpus`; the default prose skill is `humanized-chinese-prose` (a project-level skill with the same name can override it). Drafting applies it and its Chinese anti-AI reference by default, without waiting for an explicit de-AI request. See [Agent skills](../../docs/agent-skills.md).

## Desktop

- The Electron shell runs the same workspace and the same `backend.main:app`, adding a workspace picker, Python sidecar lifecycle and installers.
- On first launch it asks for one global workspace root (default `~/Documents/Yanxu Story`); it does not create directories or start the backend before confirmation.
- Choosing an existing folder with `.storyide` opens that vault as-is; changing the location only switches workspaces and never moves, copies or deletes old data.
- The `0.6.3` installers are published on [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3) as unsigned / ad-hoc signed builds; macOS Gatekeeper and Windows SmartScreen will warn. Verify the published SHA-256 after downloading.

## Backup, upgrade and restore

- Project ZIP backup and restore; `yanxu-story diagnose` / `preflight` / `upgrade` inspect a vault and produce a new vault plus a pre-upgrade SQLite snapshot; `restore` restores a project ZIP into a new directory.
- Upgrades never replace the source vault; keep the original vault as the whole-vault rollback copy.
- Stop the service before upgrading so Markdown and the database come from the same point in time.
- Example commands:

```bash
yanxu-story diagnose --vault /path/to/vault
yanxu-story preflight --vault /path/to/vault
yanxu-story upgrade --vault /path/to/vault \
  --target /path/to/vault-upgraded \
  --backup /path/to/recovery/pre-upgrade.sqlite3
yanxu-story restore /path/to/project-backup.zip --target /path/to/restored-vault
```

## Data and privacy

- Project data lives under `<vault>/.storyide/`: `story.sqlite3`, `agent.sqlite3`, `knowledge.sqlite3`, `auth.sqlite3`, `deliveries/` and `backups/`; Markdown manuscripts stay in the vault.
- Provider keys live in the user configuration directory and are never written to project databases, project backups, Story Commits or exports; identity-mode refresh tokens also live outside the vault.
- The repository currently has no telemetry, analytics, Sentry, PostHog or Mixpanel reporting; data leaves the machine only when you configure and call an external provider, a remote retrieval API, an account service, a plugin with network permission or an MCP server.
- The default bind is `127.0.0.1`; LAN or hosted deployments must set `STORYIDE_HOST`, enable authentication, provide `AUTHENTICATION_SECRET_KEY` plus a password / API key, and replace the default `server.allowed_origins`.

## Known limitations

- This is the `0.6.3` stable release (pre-1.0); APIs, data shapes and UI may still change. Back up the vault before upgrading.
- Desktop installers are unsigned / ad-hoc signed builds; download them from GitHub Releases and verify the SHA-256.
- Agent output quality depends on the configured model and service; without a model you can still edit, organize materials and deliver, but no model-generated content is produced.
- The local runtime is designed for a single Uvicorn worker; queue limits are 200 globally, 50 per project and 32 per Agent session, and execution payloads are capped at 512 KiB. Full queues return `429 capacity_exceeded`; oversized payloads return `413 payload_too_large`.
- The account service, plugin market, authentication and remote retrieval are optional deployment choices; the default configuration does not enable them.

## Related documentation

- Plugin details: [Plugins](../PLUGINS.md)
- Skill format: [Agent skills](../agent-skills.md)
- Retrieval models: [Local advanced retrieval models](../implementation/local-rag-models.md)
- Desktop status: [Desktop progress](../implementation/electron-desktop-progress.md)
- Upgrade proof: [Upgrade proof](../implementation/n-upgrade-proof.md)
- Agent development boundary: [Agent Core contract](../architecture/agent-core-contract.md)
- Implementation and acceptance records: [Documentation](../README.md) · [Rebuild progress](../implementation/rebuild-progress.md)
