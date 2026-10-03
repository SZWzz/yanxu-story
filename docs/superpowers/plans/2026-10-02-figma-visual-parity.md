# Figma Visual Parity Implementation Plan

> **For agentic workers:** Follow the tasks in order and keep each phase reviewable. Use current Figma frame layouts as the target; do not edit the Figma file.

**Goal:** Close the confirmed visual gaps between StoryIDE's current frontend and the connected `StoryIDE · 界面重建` Figma page while preserving the existing working-tree changes.

**Architecture:** Keep the legacy palette intact because several Figma frames still bind it. Add explicit Theme v2 surface/border/tint mappings and apply the right surface family at the workspace frame boundary. Then align the conversation shell, selected workspaces, settings arrangement, and responsive track placement to their named Figma frames.

**Tech Stack:** React, TypeScript, Tailwind CSS v4, CSS custom properties, existing Vite frontend.

## Global Constraints

- Preserve all existing uncommitted and untracked user work; do not reset, clean, stash, or overwrite it.
- Do not edit the Figma file or invent a new visual direction.
- Keep old and Theme v2 tokens distinct wherever the Figma frames bind different collections.
- Hide the ordinary connected-success status in the base conversation; retain failure, retry, reconnect, and technical diagnosis access.
- Use detailed Figma node/layout values as measurement evidence; report unresolved summary-board conflicts instead of hiding them.
- Do not add or run tests unless the user asks for testing or implementation verification.
- Keep project status in `docs/DEVELOPMENT.md`; keep this file limited to goal, steps, dependencies, and acceptance.

---

## Task 1: Add frame-scoped Figma surface and border tokens

**Files:**
- Modify: `frontend/src/design/globals.css`
- Modify: `frontend/src/shell/ProjectShell.tsx`
- Modify: `frontend/src/shell/AgentWorkspace.tsx`
- Modify: `frontend/src/features/settings/SettingsPage.tsx`
- Modify: `frontend/src/features/graph/StoryGraphWorkspace.tsx`

**Interfaces:**
- Preserve the existing legacy CSS variables and their Tailwind aliases.
- Add named v2 variables for `#E3E7EB`, `#F1F3F5`, `#E5E9EC`, `#D5DADE`, and dark `#121315`, `#1D1F22`, `#33363A`, `#43464B`.
- Select a frame surface from the current workspace (`task`, `story`, `delivery`, `graph`, `settings`) rather than changing `--canvas` globally.

- [x] Map each named Figma frame to its legacy/v2 page/canvas background and keep story-data card backgrounds white.
- [x] Bind conversation-card ring and shadow to the v2 Figma values.
- [ ] Update dark status tint variables to the Figma solid values; exact values were not recoverable from the reviewed Figma evidence, so existing alpha tints remain unchanged.
- [x] Review the scoped `git diff`; preserve the unrelated existing shell/theme and working-tree changes.

**Acceptance:** Confirmed frame roots and card/border surfaces use the exact Figma values; legacy-only frames retain their current legacy colors. The unavailable dark status-tint values remain explicitly unresolved.

## Task 2: Align conversation geometry, responsive rail, and steady-state status

**Files:**
- Modify: `frontend/src/shell/AgentWorkspace.tsx`
- Modify: `frontend/src/shell/ProjectShell.tsx`
- Modify: `frontend/src/domain/layout.ts`
- Modify: `frontend/src/features/agent/Timeline.tsx`
- Modify: `frontend/src/design/globals.css`

**Interfaces:**
- Keep the 14px conversation radius and the existing draft/session/stream behavior.
- At the 768–1023px task-only tablet range, place the collapsed rail on the right as frame 202 shows; keep it left for the 390px frame 203, open-document/split layouts such as 201, and other workspaces.
- Use 12px/8px conversation padding/gap, 17px task title typography, and the Figma 640px answer measure where applicable.
- Follow 492px for the 1440px 102/217 conversation frame because both detailed frames use 492px; retain the 500px summary-board conflict in the audit.
- Do not show ordinary `已连接`; keep actionable exceptional stream states and retain diagnosis access.

