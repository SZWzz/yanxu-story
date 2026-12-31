from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from backend.agent_harness import instructions_for
from backend.agent_tools import AgentToolContext
from backend.story_blueprint_rules import (
    blueprint_content_hash,
    chapter_blueprint_projection,
    chapter_contract_patch,
    normalize_chapter_content,
)
from backend.story_cognition_hints import compute_onstage_cognition_gaps, format_scene_beats_prompt
from backend.story_review import ReviewService, content_fingerprint
from backend.story_state import StoryStateStore


def test_agent_scene_guidance_preserves_custom_types_and_author_intent():
    from backend.agent_tool_schemas import StageBlueprintProposalArgs

    prompt = format_scene_beats_prompt({"scene_beats": [
        {"title": "饭后", "beat_kind": "余韵", "action": "父亲收碗。", "outcome": "她没有走。",
         "emotion": "松了口气", "subtext": "不再催她", "hook_label": "悬念保留"},
        {"title": "归家"},
    ]})
    for phrase in ("余韵", "父亲收碗。", "她没有走。", "松了口气", "不再催她", "悬念保留", "归家"):
        assert phrase in prompt
    assert "冲突" not in prompt
    description = StageBlueprintProposalArgs.model_fields["content"].description
    assert all(token in description for token in ("scene", "自定义", "action", "outcome", "emotion"))


def test_chapter_scene_beats_preserve_legacy_hash_and_roundtrip_projection():
    legacy_raw = {"title": "第8章", "direction": "试探", "goals": [], "outline": []}
    legacy = normalize_chapter_content(legacy_raw)
    assert "scene_beats" not in legacy

    with_beats = normalize_chapter_content({
        **legacy_raw,
        "scene_beats": [
            {
                "id": "sb_1",
                "title": "茶棚试探（开篇切入）",
                "beat_kind": "opening",
                "active_entity_id": "ent_gu",
                "subtext": "顾遥借谈粮价试探沈青伤势；沈青隐藏左肩不适。",
                "thread_node_id": "",
                "hook_label": "",
            },
            {
                "id": "sb_2",
                "title": "章末钩子",
                "beat_kind": "hook",
                "subtext": "门缝塞进一张沾水字条。",
                "hook_label": "危机迫近",
            },
        ],
    })
    assert len(with_beats["scene_beats"]) == 2
    assert blueprint_content_hash(with_beats) != blueprint_content_hash(legacy)

    patch = chapter_contract_patch(with_beats)
    assert len(patch["blueprint"]["scene_beats"]) == 2
    projected, diagnostics = chapter_blueprint_projection({
        "id": "ch_8",
        "title": "第8章",
        "contract": patch,
        "participant_entity_ids": ["ent_gu"],
    })
    assert diagnostics == []
    assert len(projected["scene_beats"]) == 2
    assert projected["scene_beats"][0]["subtext"].startswith("顾遥借谈粮价")


def test_cognition_gaps_detects_onstage_asymmetry_excludes_offstage_and_isolates_project(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")

    shen = alpha.create_entity(kind="character", name="沈青")
    gu = alpha.create_entity(kind="character", name="顾遥")
    lu = alpha.create_entity(kind="character", name="陆远")
    offstage = alpha.create_entity(kind="character", name="幕后人")

    thread = alpha.create_thread(title="粮船沉没真实原因")
    seal = alpha.create_thread(title="青铜印信")

    alpha.record_cognition(
        knower_entity_id=shen["id"],
        record_type="thread",
        record_id=thread["id"],
        stance="knows",
        content="亲眼目睹暗桩凿船",
    )
    alpha.record_cognition(
        knower_entity_id=gu["id"],
        record_type="thread",
        record_id=thread["id"],
        stance="misbelieves",
        content="以为是帮派内讧",
    )
    alpha.record_cognition(
        knower_entity_id=lu["id"],
        record_type="thread",
        record_id=seal["id"],
        stance="unaware",
        content="对白中不可说破",
    )
    alpha.record_cognition(
        knower_entity_id=offstage["id"],
        record_type="thread",
        record_id=thread["id"],
        stance="knows",
        content="幕后人知道一切",
    )

    ch = alpha.create_chapter(
        note_path="chapters/ch08.md",
        title="第8章",
        pov_entity_id=shen["id"],
        participant_entity_ids=[gu["id"], lu["id"]],
    )

    gaps = compute_onstage_cognition_gaps(alpha, chapter_id=ch["id"])
    assert gaps["onstage_entity_ids"] == [shen["id"], gu["id"], lu["id"]]
    assert gaps["gap_count"] >= 2
    assert "沈青" in gaps["prompt_block"]
    assert "顾遥" in gaps["prompt_block"]
    assert "陆远" in gaps["prompt_block"]
    assert "幕后人" not in gaps["prompt_block"]

    assert compute_onstage_cognition_gaps(beta)["items"] == []


def test_cognition_gaps_http_agent_instructions_and_review_leak_risk(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    store = StoryStateStore(tmp_path, project_id="default")
    client = TestClient(main.app)

    shen = store.create_entity(kind="character", name="沈青")
    lu = store.create_entity(kind="character", name="陆远")
    seal = store.create_thread(title="青铜印信")
    store.record_cognition(
        knower_entity_id=lu["id"],
        record_type="thread",
        record_id=seal["id"],
        stance="unaware",
        content="不知青铜印信存在",
    )

    (tmp_path / "chapters").mkdir(parents=True, exist_ok=True)
    body = "# 第8章\n\n陆远盯着茶盏，忽然开口问道：“你怀里那枚青铜印信是从哪来的？”\n"
    (tmp_path / "chapters" / "ch08.md").write_text(body, encoding="utf-8")
    ch = store.create_chapter(
        note_path="chapters/ch08.md",
        title="第8章",
        pov_entity_id=shen["id"],
        participant_entity_ids=[lu["id"]],
    )
    ch = store.update_chapter(
        ch["id"],
        content_hash=content_fingerprint(body),
        content_length=len(body),
        content=body,
    )

    resp = client.get(f"/api/story/blueprints/cognition-gaps?chapter_id={ch['id']}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["gap_count"] == 1
    assert data["items"][0]["record_label"] == "青铜印信"

    ctx = AgentToolContext(
        project_id="default",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=Path(tmp_path),
        context_snapshot={
            "workflow": "continue_chapter",
            "onstage_cognition_hints": data["prompt_block"],
            "chapter_scene_beats_prompt": "<chapter-scene-beats>\n1. 茶棚试探\n</chapter-scene-beats>",
        },
    )
    instr = instructions_for(ctx)
    assert "<onstage-cognition-gaps" in instr
    assert "<chapter-scene-beats>" in instr

    audit = ReviewService(store, notes_root=tmp_path).create_audit(
        chapter_id=ch["id"],
        chapter_revision_id=ch["current_revision_id"],
        run_rules=True,
    )
    risks = [f for f in audit["findings"] if f["rule_id"] == "cognition.unaware_leak_risk"]
    assert risks
    assert "陆远" in risks[0]["message"] and "青铜印信" in risks[0]["message"]
