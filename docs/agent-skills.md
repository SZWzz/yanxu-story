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

## Built-in writing Skill

Yanxu Story ships `humanized-chinese-prose` in the application-level `skills/`
directory. Every project can discover it through the normal catalog, while a
project-local Skill with the same name can override it for a specific author or
genre. The Harness routes Chinese chapter prose generation and revision to this
Skill before drafting; its guidance preserves the author's voice, favors
scene-specific concrete detail, and removes templated or over-explained model
phrasing. The default pass is compact; an explicit request such as “去 AI 味” or
“自然一点” loads its Chinese anti-AI reference for a stronger, still
voice-preserving pass. The reference is diagnostic rather than a mechanical
banned-word list, and it keeps fiction-specific exceptions for dialogue,
character voice, setting terms, and intentional rhythm. It does not rewrite
story facts, grant tools, bypass the active authorization mode, or force a
quality scorecard. Non-prose questions and structured story operations do not
need to load it.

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
