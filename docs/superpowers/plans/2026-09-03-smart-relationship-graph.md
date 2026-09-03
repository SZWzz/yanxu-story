# Smart Relationship Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不引入新运行时依赖的前提下，把当前静态关系图升级为带章节触达、关系变化、证据覆盖、可解释洞察和可选模型候选提取的写作辅助图谱。

**Architecture:** 保持 Markdown/JSON 为事实源，在 `story_index` 中增加纯规则分析，扩展现有 `/api/graph` 响应；新增一个轻量图谱助手负责构造模型提取上下文和归一化候选，模型输出只在用户确认后调用现有正典写入 API。前端继续使用单页 SVG 图谱，添加筛选、统计、洞察和候选确认区域，不引入图谱库或前端框架。

**Tech Stack:** Python 3.11 标准库、`http.server`、`urllib.request`、HTML/CSS/JavaScript、SVG、pytest、现有 Markdown/JSON 存储。

**Spec:** `docs/superpowers/specs/2026-09-03-smart-relationship-graph-design.md`

## Global Constraints

- 规则洞察在未配置模型时必须可用，模型失败不能影响图谱返回。
- 模型候选必须包含来源片段，不能自动写入 `canon/*.json` 或提交快照。
- 保留 `/api/graph?chapter=N&focus=X` 的已有字段和行为兼容性。
- 不引入 Neo4j、向量数据库、Meilisearch、React、Cytoscape.js 或新的运行时依赖。
- 节点颜色不能成为唯一状态信号，动效必须尊重 `prefers-reduced-motion: reduce`。
- 用户正文、实体名、关系类型和模型文本不能未经转义直接拼入 HTML。
- 每个任务先写失败测试，再实现最小代码，任务完成后独立运行测试并提交。

---

### Task 1: Build graph metrics, chapter deltas, and rule insights

**Files:**
- Modify: `storyos/story_index.py: graph section and helpers`
- Modify: `tests/test_graph.py: append smart graph cases`

**Interfaces:**
- Consumes: existing `list_entities()`, `list_relations()`, chapter Markdown files and current chapter number.
- Produces: `graph(root, *, chapter_no: int, focus: str | None = None, hops: int = 2, types: set[str] | None = None) -> dict` with legacy `nodes`/`edges` fields plus `stats`, `changes`, and `insights`.
- Node additions: `distance: int | None`, `degree: int`, `mention_count: int`, `last_seen: int | None`, `is_mentioned: bool`.
- Edge additions: `evidence_count: int`, `state: str` where the current graph uses `"active"`.
- Insight shape: `{"kind": str, "severity": "info" | "warning", "title": str, "message": str, "refs": list[str], "action": str}`.
- Change shape: `added` and `ended` contain edge summaries; `changed` contains `from`, `to`, `before`, and `after` relation-type lists.

- [ ] **Step 1: Add failing tests for mention metrics and last-seen chapter**

Append tests that create two chapters, an entity with an alias, and a relation, then assert the graph reports both the canonical name and alias counts without double-counting a shorter name:

