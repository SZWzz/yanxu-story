# Skill stage consolidation — 2026-12-21

Implemented at the author's request after reviewing the built-in Skill catalog
against the structure of [obra/superpowers](https://github.com/obra/superpowers).

## Outcome

- 15 built-in Skills → 11, grouped by stage or action rather than product feature × long/short.
- Added `story-brainstorm` as a separate conversation entry with a standalone source repository at
  `/Volumes/etx/coding/story-brainstorm` (copied into `skills/story-brainstorm`; its
  `sync_bundle.py --check` verifies the bundle).
- Merged: `story-setup` → `story`; `story-long-write` + `story-short-write` planning parts →
  `story-plan`; their prose parts → `story-write`; `story-long-analyze` + `story-short-analyze` →
  `story-analyze`; `story-long-scan` + `story-short-scan` + `story-web-research` → `story-research`;
  `story-deslop` → `humanized-chinese-prose`.
- Kept separate: `story-review`, `story-import`, `story-cover`, `webnovel-corpus`.
- Long/short differences stay in on-demand references; shared tool/authorization rules are not
  repeated in every new entry.

## story-brainstorm

- `SKILL.md`: decide whether to enter; six situations (A first book, B new volume/arc, C side line
  or character, D stuck, E deliberate reversal, F opinion on a premise); dialogue is the deliverable.
- `references/question-map.md`: the author's eight groups / full question set, labelled per question
  as ask-directly vs offer-as-hypothesis and now vs later vs another Skill; explicitly not a
  questionnaire.
- `references/existing-story.md`: B–F playbook, evidence-first, never re-asks the first-book set.
- `references/option-bank.md`: dated (2026-12-21) directions grounded in the public 2025 annual
  reports; each has evidence, cost and audience; every option set ends with “都不是，我自己说”.
  Real-time platform rankings stay in `story-research`.
- `SOURCES.md` gives the two public sources, their different samples (not comparable) and the
  maintenance rule; the MIT `LICENSE` is shared by the adapted stage Skills instead of copied into
  every old directory.

## Wiring

- `backend/story_creation_guidance.py`: first-use flow points to `story-brainstorm` (with its
  references and option bank) → `story-plan` → `story-write`.
- `backend/agent_harness.py`: prose route keeps `humanized-chinese-prose` (explicit 去 AI 味 uses the
  same reference); adds a narrow brainstorming route for unformed/new-volume/changing-direction
  conversations without overriding clear writing/review/research tasks; workflow Skills now
  `story-write` + `humanized-chinese-prose`, review stays `story-review`.
- Fingerprint-bound `.storyide-routing.json` for every routed entry. Skill descriptions and routing
  cues were shortened so the whole index still fits the 5k-context request-budget tests.
- `story-plan` never writes prose or adopts a blueprint; `story-write` never adopts canon on a
  discussion; `story-brainstorm` writes nothing.
- Firewall/packaging names updated in `scripts/skill_package_install_proof.py`; guides updated.

## Verification

- `.venv/bin/python -m pytest -q tests/test_story_skill_consolidation.py tests/test_skill_routing_metadata.py tests/test_agent_skills.py tests/test_skill_readiness_routing.py tests/test_skill_readiness_agent_service.py tests/test_agent_creation_guidance.py tests/test_candidate_review_revision.py tests/test_narrative_director.py tests/agent_runtime/test_skill_goal_routing.py` → 278 passed.
- `.venv/bin/python -m pytest -q` for the final focused set (the 9 skill suites above plus `tests/agent_runtime/test_core_service_flow.py` and `tests/test_hup_token_budget.py`) → 335 passed.
- Full suite (before the final compact-index change): 6106 passed, 15 failed. Two failures were
  caused by the longer brainstorming/prose prompt text exceeding 5k/12k test token budgets; both
  passed after description/routing-cue compaction. The remaining 12 failures (harness runtime
  guard, 2 MCP end-to-end, persistence boundary, 2 agent_tasks usage fields, hup_plan MCP, 4
  sa05 child eval, ta01 write gateway audit) reproduce identically at unmodified `HEAD` in a
  clean worktree, so they are environment/pre-existing, not introduced by this change.
- `.venv/bin/python scripts/skill_package_install_proof.py --evidence ...` → passed: 11 catalog names,
  all bodies load, 73 installed skill files hash-identical, prose diagnostic reference loads from wheel.
- `python3 -m unittest discover -s tests` in `/Volumes/etx/coding/story-brainstorm` → 7 passed.
- `.venv/bin/python scripts/docs_anchor_check.py` → OK (no new bad anchors).
- Standalone `python3 /Volumes/etx/coding/story-brainstorm/sync_bundle.py /Volumes/etx/coding/yanxu-story --check` → in sync (6 files).

Notes: cross-Skill references are written as `view_skill("name", "references/file.md")` instead of `../other-skill/...`, because `view_skill` refuses paths that leave the Skill directory.

## Not done / caveats

- No live model behavioral evals were run; this is structural/code verification only.
- No commit made in yanxu-story (working tree changes remain uncommitted for author review).
- Git history still contains the removed Skills; they are deleted from the working tree only.
- The standalone brainstorm repository is local (`main`, commits d39e285 and 6ba553e), no remote.

## Follow-up (2026-12-21): complete category and allowed-tools metadata

All 11 built-in Skills now carry a fingerprint-bound routing sidecar and an
explicit `allowed-tools` list (previously only 7 had sidecars and 1 had tools):

| Skill | Category | allowed-tools |
|---|---|---|
| story | story-planning | context/project/rules, skill list/view, chapter/blueprint/search reads, read_document/read_file, write_file |
| story-brainstorm | story-planning | context/project, skill list/view, chapter/blueprint/search reads, read_file/read_document, ask_user_question |
| story-plan | story-planning | context/project, skill list/view, chapter/blueprint/search reads, manage_chapter, stage_blueprint_proposal, ask_user_question |
| story-write | story-writing | context, skill view, chapter/blueprint/search reads, write_chapter, manage_chapter, ask_story_direction |
| story-review | story-review | context, skill list/view, chapter/blueprint/search reads, read/write file for reports |
| story-analyze | story-review | context, chapter/search reads, read_document/read_file, write_file for reports |
| story-research | research | context/project, story search, read/write file, web_search, web_fetch |
| humanized-chinese-prose | story-writing | get_current_context, read_chapter, write_chapter |
| story-import | story-import (new built-in category) | context, chapter/blueprint/story reads, read/write file, manage_chapter/write_chapter and the four material write tools |
| story-cover | story-writing | context/project, story search, blueprint/chapter/file reads, write_file |
| webnovel-corpus | workspace | get_current_context, view_skill, read/write file, run_bash (host-gated; never granted by the Skill) |

`story-import` and `story-cover` are added to `SKILL_CATEGORY_DEFINITIONS` and the
settings category labels. Tests: 14 consolidation contracts, 280 focused passes,
frontend typecheck, 17 SkillsSettingsPanel vitest cases. `requires_tools` stays
empty for the new stage entries; `humanized-chinese-prose` keeps its existing
`hermes.requires_tools`.

## Follow-up (2026-12-21): host-side SkillHub install and AI adaptation for all install paths

Implemented after the metadata follow-up, driven by tests in
`tests/test_skill_store_and_adaptation.py` (28 tests). No external SkillHub
script is executed and no SkillHub CLI is installed.

### What shipped

- `backend/agent_skill_store.py` — host-side adapter for SkillHub:
  - `search_skillhub(keyword, limit, page)` calls the public search endpoint
    (`api.skillhub.cn/api/skills`) and returns bounded candidate metadata only
    (coordinate, version, description, publisher, flags, source URL), marked
    `untrusted_external_listing`.
  - `stage_skillhub_package(workspace, session_id, namespace, slug, version)`
    validates coordinates/version strictly, resolves the latest version via the
    detail endpoint when omitted, and downloads one ZIP to the project's private
    `skill-uploads` area. Host allow-list: only `api.skillhub.cn` JSON/search
    and SkillHub COS download buckets (`*.cos.<region>.myqcloud.com`) after
    redirects; HTTPS only, no URL credentials; DNS resolved and pinned to a
    public address; bounded time/size/redirects; error states are explicit
    (`SkillStoreError` with a stable code); nothing is installed by staging.
  - Live smoke on 2026-12-21: search returned 1147 results for “拆小说”; detail
    and download for `@clawhub_paudyyin/summarize@1.0.0` redirected host-side to
    `skillhub-...cos.accelerate.myqcloud.com` (2075-byte ZIP). The bounded parser
    listed 2 files (`SKILL.md`, `_meta.json`); `summarize` declares no tools.
- Agent tools registered in the single catalogue and routed through new
  capability `skills.store` (read group, optional for `skill_use` /
  `skill_maintenance`):
  - `skill_store_search` — read-only candidate search (keyword sent to store).
  - `skill_store_inspect` — downloads to private upload with the same bounded
    ZIP parser, returns archive id/hash, file list, bounded `SKILL.md`, source
    metadata, raw `source_declarations`, and `host_tools` (real deployment tool
    names for adaptation). Result status `staged_not_installed`.
  - `install_attached_skill_archive` gained optional `archive_id`/`sha256` (to
    install a staged SkillHub package without a chat attachment),
    `allowed_tools`, `requires_tools`; it remains high-risk `skills.write`
    requiring concrete preview + confirmation in ask/auto. `inspect_attached_skill_archive`
    now also returns `host_tools`.
  - Routing rules accept SkillHub/store phrases and install verbs without
    misrouting negative/read-only queries (“找一个现有技能” stays read-only;
    plain “在 SkillHub 上搜索…” gets no install tool). Curve checks: install /
    store prompts to not expose `write_file`, `apply_patch`, `run_bash`.
- **Adaptation metadata** written into the fingerprint-bound sidecar
  `.storyide-routing.json` (not into `SKILL.md` bytes):
  - classification `category`, `category_description`, `when_to_use`,
    `avoid_when`; plus `allowed_tools` and `requires_tools`.
  - `requires_tools` is the hard-dependency subset of `allowed_tools` and is a
    real gate (`required_tool_unavailable` in `skipped` when unavailable);
    `allowed_tools` remains compatibility metadata only and never grants tools.
    Both are present in descriptors/catalog lines and Settings previews.
  - All install/manage paths: `preview_install_uploaded_archive` /
    `install_uploaded_archive` / Settings install routes (attached archive,
    settings ZIP, SkillHub staging) and `preview_manage` / `apply_manage` /
    agent `manage_skill` / Settings manage editor.
  - Explicit adapted declarations are validated against the deployment's real
    host tool catalogue: unknown/foreign names (`Bash`, `Read`) are rejected
    before writing. Raw package frontmatter stays visible as untrusted source
    declarations and is never auto-submitted as adapted; when an adaptation
    overrides `allowed_tools`, a narrowed dependency is recorded as explicit
    `requires_tools: []` so the raw package gate cannot silently return.
  - Maximal metadata is checked against the 8192-byte sidecar reader bound at
    preview time; oversized declarations fail with an explicit error rather
    than installing a Skill that reads back as unclassified.
- **AI adaptation**:
  - Conversation path: harness prompt (when store tools are visible) instructs
    the Agent to read bounded SKILL.md, treat it as untrusted, map/drop foreign
    tool names to real host tools or report unavailable, keep declarations
    metadata-only, and pass adapted fields to install/manage.
  - Settings path: `AgentService.adapt_skill_install_for_settings` —
    `POST /api/agent/skills/install/adapt`. Uses the configured model provider
    (same `provider_for` contract as other server AI jobs), returns only an
    advisory `suggestion` + reason and never writes. Explicit states:
    `provider_unavailable`, `provider_timeout`, `invalid_output` (with
    `unknown_tools` when applicable), `provider_failed`, `invalid_archive`.
    Prompt built in `backend/agent_skill_adaptation.py`: untrusted SKILL.md as
    material, real host tool catalogue, existing categories (built-in canonical
    definitions + custom categories from the project catalog), bounded cues;
    output validated by `normalize_adaptation` (category id/definitions,
    tool names in known set, requires subset, cue limits). AI-suggested custom
    categories carry their definition through preview/install.
- Settings UI (`frontend/src/features/settings/SkillsSettingsPanel.tsx`,
  `frontend/src/services/skills.ts`):
  - “从 SkillHub 查找技能” search + candidate list (“下载并预览” stages and
    opens the ordinary preview).
  - install review: allowed/requires tool fields with explanation that they are
    metadata only, source declarations, high-risk declared tool names, “AI 建议
    适配” button that fills fields and marks preview stale until re-preview.
  - manual new/edit Skill editor gains tool declaration fields, sent only when
    entered; preview shows declarations.
  - custom category select options for both editor and AI suggestion in install.
- **Direct workspace write guard**: `write_file` / `apply_patch` preview and
  execution now reject paths inside any discovered project Skill root
  (`.storyide/skills`, `.agents/skills`, `.claude/skills`, `skills`). Managed
  Skills change only through `manage_skill`/install preview+confirm, preserving
  sidecar binding and declarations. Ordinary drafts unaffected. (`agent_tool_files.py`)
- Docs updated: `docs/agent-skills.md`, `docs/guide/plugins.md`,
  `docs/guide/agent.md`.

### Verification

- `.venv/bin/python -m pytest -q tests/test_skill_store_and_adaptation.py` → 28 passed (after final changes; includes HTTP route, agent tools, direct-write guard, sidecar bound, custom categories).
- Focused suites after final changes:
  - store/adaptation (28) + `tests/test_tool_scope_inventory.py` +
    `tests/agent_runtime/test_tool_gateway.py` + `tests/agent_runtime/test_skill_goal_routing.py` +
    `tests/agent_runtime/test_agent_tool_router.py` + `tests/test_agent_tool_registry.py` +
    `tests/test_agent_tool_contracts.py` + `tests/test_agent_tool_scope.py` +
    `tests/test_agent_tool_scope_owner.py` → 463 passed.
  - skill suites (`test_agent_tool_skills.py`, `test_agent_skills.py`,
    `test_skill_routing_metadata.py`, `test_skill_readiness_routing.py`,
    `test_skill_readiness_agent_service.py`, `test_story_skill_consolidation.py`,
    `test_agent_creation_guidance.py`, `test_skill_store_and_adaptation.py`) → 143 passed.
  - broader batch earlier in this phase (all skill + routing + scope + core flow +
    hup token budget suites) → 665 passed, includes `core_service_flow.py` and
    `test_hup_token_budget.py` after harness prompt additions.
  - `tests/test_agent_p08_checkpoint.py`, `test_agent_tool_scope_owner.py`,
    `test_agent_tool_contracts.py`, `test_first_batch_recommendation.py`,
    `test_runner_routing_diagnostics.py`, `test_read_first_batch_readiness.py` → 70 passed.
- Frontend: `npm --prefix frontend run typecheck` passed; from `frontend/`,
  `npx vitest run src/features/settings/SkillsSettingsPanel.test.tsx` → 20 passed
  (17 pre-existing + 3 new SkillHub/AI adaptation tests; one existing edit test
  updated to assert the loaded tool declaration is preserved).
- Live store smoke (not a test suite): search for “拆小说” → 1147 results; detail
  for `summarize` OK; download redirected host-side to the SkillHub COS bucket;
  `stage_skillhub_package` staged and `inspect_uploaded_archive` parsed it.
- `.venv/bin/python scripts/skill_package_install_proof.py --evidence /tmp/skill-work/skill-package-install-proof.json` → passed; 11 catalog names, 77 installed skill files hash-identical; refreshed `docs/implementation/skill-readiness-routing/skill-package-install-proof.json` (paths sanitized to `<TMPDIR>`).

### Caveats

- Full Python suite (≈13 min) was not rerun after this phase; earlier baseline
  and 12 pre-existing failures still apply (known_failures.txt empty, not
  introduced here).
- SkillHub HTTP endpoints are public/unofficial and can change; failures are
  explicit (`skillhub_invalid_response`, etc.) and isolated in
  `backend/agent_skill_store.py`.
- Live model behavioral evaluation of AI suggestions was not run; tests inject a
  stub provider and verify request contract, validation and explicit failure
  states. Real provider availability remains an author environment concern.
- No commit made (uncommitted working tree preserved).

## Follow-up (2026-12-21): documentation cleanup after the port correction

The web app's default local start uses `config.yaml` `server.port: 8000`. During
the earlier restart in this session I mistakenly started it on 8765 (an old
historical verification port), then corrected it back to 8000. To stop the old
records from misleading future starts:

- Rewrote stale present-tense / "next: refresh" / "current service still at
  8765" claims in `docs/DEVELOPMENT.md` (53 lines) and
  `docs/implementation/rebuild-progress.md` (88 changed lines) as clearly
  historical temporary-verification notes; deleted four obsolete standalone
  "下一步：刷新 8765…" instructions in DEVELOPMENT.md.
- Updated other hand-written historical marker statements in `docs/audits`,
  `docs/implementation/reviews`, `docs/implementation/evidence` READMEs,
  `docs/implementation/author-materials-baseline.md`,
  `docs/implementation/blueprint-figma-codegen.md` where they still read as
  live-service status, without erasing the historical verification evidence.
- Clarified in `README.md`, `README.en.md`, `docs/guide/installation.md`,
  `docs/guide/troubleshooting.md` and the old distribution spec that **Docker
  Compose's host-side publish port is `${STORYIDE_PORT:-8765}` mapping to
  container `8000`** — real configuration, not a typo — while direct
  `python -m backend.cli` / `uvicorn` and `config.yaml` use `server.port: 8000`.
- Left `compose.yaml`, `tests/test_security_defaults.py`,
  `tests/test_readme_docs.py`, historical performance evidence JSONs and raw
  audit evidence untouched where 8765 is a real measured port of that run.
- Current server remains on `http://127.0.0.1:8000/` (PID 64332).

Verification: `.venv/bin/python -m pytest -q tests/test_readme_docs.py
tests/test_docs_anchor_check.py tests/test_security_defaults.py --tb=short`
→ 61 passed, 12 skipped. `git diff --check` on the touched docs has no
whitespace errors (LF/CRLF only, matching existing repo state).

## Follow-up (2026-12-22): staging, commits, full gates and push

- Staged all changes present at 00:47 (`git add -A`): 271 files changed,
  including 55 added modules/tests/Skills, 166 modified and 17 renames.
  Committed as `2935710 feat: consolidate built-in skills and host SkillHub installs`.
- Full local gates on that tree:
  - `.venv/bin/python -m pytest -q` → 12 failed, 6152 passed, 33 skipped,
    1 xfailed in 793s. Failures were contract drift exposed by the new tools
    plus pre-existing goal-task/SA05 items.
  - `npm --prefix desktop test` → 93 pass / 0 fail (local terminal, loopback and
    sandbox-exec cases included).
- Follow-up fixes committed as `b411664 fix: align SkillHub install contracts
  and goal audit gates`:
  - registered `skills.store` in `ToolCapabilityId`; raised no-window
    declaration ceiling `MAX_DECLARATION_TOKENS` 24k→30k because the real
    deployment face is now >24k and routing-off batches were silently dropping
    goal/install tools;
  - compressed harness Skill routing prompt (full prose guidance only for
    author turns, short pinned version for read-only child runs; brainstorm
    guidance omitted for read-only children), and the compact Skill index now
    shows one use/avoid cue per Skill (full lists stay in descriptors/view);
  - compacted the two SkillHub tool descriptions/args help;
  - added server-owned previews and version baselines for `create_goal` /
    `update_goal` (TA01 coverage), made `update_goal` reject a model-supplied
    version differing from the approved baseline;
  - updated tests for the three new HTTP routes (81→84), history credentials
    via shared `httpClient.sendJson`, `cache_read_tokens` in task usage
    assertions, and harness runtime guard coverage for
    `yanxu_harness.core.outcome` / `yanxu_harness.goals`.
- `d33a53c test: refresh small-window catalogue token baseline` updates the
  small-window read-chain schema estimate 3588→3592 (two store declarations
  joined the catalogue; the 3600 capacity ceiling still holds).
- Clean committed-HEAD full suite (detached worktree at `b411664`, 01:30–01:43):
  **5 failed, 6156 passed, 36 skipped, 1 xfailed in 785s**. One failure was the
  introduced schema estimate baseline (fixed in `d33a53c`); the remaining four
  are `test_sa05_child_eval_report.py` POV cases failing on the 12000-token
  window with `request_budget_exceeded` (~9203 input + 2400 reserve + 512
  protocol > 12000); baseline `81e7778` fails those same POV cases
  (`/tmp/pov_base.log`), so they are pre-existing and not introduced here.
- `npm --prefix desktop test` on main checkout → 93 passed / 0 failed.
- `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`
  passed on the committed HEAD (it was not in the 5-failure list). In the live
  working tree after 01:30 another concurrent editor added 14 untracked
  blueprint/style/branch/resource files (and changed 25 files); that gate now
  fails again on those *uncommitted concurrent* files. They were deliberately
  left unstaged/uncommitted, not overwritten or included in this commit chain.
