# Story Data Detail Editing Implementation Plan

**Status:** 实施完成；后端源码编译、前端类型检查和生产构建通过，浏览器已核对主要表单入口。自动化测试按本次执行约束未运行。

> **For agentic workers:** Execute inline in the current StoryIDE workspace; preserve all existing working-tree changes. Do not stage or commit files.

**Goal:** Make the author-facing story detail panel provide clear, revision-safe editing for its editable records while keeping computed scope and chapter associations aligned with the existing data model.

**Architecture:** Keep the existing summary panel and add edit controls at the underlying relationship, fact, thread, disclosure, and cognition records. Add revision-checked backend updates for cognition and disclosure; reuse story-thread `entity_ids` and `chapter_ids` for chapter associations, and keep entity scope as a server-computed read-only result.

**Tech Stack:** FastAPI, project-scoped SQLite `StoryState`, typed TypeScript service client, React, existing Tailwind token classes.

## Global Constraints

- Preserve all current user changes; do not reset, clean, stage, or commit the shared checkout.
- All data operations remain project-scoped and all edits use the relevant server-issued revision ID.
- Do not add or run automated tests in this execution; run only source compilation, frontend typecheck, and frontend production build.
- Entity visibility remains server-computed; chapter links continue through story lines.

---

## File Map

- `backend/story_state.py`: add CAS updates for cognition and disclosure rows without changing schema.
- `backend/http/routers/story_records.py`: expose PATCH routes with expected revision fields.
- `frontend/src/services/story.ts`: typed cognition/disclosure write methods and complete supported fact patch shape.
- `frontend/src/features/story/EntityDetailPanel.tsx`: relation, fact, cognition, and story-line management controls in the selected entity view.
- `frontend/src/features/story/EntityScopeSections.tsx`: disclosure editor and relation-scoped visibility-grant management.
- `frontend/src/features/story/StoryPanel.tsx`: open the related thread editor from an entity detail action.
- `docs/DEVELOPMENT.md`: record actual implementation and verification evidence.
- `docs/superpowers/plans/README.md`: point to the active feature plan.

### Task 1: Revision-safe cognition and disclosure updates

**Files:**
- Modify: `backend/story_state.py`
- Modify: `backend/http/routers/story_records.py`
- Modify: `frontend/src/services/story.ts`

**Interfaces:**
- `StoryState.update_cognition(cognition_id, *, expected_revision_id, expected_updated_at=None, **changes)` accepts only `knower_entity_id`, `record_type`, `record_id`, `stance`, `content`, `from_position_id`, `until_position_id`, `evidence`, and `metadata`.
- `StoryState.update_disclosure(disclosure_id, *, expected_revision_id, expected_updated_at=None, **changes)` accepts only `record_type`, `record_id`, `audience`, `position_id`, `evidence`, and `metadata`.
- Add `PATCH /api/story/cognitions/{id}` and `PATCH /api/story/disclosures/{id}`; stale revisions return the existing revision-conflict response.
- Add typed frontend update methods returning `StoryCognitionRow` / `StoryDisclosureRow` and existing transport/conflict/unknown-outcome states.

- [x] Add each update method beside its existing record/read/remove methods, validate references with the current project store, rotate `revision_id`, update `updated_at`, and use a conditional SQL update keyed by project, record ID, and expected revision.
- [x] Add router methods that strip revision metadata from the change fields and pass it separately to the store.
- [x] Add frontend `createStoryCognition`, `patchStoryCognition`, `createStoryDisclosure`, and `patchStoryDisclosure`; include project ID in every request and classify malformed successful writes as unknown outcome.
- [x] Expand `patchFact` to the fields already accepted by `StoryState.update_fact`.

### Task 2: Make relationship and fact records editable in entity detail

**Files:**
- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`
- Modify: `frontend/src/features/story/StoryPanel.tsx`
- Modify: `frontend/src/state/story.ts`
- Modify: `frontend/src/services/story.ts`

**Interfaces:**
- Relationship detail edit accepts `relation_type`, `status`, `confidence`, `visibility`, and `notes` and uses the existing revision-aware PATCH route.
- Fact detail edit accepts subject, predicate, entity or literal object, status, confidence, and notes and uses the existing fact PATCH route.
- New relationship/fact rows use their existing POST routes; no delete action is added.

- [x] Extend the relationship card draft and save patch with the listed fields; keep source and target fixed in edit mode.
- [x] Extend relationship edit callback types to carry supported fields and route it through the existing story store/service.
- [x] Add relation-scoped `EntityScopeSections` so `pov-limited` relations expose their existing author-only grant list manager.
- [x] Add clear add/edit actions to the fact detail list; keep the existing list as the read model and refresh it after successful writes.
- [x] Show loading, refused, conflict, and unknown-outcome states using the existing service conventions.

### Task 3: Add disclosure and cognition editors

**Files:**
- Modify: `frontend/src/features/story/EntityScopeSections.tsx`
- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`

**Interfaces:**
- Disclosure editor fields: audience (`reader` or a project entity), optional story position.
- Character cognition editor fields: related fact / relationship / thread, stance, content, and optional start/end positions; the selected character remains the knower.
- Existing rows can be edited with their own revision IDs.

- [x] Add disclosure add/edit forms and refresh the section after successful writes.
- [x] Add cognition add/edit forms for character detail using only records already loaded for that character; preserve cognition as a separate row from canonical facts.
- [x] Keep non-character scope output read-only and keep empty, failure, and pagination states intact, including load-more actions for disclosures, grants, and story positions.

### Task 4: Link chapter and story-line summaries to the editor

**Files:**
- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`
- Modify: `frontend/src/features/story/StoryPanel.tsx`

- [x] Preserve the compact chapter/thread summary values, retaining thread IDs from the focus graph.
- [x] Add an action that switches to the existing story-line face and opens the relevant thread editor, where authors already maintain entity and chapter IDs.
- [x] Do not add a direct entity-to-chapter data relationship.

### Task 5: Update project records and perform static/build verification

**Files:**
- Modify: `docs/DEVELOPMENT.md`
- Modify: `docs/superpowers/plans/README.md`

- [x] Record actual changed files, commands, results, limitations, and shared-worktree/no-commit state in `docs/DEVELOPMENT.md`.
- [x] Update the plan index to reflect implementation completion after all acceptance criteria are met.
- [x] Compile backend sources. The project venv launcher was blocked, so record its exact error and verify the sources with the bundled Python interpreter.
- [x] Run `npm --prefix frontend run typecheck` and `npm --prefix frontend run build`; report any pre-existing or newly introduced failures exactly.
