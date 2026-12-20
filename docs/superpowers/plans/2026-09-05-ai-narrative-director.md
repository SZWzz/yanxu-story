# AI 叙事导演 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 StoryOS V1 的版本安全边界内，交付“抽卡 → 三条剧情方向 → 选择/合并 → 大纲 → 正文草稿 → 连续性审计 → 提案确认”的作者可控 AI 叙事闭环。

**Architecture:** 新增叙事导演领域服务和可恢复生成会话，复用现有 ContextRequest、Provider、Job/JobEvent、chapter revision、proposal、audit 和 commit。AI 只产生结构化方向、大纲、草稿和 pending proposal；所有写入绑定章节/工作区指纹，最终正典变更仍由作者确认的服务端事务完成。当前 Lite 工作台先在现有 `frontend/app.js` 中增加右侧分步面板，Docker HTTP 与 Tauri IPC 共用同一组 `/api/v1/narrative` 路由。

**Tech Stack:** Python 3.12、现有 SQLite 事务层、标准库 Provider/FakeProvider、现有 Job/JobEvent、TypeScript 检查、Vite 静态构建、Tauri 2 IPC、Playwright E2E。

## Global Constraints

- V1.1 首批卡牌固定为事件、冲突、揭示、代价、意象五类。
- 默认生成三条互相有明显差异的方向；不足三条显示实际数量，不复制凑数。
- 上下文必须返回 manifest、预算估算、省略记录和 fingerprint；硬性契约装不下时停止请求，不能静默截断。
- 整书脉络采用故事状态感知的混合 RAG：全书地图、情节线/伏笔账本、章节记忆、实体状态和原文证据分层检索；Embedding 只能作为可插拔增强，不是运行前提。
- `local-lite` 默认使用 `Qwen3-Embedding-0.6B`，GPU 质量档使用 `Qwen3-Embedding-4B`，`local-hybrid` 使用 `BAAI/bge-m3`；云端 profile 默认保留阿里百炼 `text-embedding-v4`，并支持 OpenAI `text-embedding-3-large`。
- RAG 的 LLM 查询扩展、重排和压缩只能作用于已通过 project、revision、POV、知识时点和章节顺序过滤的候选，不能替代正典事实。
- AI 只能创建草稿、候选和 pending proposal，不能静默修改正典。
- 生成结果绑定 `project_id`、`chapter_revision_id`、`workspace_revision`、`context_fingerprint` 和 `input_fingerprint`；指纹变化必须返回 stale。
- JSON 任务与正文 text 任务分别校验；未知 Provider 结果不自动重发。
- 沿用现有幂等键、任务取消/重试、SSE/IPC 事件回放和费用脱敏规则。
- 0.1.1/0.2.0 保持手动卡片模式，不引入多 Agent 平台、自动连写整本书、多人协作、模型市场或云端长任务编排；0.3.0 引入单一 Story Director 的自动卡片模式，受控多 Agent 作为 0.4.0 的独立路线评估，外层仍复用 StoryOS Native Narrative Harness。详见 [`AI 叙事协作与 Agent 编排路线`](./2026-09-07-ai-narrative-collaboration-roadmap.md)。

---

### Task 1: 创作卡牌与可重放卡组

**Files:**
- Create: `storyos_v1/writing/cards.py`
- Modify: `storyos_v1/storage/db.py`（增加 `card_sets`、`story_cards` schema）
- Modify: `storyos_v1/api/http.py`（增加卡牌路由）
- Test: `tests/v1/test_story_cards.py`

**Interfaces:**
- `draw_card_set(session, *, chapter_id: str, expected_revision_id: str, count: int = 3, seed: int | None = None, locked_card_ids: tuple[str, ...] = ()) -> dict`
- `get_card_set(session, card_set_id: str) -> dict | None`
- `replace_card(session, *, card_set_id: str, card_id: str, seed: int) -> dict`
- `set_card_lock(session, *, card_set_id: str, card_id: str, locked: bool) -> dict`

