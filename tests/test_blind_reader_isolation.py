"""WP-07: physical isolation for reader-sim blind-reader scope (scope="reader")."""

from __future__ import annotations

import json
from pathlib import Path

from backend.agent_child_policy import (
    CHILD_PROFILE_READONLY,
    CHILD_PROFILE_STAGED,
    REFUSAL_READER_SCOPE_STAGED,
    ChildRequest,
    plan_child_delegation,
)
from backend.agent_child_scope import ChildMaterialScope, build_scope_fact, verify_scope_fact
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore


def _scene(tmp_path: Path):
    notes = tmp_path / "notes"
    notes.mkdir()
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="Alpha")

    chapters = []
    positions = []
    for idx in range(1, 4):
        note_path = f"chapters/{idx:02d}.md"
        target = notes / note_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "---\n"
            f"title: 第{idx}章\n"
            "tags: [伏笔]\n"
            "---\n\n"
            "<!-- 作者备注：隐藏设定 -->\n"
            f"# 第{idx}章 标题{idx}\n\n"
            f"第{idx}章正文：“你听，”林夜说，“船底又响了。”\n\n"
            f"%% 伏笔备注：第{idx}章秘密 %%\n"
            "[作者注: 不要给读者看这段]\n",
            encoding="utf-8",
        )
        chapter = store.create_chapter(
            note_path=note_path, title=f"第{idx}章 标题{idx}", status="drafting"
        )
        chapters.append(chapter)
        positions.append(
            store.create_position(label=f"第{idx}幕", chapter_id=chapter["id"], ordinal=idx)
        )
    entity = store.create_entity(kind="character", name="林夜")
    fact = store.create_fact(
        subject_entity_id=entity["id"], predicate="holds", object_value="半枚印信"
    )
    thread = store.create_thread(title="渡口暗号", entity_ids=[entity["id"]])
    event = store.create_event(title="茶棚对峙", position_id=positions[0]["id"])
    rel = store.create_relationship(
        source_entity_id=entity["id"],
        target_entity_id=store.create_entity(kind="character", name="沈青")["id"],
        relation_type="friend",
    )
    return store, notes, chapters, positions, entity, fact, thread, event, rel


def _reader_scope(store, reader_position_id=None):
    snapshot = {"scope": "reader", "reader_position_id": reader_position_id or ""}
    return ChildMaterialScope(store, build_scope_fact(snapshot))


def test_reader_scope_rejects_missing_reader_position(tmp_path):
    store, _notes, chapters, _positions, *_rest = _scene(tmp_path)
    scope = _reader_scope(store, reader_position_id=None)
    decision = scope.decision(chapters[0]["id"])
    assert decision["allowed"] is False
    assert decision["reason"] == "reader_position_required"
    assert decision["epistemic"] == ""
    assert decision["believed_content"] == ""
    assert "标题1" not in json.dumps(decision, ensure_ascii=False)


def test_reader_scope_allows_chapters_up_to_reader_position_only(tmp_path):
    store, _notes, chapters, positions, *_rest = _scene(tmp_path)
    fact = build_scope_fact({"scope": "reader", "reader_position_id": positions[1]["id"]})
    assert verify_scope_fact(fact) is not None
    assert fact["scope"] == "reader"
    scope = ChildMaterialScope(store, fact)
    assert scope.decision(chapters[0]["id"])["allowed"] is True
    assert scope.decision(chapters[1]["id"])["allowed"] is True
    future = scope.decision(chapters[2]["id"])
    assert future["allowed"] is False
    assert future["reason"] == "reader_scope_future_chapter"


def test_reader_scope_blocks_future_chapters_without_leaking_title(tmp_path):
    store, _notes, chapters, positions, *_rest = _scene(tmp_path)
    scope = _reader_scope(store, reader_position_id=positions[0]["id"])
    decision = scope.decision(chapters[2]["id"])
    blob = json.dumps(decision, ensure_ascii=False)
    assert decision["allowed"] is False
    assert decision["reason"] == "reader_scope_future_chapter"
    assert "标题3" not in blob
    assert "第3章" not in blob
    assert "林夜" not in blob


def test_reader_scope_blocks_entities_facts_threads_events_and_relationships(tmp_path):
    store, _notes, _chapters, positions, entity, fact, thread, event, rel = _scene(tmp_path)
    scope = _reader_scope(store, reader_position_id=positions[2]["id"])
    refs = [
        entity["id"],
        fact["id"],
        thread["id"],
        event["id"],
        rel["id"],
        "note:chapters/01.md",
        "blueprint:chapter:whatever",
        "settlement:abc",
    ]
    for ref in refs:
        decision = scope.decision(ref)
        assert decision["allowed"] is False, ref
        assert decision["reason"] == "reader_scope_chapter_only", ref
        assert decision["epistemic"] == ""
        assert decision["believed_content"] == ""
        blob = json.dumps(decision, ensure_ascii=False)
        for hidden in ("林夜", "沈青", "渡口暗号", "茶棚对峙", "半枚印信"):
            assert hidden not in blob