```python
def test_smart_graph_reports_mentions_and_last_seen(project):
    ps.create_chapter(project, title="初遇", pov="林昭")
    ps.save_chapter(project, "ch-001", title="初遇", pov="林昭",
                    status="done", body="林昭在旧宅遇见阿宁。")
    ps.create_chapter(project, title="回声", pov="林昭")
    ps.save_chapter(project, "ch-002", title="回声", pov="林昭",
                    status="draft", body="阿宁没有回答林昭。")
    si.add_entity(project, name="林昭", type="character")
    si.add_entity(project, name="顾宁", type="character", aliases=["阿宁"])

    graph = si.graph(project, chapter_no=2)
    lin = next(node for node in graph["nodes"] if node["name"] == "林昭")
    gu = next(node for node in graph["nodes"] if node["name"] == "顾宁")
    assert lin["mention_count"] == 2
    assert gu["mention_count"] == 2
    assert gu["is_mentioned"] is True
    assert gu["last_seen"] == 2
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `python3 -m pytest tests/test_graph.py::test_smart_graph_reports_mentions_and_last_seen -q`

Expected: FAIL because `graph()` does not yet return `mention_count`, `is_mentioned`, or `last_seen`.

- [ ] **Step 3: Add failing tests for relation changes, filters, and insight rules**

Append a test covering `added`, `ended`, `changed`, type filtering, missing source, orphan entity, multiple relation types, and an unconnected thread:

```python
def test_smart_graph_reports_changes_and_insights(project):
    ps.create_chapter(project, title="第一章", pov="林昭")
    ps.save_chapter(project, "ch-001", title="第一章", pov="林昭",
                    status="done", body="林昭来到旧宅，看到红线。")
    ps.create_chapter(project, title="第二章", pov="林昭")
    ps.save_chapter(project, "ch-002", title="第二章", pov="林昭",
                    status="draft", body="林昭与顾宁争执，红线仍在。")
    for name, type_ in (("林昭", "character"), ("顾宁", "character"),
                        ("旧宅", "location"), ("红线", "thread")):
        si.add_entity(project, name=name, type=type_)
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="收留",
                    valid_from=1, valid_to=1, source_ref="ch-001#p1")
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=2, source_ref="ch-002#p1")
    si.add_relation(project, from_name="林昭", to_name="旧宅", type="相关",
                    valid_from=1)

    graph = si.graph(project, chapter_no=2, types={"character", "location"})
    assert {node["type"] for node in graph["nodes"]} <= {"character", "location"}
    assert any(edge["type"] == "怀疑" for edge in graph["edges"])
    assert any(edge["type"] == "收留" for edge in graph["changes"]["ended"])
    assert any(item["from"] == "林昭" and item["to"] == "顾宁"
               for item in graph["changes"]["changed"])
    kinds = {item["kind"] for item in graph["insights"]}
    assert "unreferenced_relation" in kinds
```

- [ ] **Step 4: Run the focused test and verify it fails**

Run: `python3 -m pytest tests/test_graph.py::test_smart_graph_reports_changes_and_insights -q`

Expected: FAIL because the response has no `changes`, `insights`, or type filtering.

- [ ] **Step 5: Implement pure helpers and extend `graph()`**

In `storyos/story_index.py`, add focused helpers beside the graph section:

```python
def _chapter_mentions(root: Path, chapter_no: int, entities: list[dict]) -> dict[str, int]:
    """Count longest-first, non-overlapping canonical names and aliases in ch-NNN."""

def _last_seen(root: Path, entity: dict) -> int | None:
    """Return the latest chapter containing the canonical name or an alias."""

def _graph_changes(root: Path, chapter_no: int) -> dict[str, list[dict]]:
    """Compare canonical relation signatures at chapter_no and chapter_no - 1."""

def _graph_insights(nodes: list[dict], edges: list[dict], changes: dict,
                    chapter_no: int, focus: str | None) -> list[dict]:
    """Produce stable, structured rule insights without calling the model."""