- [ ] **Step 1: Write the failing tests**

```python
def test_draw_cards_is_bound_to_revision_and_seed(session):
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "抽卡", "body": "正文"}).json["chapter"]
    payload = {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 3, "seed": 7}
    first = api_request(session, "POST", "/api/v1/card-sets", payload)
    second = api_request(session, "POST", "/api/v1/card-sets", payload)
    assert first.status == second.status == 201
    assert first.json["card_set"]["input_fingerprint"] == second.json["card_set"]["input_fingerprint"]
    assert [c["type"] for c in first.json["card_set"]["cards"]] == [c["type"] for c in second.json["card_set"]["cards"]]

def test_card_replace_preserves_locked_cards_and_rejects_stale_revision(session):
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "锁卡", "body": "正文"}).json["chapter"]
    created = api_request(session, "POST", "/api/v1/card-sets", {
        "chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 3, "seed": 9,
    }).json["card_set"]
    locked_id = created["cards"][0]["id"]
    replace_id = created["cards"][1]["id"]
    assert api_request(session, "POST", f"/api/v1/card-sets/{created['id']}/cards/{locked_id}/lock", {"locked": True}).status == 200
    replaced = api_request(session, "POST", f"/api/v1/card-sets/{created['id']}/cards/{replace_id}/replace", {"seed": 10})
    assert replaced.status == 200
    assert next(card for card in replaced.json["card_set"]["cards"] if card["id"] == locked_id)["locked"] is True
    api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "body": "新正文"})
    stale = api_request(session, "POST", f"/api/v1/card-sets/{created['id']}/cards/{replace_id}/replace", {"seed": 11})
    assert stale.status == 409
    assert stale.json["error"]["code"] == "card_stale"
```

- [ ] **Step 2: Run the focused test to verify it fails**

Run: `python -m pytest tests/v1/test_story_cards.py -q`

Expected: FAIL because the card-set routes and storage tables do not exist.

- [ ] **Step 3: Implement the minimal card domain**

Store `card_sets.input_json` with chapter revision, contract revision, head commit, seed, lock list and card types. Store each card with `type`, `title`, `instruction`, `weight`, `position`, `locked` and `status`. Use a deterministic `random.Random(seed)` selection and `hashlib.sha256(json_dumps(...))` for the input fingerprint. Reject counts outside 1–5 and reject a stale chapter revision before writing.

- [ ] **Step 4: Add the HTTP routes**

Implement `POST /api/v1/card-sets`, `GET /api/v1/card-sets/{id}`, `POST /api/v1/card-sets/{id}/cards/{card_id}/lock`, and `POST /api/v1/card-sets/{id}/cards/{card_id}/replace`. Return `201 {"card_set": ...}` for create, `200` for lock/replace, `409 card_stale` for revision changes, and `422 invalid_payload` for invalid counts or card IDs.

- [ ] **Step 5: Run the focused test to verify it passes**

Run: `python -m pytest tests/v1/test_story_cards.py -q`

Expected: PASS for deterministic replay, lock preservation, stale rejection and project isolation.

- [ ] **Step 6: Commit**

```bash
git add storyos_v1/writing/cards.py storyos_v1/storage/db.py storyos_v1/api/http.py tests/v1/test_story_cards.py
git commit -m "feat: add replayable narrative card sets"
```

### Task 2A: 整书脉络记忆与混合 RAG

**Files:**
- Create: `storyos_v1/context/rag.py`
- Create: `storyos_v1/context/memory.py`
- Create: `storyos_v1/context/embeddings.py`
- Modify: `storyos_v1/context/builder.py`
- Modify: `storyos_v1/context/search.py`
- Modify: `storyos_v1/storage/db.py`（增加 `story_memories`、`memory_chunks` schema）
- Test: `tests/v1/test_story_rag.py`
- Test: `tests/v1/test_embedding_provider.py`
- Test: `tests/v1/test_context.py`

