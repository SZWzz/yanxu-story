# M06-A Chapter Task Implementation Plan

> **For agentic workers:** Implement inline in the current StoryIDE checkout under the approved M01–M07 plan. Keep all existing shared worktree changes; do not stage, commit, reset, clean, or overwrite them.

**Goal:** Give each Agent task an on-demand chapter summary with the chapter's existing goals, participants, current draft state, and the same reference-material preview Composer sends, while preserving free editing and session history.

**Architecture:** Add a collapsed `ChapterTaskPanel` within Composer, where session and context preview already meet. An unbound task can create a new Agent session with the selected existing `chapter_id`; changing chapter creates another session and leaves the old task untouched. Read chapter/entity data from Story APIs, derive unsaved state from the document store, and route document opening through the existing open-path request. Do not add a chapter blueprint table, mutate existing session bindings, or introduce a resident task workspace.

**Tech Stack:** Existing React 19, TypeScript, Zustand, Vitest/Testing Library, FastAPI services already exposed by `services/story.ts` and `services/agent.ts`.

## Global Constraints

- Follow `E:\coding\StoryIDE\AGENTS.md`: write a focused failing test first, confirm RED, then make the smallest change and rerun the relevant suite.
- `StoryStateStore` remains authoritative for chapter goals/people; `DocumentService` and the document store remain authoritative for Markdown and local unsaved drafts.
- Chapter/task context stays project-scoped and bound to existing IDs/revisions; do not save a second blueprint copy.
- A missing chapter contract, failed context preview, or unavailable model must not disable the Markdown editor or the existing Open Document action.
- Keep the current task header and Composer compact; render chapter details only after the author opens the control.
- No schema or dependency change. No commit or push in the shared worktree.

## File Map

- Create `frontend/src/features/agent/ChapterTaskPanel.tsx`: chapter selection/summary, goal and participant projection, reference list, draft status, chapter-task creation, and open-document action.
- Create `frontend/src/features/agent/ChapterTaskPanel.test.tsx`: empty, bound, switched, stale/failed, and editor-available states.
- Create `frontend/browser-tests/chapter-task-panel.spec.ts`: chapter-bound session behavior, no-model manual edit path, and 390px keyboard/overflow acceptance with desktop and narrow screenshots.
- Modify `frontend/src/features/agent/Composer.tsx`: mount the on-demand panel and pass its current Composer reference preview and refresh action.
- Modify `frontend/src/features/agent/Composer.test.tsx`: assert the compact control is collapsed by default and opens against the active session.
- Modify `frontend/src/features/agent/AgentWorkspace.tsx`: pass the existing document-workspace opener into Composer.
- Modify `frontend/src/state/agent.ts` and `frontend/src/state/agent.test.ts`: add optional `chapterId` to `createAndOpen` and verify it reaches `createSession`.
- Reuse existing `fetchChapters`, `fetchStoryChapter`, `fetchEntity`, `createSession`, `previewAgentContext`, `requestOpenPath`, `StoryChapterRow`, and `AgentContextPreview`; no service endpoint changes.

## Tasks

### Task 1: Bind new Agent sessions to a selected chapter

**Files:** Modify `frontend/src/state/agent.ts`; test `frontend/src/state/agent.test.ts`.

**Interface:** `createAndOpen(projectId: string, title: string, chapterId?: string | null): Promise<string | null>`; existing two-argument callers remain unchanged.

- [x] Add a test calling `createAndOpen('alpha', '写作：第一章', 'chapter_1')`; assert `createSession` receives `{ title: '写作：第一章', chapterId: 'chapter_1' }` and the returned session becomes active.
- [x] Run `npm --prefix frontend test -- state/agent.test.ts`; confirm the new chapterId expectation fails before implementation.
- [x] Extend only the `createAndOpen` action signature and forward `chapterId` to the already-supported service argument.
- [x] Rerun `npm --prefix frontend test -- state/agent.test.ts`; expect the new case and existing session-creation cases to pass.

### Task 2: Build the on-demand chapter task panel

**Files:** Create `frontend/src/features/agent/ChapterTaskPanel.tsx` and its test.

**Interface:**

