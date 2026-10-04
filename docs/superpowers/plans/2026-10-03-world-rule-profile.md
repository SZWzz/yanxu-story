# World Rule Profile Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Give every world rule a concise introduction and optional structured settings while keeping world-rule details free of generic relation/story/knowledge panels.

**Architecture:** Keep `entities.summary` as the introduction. Add a project-scoped `world_rule` profile with four bounded optional text fields, a dedicated repository and Markdown coordinator, and focused GET/PATCH routes. Add an isolated React editor under `features/story/world-rule/`; `EntityDetailPanel` only composes the specialized view for `world_rule`.

**Tech Stack:** FastAPI, SQLite extension schema, Story Markdown synchronization, React, TypeScript, Vitest, pytest.

## Global Constraints

- Use `.venv\Scripts\python.exe` for Python on this Windows workspace.
- Every new profile read/write is scoped by `project_id`; PATCH requires `expected_revision_id` CAS.
- Keep validation, persistence, Markdown mapping/sync, HTTP transport, and UI interaction in separate modules.
- Preserve existing summaries; do not infer structured fields from old prose.
- Preserve linked Markdown author text and surface outcome-unknown writes for explicit reconciliation.
- Do not mutate live author data, stage unrelated work, or commit unless separately requested.

---

## Task 1: Rules and repository

**Files:**
- Create: `backend/story_world_rule_profile_rules.py`
- Create: `backend/story_world_rule_profile_repository.py`
- Modify: `backend/story_schema.py`
- Modify: `backend/story_state.py`
- Test: `tests/test_story_world_rule_profile.py`

**Interfaces:**
- `WORLD_RULE_PROFILE_LIMITS: Mapping[str, int]` defines `scope`, `conditions`, `effect`, and `limits_exceptions`, each capped at 2000 characters.
- `normalize_world_rule_profile(value) -> dict[str, str]` strips whitespace, removes empty optional fields, and rejects invalid shape, unknown keys, non-text values, and over-limit text.
- Repository `get_world_rule_profile(store, entity_id)` returns `{entity_id, profile, revision_id}`; `update_world_rule_profile(store, entity_id, profile, expected_revision_id=...)` writes profile and bumps entity revision in one immediate transaction.
- `StoryStateStore` methods are same-signature facade delegates only.

- [x] Write tests for empty profile, normalized values, clear-all, non-world_rule rejection, project isolation, stale CAS, and schema upgrade/idempotency.
- [x] Run `.venv\Scripts\python.exe -m pytest -q tests/test_story_world_rule_profile.py --basetemp=.scratch/world-rule-profile-red`; verify failures are from missing rules/repository/schema/facade.
- [x] Add pure validation and extension schema table `story_world_rule_profiles(project_id, entity_id, scope, conditions, effect, limits_exceptions, updated_at)` with project/entity primary key and entity cascade.
- [x] Add repository reads and immediate transactional writes, checking that entity is in `store.project_id`, has `kind='world_rule'`, and matches the supplied revision before profile change.
- [x] Add one-line facade methods and rerun the focused test; expected result: all repository tests pass.

## Task 2: API and linked Markdown

**Files:**
- Modify: `backend/story_world_rule_markdown.py`
- Create: `backend/story_world_rule_profile_sync.py`
- Modify: `backend/story_rule_documents.py`
- Modify: `backend/story_record_markdown.py`
- Modify: `backend/http/routers/story_records.py`
- Test: `tests/test_story_world_rule_profile_api.py`
- Test: `tests/test_story_world_rule_profile_markdown.py`

**Interfaces:**
- Mapper exposes stable Chinese field labels, parsing from localized keys and English field IDs, and ordered formatting of populated values.
- `GET /api/story/entities/{entity_id}/world-rule-profile?project_id=...` returns the facade record.
- `PATCH /api/story/entities/{entity_id}/world-rule-profile?project_id=...` accepts `{profile, expected_revision_id}` and delegates to the dedicated sync coordinator.
- Coordinator `update_story_world_rule_profile_record(notes_root, store, entity_id, profile, expected_revision_id=...)` validates source identity and path, synchronizes the linked `world.md` block using fingerprint CAS, writes profile with entity CAS, and returns `document_sync` receipt.