**Interfaces:**
- `build_book_memory(session, *, chapter_id: str, source_revision_id: str) -> dict`
- `update_chapter_memory(session, *, chapter_revision_id: str, summary: dict, source_refs: list[dict]) -> dict`
- `retrieve_story_context(session, *, chapter_id: str, intent: dict, scope: str = "pov", max_chars: int = 12000) -> ContextBundle`
- `rerank_candidates(candidates: list[dict], intent: dict, provider: Provider | None = None) -> list[dict]`
- `create_embedding_provider(settings: dict) -> EmbeddingProvider`
- `index_embeddings(session, *, index_generation: str, chunks: list[dict], provider: EmbeddingProvider) -> dict`

- [ ] **Step 1: Write the failing retrieval tests**

```python
def test_retrieval_keeps_early_foreshadowing_in_a_late_chapter(session):
    seed_book_with_chapters_and_thread(session, chapters=10, thread_first_seen=1, thread_last_seen=4)
    bundle = retrieve_story_context(session, chapter_id="chapter-10", intent={"thread_ids": ["thread-1"], "entities": []}, max_chars=12000)
    assert "thread-1" in bundle.manifest["threads"]
    assert any(source["chapter_id"] == "chapter-1" for source in bundle.visible_sources)

def test_pov_and_future_filters_run_before_llm_reranking(session):
    seed_book_with_pov_and_future_secret(session)
    bundle = retrieve_story_context(session, chapter_id="chapter-3", intent={"entities": ["entity-1"]}, scope="pov", max_chars=12000)
    assert all(source["display_order"] <= 3 for source in bundle.visible_sources)
    assert all(source["pov"] == "林" for source in bundle.visible_sources)

def test_reranker_failure_falls_back_to_deterministic_order(session):
    candidates = [{"id": "exact", "score": 8}, {"id": "summary", "score": 5}]
    assert [item["id"] for item in rerank_candidates(candidates, {"query": "信"}, provider=FailingProvider())] == ["exact", "summary"]

def test_embedding_model_switch_creates_a_new_index_generation(session):
    first = index_embeddings(session, index_generation="idx-qwen-1024", chunks=[{"id": "chunk-1", "text": "潮痕"}], provider=FakeEmbeddingProvider("Qwen3-Embedding-0.6B", 1024))
    second = index_embeddings(session, index_generation="idx-openai-1536", chunks=[{"id": "chunk-1", "text": "潮痕"}], provider=FakeEmbeddingProvider("text-embedding-3-large", 1536))
    assert first["dimensions"] == 1024
    assert second["dimensions"] == 1536
    assert first["index_generation"] != second["index_generation"]
```

- [ ] **Step 2: Run the focused tests to verify they fail**

Run: `python -m pytest tests/v1/test_story_rag.py tests/v1/test_context.py -q`

Expected: FAIL because layered memory, retrieval intent and the RAG composer do not exist.

- [ ] **Step 3: Implement the persistent memory projection**

Store `story_memories` with `level` (`book`, `volume`, `arc`, `chapter`), `source_revision_id`, `payload_json`, `fingerprint` and `status`. Store `memory_chunks` with `memory_id`, `source_ref_json`, normalized text, lexical terms and optional embedding metadata. Provide `build_book_memory` as a deterministic projection of confirmed setup, open threads, canon facts and chapter summaries; drafts never update this projection.

- [ ] **Step 4: Implement hybrid candidate retrieval**

Build candidates from exact entity/alias hits, the existing search index, graph/plot-thread neighbors, hierarchical memories and optional `EmbeddingIndex`. Apply project, revision, POV, knowledge and future-chapter filters before ranking. Return each candidate with `source_ref`, `retrieval_channel`, `score`, `evidence_status` and `revision_id`.

- [ ] **Step 4A: Implement the embedding Provider adapters**

