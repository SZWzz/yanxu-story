# Yanxu Story Agent Skills

Yanxu Story supports the vendor-neutral Agent Skills directory format. A Skill is
a directory containing a `SKILL.md` with YAML frontmatter and Markdown
instructions. The required fields are `name` and `description`; `license`,
`compatibility`, `metadata`, and the experimental `allowed-tools` field are
preserved when present.

For the user-facing overview, see [Plugins and skills](guide/plugins.md) and [Plugins](PLUGINS.md).

## Managing Skills in Settings

**Settings → Agent skills** installs ZIP skill packages, lists project and built-in Skills in a full-width two-column card grid, and opens a detail view with `SKILL.md`, skill information and routing cues when a card is clicked. Project cards can be uninstalled after an inline confirmation; uninstall moves the skill to the recoverable `.storyide/trash/skills/` trash. Installation uploads a `.zip` with `SKILL.md` at its root or in one top-level folder; after confirming the category and use/avoid cues it copies the package to `.storyide/skills/<name>/`, and refuses an existing name. Built-in Skills are read-only; a project Skill with the same name overrides them. Writes still go through the canonical `.storyide/skills/` path and require explicit confirmation.

## Skill locations

The runtime scans these project-local locations in order:

1. `.storyide/skills/`
2. `.agents/skills/`
3. `.claude/skills/`
4. `skills/`

The first Skill with a given name shadows lower-priority copies. The optional
application `skills/` directory is read as a bundled source. Skill reads are
always bounded to the server-resolved project workspace.

## Built-in Skills

Yanxu Story ships its built-in skills in the application-level `skills/`
directory. Every project discovers them through the normal catalog, while a
project-local Skill with the same name can override one for a specific author or
book. Built-in skills are grouped by the stage or action they serve, so the
entry names say what the author is trying to do, not how long the work is:

| Skill | Use when | On-demand references |
|---|---|---|
| `story` | navigation, first-use writing preparation | `references/execution.md`, `references/provenance.md` |
| `story-brainstorm` | the idea is unformed; talking through a new volume, arc, side line, stuck direction or deliberate change; asking for an opinion | `references/question-map.md` (first book), `references/existing-story.md` (existing work), `references/option-bank.md` (dated directions) |
| `story-plan` | turning a settled direction into a book blueprint, volume or chapter outline, short-story structure | `references/planning.md`, `references/craft.md`, `references/progression.md`, `references/storyide-tools.md` |
| `story-write` | drafting or revising long-form chapters or a complete short story | `references/chapter.md`, `references/webnovel-mechanisms.md`, `references/webnovel-prompts.md` |
| `story-review` | read-only review of a requested chapter, passage or plan; the author asks to revise after | `references/rubric.md`, `references/findings.md`, `references/revision.md` |
| `story-analyze` | source-grounded analysis of a reference long or short work | `references/long.md`, `references/short.md` |
| `story-research` | market samples for long or short fiction and verifying public sources | `references/method.md`, `references/sources.md` |
| `humanized-chinese-prose` | default prose writing and revision; explicit “去 AI 味” diagnosis as the same reference | `references/anti-ai-patterns-zh.md` |
| `story-import` | rebuilding characters, timelines and threads from the author's old manuscript | `references/reconstruction.md` |
| `story-cover` | cover art direction and prompts (no image tool is declared) | `references/design.md` |
| `webnovel-corpus` | optional deterministic TXT chapter splitting, conservative cleaning, descriptive statistics | references and scripts listed in its SKILL.md |
| `expert-structure`, `expert-plot`, `expert-world` | check narrative progress, explore the consequences of a choice or test a world rule | method and example in each SKILL.md |
| `expert-character`, `expert-continuity`, `expert-suspense` | examine motivation, track an inconsistency or check the timing of a reveal | method and example in each SKILL.md |
| `expert-style`, `expert-reader` | listen for a change in voice or report a first reading | method and example in each SKILL.md |

