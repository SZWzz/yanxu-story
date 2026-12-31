from fastapi.testclient import TestClient

from backend import main
from backend.story_branch_sandbox import (
    adopt_sandbox_branch,
    build_branch_context_manifest,
    generate_read_only_branches,
    get_latest_branch_sandbox,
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


def test_sandbox_allows_an_open_question_without_inventing_a_confrontation(tmp_path):
    from backend.story_branch_sandbox import _build_branch_prompt

    store = StoryStateStore(tmp_path, project_id="dinner")
    chapter = store.create_chapter(note_path="dinner.md", title="晚饭", status="planned")
    question = "父亲该不该点破，她只是想再坐一会儿？"
    result = generate_read_only_branches(store, chapter_id=chapter["id"], prompt_hint=question, mode="template")
    manifest = result["context_manifest"]
    assert manifest["style_scene_type"] == "general"
    assert result["generation_source"] == "template"
    assert result["prompt_hint"] == question
    assert get_latest_branch_sandbox(store, chapter_id=chapter["id"])["prompt_hint"] == question
    assert len({option["title"] for option in result["branches"]}) >= 2
    for option in result["branches"]:
        assert question in option["suggested_direction"]
        assert "当前悬念主线" not in str(option)
        assert "硬破局" not in str(option)
        assert not option["consistency_risks"]
        assert all(beat["beat_kind"] == "scene" for beat in option["suggested_beats"])

    for hint, expected in [("当面对质", "confrontation"), ("集市闲谈", "daily")]:
        context = build_branch_context_manifest(store, chapter_id=chapter["id"], prompt_hint=hint)
        assert context["style_scene_type"] == expected
    system, user = _build_branch_prompt(manifest, prompt_hint=question, custom_scenarios=None)
    assert question in user
    assert "高风险/强冲突" not in user
    assert "scene" in system
    assert "留白" in user


def test_template_uses_authors_existing_chapter_thought_and_keeps_custom_options(tmp_path):
    store = StoryStateStore(tmp_path, project_id="dinner")
    chapter = store.create_chapter(note_path="dinner.md", title="晚饭", status="planned")
    service = store.blueprint_service()
    scope = f"chapter:{chapter['id']}"
    current = service.current(scope)
    direction = "女儿把包从膝上拿下来，挂到了椅背上。"
    draft = service.save_draft(
        scope_key=scope, content={**current["content"], "direction": direction},
        base_content_hash=current["content_hash"], base_adopted_revision_id=None,
        base_book_revision_id=None, operation_id="save_dinner",
    )
    service.adopt(
        draft_id=draft["draft_id"], expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"], expected_adopted_revision_id=None,
        operation_id="adopt_dinner",
    )
    result = generate_read_only_branches(store, chapter_id=chapter["id"], mode="template")
    for option in result["branches"]:
        assert direction in option["summary"]
    choices = ["谁也没说话", "父亲说穿她的心思"]
    custom = generate_read_only_branches(store, chapter_id=chapter["id"], mode="template", custom_scenarios=choices)
    assert custom["generation_source"] == "manual"
    assert not custom["fallback_reason"]
    assert [item["suggested_direction"] for item in custom["branches"]] == choices
    staged = adopt_sandbox_branch(
        store, chapter_id=chapter["id"], sandbox_id=custom["sandbox_id"], branch_id=custom["branches"][0]["id"],
        operation_id="proposal-dinner",
    )
    proposal = service.draft(staged["draft"]["draft_id"])
    assert proposal["status"] == "proposed"
    assert proposal["content"]["direction"].count(direction) == 1
    assert service.current(scope)["content"]["direction"] == direction


def test_branch_model_keeps_non_conflict_scenes_and_leaves_summaries_alone():
    import json

    from backend.story_branch_sandbox import _parse_model_branches

    raw = json.dumps({"branches": [
        {"title": "沉默", "summary": "放下手里的包。", "suggested_beats": [
            {"title": "饭后", "beat_kind": "余韵", "action": "放下碗", "outcome": "留下来", "emotion": "释然"},
        ]},
        {"title": "闲谈", "summary": "说起家常。"},
    ]}, ensure_ascii=False)
    first, second = _parse_model_branches(raw, manifest={}, chapter={})
    beat = first["suggested_beats"][0]
    assert (beat["beat_kind"], beat["action"], beat["outcome"], beat["emotion"]) == ("余韵", "放下碗", "留下来", "释然")
    assert second["summary"] == "说起家常。"
    assert second["suggested_beats"] == []


def test_branch_exploration_can_start_from_a_scene_alone(tmp_path):
    from backend.story_branch_sandbox import _build_branch_prompt

    store = StoryStateStore(tmp_path, project_id="dinner")
    chapter = store.create_chapter(note_path="dinner.md", title="晚饭", status="planned")
    service = store.blueprint_service()
    scope = f"chapter:{chapter['id']}"
    current = service.current(scope)
    scene = {"id": "s1", "title": "收碗", "action": "她把碗摆回桌上。", "outcome": "多坐了一会儿。", "emotion": "依依不舍"}
    draft = service.save_draft(
        scope_key=scope, content={**current["content"], "scene_beats": [scene]},
        base_content_hash=current["content_hash"], base_adopted_revision_id=None,
        base_book_revision_id=None, operation_id="save_scene",
    )
    service.adopt(
        draft_id=draft["draft_id"], expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"], expected_adopted_revision_id=None,
        operation_id="adopt_scene",
    )
    result = generate_read_only_branches(store, chapter_id=chapter["id"], mode="template")
    assert scene["action"] in result["branches"][0]["summary"]
    _, user = _build_branch_prompt(result["context_manifest"], prompt_hint="让她离开吗？", custom_scenarios=None)
    for field in ("title", "action", "outcome", "emotion"):
        assert scene[field] in user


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
    path = f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox"
    assert client.get(path).json()["items"][0]["sandbox_id"] == sb["sandbox_id"]
    detail = path + "/" + sb["sandbox_id"]
    assert client.post(detail + "/keep", json={"branch_id": chosen["id"]}).json()["kept_branch_ids"] == [chosen["id"]]
    assert client.get(detail).json()["branches"] == sb["branches"]
    assert client.get(path + "/other").status_code == 404

    commits_before = len(store.list_commits())
    adopt_resp = client.post(
        f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox/{sb['sandbox_id']}/adopt",
        json={"branch_id": chosen["id"], "operation_id": "op_adopt_sb_1"},
    )
    assert adopt_resp.status_code == 200
    adopted_draft = adopt_resp.json()
    assert adopted_draft["draft"]["draft_id"]
    assert adopted_draft["draft"]["status"] == "proposed"
    assert len(store.list_commits()) == commits_before

    # Visible in pending proposals inbox immediately
    pending = store.blueprint_service().pending_proposals(limit=20)
    assert any(item["id"] == adopted_draft["draft"]["draft_id"] for item in pending["items"])

    # Latest endpoint returns the persisted sandbox with adopted_branch_id
    latest_resp = client.get(f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox/latest")
    assert latest_resp.status_code == 200
    assert latest_resp.json()["sandbox"]["sandbox_id"] == sb["sandbox_id"]
    assert latest_resp.json()["sandbox"]["adopted_branch_id"] == chosen["id"]


def test_branch_sandbox_preserves_beats_by_default_and_fixes_beat_kinds_and_prompt(monkeypatch, tmp_path):
    from backend.story_branch_sandbox import _build_branch_prompt, _parse_model_branches

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    store = main.get_story_store(None)
    _, _, _, ch8, _ = _seed_story_fixture(store, tmp_path)

    # Seed existing chapter blueprint with purpose, direction, outline, and scene_beats
    svc = store.blueprint_service()
    scope_key = f"chapter:{ch8['id']}"
    current = svc.current(scope_key)
    seeded = dict(current["content"])
    seeded["purpose"] = "验证茶棚暗线的真正目的"
    seeded["direction"] = "低烈度试探开场"
    seeded["outline"] = [{"id": "o1", "text": "顾遥落座试探口风"}]
    seeded["scene_beats"] = [
        {"id": "sb_existing_1", "title": "旧节拍一", "beat_kind": "opening", "subtext": "保留不丢"},
    ]
    draft = svc.save_draft(
        scope_key=scope_key,
        content=seeded,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current.get("target_ref", {}).get("book_revision_id"),
        operation_id="op_seed_ch8",
    )
    svc.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_adopt_seed_ch8",
    )
    # Seed book synopsis
    book_cur = svc.current("book")
    book_content = dict(book_cur["content"])
    book_content["synopsis"] = "全书核心梗概：雨夜青铜印信迷案"
    book_draft = svc.save_draft(
        scope_key="book",
        content=book_content,
        base_content_hash=book_cur["content_hash"],
        base_adopted_revision_id=book_cur["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_seed_book",
    )
    svc.adopt(
        draft_id=book_draft["draft_id"],
        expected_draft_revision=book_draft["revision"],
        expected_current_hash=book_cur["content_hash"],
        expected_adopted_revision_id=book_cur["adopted_revision_id"],
        operation_id="op_adopt_seed_book",
    )

    # 1. Prompt includes purpose, direction, outline, synopsis, and cognition gap details
    manifest = build_branch_context_manifest(store, chapter_id=ch8["id"], prompt_hint="测试焦点")
    sys_prompt, user_prompt = _build_branch_prompt(manifest, prompt_hint="测试焦点", custom_scenarios=None)
    assert "conflict" in sys_prompt
    assert "验证茶棚暗线的真正目的" in user_prompt
    assert "低烈度试探开场" in user_prompt
    assert "顾遥落座试探口风" in user_prompt
    assert "雨夜青铜印信迷案" in user_prompt
    assert "顾遥" in user_prompt and "青铜印信" in user_prompt

    # 2. Beat kind normalization strictly emits opening/conflict/reveal/hook
    import json
    raw = json.dumps({
        "branches": [
            {
                "title": "B1",
                "summary": "S1",
                "suggested_beats": [
                    {"title": "升级", "beat_kind": "escalation"},
                    {"title": "转折", "beat_kind": "turn"},
                    {"title": "余波", "beat_kind": "aftermath"},
                    {"title": "揭示", "beat_kind": "reveal"},
                ],
            },
            {"title": "B2", "summary": "S2"},
        ]
    }, ensure_ascii=False)
    parsed = _parse_model_branches(raw, manifest=manifest, chapter=store.get_chapter(ch8["id"]))
    kinds = [b["beat_kind"] for b in parsed[0]["suggested_beats"]]
    assert set(kinds).issubset({"opening", "conflict", "reveal", "hook"})
    assert kinds == ["conflict", "conflict", "hook", "reveal"]

    # 3. Default adopt uses beats_mode=append (keeps sb_existing_1)
    sb = generate_read_only_branches(store, chapter_id=ch8["id"], mode="template")
    appended = adopt_sandbox_branch(
        store,
        chapter_id=ch8["id"],
        sandbox_id=sb["sandbox_id"],
        branch_id=sb["branches"][0]["id"],
        operation_id="op_adopt_append",
    )
    appended_detail = svc.draft(appended["draft"]["draft_id"])
    assert appended_detail["status"] == "proposed"
    appended_titles = [b["title"] for b in appended_detail["content"]["scene_beats"]]
    assert "旧节拍一" in appended_titles
    assert len(appended_titles) > 1

    # 4. beats_mode=replace drops sb_existing_1
    replaced = adopt_sandbox_branch(
        store,
        chapter_id=ch8["id"],
        sandbox_id=sb["sandbox_id"],
        branch_id=sb["branches"][0]["id"],
        operation_id="op_adopt_replace",
        beats_mode="replace",
    )
    replaced_detail = svc.draft(replaced["draft"]["draft_id"])
    replaced_titles = [b["title"] for b in replaced_detail["content"]["scene_beats"]]
    assert "旧节拍一" not in replaced_titles

    # 5. Latest returns null when no sandbox exists for a new chapter
    ch_empty = store.create_chapter(note_path="chapters/empty.md", title="空章", status="planned")
    empty_latest = client.get(f"/api/story/blueprints/chapters/{ch_empty['id']}/branch-sandbox/latest")
    assert empty_latest.status_code == 200
    assert empty_latest.json()["sandbox"] is None


def test_manifest_records_revision_and_predecessor_settlement_anchors(tmp_path):
    from backend.story_continuity_service import ChapterSettlementService

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    _, _, ch7, ch8, _ = _seed_story_fixture(alpha, tmp_path)
    settlement = ChapterSettlementService(alpha, notes_root=tmp_path).save_author_settlement(
        ch7["id"],
        {
            "actual_exit_state": {"location": "渡口", "hook": "门外脚步停住"},
            "new_facts": ["通行火漆令已交予守卫"],
            "resolved_threads": [],
        },
    )
    svc = alpha.blueprint_service()
    scope_key = f"chapter:{ch8['id']}"
    current = svc.current(scope_key)
    content = dict(current["content"])
    content["purpose"] = "验证锚点"
    saved = svc.save_draft(
        scope_key=scope_key,
        content=content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id="manifest-anchor-save",
    )
    adopted = svc.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=saved["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="manifest-anchor-adopt",
    )
    manifest = build_branch_context_manifest(alpha, chapter_id=ch8["id"])
    assert manifest["chapter_revision_id"] == ch8["current_revision_id"]
    assert manifest["blueprint_revision_id"] == adopted["revision_id"]
    assert manifest["predecessor_chapter_id"] == ch7["id"]
    assert manifest["predecessor_settlement_id"] == settlement["id"]


def test_branch_sandbox_freshness_turns_stale_when_prose_or_blueprint_changes(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter
    from backend.story_state_base import _now

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    _, _, ch7, ch8, _ = _seed_story_fixture(alpha, tmp_path)
    sandbox = generate_read_only_branches(alpha, chapter_id=ch8["id"], mode="template")
    assert sandbox["freshness"] == {"state": "fresh", "reason": ""}
    latest = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"])
    assert latest is not None
    assert latest["freshness"] == {"state": "fresh", "reason": ""}

    # 1) Prose revision changes -> stale / chapter_revision_changed.
    adapter = ChapterDocumentAdapter(tmp_path, alpha)
    adapter.update(
        ch8["id"],
        content="# 第8章\n\n作者手改后的新正文。\n",
        content_supplied=True,
        expected_revision_id=ch8["current_revision_id"],
    )
    latest = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"])
    assert latest is not None
    assert latest["freshness"]["state"] == "stale"
    assert latest["freshness"]["reason"] == "chapter_revision_changed"

    # 2) Fresh sandbox, then blueprint revision changes -> stale / blueprint_revision_changed.
    sandbox2 = generate_read_only_branches(alpha, chapter_id=ch8["id"], mode="template")
    assert sandbox2["freshness"] == {"state": "fresh", "reason": ""}
    svc = alpha.blueprint_service()
    scope_key = f"chapter:{ch8['id']}"
    current = svc.current(scope_key)
    content = dict(current["content"])
    content["purpose"] = "改版验证"
    draft = svc.save_draft(
        scope_key=scope_key,
        content=content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id="freshness-bp-save",
    )
    svc.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="freshness-bp-adopt",
    )
    latest2 = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"])
    assert latest2 is not None
    assert latest2["freshness"]["state"] == "stale"
    assert latest2["freshness"]["reason"] == "blueprint_revision_changed"


def test_legacy_sandbox_without_anchor_keys_is_readable_but_unverifiable(tmp_path):
    import json

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    _, _, _, ch8, _ = _seed_story_fixture(alpha, tmp_path)
    with alpha._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_branch_sandboxes
            (id, project_id, chapter_id, read_only, prompt_hint, context_manifest_json,
             branches_json, adopted_branch_id, created_at)
            VALUES (?, ?, ?, 1, '', ?, ?, NULL, ?)
            """,
            (
                "sbx_legacy",
                alpha.project_id,
                ch8["id"],
                json.dumps({"chapter_id": ch8["id"], "chapter_title": "第8章"}),
                json.dumps([]),
                "2026-01-01T00:00:00+00:00",
            ),
        )
    latest = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"])
    assert latest is not None
    assert latest["sandbox_id"] == "sbx_legacy"
    assert latest["freshness"] == {"state": "unverifiable", "reason": "legacy_snapshot"}


def test_adopt_sandbox_branch_returns_freshness_after_prose_change(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    _, _, _, ch8, _ = _seed_story_fixture(alpha, tmp_path)
    sandbox = generate_read_only_branches(alpha, chapter_id=ch8["id"], mode="template")
    adapter = ChapterDocumentAdapter(tmp_path, alpha)
    adapter.update(
        ch8["id"],
        content="# 第8章\n\n另一版正文。\n",
        content_supplied=True,
        expected_revision_id=ch8["current_revision_id"],
    )
    adopted = adopt_sandbox_branch(
        alpha,
        chapter_id=ch8["id"],
        sandbox_id=sandbox["sandbox_id"],
        branch_id=sandbox["branches"][0]["id"],
        operation_id="adopt-stale-sandbox",
    )
    assert adopted["freshness"]["state"] == "stale"
    assert adopted["freshness"]["reason"] == "chapter_revision_changed"


def test_branch_sandbox_freshness_detects_predecessor_reorder_and_stale_settlement(tmp_path):
    from backend.story_continuity_service import ChapterSettlementService
    from backend.story_documents import ChapterDocumentAdapter

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    _, _, ch7, ch8, _ = _seed_story_fixture(alpha, tmp_path)
    settlement_service = ChapterSettlementService(alpha, notes_root=tmp_path)
    settlement_service.save_author_settlement(
        ch7["id"],
        {
            "actual_exit_state": {"location": "渡口"},
            "new_facts": ["旧事实"],
            "resolved_threads": [],
        },
    )
    generate_read_only_branches(alpha, chapter_id=ch8["id"], mode="template", notes_root=tmp_path)
    fresh = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"], notes_root=tmp_path)
    assert fresh is not None
    assert fresh["freshness"] == {"state": "fresh", "reason": ""}

    # 1) Editing predecessor prose turns its settlement stale -> sandbox becomes stale.
    adapter = ChapterDocumentAdapter(tmp_path, alpha)
    adapter.update(
        ch7["id"],
        content="# 第7章\n\n修改后的前章正文。\n",
        content_supplied=True,
        expected_revision_id=ch7["current_revision_id"],
    )
    stale_by_settlement = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"], notes_root=tmp_path)
    assert stale_by_settlement is not None
    assert stale_by_settlement["freshness"] == {
        "state": "stale",
        "reason": "predecessor_settlement_changed",
    }

    # Re-settle ch7 and regenerate sandbox, then insert a chapter before ch8.
    updated_ch7 = alpha.get_chapter(ch7["id"])
    settlement_service.save_author_settlement(
        updated_ch7["id"],
        {"actual_exit_state": {"location": "码头"}, "new_facts": ["新事实"]},
    )
    generate_read_only_branches(alpha, chapter_id=ch8["id"], mode="template", notes_root=tmp_path)
    fresh2 = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"], notes_root=tmp_path)
    assert fresh2 is not None and fresh2["freshness"]["state"] == "fresh"

    interlude_path = tmp_path / "chapters" / "ch07_5.md"
    interlude_path.parent.mkdir(parents=True, exist_ok=True)
    interlude_path.write_text("# 间章\n\n插入的章节。\n", encoding="utf-8")
    interlude = alpha.create_chapter(
        note_path="chapters/ch07_5.md", title="第7.5章", status="drafting"
    )
    assert interlude["id"] != ch7["id"]
    stale_by_reorder = get_latest_branch_sandbox(alpha, chapter_id=ch8["id"], notes_root=tmp_path)
    assert stale_by_reorder is not None
    assert stale_by_reorder["freshness"] == {
        "state": "stale",
        "reason": "predecessor_settlement_changed",
    }