`storyos_v1/context/embeddings.py` defines `EmbeddingProvider`, `EmbeddingBatch` and `create_embedding_provider`. The local adapter loads an installed Sentence Transformers/Transformers model by path and does not import optional GPU libraries until selected. The cloud adapter sends the OpenAI-compatible JSON shape to a configured `base_url` (`https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/embeddings` for `text-embedding-v4`, or `https://api.openai.com/v1/embeddings` for `text-embedding-3-large`). Store provider, model, model revision, dimensions, normalization and content hash with every vector. Missing local model and network errors raise typed errors and leave the previous index intact.

- [ ] **Step 5: Implement bounded LLM enhancement and context composition**

`rerank_candidates` may call a Provider only with the filtered candidate list and intent. Require JSON containing candidate IDs and reasons; unknown IDs, invalid JSON or Provider errors fall back to deterministic scores. Compose `ContextBundle` with fixed slots (book map 15%, threads/entities 25%, evidence 45%, chapter bridge 15%), manifest, omitted sources and a fingerprint. Preserve hard contract fields and raise `ContextBudgetExceeded` instead of silently truncating them.

- [ ] **Step 6: Run the focused tests to verify they pass**

Run: `python -m pytest tests/v1/test_story_rag.py tests/v1/test_embedding_provider.py tests/v1/test_context.py tests/v1/test_import_search.py -q`

Expected: PASS for whole-book thread recall, POV firewall, stale source markers, deterministic fallback, hard budgets, model/dimension isolation and project isolation.

- [ ] **Step 7: Commit**

```bash
git add storyos_v1/context/rag.py storyos_v1/context/memory.py storyos_v1/context/embeddings.py storyos_v1/context/builder.py storyos_v1/context/search.py storyos_v1/storage/db.py tests/v1/test_story_rag.py tests/v1/test_embedding_provider.py tests/v1/test_context.py
git commit -m "feat: add story-aware hybrid retrieval"
```

### Task 2: 生成会话、方向结果和版本指纹

**Depends on:** Task 1 and Task 2A. Session creation must use `retrieve_story_context` so every direction request carries the whole-book memory manifest and retrieval fingerprint.

**Files:**
- Create: `storyos_v1/ai/narrative.py`
- Modify: `storyos_v1/storage/db.py`（增加 `generation_sessions`、`direction_options`、`direction_decisions`、`draft_runs` schema）
- Modify: `storyos_v1/api/http.py`
- Test: `tests/v1/test_narrative_sessions.py`

**Interfaces:**
- `create_generation_session(session, *, chapter_id: str, card_set_id: str, mode: str = "direction") -> dict`
- `get_generation_session(session, generation_id: str) -> dict | None`
- `mark_generation_stale(session, generation_id: str, reason: str) -> dict`
- `save_direction_options(session, generation_id: str, *, output: dict, model_call_id: str | None) -> list[dict]`
- `record_direction_decision(session, generation_id: str, *, selected_ids: list[str], locked_beats: list[dict], merged_payload: dict | None) -> dict`

- [ ] **Step 1: Write the failing tests**

```python
def test_generation_session_captures_context_and_card_fingerprints(session):
    response = api_request(session, "POST", "/api/v1/narrative/sessions", {"chapter_id": chapter_id, "card_set_id": card_set_id})
    assert response.status == 201
    data = response.json["session"]
    assert data["chapter_revision_id"] == revision_id
    assert data["context_fingerprint"]
    assert data["input_fingerprint"]

def test_edit_after_session_makes_old_session_stale(session):
    api_request(session, "PUT", f"/api/v1/chapters/{chapter_id}", {"expected_revision_id": revision_id, "body": "作者修改后的正文"})
    decision = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation_id}/decision", {
        "selected_ids": [direction_id], "locked_beats": [], "merged_payload": None,
    })
    assert decision.status == 409
    assert decision.json["error"]["code"] == "generation_stale"
```

- [ ] **Step 2: Run the focused test to verify it fails**