def test_reader_chapter_text_strips_author_comments_and_frontmatter(tmp_path):
    store, notes, chapters, positions, *_rest = _scene(tmp_path)
    scope = _reader_scope(store, reader_position_id=positions[1]["id"])
    text = scope.reader_chapter_text(chapters[0]["id"], notes_root=notes)
    assert text is not None
    assert "title: 第1章" not in text
    assert "作者备注" not in text
    assert "[作者注" not in text
    assert "%% 伏笔备注" not in text
    assert "第1章正文" in text
    assert "“你听，”林夜说" in text
    # Future chapter text is withheld entirely.
    assert scope.reader_chapter_text(chapters[2]["id"], notes_root=notes) is None
    # Non-chapter ref is rejected.
    assert scope.reader_chapter_text("ent_whatever", notes_root=notes) is None


def test_reader_scope_rejects_staged_profile_escalation(tmp_path):
    store, _notes, _chapters, positions, *_rest = _scene(tmp_path)
    reader_fact = build_scope_fact(
        {"scope": "reader", "reader_position_id": positions[1]["id"]}
    )
    registry = build_story_tool_registry()
    kwargs = {
        "registry": registry,
        "request": ChildRequest(instruction="盲读第2章", budget_amount=8.0),
        "parent_visible_tools": ("read_chapter", "get_material_detail", "write_chapter"),
        "parent_scope": (),
        "parent_remaining": 8.0,
        "parent_task_id": "parent-turn",
        "model_action_id": "action-1",
        "call_id": "call-1",
        "namespace": "alpha",
        "scope_fact": reader_fact,
    }
    staged = plan_child_delegation(profile=CHILD_PROFILE_STAGED, **kwargs)
    assert staged.allowed is False
    assert staged.refused_code == REFUSAL_READER_SCOPE_STAGED
    assert "标题" not in staged.reason

    readonly = plan_child_delegation(profile=CHILD_PROFILE_READONLY, **kwargs)
    assert readonly.allowed is True, readonly.reason
    assert readonly.plan is not None
    assert readonly.plan.profile == CHILD_PROFILE_READONLY
    assert all(
        registry.get(name).access == "read" for name in readonly.plan.tools
    )


def test_list_story_chapters_and_read_chapter_enforce_reader_scope(tmp_path):
    import asyncio
    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tool_schemas import ListChaptersArgs, ReadChapterArgs
    from backend.agent_tool_scope import resolve_turn_scope
    from backend.agent_tool_story_reads import _list_story_chapters, _read_chapter

    store, notes, chapters, positions, *_rest = _scene(tmp_path)
    # Add extra markers that sanitizer must strip when reading an allowed chapter.
    note_file = notes / chapters[0]["note_path"]
    note_file.write_text(
        note_file.read_text(encoding="utf-8")
        + "\n【伏笔: 必须过滤】\n> [note] 隐藏笔记\n<!-- storyide:entity:ent_x -->林夜<!-- /storyide -->\n",
        encoding="utf-8",
    )

    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=notes,
        context_snapshot={
            "scope": "reader",
            "reader_position_id": positions[1]["id"],
            "chapter_id": chapters[0]["id"],
        },
    )
    active = resolve_turn_scope(store, ctx.context_snapshot)
    assert active["scope"] == "reader"
    assert active["filtered"] is True
    assert active["purpose_applied"] == "reader_blind"
    assert active["reader_position_id"] == positions[1]["id"]

    listed = asyncio.run(_list_story_chapters(ctx, ListChaptersArgs()))
    listed_ids = [row["id"] for row in listed["chapters"]]
    assert listed_ids == [chapters[0]["id"], chapters[1]["id"]]
    blob = json.dumps(listed, ensure_ascii=False)
    assert chapters[2]["id"] not in blob
    assert "标题3" not in blob
    assert "note_path" not in blob
    assert "blueprint_link" not in blob

    allowed_read = asyncio.run(_read_chapter(ctx, ReadChapterArgs(chapter_id=chapters[0]["id"])))
    assert "第1章正文" in allowed_read["content"]
    assert "title: 第1章" not in allowed_read["content"]
    assert "作者备注" not in allowed_read["content"]
    assert "伏笔备注" not in allowed_read["content"]
    assert "[作者注" not in allowed_read["content"]
    assert "【伏笔" not in allowed_read["content"]
    assert "> [note]" not in allowed_read["content"]
    assert "<!-- storyide" not in allowed_read["content"]

    future_read = asyncio.run(_read_chapter(ctx, ReadChapterArgs(chapter_id=chapters[2]["id"])))
    missing_read = asyncio.run(_read_chapter(ctx, ReadChapterArgs(chapter_id="chapter_does_not_exist")))
    assert future_read == missing_read
    assert future_read == {"available": False, "message": "requested material unavailable"}
    assert "标题3" not in json.dumps(future_read, ensure_ascii=False)

    # Missing reader_position_id fails closed.
    missing_pos_ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=notes,
        context_snapshot={"scope": "reader"},
    )
    missing_pos_scope = resolve_turn_scope(store, missing_pos_ctx.context_snapshot)
    assert missing_pos_scope["scope"] == "reader"
    assert missing_pos_scope["filtered"] is True
    assert missing_pos_scope["purpose_applied"] == "reader_blind"
    assert missing_pos_scope["reader_position_id"] == ""
    assert asyncio.run(_list_story_chapters(missing_pos_ctx, ListChaptersArgs()))["chapters"] == []
    assert asyncio.run(_read_chapter(missing_pos_ctx, ReadChapterArgs(chapter_id=chapters[0]["id"]))) == {
        "available": False,
        "message": "requested material unavailable",
    }


