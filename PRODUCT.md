# Yanxu Story Product Context

Current product direction (2026-09-20): [0.4.0 Agent workspace development plan](docs/superpowers/plans/2026-09-20-storyide-0.4.0-agent-workspace-plan.md).

Status (2026-09-21): T01–T20 已实施完毕，0.4.0 门禁全部有实测结果或记名阻塞 —— 见
[0.4.0 发布说明](docs/implementation/v0.4.0-release-notes.md)（交付范围、升级注意、明确不做的项、
逐条重跑的命令与数字）。执行过程与证据在
[progress](docs/implementation/v0.4.0-agent-workspace-progress.md) /
[contracts](docs/implementation/v0.4.0-agent-workspace-contracts.md) /
[coverage](docs/implementation/v0.4.0-agent-workspace-coverage.md)。
一句话校准：**新的 React 前端已经建出并跑在真后端与真浏览器门禁上**（不再是"pending"），
但 `docker build` 冒烟与真实 Provider 的创作质量两项至今没有实测结果，分别卡在本机无 daemon 与需要作者授权配额。

开发排期（2026-09-22）：产品方向保持上述已交付工作区；当前技术主线为 [0.6.0 Python core 重构](docs/superpowers/plans/2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md)。其他计划状态见 [活动计划索引](docs/superpowers/plans/README.md)，不恢复旧前端或 Node 方案。

## Register

product

## Users

Yanxu Story is for individual long-form authors working locally on a novel or other sustained narrative project. The author directs creative tasks, reviews generated work, edits prose, and manages story knowledge. The primary task is to advance a novel through an author-controlled Agent while keeping documents and story state inspectable and recoverable.

## Product Purpose

Yanxu Story is a local-first narrative writing workspace. It keeps Markdown as the readable source for chapters and materials, while maintaining explicit structured state for characters, settings, facts, relationships, threads, revisions, proposals, and commits. It should help an author establish a story, write chapters, inspect supporting evidence, find continuity problems, review AI suggestions, commit intentional changes, and recover earlier story states without losing work.

The product has one Agent-centered workspace: projects and creative tasks on the left, the active task conversation in the center, and an expandable document workspace on the right. The document workspace contains a complete Markdown file tree, document tabs, editing, preview, and change review; it can expand to fill the main area. Generated text remains a non-canonical, reviewable task artifact until an authorized write. AI output never silently changes prose, canon, project settings, or history: the Agent's session authorization is the explicit author boundary.

## Brand Personality

Focused, calm, accountable.

The interface should reduce interruption while writing, make evidence and state visible when needed, and communicate failures honestly. It should feel like a dependable writing instrument rather than a dashboard or an autonomous co-author.

## Anti-references

- One visual system and one workspace with a shared document state.
- No Obsidian/IDE concept gallery, second SPA, second editor, or `/story` workspace.
- No SaaS dashboard pattern, decorative metrics, excessive cards, or full-screen workflow theater.
- No autonomous AI behavior that writes prose, canon, settings, or commits without an explicit author authorization boundary.
- The right document workspace opens on demand; task progress and authorization stay with the active conversation, without a competing task dock.

## Design Principles

1. Lead with creative tasks: the Agent conversation is the default main surface; authors can also open and edit any document directly.
2. Reveal documents on demand: the right workspace can be resized, expanded, or collapsed without losing drafts, undo history, selection, or scroll position.
3. Make state accountable: revisions, evidence, task status, failures, and pending AI proposals must be visible and attributable.
4. Use familiar controls: beautiful-ui supplies the primary UI language, react-bits supplies restrained state transitions, and a single React frontend owns rendering. Preserve data and authorization contracts while replacing obsolete layouts.
5. Authorization is a boundary: new Agent sessions default to `Approve for me`, which authorizes routine project work for that session; `Request approval` asks for each mutating operation, and `Full access` enables all registered Agent tools within server-enforced safety boundaries. An explicit request to create or update structured story data can write directly and records a Story Commit. The Agent stages changes only when the author asks for a proposal or reviewable candidate; deletion, custom field definitions, commands, and other high-risk operations retain their separate review boundary. Generated prose, directions, and diagnostics remain reviewable or read-only until the author explicitly authorizes a canonical write.

## Accessibility & Inclusion

Target a keyboard-complete, high-contrast product experience. Rail toggles and disclosure groups must expose `aria-expanded` and `aria-controls`; focus must remain predictable when drawers open; color cannot be the only state signal; reduced motion and reduced transparency preferences must be respected. Narrow screens switch between task and document surfaces. Error, loading, empty, canceled, unsaved, and unknown-outcome states must be communicated in text as well as styling.
