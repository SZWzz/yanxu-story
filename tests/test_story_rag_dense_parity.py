"""密集检索臂的合同（SV04）：项目/来源/词元/最佳片段，以及 native 与回退的平价。

这一层要钉住的是「换了打分器但换了语义」这件事没有发生：

* 项目范围、允许来源、排除来源的**前置**过滤（不是先排序再删）、本地共同词元资格，
  以及一篇超长文档不会把一个固定片段上限当成召回上限；
* 命中片段的位置来自**真正获胜的那个 chunk**，并用当前正文哈希复核（不把新正文配旧向量）；
* policy=python / auto（无 native）都给出真实 trace，且 auto 装了 extra 时**必须**报 `sqlite-vec`
  —— 自动回退不算 native 验收。缺包时 native 专用用例 skip，`STORYIDE_REQUIRE_NATIVE=1` 时变失败。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

import backend.story_rag as story_rag
from backend.story_rag import _dense_search, retrieve_story_context
from backend.story_rag_index_contracts import notes_root_key
from backend.story_state import StoryStateStore

REPO = Path(__file__).resolve().parents[1]
REQUIRE_NATIVE = os.environ.get("STORYIDE_REQUIRE_NATIVE") == "1"

try:
    import sqlite_vec  # noqa: F401
    HAVE_NATIVE = True
except ImportError:
    HAVE_NATIVE = False


def _native_gate(*, available: bool | None = None, required: bool | None = None) -> None:
    available = HAVE_NATIVE if available is None else available
    required = REQUIRE_NATIVE if required is None else required
    if available:
        return
    if required:
        pytest.fail("sqlite-vec is required for this gate (STORYIDE_REQUIRE_NATIVE=1) but is not installed")
    pytest.skip("the sqlite-vec extra is not installed")


def _store(tmp_path, project_id="alpha"):
    return StoryStateStore(tmp_path / "vault", project_id=project_id)


def _write(root: Path, relative: str, content: str) -> Path:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _paths(items):
    return [str(item.get("path") or "") for item in items]


def _assert_topk_parity(left, right, tolerance=1e-5):
    """Same per-path score within tolerance; non-near ties must not reorder."""

    assert len(left) == len(right), (left, right)
    assert {item["path"] for item in left} == {item["path"] for item in right}, (left, right)
    right_by_path = {item["path"]: item for item in right}
    rank_right = {item["path"]: index for index, item in enumerate(right)}
    for index, first in enumerate(left):
        second = right_by_path[first["path"]]
        assert first["dense_score"] == pytest.approx(second["dense_score"], abs=tolerance), (first, second)
        if index:
            previous_path = left[index - 1]["path"]
            previous_score = float(left[index - 1]["dense_score"])
            if abs(previous_score - float(first["dense_score"])) > tolerance:
                assert rank_right[previous_path] < rank_right[first["path"]], (
                    "非近似并列的两篇在 native 与回退之间换了序",
                    _paths(left), _paths(right),
                )


def test_the_parity_comparison_allows_near_ties_but_not_real_differences():
    near_left = [{"path": "a", "dense_score": 0.5}, {"path": "b", "dense_score": 0.5 - 4e-6}]
    near_swapped = [{"path": "b", "dense_score": 0.5 - 4e-6}, {"path": "a", "dense_score": 0.5}]
    _assert_topk_parity(near_left, near_swapped)

    strong = {"path": "a", "dense_score": 0.9}
    weak = {"path": "b", "dense_score": 0.5}
    _assert_topk_parity([strong, weak], [strong, weak])
    with pytest.raises(AssertionError):
        _assert_topk_parity([strong, weak], [{"path": "b", "dense_score": 0.6}, strong])


def test_notes_root_key_is_stable_and_carries_no_machine_path():
    one = notes_root_key(REPO)
    two = notes_root_key(REPO / ".")
    assert one == two and len(one) == 64
    assert str(REPO) not in one and "coding" not in one


@pytest.mark.parametrize("policy", ["python", "auto"])
def test_dense_keeps_local_zero_overlap_rule(tmp_path, monkeypatch, policy):
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", policy)
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "forest.md").write_text("山林与古树的故事", encoding="utf-8")
    store = _store(tmp_path)
    dense, trace, index = _dense_search(notes, store, "spaceship", limit=10)
    assert trace["status"] == "succeeded"
    assert trace["provider"] == "builtin-local"
    assert dense == []
    assert trace["backend"] in {"python", "sqlite-vec"}
    assert index["phase"] == "ready"


def test_a_dense_hit_never_crosses_projects(tmp_path):
    notes_a = tmp_path / "a"
    notes_b = tmp_path / "b"
    _write(notes_a, "same.md", "阿尔法灯塔的红灯规则。")
    _write(notes_b, "same.md", "贝塔灯塔的绿灯规则。")
    store_a = _store(tmp_path, "alpha")
    store_b = _store(tmp_path, "beta")

    dense_a, _, _ = _dense_search(notes_a, store_a, "灯塔规则", limit=10)
    dense_b, _, _ = _dense_search(notes_b, store_b, "灯塔规则", limit=10)

    assert _paths(dense_a) == ["same.md"] and _paths(dense_b) == ["same.md"]
    assert "红灯" in dense_a[0]["snippet"], dense_a[0]
    assert "绿灯" in dense_b[0]["snippet"], dense_b[0]


def test_an_excluded_source_is_filtered_before_ranking_and_counted(tmp_path):
    notes = tmp_path / "notes"
    _write(notes, "keep/a.md", "灯塔指引。")
    _write(notes, "secret/b.md", "灯塔潮汐灯火。")
    store = _store(tmp_path)

    control, _, _ = _dense_search(notes, store, "灯塔潮汐", limit=10)
    assert _paths(control)[0] == "secret/b.md", "对照：这一篇本来是排第一的"

    counter: dict[str, int] = {}
    dense, _, _ = _dense_search(
        notes, store, "灯塔潮汐", limit=10, exclude_paths=[notes / "secret"], excluded_counter=counter
    )
    assert _paths(dense) == ["keep/a.md"]
    assert counter == {"project_text_chunks": 1}, f"挡下的名额要留痕（不留名字）：{counter}"


def test_the_allowlist_scales_past_the_database_parameter_limit(tmp_path):
    notes = tmp_path / "notes"
    _write(notes, "target.md", "独特灯塔锚点。")
    for index in range(1100):
        _write(notes, f"bulk/{index:04d}.md", f"灯塔材料 {index}。")
    store = _store(tmp_path)
    # 1101 篇不在一次查询的 inline 预算里：显式 full 一次建齐，再量暖查询的允许集。
    story_rag.ensure_rag_index(notes, store, full=True)

    dense, trace, _ = _dense_search(notes, store, "独特灯塔锚点", limit=5)
    assert trace["status"] == "succeeded"
    assert trace["deep_reconciled"] is False, "显式 full 之后这一趟不必再读全部正文"
    assert _paths(dense)[0] == "target.md", _paths(dense)


def test_a_huge_document_does_not_hide_the_second_document(tmp_path):
    notes = tmp_path / "notes"
    _write(notes, "huge.md", "灯塔潮汐灯火。\n" * 20000)
    _write(notes, "tiny.md", "灯塔指引归航。")
    store = _store(tmp_path)
    story_rag.ensure_rag_index(notes, store, full=True)  # 超长文档超出 inline 预算，走显式 full

    dense, _, _ = _dense_search(notes, store, "灯塔潮汐灯火", limit=2)
    assert _paths(dense) == ["huge.md", "tiny.md"], (
        "第二篇被挤掉说明候选被固定片段上限截断了：那不是召回，是丢材料"
    )


def test_the_winning_chunk_is_reported_and_the_snippet_matches_it(tmp_path):
    notes = tmp_path / "notes"
    body = ("甲" * 2400) + "灯塔潮汐灯火" + ("乙" * 3000)
    _write(notes, "chapter.md", body)
    store = _store(tmp_path)

    dense, _, _ = _dense_search(notes, store, "灯塔潮汐灯火", limit=5)
    item = dense[0]
    assert item["path"] == "chapter.md"
    assert item["chunk_index"] == 2, item
    assert item["chunk_start"] == 2 * (1200 - 120), item
    assert "灯塔潮汐灯火" in item["snippet"]
    assert body[item["snippet_start"] : item["snippet_end"]] == item["snippet"]


def test_a_hit_whose_file_changed_after_staging_is_not_returned(tmp_path, monkeypatch):
    """快照之后正文又变了：宁可不答，也不拿旧向量配新原文。"""

    notes = tmp_path / "notes"
    _write(notes, "chapter.md", "灯塔熄了一刻，甲板上只剩风声。")
    store = _store(tmp_path)

    first, _, frozen_index = _dense_search(notes, store, "灯塔", limit=5)
    assert _paths(first) == ["chapter.md"]

    # 冻结索引（模拟"这一趟没重建"），再改盘：查询侧的哈希复核必须是第二条防线。
    monkeypatch.setattr(story_rag, "ensure_rag_index", lambda notes_root, inner_store, **kwargs: frozen_index)
    (notes / "chapter.md").write_text("信标整夜没灭，甲板上只剩风声。", encoding="utf-8")

    stale, trace, _ = _dense_search(notes, store, "灯塔", limit=5)
    assert trace["status"] == "succeeded"
    assert stale == [], f"旧向量配上了已经变掉的正文：{stale}"
def test_a_remote_semantic_hit_without_a_literal_overlap_is_kept(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    _write(notes, "sync.md", "飞船没有字面重合的语义段落。")
    _write(notes, "noise.md", "无关的账目材料。")
    store = _store(tmp_path)
    from backend.story_rag import update_embedding_settings

    update_embedding_settings(
        store,
        provider="openai-compatible",
        base_url="https://embed.example/v1",
        model="stub-embed",
        api_key="sk-test-not-a-real-key",
    )
    mapped = {
        "星舰与坐标": (1.0, 0.0, 0.0, 0.0),
        "飞船没有字面重合的语义段落。": (1.0, 0.0, 0.0, 0.0),
        "无关的账目材料。": (0.0, 1.0, 0.0, 0.0),
    }

    def fake_remote(inner_store, texts):
        return [mapped.get(str(text), (0.0, 0.0, 1.0, 0.0)) for text in texts]

    monkeypatch.setattr(story_rag, "_remote_embeddings", fake_remote)
    dense, trace, index = _dense_search(notes, store, "星舰与坐标", limit=10)

    assert _paths(dense)[0] == "sync.md", "远端语义向量不该被本地字面重合条件挡住"
    assert trace["provider"] == "openai-compatible"
    assert index["dimensions"] == 4


def test_a_forced_python_policy_never_reports_native(tmp_path, monkeypatch):
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "python")
    notes = tmp_path / "notes"
    _write(notes, "a.md", "灯塔规则。")
    store = _store(tmp_path)
    _, trace, _ = _dense_search(notes, store, "灯塔", limit=5)
    assert trace["backend"] == "python" and trace["backend_reason"] == "policy-python"


def test_auto_reports_native_only_when_the_extra_is_installed(tmp_path, monkeypatch):
    monkeypatch.delenv("STORYIDE_RAG_BACKEND", raising=False)
    notes = tmp_path / "notes"
    _write(notes, "a.md", "灯塔规则。")
    store = _store(tmp_path)
    _, trace, _ = _dense_search(notes, store, "灯塔", limit=5)
    if not HAVE_NATIVE:
        assert trace["backend"] == "python" and trace["backend_reason"], trace
        _native_gate(available=False, required=REQUIRE_NATIVE)
        return
    assert trace["backend"] == "sqlite-vec" and trace["backend_reason"] is None, trace


def test_real_native_and_python_agree_on_the_top_documents(tmp_path, monkeypatch):
    _native_gate()
    notes = tmp_path / "notes"
    for index in range(12):
        _write(notes, f"doc-{index:02d}.md", f"灯塔潮汐灯火材料 {index} 潮汐灯火。")
    _write(notes, "unique.md", "灯塔潮汐灯火独有的锚点词。")
    store = _store(tmp_path)
    # 13 篇超过一次查询的 inline 预算：先用显式 full 建齐，这一条量的是两种打分器的一致性。
    story_rag.ensure_rag_index(notes, store, full=True)

    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "python")
    python_hits, python_trace, _ = _dense_search(notes, store, "灯塔潮汐灯火", limit=6)
    monkeypatch.delenv("STORYIDE_RAG_BACKEND", raising=False)
    native_hits, native_trace, _ = _dense_search(notes, store, "灯塔潮汐灯火", limit=6)

    assert python_trace["backend"] == "python"
    assert native_trace["backend"] == "sqlite-vec", "auto 必须真的用上 native，回退不算验收"
    assert native_trace["space_id"] == python_trace["space_id"]
    _assert_topk_parity(python_hits, native_hits)


def test_the_hybrid_context_keeps_the_justified_note(tmp_path):
    notes = tmp_path / "notes"
    _write(notes, "chapters/opening.md", "顾宁回到旧港。\n\n[[设定/灯塔.md]]")
    _write(notes, "设定/灯塔.md", "灯塔规则：潮汐改变时，灯火必须熄灭。")
    store = _store(tmp_path)

    context = retrieve_story_context(notes, store, "灯塔")
    assert context["retrieval_mode"] == "hybrid"
    assert "设定/灯塔.md" in [item["path"] for item in context["results"]]
    assert context["trace"]["dense"]["backend"] in {"python", "sqlite-vec"}
    assert context["index"]["chunk_count"] >= 2