```

Implement longest-first matching by sorting each entity's name and aliases by descending length, scanning the chapter text once per entity, and skipping an interval that overlaps a previously accepted match. Read the selected chapter using the existing chapter parser. Scan chapter files for `last_seen`. Filter default graph relations to `status == "canon"`, clamp `hops` to 0..3, retain current relation validity checks, and include mentioned-but-unconnected entities when there is no focus. Calculate BFS distance and degree after focus/type filtering. Compare `(from, to, type)` signatures for `added` and `ended`, and compare relation type sets by node pair for `changed`. Generate the eight insight kinds from the spec and sort warnings before info, then by stable kind order.

- [ ] **Step 6: Run all graph tests and verify compatibility**

Run: `python3 -m pytest tests/test_graph.py -q`

Expected: all existing graph tests plus the new smart graph tests PASS.

- [ ] **Step 7: Commit the graph analysis slice**

```bash
git add storyos/story_index.py tests/test_graph.py
git commit -m "feat: add explainable graph insights"
```

### Task 2: Add model-assisted extraction as a non-destructive preview

**Files:**
- Modify: `storyos/llm_client.py: validators`
- Create: `storyos/graph_assistant.py`
- Create: `tests/test_extract.py`
- Modify: `server.py: GET/POST route dispatch`

**Interfaces:**
- Consumes: `read_chapter()`, `si.list_facts()`, `si.graph()`, `llm_client.run_task()` and the current chapter id.
- Produces: `llm_client.validate_extract(data) -> None` and `graph_assistant.extract_candidates(root, *, chapter_id: str) -> dict`.
- `extract_candidates()` returns `{"chapter_id": str, "demo": bool, "ok": bool, "proposals": {"facts": list, "relations": list, "threads": list}}`; failed model calls additionally return `error` and never write project files.
- HTTP endpoint: `POST /api/graph/extract` with `{"chapter_id": "ch-003"}`.

- [ ] **Step 1: Write failing validator and non-persistence tests**

Create `tests/test_extract.py` with concrete schema cases:

```python
import pytest

from storyos import llm_client
from storyos import project_store as ps
from storyos import graph_assistant


def test_validate_extract_accepts_empty_and_valid_candidates():
    llm_client.validate_extract({"facts": [], "relations": [], "threads": []})
    llm_client.validate_extract({
        "facts": [{"subject": "顾宁", "predicate": "伤势", "object": "左臂",
                   "source_span": "她捂住了左臂", "confidence": 0.9}],
        "relations": [{"from": "林昭", "to": "顾宁", "type": "怀疑",
                        "source_span": "林昭盯着她", "confidence": 0.6}],
        "threads": [{"name": "红线", "type": "thread",
                      "source_span": "桌上的红线动了一下", "confidence": None}],
    })


@pytest.mark.parametrize("bad", [
    {"facts": "not-a-list", "relations": [], "threads": []},
    {"facts": [{"subject": "顾宁"}], "relations": [], "threads": []},
    {"facts": [{"subject": "顾宁", "predicate": "伤势", "object": "左臂",
                 "source_span": "x", "confidence": 1.2}],
     "relations": [], "threads": []},
])
def test_validate_extract_rejects_invalid_candidates(bad):
    with pytest.raises(ValueError):
        llm_client.validate_extract(bad)


def test_demo_extraction_does_not_change_canon(tmp_path):
    root = tmp_path / "novel"
    ps.create_project(root, title="测试")
    ps.create_chapter(root, title="试探", pov="林昭")
    before = (root / "canon" / "relations.json").read_text(encoding="utf-8")
    result = graph_assistant.extract_candidates(root, chapter_id="ch-001")
    after = (root / "canon" / "relations.json").read_text(encoding="utf-8")
    assert result["demo"] is True
    assert result["ok"] is True
    assert result["proposals"] == {"facts": [], "relations": [], "threads": []}
    assert before == after
```

- [ ] **Step 2: Run the extract tests and verify they fail**

Run: `python3 -m pytest tests/test_extract.py -q`

Expected: FAIL because `validate_extract` and `graph_assistant` do not exist.

- [ ] **Step 3: Implement `validate_extract()`**

In `llm_client.py`, validate a top-level dict containing list values for `facts`, `relations`, and `threads`. Require `subject`, `predicate`, `object`, and non-empty `source_span` for facts; `from`, `to`, `type`, and non-empty `source_span` for relations; `name`, `type`, and non-empty `source_span` for threads. Allow optional `rationale`; accept missing or `None` confidence, otherwise require a number in the inclusive range 0..1.

- [ ] **Step 4: Implement `graph_assistant.extract_candidates()`**

Create a small module that reads the chapter, builds a bounded prompt containing the chapter id, POV, first 6000 characters of body, current active facts, current graph edges, and a short instruction to output only the validated JSON shape. Call `run_task("extract", system, user, llm_client.validate_extract)`. For demo mode, return the empty proposal shape. Catch `llm_client.LLMError` and return `ok: False` with a short error string. Normalize missing optional arrays to empty arrays and copy only schema-approved fields into the response. Do not call `add_fact`, `add_relation`, `_atomic_write_json`, or any other mutating function.

- [ ] **Step 5: Add the API route**

In `server.py`, import `graph_assistant`. In `do_POST`, add:

```python
elif self.path == "/api/graph/extract":
    self._json(graph_assistant.extract_candidates(
        project_root, chapter_id=body["chapter_id"]))