def test_unpositioned_future_chapter_cannot_bypass_reader_scope_via_high_ordinal(tmp_path):
    store, _notes, chapters, positions, *_rest = _scene(tmp_path)
    # Create chapter 2's reader position with a high ordinal (10.0).
    high_pos = store.create_position(label="第2幕高序号", chapter_id=chapters[1]["id"], ordinal=10.0)
    # Add chapter 4 with NO story_positions row (sequence index 3 -> index + 1.0 = 4.0 < 10.0).
    ch4 = store.create_chapter(note_path="chapters/04.md", title="第4章 未定位", status="drafting")
    # Also ensure chapter 1 (before chapter 2) with no position still allows? Just test ch4 denied.
    scope = _reader_scope(store, reader_position_id=high_pos["id"])
    assert scope.decision(chapters[1]["id"])["allowed"] is True
    future = scope.decision(ch4["id"])
    assert future["allowed"] is False
    assert future["reason"] == "reader_scope_future_chapter"
    # Verify unpositioned chapter earlier in sequence IS allowed.
    store2 = StoryStateStore(tmp_path / "vault2", project_id="beta")
    store2.create_project(project_id="beta", name="Beta")
    b_ch1 = store2.create_chapter(note_path="chapters/01.md", title="第1章", status="drafting")
    b_ch2 = store2.create_chapter(note_path="chapters/02.md", title="第2章", status="drafting")
    b_ch3 = store2.create_chapter(note_path="chapters/03.md", title="第3章", status="drafting")
    b_pos2 = store2.create_position(label="第2幕", chapter_id=b_ch2["id"], ordinal=10.0)
    scope2 = _reader_scope(store2, reader_position_id=b_pos2["id"])
    assert scope2.decision(b_ch1["id"])["allowed"] is True
    assert scope2.decision(b_ch2["id"])["allowed"] is True
    assert scope2.decision(b_ch3["id"])["allowed"] is False
    assert scope2.decision(b_ch3["id"])["reason"] == "reader_scope_future_chapter"


def test_reader_scope_cannot_escalate_in_child_runner(tmp_path):
    from backend.agent_child_policy import REFUSAL_SCOPE_NOT_NARROWER
    from backend.agent_child_runner import ReadonlyChildRunner, _scope_not_wider_than

    store, _notes, chapters, positions, entity, *_rest = _scene(tmp_path)
    reader_fact = build_scope_fact({"scope": "reader", "reader_position_id": positions[0]["id"]})

    # _scope_not_wider_than checks
    assert _scope_not_wider_than(
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
    ) is True
    assert _scope_not_wider_than(
        {"scope": "author"},
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
    ) is False
    assert _scope_not_wider_than(
        {"scope": "project"},
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
    ) is False
    assert _scope_not_wider_than(
        {"scope": "pov", "viewer_entity_id": entity["id"]},
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
    ) is False
    assert _scope_not_wider_than(
        {"scope": "reader", "reader_position_id": positions[1]["id"]},
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
    ) is False
    assert _scope_not_wider_than(
        {"scope": "reader", "reader_position_id": ""},
        {"scope": "reader", "reader_position_id": positions[0]["id"]},
    ) is False

    # _registration_scope_fact refuses viewer/position escalation under reader parent
    runner = ReadonlyChildRunner(
        registry=None,
        journal=None,
        story_store=store,
        notes_root=None,
        stream_fn=None,
        model=None,
        parent_context=None,  # type: ignore[arg-type]
        scope_refs=(),
        parent_remaining_budget=10.0,
        visible_tool_names=(),
        child_run_id_factory=lambda: "child-test",
        scope_fact=reader_fact,
    )
    req_viewer = ChildRequest(
        instruction="试探视角",
        budget_amount=4.0,
        viewer_entity_id=entity["id"],
        story_position_id=positions[0]["id"],
    )
    fact, code, _reason = runner._registration_scope_fact(req_viewer)
    assert fact is None
    assert code == REFUSAL_SCOPE_NOT_NARROWER

    req_wider_pos = ChildRequest(
        instruction="试探后续位置",
        budget_amount=4.0,
        story_position_id=positions[2]["id"],
    )
    fact2, code2, _reason2 = runner._registration_scope_fact(req_wider_pos)
    assert fact2 is None
    assert code2 == REFUSAL_SCOPE_NOT_NARROWER