```ts
type ChapterTaskPanelProps = {
  projectId: string;
  sessionId: string | null;
  chapterId: string | null;
  referencePreview: AgentContextPreview | null;
  referenceState: 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized' | 'refused' | 'stale';
  onRefreshReferences: () => void;
  onOpenDocument: (path: string) => void;
  onSessionCreated: (sessionId: string) => void;
  modelSummary: ModelSummary;
};
```

- [x] Test no chapter: show an explicit empty/choose-chapter state, keep `onOpenDocument` available where a path exists, and keep chapter controls keyboard reachable.
- [x] Test a chapter with no goals and no content: show “未设置章节目标” and “尚无正文”; do not block creating a chapter-bound session.
- [x] Test an existing chapter with goals, POV/participants, body, and a dirty matching document-store draft; show names, persisted chapter status, local unsaved status, and the preview's selected sources.
- [x] Test switching chapter: choosing another chapter creates a second session with the selected chapter ID; it does not patch the original session or its draft.
- [x] Test failed/unauthorized preview and missing model state: show the source-read state honestly while the document-open action remains enabled.
- [x] Run `npm --prefix frontend test -- ChapterTaskPanel.test.tsx`; confirm the new behavior fails before implementing the component.
- [x] Implement a collapsed disclosure that fetches the chapter list on open and the selected chapter/people on demand. When opening it for a bound session, call `onRefreshReferences`; display only the supplied Composer preview and never label a stale preview current.
- [x] Create sessions through the existing `createAndOpen(projectId, title, chapterId)` action. Open a chapter file by issuing `requestOpenPath(path)` before invoking the existing document workspace opener.
- [x] Rerun the panel tests; expect all listed states to pass without changing an existing session's chapter binding.

### Task 3: Integrate the panel without changing the workspace layout

**Files:** Modify `frontend/src/features/agent/Composer.tsx`, `frontend/src/features/agent/Composer.test.tsx`, and `frontend/src/features/agent/AgentWorkspace.tsx`.

- [x] Add a collapsed “本章任务” disclosure at the start of Composer; assert its goals and material rows are absent until expanded.
- [x] Pass the `referencePreview` that Composer already generated for the current input, its loading/failed state, and `refreshReference` to `ChapterTaskPanel`.
- [x] Pass the existing document opener down from AgentWorkspace; do not alter its “打开文稿” header action.
- [x] Verify chapter task creation uses the current project and opens the new session, while ordinary unbound sessions and their stored drafts remain accessible.
- [x] Run `npm --prefix frontend test -- Composer.test.tsx ChapterTaskPanel.test.tsx state/agent.test.ts`; expect the expanded panel, existing Composer flows, and chapter binding tests to pass.

### Task 4: Validate M06-A behavior

**Files:** No further product files unless a preceding test identifies a gap; update `docs/DEVELOPMENT.md`, this M plan, and `docs/FUTURE_WORK.md` only after verification.

- [x] Run `npm --prefix frontend run typecheck`.
- [x] Run `npm --prefix frontend test`.
- [x] Run the focused browser flow after build if the local browser gate is available; keep the M07 full browser gate scheduled as a full-suite requirement. Targeted chapter browser acceptance passed; the earlier full gate was 102/105 with one Story Face locator failure and a 1000-document P95 over 300ms, so M07 still owns the full-gate recheck.
- [x] Review the visible state at desktop and narrow viewport sizes; confirm no horizontal overflow, logical keyboard order, and focus remains visible.
- [x] Record exact results and any environment blocker in DEV-113; mark M06-A complete only when each acceptance case above has evidence. Evidence: 54 focused Vitest cases, 788 full Vitest cases, typecheck/build, targeted browser 1 passed; screenshots in `docs/implementation/evidence/m06-a/`.

---

## Scope Self-Review

- No-blueprint tasks use the existing chapter contract and stay writable; no blank canonical blueprint is created.
- Existing drafts are measured from Story chapter content and the document store; local dirty drafts remain owned by the document store.
- Chapter switching creates a new chapter-bound Agent session, preserving the previous session and per-session Composer draft.
- Material display comes from the exact current Composer preview, not a second source-selection path.
- Model/context failures are visible and do not disable manual document access.
- Restored Agent sessions reload `chapter_id` from the server and then refetch their current chapter and context preview.
- Statuses remain honest: not loaded, failed, unauthorized, stale, dirty, and missing blueprint do not render as empty/ready data.