```

Let missing chapter ids and missing chapter files use the existing `ProjectError` JSON error path. Return extraction failures as a normal JSON result with `ok: false`, so the graph endpoint remains usable.

- [ ] **Step 6: Add mocked model-path tests**

Monkeypatch `llm_client.run_task` in `tests/test_extract.py` to return a valid relation proposal and assert `extract_candidates()` returns it while `canon/relations.json` remains unchanged. Add a second monkeypatch that raises `llm_client.LLMError` and assert `ok` is false with a non-empty `error`.

- [ ] **Step 7: Run backend tests and commit**

Run: `python3 -m pytest tests/test_graph.py tests/test_extract.py tests/test_auditor.py -q`

Expected: PASS with no canonical files changed by extraction.

```bash
git add storyos/llm_client.py storyos/graph_assistant.py server.py tests/test_extract.py
git commit -m "feat: add safe graph extraction preview"
```

### Task 3: Upgrade the graph panel and candidate review UI

**Files:**
- Modify: `web/index.html: graph controls and right-panel sections`
- Modify: `web/app.js: graph rendering, insights, extraction, and safe text rendering`
- Modify: `web/style.css: graph panel, insights, candidate states, reduced motion`

**Interfaces:**
- Consumes: extended `/api/graph` response and `/api/graph/extract` response from Tasks 1 and 2.
- Produces: persistent graph controls, readable node details, clickable insight focus, non-blocking candidate review and explicit canon confirmation.

- [ ] **Step 1: Add stable DOM targets**

In `web/index.html`, extend `#graph-controls` with `#graph-hops`, a `#graph-types` group containing five checkbox inputs with values matching `character`, `location`, `item`, `event`, and `thread`, and keep `#btn-graph`. Add `#graph-summary`, a `#graph-insights` list under a new “本章关系洞察” title, `#btn-extract`, and `#graph-proposals` below the insights. Add `role="img"` and a dynamic `aria-label` target to the SVG. Keep the existing continuity findings panel below this graph-specific content.

- [ ] **Step 2: Add failing browser-facing assertions in a small DOM test fixture**

Because the project has no JS test runner, add a deterministic acceptance check in `scripts/acceptance.py` after the existing graph request: assert `stats.node_count`, `stats.edge_count`, `changes`, and `insights` are present; then call `/api/graph/extract` and assert the demo response is `ok` and contains the three proposal lists. Keep the original 13 acceptance checks intact.

- [ ] **Step 3: Implement query state and render the extended response**

In `web/app.js`, maintain selected graph types in a `Set`, read chapter/focus/hops/types in `refreshGraph()`, and request:

```javascript
const params = new URLSearchParams({ chapter, focus });
params.set("hops", hops);
if (types.size) params.set("types", [...types].join(","));
const graph = await api(`/api/graph?${params}`);
renderGraph(graph);
renderGraphSummary(graph.stats);
renderInsights(graph.insights, graph);
```

Update SVG rendering to use `degree` for a small radius adjustment, `evidence_count` for stroke width, and an outer ring for `is_mentioned`. Preserve stable focus-centred positions, add keyboard activation for nodes, and set SVG `aria-label` from graph stats. Keep ended relations in the changes/insights area instead of drawing them as current edges.

- [ ] **Step 4: Implement text-safe node details, insights, and proposals**