Run: `python -m pytest tests/v1/test_narrative_sessions.py -q`

Expected: FAIL because the session tables and routes do not exist.

- [ ] **Step 3: Implement session persistence**

At creation time call the existing context builder with the chapter revision, author scope and POV scope. Persist its manifest, omitted sources, budget estimate and fingerprint, plus the card-set fingerprint and workspace revision. `save_direction_options` validates an object containing `options`; each option stores beats, character impacts, thread impacts, risks, proposals and next-chapter hook. Reject non-object options, missing titles or more than three options.

- [ ] **Step 4: Implement stale guards and decision recording**

Before saving a decision, re-read the chapter current revision, contract revision and project head. If any differs from the session snapshot, set `status = 'stale'` and raise `NarrativeError('generation_stale')`. A decision records selected option IDs, locked beats, merged payload and a deterministic decision fingerprint.

- [ ] **Step 5: Add session routes and run tests**

Implement `POST /api/v1/narrative/sessions`, `GET /api/v1/narrative/sessions/{id}`, and `POST /api/v1/narrative/sessions/{id}/decision`. Run `python -m pytest tests/v1/test_narrative_sessions.py -q`; expected PASS for restart-safe reads, project isolation, stale rejection and idempotent same decision.

- [ ] **Step 6: Commit**

```bash
git add storyos_v1/ai/narrative.py storyos_v1/storage/db.py storyos_v1/api/http.py tests/v1/test_narrative_sessions.py
git commit -m "feat: persist narrative generation sessions"
```

### Task 3: 类型化方向、大纲、正文和审计任务

**Files:**
- Create: `storyos_v1/ai/narrative_tasks.py`
- Modify: `storyos_v1/ai/provider.py`（保持现有 text/json 契约）
- Modify: `storyos_v1/jobs/service.py`（暴露任务结果事件给叙事任务）
- Test: `tests/v1/test_narrative_tasks.py`

**Interfaces:**
- `build_direction_request(context: dict, cards: dict, *, option_count: int = 3) -> ModelRequest`
- `validate_direction_output(output: object) -> dict`
- `build_outline_request(context: dict, decision: dict) -> ModelRequest`
- `validate_outline_output(output: object) -> dict`
- `build_draft_request(context: dict, outline: dict) -> ModelRequest`
- `validate_draft_output(result: ModelResult) -> str`
- `build_audit_request(context: dict, draft: str) -> ModelRequest`

- [ ] **Step 1: Write the failing tests with FakeProvider**

```python
def test_direction_request_requires_cards_and_returns_three_distinct_options():
    request = build_direction_request(context_fixture(), card_fixture(), option_count=3)
    assert request.output_mode == "json"
    output = validate_direction_output(json.loads(valid_direction_json()))
    assert len(output["options"]) == 3
    assert len({item["title"] for item in output["options"]}) == 3

def test_draft_request_accepts_plain_text_without_json_parsing():
    result = FakeProvider("丙示例打开信封。\n").generate(build_draft_request(context_fixture(), outline_fixture()))
    assert validate_draft_output(result) == "丙示例打开信封。\n"

def test_invalid_entity_reference_is_rejected():
    with pytest.raises(InvalidModelOutput):
        validate_direction_output(direction_with_unknown_entity())
```

- [ ] **Step 2: Run the focused test to verify it fails**

Run: `python -m pytest tests/v1/test_narrative_tasks.py -q`

Expected: FAIL because task builders and schema validators do not exist.

- [ ] **Step 3: Implement prompt builders and validators**

Direction JSON requires `options`; each item requires `title`, `logline`, `beats` (4–6), `character_impacts`, `thread_impacts`, `risks`, `canon_proposals` and `next_hook`. Validate every referenced entity and thread ID against the context manifest. Outline JSON requires ordered scenes and a chapter ending state. Draft output must be non-empty plain text. Audit JSON requires findings and proposals with source references.

