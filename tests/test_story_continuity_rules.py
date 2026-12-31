"""WP-02/WP-03 continuity rules: deceased onstage, mention distinction, thread rules."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.story_appearances import entity_appearances
from backend.story_blueprint_rules import blueprint_content_hash, normalize_chapter_content
from backend.story_review import ReviewService, _deceased_onstage_findings
from backend.story_state import StoryStateError, StoryStateStore


def _make_store_with_positions(tmp_path: Path, project_id: str = "alpha", count: int = 3):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    chapters = []
    positions = []
    for idx in range(1, count + 1):
        note_path = f"章节/{idx:02d}.md"
        target = tmp_path / note_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"# 第{idx}章\n\n正文。\n", encoding="utf-8")
        chapter = store.create_chapter(note_path=note_path, title=f"第{idx}章", status="drafting")
        chapters.append(chapter)
        positions.append(
            store.create_position(
                label=f"第{idx}幕",
                chapter_id=chapter["id"],
                ordinal=idx,
            )
        )
    return store, chapters, positions


def _adopt_chapter_blueprint(service, chapter_id: str, content: dict, op_prefix: str):
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content=content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id=f"{op_prefix}:save",
    )
    return service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=saved["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id=f"{op_prefix}:adopt",
    )


def _chapter_content(*, participant_ids=(), mentioned_ids=(), transition_mode="direct", title="章"):
    content = {
        "kind": "chapter",
        "title": title,
        "purpose": "",
        "goals": [],
        "direction": "",
        "outline": [],
        "conflict_and_emotion": "",
        "author_notes": "",
        "pov_entity_id": None,
        "participant_entity_ids": list(participant_ids),
        "references": [],
        "thread_plans": [],
    }
    if mentioned_ids:
        content["mentioned_entity_ids"] = list(mentioned_ids)
    if transition_mode != "direct":
        content["continuity"] = {"transition_mode": transition_mode}
    return content


def _deceased(store, positions, chapter_id, *, name="沈青"):
    return store.create_entity(
        kind="character",
        name=name,
        metadata={
            "life_status": "deceased",
            "died_at_position_id": positions[0]["id"],
            "died_in_chapter_id": chapter_id,
        },
    )


def _deceased_onstage_findings_for(store, chapter_id):
    return _deceased_onstage_findings(store, chapter_id)


def test_legacy_chapter_blueprint_hash_unchanged_without_mentioned_entities():
    legacy_raw = {"title": "第1章", "purpose": "开篇", "goals": [{"id": "g1", "text": "立住悬念"}]}
    legacy = normalize_chapter_content(legacy_raw)
    with_empty = normalize_chapter_content({**legacy_raw, "mentioned_entity_ids": []})
    assert "mentioned_entity_ids" not in legacy
    assert "mentioned_entity_ids" not in with_empty
    assert blueprint_content_hash(legacy) == blueprint_content_hash(with_empty)

    with_mentioned = normalize_chapter_content({**legacy_raw, "mentioned_entity_ids": ["ent_ghost"]})
    assert with_mentioned["mentioned_entity_ids"] == ["ent_ghost"]
    assert blueprint_content_hash(with_mentioned) != blueprint_content_hash(legacy)


def test_deceased_entity_onstage_after_death_triggers_warning(tmp_path):
    store, chapters, positions = _make_store_with_positions(tmp_path)
    entity = _deceased(store, positions, chapters[0]["id"])
    service = store.blueprint_service()
    _adopt_chapter_blueprint(
        service,
        chapters[2]["id"],
        _chapter_content(participant_ids=[entity["id"]], title="第3章"),
        "wp02-onstage",
    )

    findings = _deceased_onstage_findings_for(store, chapters[2]["id"])
    assert len(findings) == 1
    finding = findings[0]
    assert finding["rule_id"] == "continuity.deceased_onstage"
    assert finding["severity"] == "warning"
    assert "沈青" in finding["message"]
    assert "本章蓝图" in finding["message"] and "忽略" in finding["message"]
    assert not any(term in finding["message"] for term in ("物理出场", "位次", "豁免"))
    assert finding["source"]["entity_id"] == entity["id"]
    assert finding["source"]["death_order"] == 1
    assert finding["source"]["current_order"] == 3
    assert finding["source"]["died_in_chapter_id"] == chapters[0]["id"]
    assert finding["source"]["died_at_position_id"] == positions[0]["id"]

    audit = ReviewService(store, notes_root=tmp_path).create_audit(
        chapter_id=chapters[2]["id"],
        chapter_revision_id=chapters[2]["current_revision_id"],
        run_rules=True,
    )
    rules = [f["rule_id"] for f in audit["findings"]]
    assert "continuity.deceased_onstage" in rules


def test_deceased_entity_in_mentioned_entity_ids_does_not_trigger(tmp_path):
    store, chapters, positions = _make_store_with_positions(tmp_path)
    entity = _deceased(store, positions, chapters[0]["id"])
    service = store.blueprint_service()
    _adopt_chapter_blueprint(
        service,
        chapters[2]["id"],
        _chapter_content(mentioned_ids=[entity["id"]], title="第3章"),
        "wp02-mentioned",
    )

    assert _deceased_onstage_findings_for(store, chapters[2]["id"]) == []


def test_deceased_entity_in_flashback_chapter_does_not_trigger(tmp_path):
    store, chapters, positions = _make_store_with_positions(tmp_path)
    entity = _deceased(store, positions, chapters[0]["id"])
    service = store.blueprint_service()
    _adopt_chapter_blueprint(
        service,
        chapters[2]["id"],
        _chapter_content(
            participant_ids=[entity["id"]],
            transition_mode="flashback",
            title="第3章",
        ),
        "wp02-flashback",
    )

    assert _deceased_onstage_findings_for(store, chapters[2]["id"]) == []


def test_deceased_entity_in_same_or_earlier_chapter_does_not_trigger(tmp_path):
    store, chapters, positions = _make_store_with_positions(tmp_path)
    service = store.blueprint_service()
    # 死于第 3 章：第 2 章（更早）和第 3 章（同章）都不算「死亡之后出场」。
    later_death = store.create_entity(
        kind="character",
        name="林夜",
        metadata={
            "life_status": "deceased",
            "died_at_position_id": positions[2]["id"],
            "died_in_chapter_id": chapters[2]["id"],
        },
    )
    _adopt_chapter_blueprint(
        service,
        chapters[1]["id"],
        _chapter_content(participant_ids=[later_death["id"]], title="第2章"),
        "wp02-earlier",
    )
    _adopt_chapter_blueprint(
        service,
        chapters[2]["id"],
        _chapter_content(participant_ids=[later_death["id"]], title="第3章"),
        "wp02-same",
    )

    assert _deceased_onstage_findings_for(store, chapters[1]["id"]) == []
    assert _deceased_onstage_findings_for(store, chapters[2]["id"]) == []


def test_deceased_onstage_finding_can_be_waived(tmp_path):
    store, chapters, positions = _make_store_with_positions(tmp_path)
    entity = _deceased(store, positions, chapters[0]["id"], name="顾宁")
    service = store.blueprint_service()
    _adopt_chapter_blueprint(
        service,
        chapters[2]["id"],
        _chapter_content(participant_ids=[entity["id"]], title="第3章"),
        "wp02-waive",
    )
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapters[2]["id"],
        chapter_revision_id=chapters[2]["current_revision_id"],
        run_rules=True,
    )
    finding = next(f for f in audit["findings"] if f["rule_id"] == "continuity.deceased_onstage")
    waiver = review.waive_finding(finding["id"], reason="作者设定为幽灵出场")
    assert waiver["finding_id"] == finding["id"]
    with store._connect() as connection:
        row = connection.execute(
            "SELECT id, reason FROM story_waivers WHERE id = ? AND project_id = ?",
            (waiver["id"], store.project_id),
        ).fetchone()
    assert row is not None
    assert row["reason"] == "作者设定为幽灵出场"


def test_entity_appearances_distinguishes_onstage_and_mentioned(tmp_path):
    store, chapters, _positions = _make_store_with_positions(tmp_path, count=2)
    entity = store.create_entity(kind="character", name="沈青")
    service = store.blueprint_service()
    _adopt_chapter_blueprint(
        service,
        chapters[0]["id"],
        _chapter_content(participant_ids=[entity["id"]], title="第1章"),
        "wp02-appear-onstage",
    )
    _adopt_chapter_blueprint(
        service,
        chapters[1]["id"],
        _chapter_content(mentioned_ids=[entity["id"]], title="第2章"),
        "wp02-appear-mentioned",
    )

    result = entity_appearances(store, entity["id"])
    assert result["total"] == 2
    by_chapter = {row["chapter_id"]: row["via"] for row in result["chapters"]}
    assert by_chapter[chapters[0]["id"]] == ["onstage"]
    assert by_chapter[chapters[1]["id"]] == ["mentioned"]


def test_invalid_life_status_metadata_is_rejected(tmp_path):
    store, _chapters, _positions = _make_store_with_positions(tmp_path, count=1)
    with pytest.raises(StoryStateError, match="invalid_life_status"):
        store.create_entity(
            kind="character",
            name="非法状态",
            metadata={"life_status": "deceased-ish"},
        )
    assert not store.list_entities()


# --- WP-03: 伏笔子类扩展与埋设/兑现时序校验 ---------------------------------------


def test_thread_kinds_accepts_clue_promise_question_and_preserves_legacy(tmp_path):
    from backend.story_state_base import THREAD_KINDS

    for legacy in ("plot", "mystery", "character_arc", "foreshadowing"):
        assert legacy in THREAD_KINDS
    for extended in ("clue", "promise", "question"):
        assert extended in THREAD_KINDS

    store = StoryStateStore(tmp_path, project_id="alpha")
    for index, kind in enumerate(THREAD_KINDS):
        thread = store.create_thread(
            title=f"线索-{kind}-{index}", thread_kind=kind, metadata={"red_herring": False}
        )
        assert thread["thread_kind"] == kind
    with pytest.raises(StoryStateError, match="unsupported thread_kind"):
        store.create_thread(title="非法类别", thread_kind="not-a-kind")
    with pytest.raises(StoryStateError):
        store.create_thread(title="非法布尔", thread_kind="clue", metadata={"red_herring": "yes"})
    with pytest.raises(StoryStateError):
        store.create_thread(
            title="非法布尔二", thread_kind="clue", metadata={"significance_delayed": 1}
        )


def test_red_herring_clue_does_not_trigger_payoff_overdue(tmp_path):
    from backend.story_thread_repository import evaluate_thread_payoff_windows

    store, chapters, _positions = _make_store_with_positions(tmp_path, count=4)
    red_herring = store.create_thread(
        title="红鲱鱼线索",
        thread_kind="clue",
        payoff_min_chapter=1,
        payoff_max_chapter=2,
        metadata={"red_herring": True},
    )
    real_clue = store.create_thread(
        title="真实线索",
        thread_kind="clue",
        payoff_min_chapter=1,
        payoff_max_chapter=2,
        metadata={"red_herring": False},
    )

    report = evaluate_thread_payoff_windows(store, chapter_id=chapters[3]["id"])
    by_id = {item["thread_id"]: item for item in report["items"]}
    assert by_id[red_herring["id"]]["urgency_status"] == "on_track"
    assert by_id[red_herring["id"]]["overdue_by"] == 0
    assert report["overdue_count"] == 1
    assert by_id[real_clue["id"]]["urgency_status"] == "overdue"

    # 红鲱鱼即使超期也不应产生 thread.payoff_overdue 审计告警。
    audit = ReviewService(store, notes_root=tmp_path).create_audit(
        chapter_id=chapters[3]["id"],
        chapter_revision_id=chapters[3]["current_revision_id"],
        run_rules=True,
    )
    overdue_threads = [
        f["source"]["thread_id"]
        for f in audit["findings"]
        if f["rule_id"] == "thread.payoff_overdue"
    ]
    assert red_herring["id"] not in overdue_threads
    assert real_clue["id"] in overdue_threads


def test_payoff_before_plant_triggers_chronology_error(tmp_path):
    from backend.story_thread_repository import evaluate_thread_chronology_anomalies

    store, chapters, positions = _make_store_with_positions(tmp_path, count=4)
    thread = store.create_thread(title="倒序伏笔", thread_kind="foreshadowing")
    store.add_thread_node(thread["id"], stage="plant", position_id=positions[2]["id"], occurrence="occurred")
    store.add_thread_node(thread["id"], stage="payoff", position_id=positions[1]["id"], occurrence="occurred")

    anomalies = evaluate_thread_chronology_anomalies(store)
    matched = [item for item in anomalies if item.get("rule_id") == "thread.payoff_before_plant"]
    assert len(matched) == 1
    finding = matched[0]
    assert finding["severity"] == "error"
    assert finding["source"]["thread_id"] == thread["id"]
    assert "倒序伏笔" in finding["message"]
    assert finding["source"]["min_plant_ordinal"] > finding["source"]["min_payoff_ordinal"]

    audit = ReviewService(store, notes_root=tmp_path).create_audit(
        chapter_id=chapters[3]["id"],
        chapter_revision_id=chapters[3]["current_revision_id"],
        run_rules=True,
    )
    assert any(f["rule_id"] == "thread.payoff_before_plant" for f in audit["findings"])


def test_payoff_same_or_after_plant_is_valid(tmp_path):
    from backend.story_thread_repository import evaluate_thread_chronology_anomalies

    store, _chapters, positions = _make_store_with_positions(tmp_path, count=4)
    same = store.create_thread(title="同章兑现", thread_kind="promise")
    store.add_thread_node(same["id"], stage="plant", position_id=positions[1]["id"])
    store.add_thread_node(same["id"], stage="payoff", position_id=positions[1]["id"])
    later = store.create_thread(title="后文兑现", thread_kind="question")
    store.add_thread_node(later["id"], stage="plant", position_id=positions[0]["id"])
    store.add_thread_node(later["id"], stage="payoff", position_id=positions[2]["id"])

    assert evaluate_thread_chronology_anomalies(store) == []


def test_deceased_onstage_respects_fractional_ordinals_and_unattached_positions(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapters = []
    for idx in (1, 2):
        note_path = f"chapters/ch{idx}.md"
        file_path = tmp_path / note_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(f"# 第{idx}章\n\n正文 {idx}。\n", encoding="utf-8")
        chapters.append(
            store.create_chapter(
                note_path=note_path,
                title=f"第{idx}章",
                status="drafting",
            )
        )
    pos_1_0 = store.create_position(label="前段", chapter_id=chapters[0]["id"], ordinal=1.0)
    pos_1_5 = store.create_position(label="后段", chapter_id=chapters[1]["id"], ordinal=1.5)
    pos_unattached = store.create_position(label="无章死亡点", chapter_id=None, ordinal=1.2)

    deceased_frac = store.create_entity(
        kind="character",
        name="苏白",
        metadata={"life_status": "deceased", "died_at_position_id": pos_1_0["id"]},
    )
    deceased_unattached = store.create_entity(
        kind="character",
        name="陆沉",
        metadata={"life_status": "deceased", "died_at_position_id": pos_unattached["id"]},
    )
    assert pos_1_5["ordinal"] == 1.5
    service = store.blueprint_service()
    _adopt_chapter_blueprint(
        service,
        chapters[1]["id"],
        _chapter_content(participant_ids=[deceased_frac["id"], deceased_unattached["id"]], title="第2章"),
        "wp02-fractional",
    )
    findings = _deceased_onstage_findings_for(store, chapters[1]["id"])
    by_entity = {f["source"]["entity_id"]: f for f in findings}
    assert deceased_frac["id"] in by_entity
    assert by_entity[deceased_frac["id"]]["source"]["death_order"] == 1.0
    assert by_entity[deceased_frac["id"]]["source"]["current_order"] == 1.5
    assert deceased_unattached["id"] in by_entity
    assert by_entity[deceased_unattached["id"]]["source"]["death_order"] == 1.2


def test_plugin_error_findings_do_not_block_story_commit(tmp_path):
    store, chapters, _positions = _make_store_with_positions(tmp_path, count=1)
    entity = store.create_entity(kind="character", name="甲")
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapters[0]["id"],
        chapter_revision_id=chapters[0]["current_revision_id"],
        run_rules=True,
    )
    review.add_finding(
        audit_id=audit["id"],
        rule_id="plugin.demo.advisory_error",
        severity="error",
        message="插件建议",
        source={"plugin_id": "demo"},
    )
    proposal = store.create_proposal(
        kind="fact_create",
        payload={
            "changes": {
                "subject_entity_id": entity["id"],
                "predicate": "p",
                "object_entity_id": None,
                "object_value": "v",
                "status": "active",
                "evidence": [],
                "valid_from": None,
                "valid_to": None,
                "source": "author",
                "confidence": "confirmed",
                "notes": "",
            }
        },
        source_revision=chapters[0]["current_revision_id"],
    )
    committed = review.commit(
        audit_id=audit["id"],
        selected_proposal_ids=[proposal["id"]],
        message="提交",
        author="author",
        idempotency_key="plugin-non-blocking",
    )
    assert committed["commit"]["id"]
