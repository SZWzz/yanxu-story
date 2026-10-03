# Story Materials Detail Optimization Implementation Plan

> **For agentic workers:** Follow the approved Figma frame `78:400` and implement the tasks in order. Keep all existing data and author actions available.

**Goal:** Improve the story-material detail page scanability while keeping its data and editing flows intact at narrow, regular, and wide viewport sizes.

**Architecture:** Keep the current `EntityDetailPanel` and `EntityScopeSections` ownership of state and requests. Change only their presentation: group the four relationship metrics, place visibility and disclosure in paired cards, and move the redundant divider to the first editable section. Use native `details` and `summary` for long rule explanations.

**Tech Stack:** React, TypeScript, Tailwind CSS v4, existing StoryIDE design tokens, semantic HTML.

## Global Constraints

- Use current Noto Sans SC, `bg-inset`, `border-line`, `rounded-control`, `text-ink`, `text-ink-2`, `text-ink-3`, and `text-accent-ink` styles.
- Keep API calls, server-owned visibility decisions, forms, loading/error states, pagination, and author controls unchanged.
- Preserve every existing rule explanation and make it available through a keyboard-operable native disclosure.
- Keep the association overview two columns at regular widths and expand it to four columns at `2xl`; stack all content below `sm`.

---

### Task 1: Reflow the association overview

**Files:**
- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`

**Interfaces:**
- Consumes: existing `relationships`, `facts`, `neighbours`, `onEditStoryline`, and `STORY_SECTION_ACTION_CLASS` values.
- Produces: a responsive overview where relationship/chapter metrics share the first row, facts/storyline share the second, and all four can sit in one row on extra-wide screens.

- [x] Keep the current metric content and buttons, while grouping the four definition items under a responsive grid using these breakpoints:

```tsx
<dl className="mt-2 grid grid-cols-1 gap-x-3 sm:grid-cols-2 2xl:grid-cols-4">
```

- [x] Preserve each item’s minimum width and let long values/actions wrap without horizontal overflow.
- [x] Keep chapter management and storyline actions styled with `STORY_SECTION_ACTION_CLASS`.

### Task 2: Group visibility and disclosure rules

**Files:**
- Modify: `frontend/src/features/story/EntityScopeSections.tsx`

**Interfaces:**
- Consumes: the existing scope, grants, disclosures, positions, editing state, and actions.
- Produces: one `知情与披露` section with side-by-side visibility/disclosure cards from `sm` upwards and stacked cards on narrower screens.

- [x] Wrap the existing sections in a parent labelled `知情与披露`; style the heading at 14px bold and place the cards in `grid grid-cols-1 gap-3 sm:grid-cols-2`.
- [x] Give each card `min-w-0 rounded-control border border-line bg-inset p-2`; retain current loading/error states, actual grants/disclosures, forms, and management buttons.
- [x] Show the short visibility guidance and current disclosure state in the cards. Place the existing full visibility/privacy and story-axis explanations inside a native disclosure with the exact label `查看故事轴与披露轴说明`.
- [x] Keep the disclosure registration action in the card header using `STORY_SECTION_ACTION_CLASS` and preserve visible keyboard focus.

### Task 3: Remove the duplicate editable heading and verify

**Files:**
- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`
- Modify: `docs/superpowers/specs/2026-10-03-story-materials-detail-optimization-design.md`
- Modify: `docs/DEVELOPMENT.md`

- [x] Remove `关联明细（可编辑）` and move its top border and spacing to the `关联人物与地点` section so the first editable group remains visually separated.
- [x] Run `npm --prefix frontend run typecheck` and `npm --prefix frontend run build`.
- [x] Refresh `http://127.0.0.1:8765/`; review the page at 694px content width and at a 2xl viewport. Expand the rule disclosure and confirm there is no horizontal overflow.
- [x] Append one implementation record to `docs/DEVELOPMENT.md` with the actual commands, outcomes, visual review evidence, any limitation, and the uncommitted state.

## Acceptance

- The 694px Figma-sized content area shows the four association items in two columns and the two rule cards side by side.
- A 2xl viewport shows the association overview in four columns without squeezing labels or actions; the two rule cards remain readable.
- Narrow content stacks metric items and rule cards with no horizontal scrolling or clipped actions.
- Existing status, error, empty-state, grant, disclosure, edit, and registration content remains available.
- The old privacy and story-axis explanations remain fully readable after expanding the keyboard-accessible disclosure.
- The Figma proposal frame remains `78:400`; no backend/API or application-level layout changes are made.