- [ ] **Step 4: Add task execution adapters**

Map task names to the existing worker without holding a database transaction during Provider calls: `chapter.direction.generate` validates and saves direction options; `chapter.outline.generate` validates and saves an outline draft; `chapter.draft.generate` validates and saves a plain-text draft; `chapter.continuity.audit` validates and records findings/proposals. Provider errors are typed job errors and `outcome_unknown` remains manual review only.

- [ ] **Step 5: Run tests**

Run: `python -m pytest tests/v1/test_narrative_tasks.py tests/v1/test_provider.py tests/v1/test_jobs.py -q`

Expected: PASS; no fake success is returned when the Provider is unconfigured.

- [ ] **Step 6: Commit**

```bash
git add storyos_v1/ai/narrative_tasks.py storyos_v1/ai/provider.py storyos_v1/jobs/service.py tests/v1/test_narrative_tasks.py
git commit -m "feat: add typed narrative generation tasks"
```

### Task 4: 叙事导演 API 与提案安全写入

**Files:**
- Create: `storyos_v1/writing/narrative_apply.py`
- Modify: `storyos_v1/api/http.py`
- Modify: `storyos_v1/canon/proposals.py`
- Test: `tests/v1/test_narrative_api.py`
- Test: `tests/v1/test_narrative_apply.py`

**Interfaces:**
- `enqueue_direction_job(session, generation_id: str, *, idempotency_key: str) -> dict`
- `enqueue_outline_job(session, generation_id: str, decision_id: str, *, idempotency_key: str) -> dict`
- `enqueue_draft_job(session, generation_id: str, draft_run_id: str, *, idempotency_key: str) -> dict`
- `apply_narrative_draft(session, *, draft_run_id: str, expected_revision_id: str, idempotency_key: str) -> dict`

- [ ] **Step 1: Write the failing API tests**

```python
def test_direction_generation_returns_job_and_persists_input_snapshot(session):
    response = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation_id}/directions", {"idempotency_key": "dir-1"})
    assert response.status == 202
    assert response.json["job"]["task"] == "chapter.direction.generate"

def test_apply_draft_only_creates_new_revision_and_leaves_proposals_pending(session):
    response = api_request(session, "POST", f"/api/v1/narrative/drafts/{draft_run_id}/apply", {
        "expected_revision_id": revision_id, "idempotency_key": "draft-1",
    })
    assert response.status == 201
    assert response.json["revision"]["id"] != revision_id
    assert all(item["status"] == "pending" for item in response.json["proposals"])

def test_stale_generation_cannot_apply_after_edit(session):
    response = api_request(session, "POST", f"/api/v1/narrative/drafts/{draft_run_id}/apply", {
        "expected_revision_id": old_revision_id, "idempotency_key": "draft-stale",
    })
    assert response.status == 409
    assert response.json["error"]["code"] == "generation_stale"
```

- [ ] **Step 2: Run focused tests to verify they fail**

Run: `python -m pytest tests/v1/test_narrative_api.py tests/v1/test_narrative_apply.py -q`

Expected: FAIL because narrative routes and draft apply service do not exist.

- [ ] **Step 3: Implement the routes**

Add `POST /api/v1/narrative/sessions/{id}/directions`, `POST /api/v1/narrative/sessions/{id}/outline`, `POST /api/v1/narrative/sessions/{id}/draft`, `POST /api/v1/narrative/sessions/{id}/audit`, `GET /api/v1/narrative/sessions/{id}/directions`, `GET /api/v1/narrative/sessions/{id}/drafts`, and `POST /api/v1/narrative/drafts/{id}/apply`. Generation routes return `202` with the existing job shape; same idempotency key and payload returns the same job, while changed payload returns `409 revision_conflict`.

- [ ] **Step 4: Implement safe draft application**