Add DOM helpers that create elements and assign user/model strings through `textContent`. Replace affected graph `innerHTML` use. Render node details with definition, aliases, mention count, degree, last-seen chapter, and source references. Render at most five insights in warning-first order; clicking an insight with a matching ref sets the focus to the referenced node. Render extraction candidates with kind, source span, rationale, and confidence. For relation candidates, enable “加入正典” only when both entities already exist, then call `/api/canon/relation` with the proposal fields and `source_ref: currentChapterId`; for facts, call `/api/canon/fact` with `status: "proposed"` and `valid_from` equal to the selected chapter. Remove or disable each candidate only after its request succeeds. Threads remain display-only.

- [ ] **Step 5: Implement loading, demo, failure, and reduced-motion states**

Disable graph refresh and extraction buttons while their request is active, show a local loading label, and restore controls in `finally`. Show “演示模式，未配置模型” for demo extraction, “候选提取失败，图谱仍可用” for `ok: false`, and “当前关系没有明显变化” when insights are empty. Add `@media (prefers-reduced-motion: reduce)` to remove graph/card transitions. Keep copy concise and use verb-plus-object button labels.

- [ ] **Step 6: Remove the detected side-stripe accent and refine panel styles**

Replace `.finding` and severity-specific `border-left` rules with a complete border plus severity badge/background treatment. Add compact summary, insight, source, and proposal styles without large shadows or oversized radii. Keep the existing dark writing-desk palette and avoid turning the right panel into a saturated dashboard.

- [ ] **Step 7: Run the acceptance script and commit the UI slice**

Run: `python3 -m pytest tests/ -q` and, with a fresh server/project, `python3 scripts/acceptance.py http://127.0.0.1:8767`.

Expected: all unit tests pass and the acceptance script reports the original 13 checks plus the new graph stats, insight, and extraction checks as PASS.

```bash
git add web/index.html web/app.js web/style.css scripts/acceptance.py
git commit -m "feat: add smart graph panel interactions"
```

### Task 4: Verify the full writing loop and visual quality

**Files:**
- Modify: `README.md: progress and verification notes if needed`
- Inspect: `PRODUCT.md`, `docs/superpowers/specs/2026-09-03-smart-relationship-graph-design.md`
- Inspect: `web/index.html`, `web/app.js`, `web/style.css`, `storyos/story_index.py`, `storyos/graph_assistant.py`

**Interfaces:**
- Consumes: all completed graph, extraction, API, and UI behavior from Tasks 1 to 3.
- Produces: verified test output, browser-visible evidence, and a concise delivery note.

- [ ] **Step 1: Start a fresh local server with a disposable project**

Run: `python3 server.py --project /tmp/storyos-lite-smart-graph --port 8767`

Use the existing acceptance script to populate the project and confirm the server responds to `/api/state`, `/api/graph`, and `/api/graph/extract`.

- [ ] **Step 2: Run the complete automated verification**

Run: `python3 -m pytest tests/ -q && python3 scripts/acceptance.py http://127.0.0.1:8767`

Expected: pytest reports all tests passed; acceptance reports every original and new item as PASS.

- [ ] **Step 3: Inspect the rendered browser surface**

Open `http://127.0.0.1:8767`, select a chapter, verify the right panel shows the graph, stats, insight list, node details, type filters, and extraction state. Click a node, set a focus, change hops, toggle a type, and confirm that the graph updates without losing the selected chapter. Verify a candidate confirmation changes only the explicitly selected canonical record.

- [ ] **Step 4: Check accessibility and responsive failure states**

Verify graph controls have visible labels, node keyboard activation works, color is supplemented by text/border treatment, focus indicators remain visible, empty graph and empty insight states teach the next action, and reduced-motion mode removes transitions. Check the right panel at a narrow viewport for horizontal overflow.

- [ ] **Step 5: Run final diff and status checks**

Run: `git diff --check && git status --short && git log -4 --oneline`

Expected: no whitespace errors, only intended project files changed, and the graph feature commits are visible in the recent history.

- [ ] **Step 6: Commit documentation updates only if required**

If the actual verification command or progress list differs from the README, update only the relevant verification text and commit:

```bash
git add README.md
git commit -m "docs: record smart graph verification"
```