The application loads one bundled method for each built-in specialist. Project files
cannot replace the instructions of a built-in child. A custom agent can pin up to
two enabled methods in `expert_skills` in its extension settings. A shadowed name
cannot be pinned. Using a reading method in an existing conversation does not
isolate that agent from spoilers. Use the built-in reader for a restricted view.
See the [author guide](guide/agent.md#给自定义助手固定专家方法) and
[source and license notices](licenses/expert-skills-NOTICE.txt).

Every built-in entry declares its category in a fingerprint-bound
`.storyide-routing.json` (planning, writing, review, research, import, cover or
workspace) and a closed `allowed-tools` list in its frontmatter — context,
chapter/story reads, skill views, the specific proposal or write tools that
stage needs, and asking tools. `webnovel-corpus` lists `run_bash`, which stays
gated by the host's full-mode / approval boundary and is never granted by the
Skill. `allowed-tools` remains compatibility metadata; it does not make a tool
available in a batch. No new stage entry declares `requires_tools`, so a missing
tool batch cannot hide it; only `humanized-chinese-prose` keeps its original
`requires_tools` contract (`get_current_context`, `read_chapter`).

`story-brainstorm` is the conversation entry: its deliverable is shared
understanding, and it writes no canon and saves no blueprint. It reads existing
project evidence before asking, asks one open question at a time while intent is
unclear, and offers 2–4 concrete, costed directions only when the author asks
for some or a real choice is due; every option set ends with “都不是，我自己说”.
For an existing work it never re-asks the first-book questionnaire: it works from
the current blueprint, recent chapters and unresolved threads. The option bank is
preloaded from the public 2025 annual reports checked on 2026-12-21; it is not
a live ranking, and current platform data belongs to `story-research`.
It waits with `ask_user_question`; `ask_story_direction` stays the per-chapter
2–4-route choice for an existing chapter.

The prose Skill is consulted by default for Chinese chapter or short-story
prose; its Chinese anti-AI reference is read before drafting rather than after
the author complains. A request to “去 AI 味”, “自然一点” or an AI-flavor review
uses the same reference more deeply — there is no separate deslop Skill. Diagnose
patterns rather than mechanically replacing words; if the author only wants to
see where the AI flavor is, report instead of rewriting unasked. Non-prose tasks
and structured story operations do not need it. Worker-run draft and
review-revision prompts carry the same built-in Skill and reference directly,
since those jobs have no `view_skill` tool; project skills are not pulled into
those prompts implicitly.

The long-form and short-form guidance shares an entry per action; the differences
(density, closure, chapter hooks, serial mechanics) live in the on-demand
references listed above. Shared tool and authorization rules live in the built-in runtime
guidance and in the execution references that still need them (navigation,
research, import, cover, corpus), not copied into every entry.

## Installing third-party Skills: SkillHub, uploads and attachments

Yanxu Story never runs a store's install script or CLI. The host performs the
bounded HTTPS exchange itself for SkillHub (`api.skillhub.cn` and the SkillHub
download CDN; no arbitrary URLs, no cookies), and the same bounded ZIP parser
used for uploaded archives validates the result. A store package or uploaded ZIP
is untrusted external content until the author confirms installation.

- In conversation the Agent may call `skill_store_search` (candidate listings
  only), then `skill_store_inspect` with `namespace`, `slug` and an optional
  `version`. Inspect downloads into the project's private Skill upload area and
  returns the file list, bounded `SKILL.md`, archive hash and archive id — it
  does **not** install.
- In Settings → Agent skills choose **从 SkillHub 查找**: search, then **下载并预览**
  to stage a candidate and open the ordinary install preview. The Settings
  endpoints are `/api/agent/skills/store/search` and `/api/agent/skills/store/inspect`;
  the preview, apply, adapt and archive routes share the upload shape.
- Installation always goes through `install_attached_skill_archive` (or the
  Settings install apply route), a high-risk tool that requires the concrete
  preview and author confirmation in ask/auto and the session grant in full.
  Passing `archive_id`/`sha256` refers to a staged SkillHub package; those values
  are verified against the staged ZIP so the approved bytes cannot be swapped.
  Nothing is installed by searching or inspecting, and store packages cannot be
  written into a Skill directory with `write_file` or `run_bash`. The direct
  workspace tools `write_file` and `apply_patch` reject paths inside any
  discovered project Skill root (`.storyide/skills`, `.agents/skills`,
  `.claude/skills`, `skills`): managed Skills change only through `manage_skill`
  and the install preview/confirm path so classification, sidecars and
  adaptation declarations stay in step. Ordinary draft files are unaffected.

### Adaptation of installed Skills

Third-party packages often use another agent's vocabulary or carry no routing
metadata. Every install path (SkillHub, uploaded ZIP, chat attachment, and
`manage_skill` create/update) can carry StoryIDE adaptation metadata in the same
fingerprint-bound `.storyide-routing.json` sidecar as classification:

- `category`, `category_description`, `when_to_use`, `avoid_when` — where the
  Skill matches and where it must not load;
- `allowed_tools` — host tool names the Skill's instructions actually use,
  taken from the real tool catalogue; foreign names (`Bash`, `Read`, `Write`)
  are mapped or dropped, never invented;
- `requires_tools` — the hard-dependency subset of `allowed_tools`; omitting it
  means no hard dependency. A Skill with unavailable required tools is listed in
  `skipped` as `required_tool_unavailable`, which is a real gate, unlike
  `allowed_tools`.

Both lists are compatibility metadata only: they never grant tools, change the
batch declaration, or bypass the active authorization mode. Install previews
show source declarations and the high-risk tool names a package claims to use;
the adapted declarations are written into the sidecar (not into `SKILL.md`
bytes) after preview and confirmation. Copied scripts are never executed by
loading or viewing a Skill.

Explicitly adapted declarations (anything supplied through an install, preview,
manage or Settings adaptation call) are additionally checked against the
deployment's real host tool catalogue: a foreign name such as `Bash` or `Read`
is rejected with `unknown host tool` before anything is written. Raw package
frontmatter stays visible in inspection as untrusted source declarations and is
never auto-submitted as an adapted declaration. Narrowing `allowed_tools` below
a raw `requires_tools` hard dependency records an explicit empty dependency
list so the old package gate cannot silently come back; a Skill does not load
when any declared required tool is outside the current deployment.

AI assistance: in conversation the Agent reads the bounded `SKILL.md` and writes
the adapted classification/tool fields on the install tool call. In Settings the
upload flow has **AI 建议适配**, which calls
`POST /api/agent/skills/install/adapt`; it uses the configured model provider
and returns an advisory `suggestion` (never written automatically). An
unavailable provider returns `provider_unavailable`; unknown/hallucinated tool
names or invalid JSON return explicit `invalid_output` (with `unknown_tools`
when applicable) and no suggestion. The author may always edit the fields by
hand and then re-preview. These declarations remain metadata; actual tools are
decided by the host's batch and authorization boundary.

## Minimal Skill

```markdown
---
name: chapter-review
description: Review a chapter for continuity and propose author-reviewable fixes.
license: MIT
compatibility: Requires a Yanxu Story project workspace.
metadata:
  author: Yanxu Story
allowed-tools: read_file search_story_context stage_story_change
---

# Chapter Review

1. Load the current chapter and relevant story context.
2. Check continuity issues.
3. Keep analysis and structured changes reviewable. For chapter prose, use `write_chapter` only after the author has clearly asked for a canonical write; the active Agent authorization mode remains the final permission boundary.
4. Report evidence and verification.
```

The directory name must match the lowercase kebab-case `name`. Supporting
files may live under `references/`, `templates/`, `scripts/`, or `assets/` and
are loaded with a relative path only when needed.

## Agent behavior

- `list_skills` exposes bounded metadata only.
- `view_skill` loads `SKILL.md` or one bounded supporting file on demand.
- The Harness adds only a compact name/description index to the run
  instructions; it does not preload Skill bodies.
- `metadata.hermes.requires_tools` and `platforms` are understood as optional
  compatibility extensions. Unsupported or unavailable Skills are reported in
  the catalog's `skipped` list.
- `allowed-tools` is compatibility metadata. It does not grant permissions or
  bypass Yanxu Story Tool Registry approval.
- `manage_skill` writes only the canonical `.storyide/skills/` location and
  requires author approval with a preview, diff, and before/after hash.
- Scripts are stored as Skill resources but are not automatically executed by
  the Skill Runtime.
