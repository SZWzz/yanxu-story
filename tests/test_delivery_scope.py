"""Selected-chapter export blocks every relevant or indeterminate finding."""

import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


@pytest.fixture
def book(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    docs = ChapterDocumentAdapter(tmp_path, store)
    chapters = [
        docs.create(note_path=f"{n}.md", title=f"第{n}章", content=f"第{n}场雨。", status="completed")
        for n in (1, 2, 3)
    ]
    return NarrativeStore(store, notes_root=tmp_path), ReviewService(store, notes_root=tmp_path), chapters


def finding(review, chapter, *, report=None, source=None, rule="contract.required"):
    audit = review.create_audit(
        chapter_id=chapter["id"], chapter_revision_id=chapter["current_revision_id"], run_rules=False, report=report,
    )
    return review.add_finding(
        audit_id=audit["id"], rule_id=rule, severity="error", message="雨伞去向未交代", source=source,
    )


def test_outside_review_does_not_block_delivery_but_retains_its_report_and_chapter(book):
    delivery, review, (first, second, _) = book
    problem = finding(review, second)
    preview = delivery.preview_delivery(chapter_ids=[first["id"]])
    assert preview["status"] == "ready" and not preview["issues"]
    warning, = preview["preflight"]["warnings"]
    assert warning["outside_selection"] is True
    assert warning["audit_id"] == problem["audit_id"] and warning["finding_id"] == problem["id"]
    assert warning["chapter_id"] == second["id"] and warning["chapter_title"] == second["title"]
    artifact = delivery.create_delivery(chapter_ids=[first["id"]])
    assert artifact["chapter_order"] == [first["note_path"]]
    for chosen in (None, [], [second["id"]]):
        preview = delivery.preview_delivery(chapter_ids=chosen, allow_drafts=True)
        assert preview["status"] == "blocked" and preview["issues"][0]["chapter_id"] == second["id"]
        with pytest.raises(NarrativeError, match="preflight blocked"):
            delivery.create_delivery(chapter_ids=chosen, allow_drafts=True)


@pytest.mark.parametrize("scope", ["seam", "blind", "source"])
def test_compound_review_checks_both_sides_but_not_the_rest_of_the_book(book, scope):
    delivery, review, (first, second, third) = book
    options = {
        "seam": {"report": {"kind": "seam_review", "prev_chapter_id": first["id"]}, "rule": "seam.time_jump"},
        "blind": {"report": {"kind": "blind_reader", "window_chapter_ids": [first["id"], second["id"]]}},
        "source": {"source": {"prev_chapter_id": first["id"], "curr_chapter_id": second["id"]}},
    }
    problem = finding(review, second, **options[scope])
    for chapter in (first, second):
        preview = delivery.preview_delivery(chapter_ids=[chapter["id"]])
        issue, = preview["issues"]
        assert set(issue["chapter_ids"]) == {first["id"], second["id"]}
        assert issue["finding_id"] == problem["id"] and preview["status"] == "blocked"
    assert delivery.preview_delivery(chapter_ids=[third["id"]])["status"] == "ready"
    review.waive_finding(problem["id"], reason="有意留白")
    assert delivery.preview_delivery()["status"] == "ready"


def test_changed_seam_input_keeps_the_error_scoped_to_both_reviewed_chapters(book, tmp_path, monkeypatch):
    from backend import story_seam_review as seam

    delivery, review, (first, second, third) = book
    monkeypatch.setattr(seam, "call_configured_model_text", lambda *a, **kw: {
        "text": '{"findings":[{"rule_id":"seam.time_jump","severity":"error","message":"日期冲突"}]}',
    })
    result = seam.run_seam_review(delivery.store, tmp_path, chapter_id=second["id"], prev_chapter_id=first["id"])
    (tmp_path / first["note_path"]).write_text("前章改稿。", encoding="utf-8")
    assert review.get_audit(result["audit_id"])["freshness"]["reason"] == "seam_source_changed"
    for chapter in (first, second):
        assert delivery.preview_delivery(chapter_ids=[chapter["id"]])["status"] == "blocked"
    other = delivery.preview_delivery(chapter_ids=[third["id"]])
    assert other["status"] == "ready"
    warning, = other["preflight"]["warnings"]
    assert warning["outside_selection"] and set(warning["chapter_ids"]) == {first["id"], second["id"]}


@pytest.mark.parametrize(("source", "scope"), [
    ({"scope": "book"}, "book"),
    ({"scope": "unrecognized"}, "unknown"),
    ({"kind": "seam_review"}, "unknown"),
    ({"kind": "blind_reader", "window_chapter_ids": []}, "unknown"),
    ({"chapter_ids": ["other-project"]}, "unknown"),
    ({"chapter_ids": "bad shape"}, "unknown"),
])
def test_global_or_unverifiable_scope_is_explicit_and_never_bypassed(book, source, scope):
    delivery, review, (first, second, _) = book
    finding(review, second, source=source)
    preview = delivery.preview_delivery(chapter_ids=[first["id"]])
    assert preview["status"] == "blocked" and preview["issues"][0]["scope"] == scope
    assert "other-project" not in str(preview["issues"])
    with pytest.raises(NarrativeError, match="preflight blocked"):
        delivery.create_delivery(chapter_ids=[first["id"]])


def test_stale_candidates_and_unresolved_runs_keep_their_project_chapter_scope(book, tmp_path):
    delivery, _, (first, second, _) = book
    cid = second["id"]
    created = delivery.create_card_set(chapter_id=cid, count=3, seed=3)
    selected = delivery.select_card(created["card_set"]["id"], created["cards"][0]["id"])
    run = delivery.create_run(
        chapter_id=cid, kind="draft", card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
    )
    candidate = delivery.stage_draft_candidate(run["id"], content="雨夜停船。")
    with delivery.store._connect() as db:
        db.execute("UPDATE narrative_runs SET status='outcome_unknown' WHERE id=?", (run["id"],))
    ChapterDocumentAdapter(tmp_path, delivery.store).update(
        cid, content="船已启程。", content_supplied=True, expected_revision_id=second["current_revision_id"],
    )
    preview = delivery.preview_delivery(chapter_ids=[first["id"]])
    assert preview["status"] == "ready" and len(preview["preflight"]["warnings"]) == 2
    issues = delivery.preview_delivery(chapter_ids=[cid])["issues"]
    assert any(i.get("run_id") == run["id"] and i["chapter_id"] == cid for i in issues)
    assert any(i.get("candidate_id") == candidate["id"] and i["chapter_id"] == cid for i in issues)
