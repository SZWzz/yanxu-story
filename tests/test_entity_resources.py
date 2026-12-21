from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.context_builder import build_context
from backend.story_resource_repository import project_entity_resources, record_resource_delta
from backend.story_review import ReviewService, content_fingerprint
from backend.story_state import StoryStateError, StoryStateStore


def test_resource_ledger_projects_by_chapter_and_isolates_projects(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")

    shen = alpha.create_entity(kind="character", name="沈青")
    chapters = [
        alpha.create_chapter(note_path=f"chapters/ch{idx:02d}.md", title=f"第{idx}章", status="drafting")
        for idx in range(1, 9)
    ]

    record_resource_delta(
        alpha,
        entity_id=shen["id"],
        name="通行火漆令",
        category="consumable",
        unit="枚",
        chapter_id=chapters[4]["id"],  # Ch 5
        delta_type="set",
        value_after="1 枚",
        quantity_after=1,
        status_badge="holding",
        note="渡口库房领取",
    )
    record_resource_delta(
        alpha,
        entity_id=shen["id"],
        name="左肩箭伤",
        category="injury",
        chapter_id=chapters[5]["id"],  # Ch 6
        delta_type="state_change",
        value_after="未愈（影响发力）",
        status_badge="limited",
        note="城门突围中箭",
    )
    record_resource_delta(
        alpha,
        entity_id=shen["id"],
        name="通行火漆令",
        category="consumable",
        unit="枚",
        chapter_id=chapters[6]["id"],  # Ch 7
        delta_type="adjust",
        quantity_delta=-1,
        value_after="剩余 0 枚",
        note="已交予北门守卫",
    )

    at_ch6 = project_entity_resources(alpha, entity_id=shen["id"], up_to_chapter_id=chapters[5]["id"])
    items_6 = {item["name"]: item for item in at_ch6["items"]}
    assert items_6["通行火漆令"]["quantity_after"] == 1
    assert items_6["通行火漆令"]["status_badge"] == "holding"
    assert items_6["左肩箭伤"]["status_badge"] == "limited"

    at_ch7 = project_entity_resources(alpha, entity_id=shen["id"], up_to_chapter_id=chapters[6]["id"])
    items_7 = {item["name"]: item for item in at_ch7["items"]}
    assert items_7["通行火漆令"]["quantity_after"] == 0
    assert items_7["通行火漆令"]["status_badge"] == "depleted"

    with pytest.raises(StoryStateError):
        project_entity_resources(beta, entity_id=shen["id"])


def test_resource_changeset_requires_author_confirmation_and_flags_depleted_usage(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    notes_dir = tmp_path
    (notes_dir / "chapters").mkdir(parents=True, exist_ok=True)
    client = TestClient(main.app)
    store = main.get_story_store(None)

    shen = store.create_entity(kind="character", name="沈青")
    chapters = []
    for idx in range(1, 9):
        body = f"# 第{idx}章\n\n沈青正在赶路。\n"
        if idx == 8:
            body = "# 第8章\n\n第 22 段：沈青掏出怀中通行火漆令递给渡口守卫。\n"
        (notes_dir / "chapters" / f"ch{idx:02d}.md").write_text(body, encoding="utf-8")
        ch = store.create_chapter(
            note_path=f"chapters/ch{idx:02d}.md",
            title=f"第{idx}章",
            status="drafting",
            pov_entity_id=shen["id"],
        )
        ch = store.update_chapter(
            ch["id"],
            content_hash=content_fingerprint(body),
            content_length=len(body),
            content=body,
        )
        chapters.append(ch)

    # Confirm direct author delta on Ch 7
    unconfirmed = client.post(
        f"/api/story/entities/{shen['id']}/resources/deltas",
        json={
            "name": "通行火漆令",
            "category": "consumable",
            "chapter_id": chapters[6]["id"],
            "value_after": "剩余 0 枚",
            "quantity_after": 0,
            "status_badge": "depleted",
            "message": "第7章交出火漆令",
        },
    )
    assert unconfirmed.status_code == 400

    confirmed = client.post(
        f"/api/story/entities/{shen['id']}/resources/deltas",
        json={
            "confirm": True,
            "name": "通行火漆令",
            "category": "consumable",
            "chapter_id": chapters[6]["id"],
            "value_after": "剩余 0 枚",
            "quantity_after": 0,
            "status_badge": "depleted",
            "note": "第7章已交予北门守卫",
            "message": "第7章交出火漆令",
        },
    )
    assert confirmed.status_code == 200
    assert "story_commit" in confirmed.json()

    # Pre-write context for Ch 8 sees Ch 7 snapshot
    bundle = build_context(
        notes_dir,
        store,
        scene="chapter_generation",
        chapter_id=chapters[7]["id"],
        scope="author",
    )
    ledger_sources = [s for s in bundle["manifest"] if s["source_id"] == f"resource_ledger:{shen['id']}"]
    assert ledger_sources
    assert "通行火漆令" in ledger_sources[0]["excerpt"] or "已耗尽" in ledger_sources[0]["reason"]

    # Post-write review flags depleted item reuse in Ch 8
    audit = ReviewService(store, notes_root=notes_dir).create_audit(
        chapter_id=chapters[7]["id"],
        chapter_revision_id=chapters[7]["current_revision_id"],
        run_rules=True,
    )
    conflict_findings = [f for f in audit["findings"] if f["rule_id"] == "resource.depleted_item_used"]
    assert conflict_findings
    assert conflict_findings[0]["severity"] == "error"
    assert "通行火漆令" in conflict_findings[0]["message"]

    # Stage candidate resource delta via story_changeset (pending until author adopts)
    staged = client.post(
        "/api/story/changesets",
        headers={"Idempotency-Key": "res_prop_1"},
        json={
            "actions": [
                {
                    "action_id": "act_res_1",
                    "type": "record_resource_delta",
                    "entity_id": shen["id"],
                    "name": "库银银票",
                    "category": "asset",
                    "chapter_id": chapters[7]["id"],
                    "delta_type": "set",
                    "value_after": "120 两",
                    "quantity_after": 120,
                    "status_badge": "holding",
                    "evidence_paragraph": 2,
                    "note": "第8章抵押后余银",
                }
            ]
        },
    )
    assert staged.status_code == 200
    proposal_id = staged.json()["proposal_id"]

    # Before author confirmation, 库银银票 is NOT in Ch 8 canon ledger, but IS in pending_proposals
    before_confirm = client.get(f"/api/story/entities/{shen['id']}/resources?up_to_chapter_id={chapters[7]['id']}").json()
    assert not any(item["name"] == "库银银票" for item in before_confirm["items"])
    assert len(before_confirm["pending_proposals"]) == 1
    assert before_confirm["pending_proposals"][0]["proposal_id"] == proposal_id

    # Author confirms the proposal -> lands in canon + clears pending_proposals
    accepted = client.patch(
        f"/api/story/proposals/{proposal_id}",
        json={"status": "accepted"},
    )
    assert accepted.status_code == 200

    after_confirm = client.get(f"/api/story/entities/{shen['id']}/resources?up_to_chapter_id={chapters[7]['id']}").json()
    names = {item["name"]: item for item in after_confirm["items"]}
    assert names["库银银票"]["value_after"] == "120 两"
    assert after_confirm["pending_proposals"] == []