- [x] Update the conversation workspace metrics and title style without changing story/delivery surfaces.
- [x] Add the tablet-only rail-side rule while preserving mobile and split-workspace rail placement.
- [x] Remove only the normal success status label; retain connecting/retry/failed states from Figma 208.
- [x] Keep existing user edits in `AgentWorkspace.tsx` and `ProjectShell.tsx` intact while applying the focused changes.

**Acceptance:** Frames 101/102/202 match the conversation panel inset, title hierarchy, and normal status; 768px rail is right-side, 390px and split-frame rails remain left-side; width 492px follows the detailed 102/217 frame geometry.

## Task 3: Align graph, story, delivery, settings, and preview surfaces

**Files:**
- Modify: `frontend/src/features/graph/StoryGraphWorkspace.tsx`
- Modify: `frontend/src/features/story/StoryPanel.tsx`
- Modify: `frontend/src/features/delivery/DeliveryPanel.tsx`
- Modify: `frontend/src/features/settings/SettingsPage.tsx`
- Modify: `frontend/src/components/editor/MarkdownPreview.tsx`
- Modify: `frontend/src/design/globals.css`

**Interfaces:**
- Graph empty-selection behavior remains hidden-detail-pane; do not reintroduce an empty sidebar.
- Story data uses the 204 white two-pane workspace at 12px padding/8px gap.
- Delivery uses the 205 page-colored work surface at 12px padding/12px gap with the content card nested inside.
- Settings 210 uses the `#FAFAFB` work surface; at the 3000px width of 213 render the model/connection, project, and appearance groups side by side. Keep narrower settings layouts usable without clipping groups.
- Only add the h1/h2 preview rule after matching it against the stored 207 frame image; do not infer a border from the textual summary alone.

- [x] Change only the surface/layout classes needed for frames 204/205/210/213/214 and keep their existing data flows.
- [x] Change the settings composition at the 213 wide breakpoint while preserving all seven settings groups and their current actions.
- [ ] Compare 207 heading appearance to its Figma image; the source image is unavailable, so the h1/h2 rule remains unverified and unchanged.

**Acceptance:** Graph, story data, delivery, and settings use the confirmed frame-specific colors, insets, and grouping; existing graph selection and settings interactions remain present. Preview 207 remains unverified until its source image is available, so no heading rule is introduced from text alone.

## Task 4: Frame review and project record

**Files:**
- Modify: `docs/implementation/figma-visual-audit-2026-10-02.md`
- Modify: `docs/DEVELOPMENT.md`
- Modify: `docs/superpowers/plans/README.md`
- Modify: `.planning/2026-10-02-figma-visual-parity/task_plan.md`
- Modify: `.planning/2026-10-02-figma-visual-parity/findings.md`
- Modify: `.planning/2026-10-02-figma-visual-parity/progress.md`

- [x] Review the named Figma frame set at 1440×900, 1032×768, 768×1024, 390×844, and 3000×800; preserve per-frame differences rather than forcing one global layout.
- [x] Reconcile every confirmed item in the audit as fixed, intentionally retained, or still blocked by a Figma source conflict.
- [x] Record implementation facts and actual manual browser observations in `docs/DEVELOPMENT.md`; no automated acceptance is claimed.
- [x] Leave unrelated user changes, staging, commits, and pushes untouched.

**Acceptance:** Every confirmed implementable gap has a recorded outcome; source-dependent dark tint/preview items and the 492px/500px contradiction remain explicit. The implementation plan index points to this plan and audit.

## Verification boundary

No automated tests were run. The standard frontend build was run after the user reported that the running page did not show changes: `npm run build` in `frontend/` passed TypeScript typecheck and Vite build. A manual browser preview was used to inspect the listed frame sizes; it does not replace the frontend browser gate. If the user later requests automated browser verification, use the project gates from `AGENTS.md` and report each command/result separately.
