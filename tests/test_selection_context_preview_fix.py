"""Regression tests for selection context-preview HTTP 413 and Agentic RAG blocking fixes."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend import story_rag
from backend.agent_service import AgentService
from backend.agent_store import AgentPayloadTooLarge
from backend.story_state import StoryStateStore


def _make_fixture(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    chapter_text = "夜色压在旧港口的石阶上，巡灯人提着风灯穿过浓雾。" * 40
    (notes / "chapter1.md").write_text(chapter_text, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="novel")
    person = story.create_entity(kind="character", name="巡灯人")
    chapter = story.create_chapter(
        note_path="chapter1.md",
        title="第一章 雾港",
        status="drafting",
        pov_entity_id=person["id"],
    )
    fact = story.create_fact(
        subject_entity_id=person["id"],
        predicate="禁忌",
        object_value="午夜后不可熄灯",
        status="active",
    )
    story.record_cognition(person["id"], record_type="fact", record_id=fact["id"], stance="knows")
    service = AgentService(lambda _project_id: story, lambda _project_id: notes)
    session = service.create_session("novel", chapter_id=chapter["id"])
    return story, notes, service, session, chapter, fact


def _large_chinese_bundle(
    *,
    project_id: str,
    chapter_id: str,
    fact_id: str,
    preparation_id: str,
    fingerprint: str,
    target_model_input_chars: int = 55_000,
    manifest_entries: int = 60,
) -> dict:
    # ~3 bytes per Chinese char -> 55k chars is ~165 KiB just for model_input.
    chinese_chunk = "海雾漫过石堤，灯塔里的铜铃轻响了一声，旧纸页被潮气打湿。"
    model_input = (chinese_chunk * ((target_model_input_chars // len(chinese_chunk)) + 1))[
        :target_model_input_chars
    ]
    manifest = [
        {
            "source_id": f"fact:{fact_id}" if i == 0 else f"note:entry-{i}.md",
            "type": "fact" if i == 0 else "note",
            "label": f"设定条目 {i}：港湾旧约与潮汐记录",
            "path": "" if i == 0 else "chapter1.md",
            "locator": f"section-{i}",
            "excerpt": ("旧港区守夜人的记录提及风灯火芯必须浸过鲸油。" * 25),
            "content_fingerprint": f"fp-{i:04d}",
            "revision_id": "",
            "project_id": project_id,
            "selected": i == 0,
            "priority": i,
            "included_chars": 120 if i == 0 else 0,
            "included_tokens": 60 if i == 0 else 0,
            "omitted_reason": "" if i == 0 else "budget",
        }
        for i in range(manifest_entries)
    ]
    visible_sources = [
        {
            "source_id": row["source_id"],
            "type": row["type"],
            "label": row["label"],
            "path": row["path"],
            "locator": row["locator"],
            "excerpt": row["excerpt"],
            "content_fingerprint": row["content_fingerprint"],
            "revision_id": row.get("revision_id", ""),
            "project_id": row["project_id"],
        }
        for row in manifest
    ]
    memory_snapshot = {
        "project_id": project_id,
        "scope_fingerprint": "scope-fp",
        "fingerprint": "mem-fp",
        "items": [{"id": f"mem-{i}", "text": "巡灯人习惯在三更检查灯油。" * 8} for i in range(20)],
        "budget": {"included_tokens": 400},
    }
    return {
        "project_id": project_id,
        "chapter_id": chapter_id,
        "scene": "chapter_generation",
        "scope": "author",
        "agent_preparation_id": preparation_id,
        "fingerprint": fingerprint,
        "model_input": model_input,
        "manifest": manifest,
        "visible_sources": visible_sources,
        "agent_memory_snapshot": memory_snapshot,
        "_agent_memory_snapshot": memory_snapshot,
        "project_summary": {"notes": [{"path": f"notes/{i}.md", "summary": "设定摘要" * 60} for i in range(80)]},
        "retrieval": {"trace": "检索轨迹" * 2000},
        "retrieval_index": {"chunks": ["索引分片" * 100 for _ in range(80)]},
        "reranker": {"scores": [{"id": i, "reason": "重排说明" * 20} for i in range(80)]},
        "budget": {"max_chars": 50_000, "used_chars": len(model_input)},
        "context_char_budget": 50_000,
        "context_token_budget": 16_000,
    }


def test_large_chinese_context_preparation_compacts_hydrates_and_validates(tmp_path):
    story, notes, service, session, chapter, fact = _make_fixture(tmp_path)
    store = service._store("novel")
    raw_bundle = _large_chinese_bundle(
        project_id="novel",
        chapter_id=chapter["id"],
        fact_id=fact["id"],
        preparation_id="agentprep_large_chinese",
        fingerprint="fp_large_chinese",
    )
    raw_bytes = len(
        json.dumps(raw_bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    assert raw_bytes > 300 * 1024, f"expected raw bundle > 300 KiB, got {raw_bytes}"

    context = {
        "scene": "chapter_generation",
        "query": "润色这段港口夜雾描写",
        "source_ids": [f"fact:{fact['id']}"],
        "excluded_source_ids": [],
        "scope": "author",
        "story_position_id": None,
        "reader_position_id": None,
    }
    normalized, _policy = service._context_with_task_policy(
        story,
        session,
        context,
        workflow="",
        target={"chapter_id": chapter["id"]},
        legacy=True,
    )
    deps_before = service._context_dependencies_for(
        "novel", session["id"], story, notes, normalized, raw_bundle
    )
    from backend.agent_service import _context_preparation_input_fingerprint

    input_fingerprint = _context_preparation_input_fingerprint(
        "novel", session["id"], normalized, context_window=None, max_output_tokens=None
    )

    store.save_context_preparation(
        session["id"],
        preparation_id=raw_bundle["agent_preparation_id"],
        fingerprint=raw_bundle["fingerprint"],
        input_fingerprint=input_fingerprint,
        source_generation=deps_before.get("source_generation"),
        memory_revision=int(deps_before.get("memory_revision") or 0),
        bundle=raw_bundle,
        dependencies=deps_before,
    )

    # Confirm compacted SQLite payload stripped duplicates and diagnostic-only blobs.
    with store._connect() as connection:
        row = connection.execute(
            "SELECT bundle_json FROM agent_v2_context_preparations WHERE project_id = ? AND session_id = ? AND preparation_id = ?",
            ("novel", session["id"], raw_bundle["agent_preparation_id"]),
        ).fetchone()
    assert row is not None
    stored_raw = json.loads(row["bundle_json"])
    for dropped in (
        "visible_sources",
        "_agent_memory_snapshot",
        "project_summary",
        "retrieval",
        "retrieval_index",
        "reranker",
    ):
        assert dropped not in stored_raw, f"expected {dropped!r} to be stripped before persistence"
    stored_bytes = len(row["bundle_json"].encode("utf-8"))
    assert stored_bytes < raw_bytes

    # Hydrated read must restore visible_sources and _agent_memory_snapshot identically.
    loaded = store.get_context_preparation(session["id"], raw_bundle["agent_preparation_id"])
    assert loaded is not None
    hydrated = loaded["bundle"]
    assert hydrated["visible_sources"] == raw_bundle["visible_sources"]
    assert hydrated["_agent_memory_snapshot"] == raw_bundle["agent_memory_snapshot"]

    deps_after = service._context_dependencies_for(
        "novel", session["id"], story, notes, normalized, hydrated
    )
    assert json.dumps(deps_after, ensure_ascii=False, sort_keys=True) == json.dumps(
        deps_before, ensure_ascii=False, sort_keys=True
    )

    validated = service.validate_context_preparation(
        "novel",
        session_id=session["id"],
        context=normalized,
        preparation_id=raw_bundle["agent_preparation_id"],
        fingerprint=raw_bundle["fingerprint"],
        context_window=None,
        max_output_tokens=None,
    )
    assert validated["visible_sources"] == raw_bundle["visible_sources"]
    assert validated["_agent_memory_snapshot"] == raw_bundle["agent_memory_snapshot"]


def test_context_preparation_still_rejects_bundle_over_2_mib_after_compaction(tmp_path):
    _story, _notes, service, session, chapter, fact = _make_fixture(tmp_path)
    store = service._store("novel")
    oversized = _large_chinese_bundle(
        project_id="novel",
        chapter_id=chapter["id"],
        fact_id=fact["id"],
        preparation_id="agentprep_oversized",
        fingerprint="fp_oversized",
        target_model_input_chars=800_000,  # ~2.4 MiB UTF-8 Chinese chars even after compaction
        manifest_entries=5,
    )
    with pytest.raises(AgentPayloadTooLarge, match="2 MiB"):
        store.save_context_preparation(
            session["id"],
            preparation_id=oversized["agent_preparation_id"],
            fingerprint=oversized["fingerprint"],
            input_fingerprint="input-fp",
            source_generation=None,
            memory_revision=0,
            bundle=oversized,
            dependencies={},
        )


def test_preview_context_skips_agentic_rag_expand_and_submits_cleanly(tmp_path, monkeypatch):
    _story, _notes, service, session, chapter, fact = _make_fixture(tmp_path)

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("_agentic_rag_expand must not be called during preview_context")

    monkeypatch.setattr(story_rag, "_agentic_rag_expand", fail_if_called)

    context = {
        "scene": "chapter_generation",
        "query": "把选中段落改写得更有压迫感",
        "chapter_id": chapter["id"],
        "selection": {
            "text": "夜色压在旧港口的石阶上，巡灯人提着风灯穿过浓雾。",
            "revision_id": chapter["current_revision_id"],
        },
        "source_ids": [f"fact:{fact['id']}"],
        "excluded_source_ids": [],
        "scope": "author",
        "story_position_id": None,
        "reader_position_id": None,
    }
    preview = service.preview_context("novel", session["id"], context=context)
    assert preview["status"] == "ready"
    assert preview["preparation_id"]
    assert preview["fingerprint"]

    validated = service.validate_context_preparation(
        "novel",
        session_id=session["id"],
        context=context,
        preparation_id=preview["preparation_id"],
        fingerprint=preview["fingerprint"],
        context_window=None,
        max_output_tokens=None,
    )
    assert validated["agent_preparation_id"] == preview["preparation_id"]

    submit_context = dict(context)
    submit_context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )
    service._schedule_turn = lambda *_args, **_kwargs: None
    submission = asyncio.run(
        service.submit_message(
            "novel",
            session["id"],
            request_id="selection-preview-submit",
            content=context["query"],
            context=submit_context,
        )
    )
    assert submission.created is True


def test_retrieve_story_context_allow_agentic_rag_flag(tmp_path, monkeypatch):
    story, notes, _service, _session, _chapter, _fact = _make_fixture(tmp_path)
    calls: list[str] = []

    def fake_expand(_notes_root, _store, query, *, notes, graph_results, story_results, limit, **_kwargs):
        calls.append(query)
        return {
            "results": notes[:limit],
            "graph_results": graph_results,
            "story_results": story_results[:limit],
            "trace": {"status": "ran", "rounds": 1, "fallback": False},
        }

    monkeypatch.setattr(story_rag, "_agentic_rag_expand", fake_expand)

    skipped = story_rag.retrieve_story_context(notes, story, "风灯", allow_agentic_rag=False)
    assert calls == []
    expected_trace = {
        "enabled": False,
        "status": "skipped",
        "reason": "interactive_preview",
        "fallback": False,
        "rounds": 0,
    }
    assert skipped["agentic_rag"] == expected_trace
    assert skipped["trace"]["agentic_rag"] == expected_trace

    default = story_rag.retrieve_story_context(notes, story, "风灯")
    assert calls == ["风灯"]
    assert default["agentic_rag"]["status"] == "ran"
