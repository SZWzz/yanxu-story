from fastapi.testclient import TestClient

from backend import main
from backend.story_branch_sandbox import (
    adopt_sandbox_branch,
    build_branch_context_manifest,
    generate_read_only_branches,
)
from backend.story_resource_repository import record_resource_delta
from backend.story_review import content_fingerprint
from backend.story_state import StoryStateStore


def _seed_story_fixture(store: StoryStateStore, notes_dir):
    shen = store.create_entity(kind="character", name="沈青")
    gu = store.create_entity(kind="character", name="顾遥")

    ch7_body = "# 第7章\n\n沈青将通行火漆令交予守卫。\n"
    ch8_body = "# 第8章\n\n茶棚风声渐紧。\n"
    (notes_dir / "chapters").mkdir(parents=True, exist_ok=True)
    (notes_dir / "chapters" / "ch07.md").write_text(ch7_body, encoding="utf-8")
    (notes_dir / "chapters" / "ch08.md").write_text(ch8_body, encoding="utf-8")

    ch7 = store.create_chapter(note_path="chapters/ch07.md", title="第7章", status="drafting", pov_entity_id=shen["id"])
    ch7 = store.update_chapter(ch7["id"], content_hash=content_fingerprint(ch7_body), content_length=len(ch7_body), content=ch7_body)
    ch8 = store.create_chapter(
        note_path="chapters/ch08.md",
        title="第8章",
        status="drafting",
        pov_entity_id=shen["id"],
        participant_entity_ids=[gu["id"]],
    )
    ch8 = store.update_chapter(ch8["id"], content_hash=content_fingerprint(ch8_body), content_length=len(ch8_body), content=ch8_body)

    thread = store.create_thread(
        title="青铜印信",
        payoff_min_chapter=1,
        payoff_max_chapter=1,
        payoff_priority="high",
    )
    store.record_cognition(
        knower_entity_id=gu["id"],
        record_type="thread",
        record_id=thread["id"],
        stance="unaware",
        content="对白中不可说破",
    )
    record_resource_delta(
        store,
        entity_id=shen["id"],
        name="通行火漆令",
        category="consumable",
        chapter_id=ch7["id"],
        quantity_after=0,
        value_after="剩余 0 枚",
        status_badge="depleted",
        note="第7章已交予守卫",
    )
    record_resource_delta(
        store,
        entity_id=shen["id"],
        name="左肩箭伤",
        category="injury",
        chapter_id=ch7["id"],
        value_after="未愈（影响发力）",
        status_badge="limited",
        note="城门突围中箭",
    )
    return shen, gu, ch7, ch8, thread


def test_branch_sandbox_is_strictly_readonly_detects_risks_and_isolates_projects(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    _, _, _, ch8, _ = _seed_story_fixture(alpha, tmp_path)

    commits_before = alpha.list_commits()
    proposals_before = alpha.list_proposals()
    revs_before = alpha.list_chapter_revisions(ch8["id"])

    manifest = build_branch_context_manifest(alpha, chapter_id=ch8["id"], prompt_hint="茶棚对峙试探")
    assert manifest["overdue_thread_count"] == 1
    assert manifest["depleted_resource_count"] == 1
    assert manifest["cognition_gap_count"] == 1

    sandbox = generate_read_only_branches(
        alpha,
        chapter_id=ch8["id"],
        prompt_hint="茶棚对峙",
        custom_scenarios=[
            "分支 A：暗中抵押印信换线索，避开消耗通行火漆令与硬拼",
            "分支 B：出示通行火漆令并带伤强行翻脸突围",
        ],
    )
    assert sandbox["read_only"] is True
    assert len(sandbox["branches"]) == 2
    branch_a, branch_b = sandbox["branches"]
    assert branch_a["status_tag"] == "recommended"
    assert branch_b["status_tag"] == "high_conflict"
    assert any("通行火漆令" in r for r in branch_b["consistency_risks"])

    # Strictly read-only to canon & prose
    assert alpha.list_commits() == commits_before
    assert alpha.list_proposals() == proposals_before
    assert alpha.list_chapter_revisions(ch8["id"]) == revs_before
    assert alpha.get_chapter(ch8["id"])["current_revision_id"] == ch8["current_revision_id"]

    # Project isolation: beta cannot adopt alpha's sandbox
    import pytest
    from backend.story_blueprint_service import BlueprintNotFound

    with pytest.raises((BlueprintNotFound, Exception)):
        adopt_sandbox_branch(
            beta,
            chapter_id=ch8["id"],
            sandbox_id=sandbox["sandbox_id"],
            branch_id=branch_a["id"],
            operation_id="op_cross",
        )


def test_branch_sandbox_http_adopt_creates_blueprint_draft_only(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    store = main.get_story_store(None)
    _, _, _, ch8, _ = _seed_story_fixture(store, tmp_path)

    manifest_resp = client.get(f"/api/story/blueprints/chapters/{ch8['id']}/context-manifest")
    assert manifest_resp.status_code == 200
    assert manifest_resp.json()["overdue_thread_count"] == 1

    sb_resp = client.post(
        f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
        json={"prompt_hint": "第8章茶棚破局"},
    )
    assert sb_resp.status_code == 200
    sb = sb_resp.json()
    assert len(sb["branches"]) >= 2
    chosen = sb["branches"][0]

    commits_before = len(store.list_commits())
    adopt_resp = client.post(
        f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox/{sb['sandbox_id']}/adopt",
        json={"branch_id": chosen["id"], "operation_id": "op_adopt_sb_1"},
    )
    assert adopt_resp.status_code == 200
    adopted_draft = adopt_resp.json()
    assert adopted_draft["draft"]["draft_id"]
    assert len(store.list_commits()) == commits_before
