# StoryIDE Product Context

## Register

product

## Users

StoryIDE is for individual long-form authors working locally on a novel or other sustained narrative project. The author moves between chapter writing, reference notes, story settings, relationships, continuity checks, and version recovery. The primary task is to keep writing in one document-centered workspace while making story state inspectable and recoverable.

## Product Purpose

StoryIDE is a local-first narrative writing workspace. It keeps Markdown as the readable source for chapters and materials, while maintaining explicit structured state for characters, settings, facts, relationships, threads, revisions, proposals, and commits. It should help an author establish a story, write chapters, inspect supporting evidence, find continuity problems, review AI suggestions, commit intentional changes, and recover earlier story states without losing work.

The product has one document-centered workspace: Markdown documents in the center, a collapsible resource rail on the left, and a collapsible context rail on the right. AI output never silently changes prose, canon, project settings, or history: the Agent's session authorization is the explicit author boundary. Generated chapter text stays in the Agent conversation until an authorized canonical write; only structured, non-canonical changes need a separate staged record.

## Brand Personality

Focused, calm, accountable.

The interface should reduce interruption while writing, make evidence and state visible when needed, and communicate failures honestly. It should feel like a dependable writing instrument rather than a dashboard or an autonomous co-author.

## Anti-references

- No second visual system or competing workspace layered on top of the writing surface.
- No Obsidian/IDE concept gallery, second SPA, second editor, or `/story` workspace.
- No SaaS dashboard pattern, decorative metrics, excessive cards, or full-screen workflow theater.
- No autonomous AI behavior that writes prose, canon, settings, or commits without an explicit author authorization boundary.
- No permanent right-side junk drawer; contextual tools belong in the collapsible right rail and longer-running work belongs in the collapsible task dock.

## Design Principles

1. Preserve the writing surface: the center document editor remains the stable place for prose, notes, preview, and chapter work.
2. Reveal context on demand: the left and right rails are useful, independently collapsible support surfaces, not competing workspaces.
3. Make state accountable: revisions, evidence, task status, failures, and pending AI proposals must be visible and attributable.
4. Prefer familiar controls: reuse the existing navigation, themes, Markdown rendering, Alpine state conventions, and responsive behavior before adding new interaction patterns.
5. Authorization is a boundary: `Request approval` asks for each mutating operation, `Approve for me` authorizes routine project work for the current session, and `Full access` authorizes all registered Agent tools within server-enforced safety boundaries. Directions and diagnostics remain conversational or read-only; a chapter write is confirmed in the Agent interaction and records a Story Commit, while structured changes that cannot be committed immediately remain staged.

## Accessibility & Inclusion

Target a keyboard-complete, high-contrast product experience. Rail toggles and disclosure groups must expose `aria-expanded` and `aria-controls`; focus must remain predictable when drawers open; color cannot be the only state signal; reduced motion and reduced transparency preferences must be respected; narrow screens must keep the editor usable rather than stacking an unreadable three-column page. Error, loading, empty, canceled, and unknown-outcome states must be communicated in text as well as styling.
