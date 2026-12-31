"""The actual prose revision, not the plot or a staged continuation, drives handoff."""

import pytest

from backend.story_continuity_service import ChapterSettlementService, compute_body_hash
from test_plot_draft_candidate import plotted as plotted
from test_story_chapter_settlements import _make_store_with_chapters


@pytest.mark.parametrize("as_candidate", [False, True])
def test_only_confirmed_application_records_settlement_for_whole_chapter(plotted, monkeypatch, as_candidate):
    host, plots, graph, script, docs, narrative = plotted
    cid = graph["chapter_id"]
    service = ChapterSettlementService(plots.store, notes_root=docs.notes_root)
    args = ("alpha", graph["session_id"], graph["artifact_id"])
    old = service.save_author_settlement(cid, {"actual_exit_state": {"location": "旧渡口"}})
    monkeypatch.setattr(
        "backend.story_continuity_service.call_configured_model_text",
        lambda *a, **kw: pytest.fail("applying a draft must not call a model"),
    )
    assert host.preview_artifact_apply(*args, artifact_version=1)["status"] == "ready"
    if as_candidate:
        candidate = host.stage_artifact_draft(*args, artifact_version=1)
        assert service.list_settlements(cid) == [old]
        narrative.apply_draft(candidate["id"], adapter=docs)
    else:
        assert service.list_settlements(cid) == [old]
        assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["status"] == "applied"
        assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["replayed"]
    current = docs.get(cid)
    pending = [s for s in service.list_settlements(cid) if s["status"] == "pending"]
    assert len(pending) == 1
    assert pending[0]["chapter_revision_id"] == current["current_revision_id"] != old["chapter_revision_id"]
    assert pending[0]["based_on_content_hash"] == compute_body_hash("渡船靠岸。\n\n她看到了船册。")
    assert pending[0]["freshness"]["state"] == "fresh" and pending[0]["payload"] == {}
    assert service.get_effective_settlement(cid)["freshness"]["state"] == "stale"
    assert plots.get(graph["id"])["status"] == "applied"
    assert len(script.calls) == 1


def test_crash_between_document_commit_and_ack_keeps_one_pending_marker(plotted, monkeypatch):
    host, plots, graph, _, docs, _ = plotted
    cid = graph["chapter_id"]
    service = ChapterSettlementService(plots.store, notes_root=docs.notes_root)
    args = ("alpha", graph["session_id"], graph["artifact_id"])

    def interrupted(*args, **kwargs):
        raise RuntimeError("lost acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(host._store("alpha"), "mark_artifact_applied", interrupted)
        with pytest.raises(RuntimeError, match="lost acknowledgement"):
            host.apply_artifact(*args, artifact_version=1, request_id="apply")
    markers = service.list_settlements(cid)
    assert len(markers) == 1 and markers[0]["status"] == "pending"
    written = docs.get(cid)
    assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["replayed"]
    assert docs.get(cid)["current_revision_id"] == written["current_revision_id"]
    assert service.list_settlements(cid) == markers


def test_pending_failure_does_not_repeat_prose_write_and_retry_can_repair(plotted, monkeypatch):
    host, plots, graph, _, docs, _ = plotted
    cid = graph["chapter_id"]
    service = ChapterSettlementService(plots.store, notes_root=docs.notes_root)
    args = ("alpha", graph["session_id"], graph["artifact_id"])

    def blocked(*args, **kwargs):
        raise RuntimeError("settlement unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(ChapterSettlementService, "record_pending_settlement", blocked)
        assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["status"] == "applied"
    assert not service.list_settlements(cid)
    written = docs.get(cid)
    assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["replayed"]
    assert len(service.list_settlements(cid)) == 1
    service.save_author_settlement(cid, {"actual_exit_state": {"hook": "船册上有她的名字"}})
    assert host.apply_artifact(*args, artifact_version=1, request_id="apply")["replayed"]
    assert service.get_latest_settlement(cid)["status"] == "author_edited"
    assert docs.get(cid)["current_revision_id"] == written["current_revision_id"]


def test_long_chapter_settlement_includes_actual_ending_within_budget(tmp_path, monkeypatch):
    store, (chapter,) = _make_store_with_chapters(tmp_path, count=1)
    body = "开篇上船。" + "波" * 20_000 + "抵达南港，发现假船票。"
    (tmp_path / chapter["note_path"]).write_text(body, encoding="utf-8")
    prompts = []

    def record(*args, user_prompt, **kwargs):
        prompts.append(user_prompt)
        return {"text": '{"actual_exit_state":{"location":"南港"}}'}

    monkeypatch.setattr("backend.story_continuity_service.call_configured_model_text", record)
    row = ChapterSettlementService(store, notes_root=tmp_path).run_chapter_settlement(chapter["id"])
    excerpt = prompts[0].split("正文内容：\n", 1)[1]
    assert excerpt.startswith("开篇上船。") and excerpt.endswith("抵达南港，发现假船票。")
    assert "省略" in excerpt and len(excerpt) <= 14_000
    assert row["based_on_content_hash"] == compute_body_hash(body)


def test_settlement_hash_is_of_prompt_source_even_if_body_changes_during_review(tmp_path, monkeypatch):
    store, (chapter,) = _make_store_with_chapters(tmp_path, count=1)
    service = ChapterSettlementService(store, notes_root=tmp_path)
    original = "渡船刚刚靠岸。\n"
    reads = iter([original, "她决定留在船上。"])
    monkeypatch.setattr(service, "_read_body", lambda _: next(reads, "她决定留在船上。"))

    def record(*args, user_prompt, **kwargs):
        assert original.strip() in user_prompt
        return {"text": '{"actual_exit_state":{"location":"码头"}}'}

    monkeypatch.setattr("backend.story_continuity_service.call_configured_model_text", record)
    row = service.run_chapter_settlement(chapter["id"])
    assert row["based_on_content_hash"] == compute_body_hash(original)
    assert row["freshness"]["state"] == "stale"
    assert service.get_effective_settlement(chapter["id"])["freshness"]["state"] == "stale"