- [x] Add direct-route tests for GET/PATCH success, malformed/unknown fields, non-world_rule and cross-project refusal, stale revision, linked document synchronization, and unknown-outcome error mapping.
- [x] Add Markdown tests that parse nested fields under one world-rule bullet without creating extra rules; round-trip the existing owner field, preserve old unstructured rules, and preserve unrelated hand-written lines.
- [x] Run the new route/Markdown tests and verify expected RED.
- [x] Implement the isolated field mapper and sync coordinator; keep SQL out of mapper, HTTP, and detail components.
- [x] Extend world-rule Markdown parsing/import and generated-block writing to pass profile fields to the coordinator; preserve old rules with no child fields and never split their summaries automatically.
- [x] Add dedicated route handlers with strict request keys and existing `story_http_error`/unknown-outcome mapping; rerun the route, Markdown, ownership, and character-profile regression tests.

## Task 3: Frontend editor and type-specific page composition

**Files:**
- Create: `frontend/src/features/story/world-rule/WorldRuleProfileEditor.tsx`
- Create: `frontend/src/features/story/world-rule/worldRuleProfileFields.ts`
- Create: `frontend/src/features/story/world-rule/WorldRuleProfileEditor.test.tsx`
- Modify: `frontend/src/services/story.ts`
- Modify: `frontend/src/services/story.test.ts`
- Modify: `frontend/src/features/story/EntityEditorFields.tsx`
- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`
- Modify: `frontend/src/features/story/StoryPanel.test.tsx`

**Interfaces:**
- Service returns typed read/write outcomes and sends project ID plus expected revision.
- Field definition module owns labels, limits, empty draft conversion, and blank-field removal.
- `WorldRuleProfileEditor` owns loading, draft, save, failure, revision-conflict refresh, and unknown-outcome reconciliation; it reports the refreshed entity through `onEntityReloaded`.
- `EntityDetailPanel` shows `简介` for world_rule summary and mounts the editor and existing owner selector; for `world_rule`, it omits generic relation summary/editor, storyline/chapter links, facts, timeline, knowledge/disclosure, and related-person sections.

- [x] Add service, field conversion, editor error-state, and StoryPanel type-specific rendering tests; update the existing world_rule summary label expectation to `简介`.
- [x] Run the tests and confirm missing service/editor behavior causes RED.
- [x] Add service types/functions and pure field conversion module.
- [x] Implement the independent editor with optional multiline fields, length limits, accessible labels, loading/error states, and explicit reload after unknown or stale outcomes.
- [x] Change only `world_rule` summary copy to `简介`, mount the specialized editor, and conditionally omit generic sections only for this kind.
- [x] Run focused frontend tests, typecheck, and production build; verify other entity kinds still render their existing panels.

## Task 4: Documentation and final verification

**Files:**
- Modify: `docs/superpowers/plans/README.md`
- Modify: `docs/DEVELOPMENT.md`
- Modify: `.planning/2026-10-03-world-rule-profile/task_plan.md`
- Modify: `.planning/2026-10-03-world-rule-profile/findings.md`
- Modify: `.planning/2026-10-03-world-rule-profile/progress.md`

- [x] Run combined backend profile, API, Markdown, world ownership, deletion, character profile, and story-record regression suites.
- [x] Run focused frontend suites, `npm --prefix frontend run typecheck`, and `npm --prefix frontend run build`.
- [x] Run `git diff --check`; inspect project isolation, schema extension migration, source CAS, and module import boundaries.
- [x] Record exact commands/results and any environment blockers; preserve `.pi/` and `.scratch/`; do not touch live project content.