Within one transaction, re-check the draft input fingerprint, current chapter revision and workspace revision; create one immutable chapter revision; create or retain pending entity/relation/fact/thread proposals with source refs; never call `promote_*` or alter canon status. Record the idempotency result only after every write succeeds.

- [ ] **Step 5: Run the full focused backend set**

Run: `python -m pytest tests/v1/test_narrative_api.py tests/v1/test_narrative_apply.py tests/v1/test_commit_invariants.py tests/v1/test_candidates.py -q`

Expected: PASS, including rollback injection, stale audit rejection, same-key replay and unchanged pending proposals.

- [ ] **Step 6: Commit**

```bash
git add storyos_v1/writing/narrative_apply.py storyos_v1/api/http.py storyos_v1/canon/proposals.py tests/v1/test_narrative_api.py tests/v1/test_narrative_apply.py
git commit -m "feat: expose safe narrative director APIs"
```

### Task 5: Lite 工作台叙事导演面板

**Files:**
- Modify: `frontend/app.js`
- Modify: `frontend/index.html`
- Modify: `frontend/styles.css`
- Test: `frontend/e2e/narrative-director.spec.ts`

**Interfaces:**
- `HostAdapter.createCardSet(payload) -> Promise<CardSet>`
- `HostAdapter.createNarrativeSession(payload) -> Promise<GenerationSession>`
- `HostAdapter.generateDirections(sessionId, payload) -> Promise<Job>`
- `HostAdapter.chooseDirection(sessionId, payload) -> Promise<DirectionDecision>`
- `HostAdapter.generateOutline(sessionId, payload) -> Promise<Job>`
- `HostAdapter.generateDraft(sessionId, payload) -> Promise<Job>`
- `HostAdapter.applyDraft(draftId, payload) -> Promise<Revision>`

- [ ] **Step 1: Add the failing browser flow**

```typescript
test('card draw leads to three directions and draft remains a proposal', async ({ page }) => {
  await page.goto('/?demo=1');
  await page.getByRole('button', { name: /抽卡/ }).click();
  await expect(page.getByText(/事件|冲突|揭示|代价|意象/).first()).toBeVisible();
  await page.getByRole('button', { name: /生成剧情方向/ }).click();
  await expect(page.getByText(/方向 1/)).toBeVisible();
  await page.getByRole('button', { name: /采用此方向/ }).first().click();
  await expect(page.getByText(/待确认|pending/)).toBeVisible();
});
```

- [ ] **Step 2: Run the browser test to verify it fails**

Run: `npm --prefix frontend run test:e2e -- narrative-director.spec.ts`

Expected: FAIL because the panel controls and HostAdapter methods do not exist.

- [ ] **Step 3: Implement the HostAdapter mappings**

Map web and desktop operations to the shared routes. Poll existing job endpoints and append events after reload; show `provider_unavailable`, `stale`, `invalid_output` and `outcome_unknown` as user-facing statuses. DemoAdapter may use deterministic fixture directions, but it must preserve the same session/decision/draft step semantics.

- [ ] **Step 4: Add the stepper panel without replacing the Lite layout**

Add a right-side panel with five explicit steps: cards, directions, outline, draft, audit. Each direction card shows logline, beats, character/thread effects, risks, source count and buttons for select, lock beat, merge and regenerate. Draft output is copied to the candidate area; the center editor remains the only正文编辑入口. Add visible saved/running/stale/provider status and cancel/retry actions.

- [ ] **Step 5: Run frontend validation**

Run:

```bash
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
npm --prefix frontend run test:e2e -- narrative-director.spec.ts
```

Expected: typecheck, build and the narrative flow pass; the existing Lite demo sections remain reachable.

- [ ] **Step 6: Commit**

```bash
git add frontend/app.js frontend/index.html frontend/styles.css frontend/e2e/narrative-director.spec.ts
git commit -m "feat: add Lite narrative director workflow"
```

### Task 6: Tauri IPC、Docker parity 与发布验收

