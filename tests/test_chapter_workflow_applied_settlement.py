"""The committed chapter revision is the source across author-approved write paths."""

import pytest

from backend.story_continuity_service import ChapterSettlementService, compute_body_hash
from backend.story_narrative import NarrativeError
from test_agent_artifacts_apply import _staged
from test_draft_apply_race import _staged_candidate


@pytest.fixture(autouse=True)
def no_generation(monkeypatch):
    monkeypatch.setattr(
        "backend.story_continuity_service.call_configured_model_text",
        lambda *args, **kwargs: pytest.fail("Applying prose must not run a settlement model."),
    )


def test_ordinary_revised_candidate_marks_only_accepted_version(tmp_path):
    store, adapter, chapter, narrative, candidate = _staged_candidate(tmp_path)
    cid = chapter["id"]
    service = ChapterSettlementService(store, notes_root=tmp_path)
    old = service.save_author_settlement(cid, {"actual_exit_state": {"location": "旧港"}})
    edited = narrative.update_candidate_content(
        candidate["id"], content="余安改道，船泊东港。", expected_content_hash=candidate["content_hash"],
        expected_revision_id=chapter["current_revision_id"],
    )
    with pytest.raises(NarrativeError):
        narrative.apply_draft(candidate["id"], adapter=adapter, expected_candidate_hash=candidate["content_hash"])
    assert service.list_settlements(cid) == [old]
    result = narrative.apply_draft(edited["id"], adapter=adapter, expected_candidate_hash=edited["content_hash"])
    marker = service.get_latest_settlement(cid)
    assert marker["status"] == "pending"
    assert marker["chapter_revision_id"] == result["chapter"]["current_revision_id"]
    assert marker["based_on_content_hash"] == compute_body_hash(edited["content"])
    assert service.get_effective_settlement(cid)["freshness"]["state"] == "stale"


@pytest.mark.parametrize("lose_ack", [True, False])
def test_ordinary_agent_chapter_marked_on_commit_and_replayed_once(tmp_path, monkeypatch, lose_ack):
    env = _staged(tmp_path, source_manifest={"source": "chapter"}, body="次日，船到东港。")
    store = env["documents"].store
    service = ChapterSettlementService(store, notes_root=tmp_path)
    chapter = store.create_chapter(
        note_path=env["path"], title="夜航", content_hash=env["fingerprint"], content="旧正文",
    )
    cid = chapter["id"]
    host = env["service"]
    args = ("alpha", env["session_id"], env["artifact_id"])
    kw = {"artifact_version": env["version"], "request_id": "ordinary"}
    assert host.preview_artifact_apply(*args, artifact_version=env["version"])["status"] == "ready"
    assert not service.list_settlements(cid)
    if lose_ack:
        with monkeypatch.context() as patch:
            def interrupted(*args, **kwargs):
                raise RuntimeError("lost acknowledgement")
            patch.setattr(env["store"], "mark_artifact_applied", interrupted)
            with pytest.raises(RuntimeError, match="lost acknowledgement"):
                host.apply_artifact(*args, **kw)
    else:
        assert host.apply_artifact(*args, **kw)["status"] == "applied"
    current = store.get_chapter(cid)
    markers = service.list_settlements(cid)
    assert len(markers) == 1 and markers[0]["status"] == "pending"
    assert markers[0]["chapter_revision_id"] == current["current_revision_id"]
    assert markers[0]["based_on_content_hash"] == compute_body_hash("旧正文\n\n" + env["body"])
    assert host.apply_artifact(*args, **kw)["replayed"]
    assert service.list_settlements(cid) == markers
    service.save_author_settlement(cid, {"actual_exit_state": {"location": "东港"}})
    assert host.apply_artifact(*args, **kw)["replayed"]
    assert service.get_latest_settlement(cid)["status"] == "author_edited"
    assert store.get_chapter(cid)["current_revision_id"] == current["current_revision_id"]
