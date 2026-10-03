# Story Materials Entity Deletion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a confirmed delete action for every story entity kind and remove all structured references scoped to the deleted entity without touching manuscript prose or media files.

**Architecture:** Reuse the existing revision-checked entity DELETE endpoint and Markdown deletion flow. Add one focused reference-cleanup repository called inside the entity delete transaction, preflight world-rule ownership before any dependent records or Markdown are removed, and implement the UI as a dedicated deletion feature that reports write outcomes to the existing panel/list owners.

**Tech Stack:** FastAPI, SQLite repositories, React, TypeScript, Vitest, pytest.

## Global Constraints

- Keep ownership, storage, Markdown synchronization, transport, and UI duties separate.
- Every database cleanup query includes `project_id`.
- Keep revision/CAS protection and explicit unknown-outcome handling.
- Preserve chapter Markdown and uploaded media bytes; never delete them as a side effect.
- Preserve unrelated working-tree changes; do not stage or commit this task.
- Write a failing test before each behavior change and record RED/GREEN results.

## File Map

- Create `backend/story_entity_reference_repository.py` for entity-target sidecar cleanup only.
- Modify `backend/story_entities_repository.py` to preflight world ownership and invoke sidecar cleanup in the entity deletion transaction.
- Modify `backend/story_state.py` only for a same-signature validation facade if required by the existing Markdown deletion use case.
- Modify `backend/story_record_markdown.py` only to run deletion preflight before dependent Markdown/record changes; leave Markdown parsing/writing in its current functions.
- Modify `frontend/src/services/story.ts` for the typed delete request/result.
- Create `frontend/src/features/story/entity-deletion/EntityDeletionAction.tsx` and its tests for confirmation, execution, and failure/unknown states.
- Modify `EntityDetailPanel.tsx` only to mount the action in the shared entity menu and delegate success.
- Modify `StoryPanel.tsx` only to clear the selected entity and refresh its current filtered listing.
- Add focused backend and frontend tests; update the active plan index and `docs/DEVELOPMENT.md` when verified.

## Tasks

### 1. Backend cleanup and deletion guards

- [x] Add tests for target cognition, disclosure, visibility-grant and asset-row cleanup, including project isolation.
- [x] Add a regression test proving a world with bound rules is rejected before any relation/fact/Markdown dependent is removed.
- [x] Run the focused tests and record the expected RED result.
- [x] Implement the dedicated reference repository and transactional entity-repository delegation.
- [x] Add preflight validation before the Markdown deletion coordinator removes any dependent record.
- [x] Run focused tests plus existing entity/world-rule/Markdown deletion suites.

### 2. Typed frontend delete operation and confirmation feature

- [x] Add service contract tests for method/path/body, stale revision, refusal, unauthorized, transport failure and unknown outcome.
- [x] Add action-component tests for menu launch, confirm/cancel, focus/labels and failure recovery; verify the tests fail before implementation.
- [x] Implement the typed service call and isolated `EntityDeletionAction` feature.
- [x] Run the focused Vitest suites.

### 3. Detail-menu and list integration

- [x] Add a `StoryPanel` regression test that confirms successful deletion returns to the entity list and removes only the selected project entity.
- [x] Mount the action from the shared detail menu; keep `EntityDetailPanel` as composition only.
- [x] Refresh the current entity listing after success; leave the detail available after refusal/conflict/unknown result.
- [x] Run focused `StoryPanel` and deletion-feature tests.

### 4. Verification and documentation

- [x] Run relevant backend regression suites, frontend focused tests, typecheck and production build. The focused suites pass; the broad StoryPanel suite has unrelated existing failures, and the broader backend surface suite stalled in this Windows environment.
- [x] Verify confirmation, service outcomes, and list refresh through isolated component and panel tests. Do not mutate persistent author data served at `127.0.0.1:8765`.
- [x] Run `git diff --check`; record environment blockers without claiming a pass.
- [x] Update `.planning/2026-10-03-story-entity-deletion/` and add a concise DEV record; do not rewrite historical progress files.

## Review Checkpoints

- After Task 1, check SQL project boundaries, transaction rollback, world-rule preflight order, and media/prose preservation.
- After Task 2, check focus return, accessible confirmation copy, and unknown-outcome reconciliation.
- Before completion, inspect the exact diff and ensure only planned files plus required tests/docs changed.