**Files:**
- Modify: `frontend/src-tauri/src/bridge.rs`
- Modify: `frontend/src-tauri/src/engine.rs`（只在事件转发需要时修改）
- Test: `tests/v1/test_narrative_transport.py`
- Modify: `docs/implementation/v1-progress.md`
- Modify: `docs/superpowers/specs/2026-09-05-storyos-distribution.md`（补充叙事任务验收）

**Interfaces:**
- Tauri operations: `card_set.create`, `card_set.get`, `card.replace`, `narrative.session.create`, `narrative.session.get`, `narrative.directions.generate`, `narrative.direction.decide`, `narrative.outline.generate`, `narrative.draft.generate`, `narrative.draft.apply`, `narrative.audit.generate`。
- Docker 使用相同 HTTP 路由，不接收客户端文件系统路径。

- [ ] **Step 1: Write transport tests**

```python
def test_narrative_routes_are_project_scoped(session):
    response = api_request(session, "POST", "/api/v1/narrative/sessions", {"chapter_id": chapter_id, "card_set_id": card_set_id})
    assert response.status == 201
    other = open_other_project()
    assert api_request(other, "GET", f"/api/v1/narrative/sessions/{response.json['session']['id']}").status == 404
```

- [ ] **Step 2: Run transport tests to verify the new route/whitelist assertions fail**

Run: `python -m pytest tests/v1/test_narrative_transport.py -q` and `cargo test --manifest-path frontend/src-tauri/Cargo.toml`.

Expected: FAIL before the new route and whitelist changes.

- [ ] **Step 3: Extend the fixed Rust whitelist**

Add only the named operations above. Each operation maps to a fixed `/api/v1` route and serialized payload; do not add a generic URL, token or filesystem proxy. Keep engine session token handling in Rust and preserve existing shutdown/restart behavior.

- [ ] **Step 4: Verify Docker and desktop parity**

Run:

```bash
docker compose config --quiet
docker compose build
cargo test --manifest-path frontend/src-tauri/Cargo.toml
cargo fmt --manifest-path frontend/src-tauri/Cargo.toml -- --check
```

Expected: Compose configuration and image build succeed when Docker is available; Rust tests and formatting pass. If Docker or an uncached Cargo dependency is unavailable, record the exact blocker instead of marking release validation complete.

- [ ] **Step 5: Run the end-to-end acceptance flow**

Run:

```bash
python -m pytest tests/v1 -q
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend run test:e2e
```

Expected: import/build chapter, draw cards, generate directions with a FakeProvider, select a direction, generate outline/draft, apply draft, audit, confirm selected proposals, reload and recover the session without duplicate writes.

- [ ] **Step 6: Update progress and commit**

Record the actual backend, frontend, Tauri, Docker and cross-platform evidence in `docs/implementation/v1-progress.md`; do not mark the phase complete when only static checks pass.

```bash
git add frontend/src-tauri/src/bridge.rs frontend/src-tauri/src/engine.rs tests/v1/test_narrative_transport.py docs/implementation/v1-progress.md docs/superpowers/specs/2026-09-05-storyos-distribution.md
git commit -m "feat: validate narrative director across transports"
```

## Plan self-review

- Spec coverage: cards, layered whole-book memory, hybrid RAG, local/cloud embedding profiles, model/dimension index isolation, context fingerprint, four typed tasks, direction comparison, outline/draft staging, proposal safety, stale handling, restart recovery, Lite UI, Docker/Tauri parity and acceptance evidence are covered by Tasks 1–6 and Task 2A.
- Placeholder scan: no task depends on an unspecified schema, route, error code or test command; implementation choices are fixed in each task.
- Type consistency: `generation_id`, `card_set_id`, `direction_decision`, `draft_run_id`, `expected_revision_id` and job task names are used consistently across backend, API and frontend tasks.
- Scope check: this plan is one vertical feature with clear domain, transport and UI boundaries; automatic full-book writing and multi-agent orchestration remain explicitly deferred.
