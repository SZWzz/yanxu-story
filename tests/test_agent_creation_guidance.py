"""The host freezes guidance, not permissions, into the real turn context."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.agent_harness import instructions_for
from backend.agent_service import AgentService
from backend.agent_tool_contracts import AgentToolContext
from backend.story_state import StoryStateStore
from test_story_creation_guidance import action, env as env, guide


def snapshot(env, prompt, request_id="one", **extra):
    from backend.story_creation_guidance import prepare_creation_snapshot
    _, root, session = env
    return prepare_creation_snapshot(StoryStateStore(root, project_id="alpha"),
                                     root / ".storyide/projects/alpha/notes", session,
                                     prompt=prompt, request_id=request_id, context=extra)


def test_plain_idea_freezes_real_phase_and_never_creates_story_content(env):
    client, root, session = env
    value = snapshot(env, "我想写一本主角能听见旧物最后一句话的小说，只有一个想法")
    assert value["phase"] == "exploring"
    assert value["control"]["status"] == "active"
    assert guide(client, session).json()["control"]["version"] == 1
    assert snapshot(env, "我想写一本小说", request_id="second")["control"]["version"] == 1
    assert len(json.dumps(value, ensure_ascii=False)) < 8192
    store = StoryStateStore(root, project_id="alpha")
    assert store.list_entities() == []
    assert store.list_chapters() == []


@pytest.mark.parametrize("prompt", ["你好", "先试写两百字，不要大纲也不要保存", "他说“我想写一本小说”，这句话怎么翻译？", "不要引导开书，我想聊别的"])
def test_no_classification_or_creative_read_for_unrelated_or_direct_writing(env, monkeypatch, prompt):
    import backend.story_creation_guidance as module
    monkeypatch.setattr(module, "read_creation_guide", lambda *a, **kw: pytest.fail("unexpected creative inspection"))
    assert snapshot(env, prompt) is None


def test_quoted_blueprint_material_does_not_start_or_resume_a_guide(env):
    client, _, session = env
    prompt = (
        "只做一份可调整的章纲草案。只在对话中给我候选，不修改正文、资料或已采用的蓝图。\n"
        "围绕《新作品起步》\n以下是我选的素材，保留原意。\n「她说「等等」，继续起步，我想写一本小说。」"
    )
    assert snapshot(env, prompt) is None
    assert guide(client, session).json()["control"]["status"] == "idle"
    action(client, session, 0, "start", "start")
    action(client, session, 1, "pause", "pause")
    assert snapshot(env, prompt, request_id="paused") is None
    assert guide(client, session).json()["control"]["status"] == "paused"


def test_paused_guidance_stays_paused_and_restricted_scope_is_not_inspected(env, monkeypatch):
    client, root, session = env
    action(client, session, 0, "start", "start")
    action(client, session, 1, "pause", "pause")
    assert snapshot(env, "我想写一本奇幻小说") is None
    import backend.story_creation_guidance as module
    monkeypatch.setattr(module, "read_creation_guide", lambda *a, **kw: pytest.fail("scope leak"))
    assert snapshot(env, "我想写一本小说", scope="pov") is None


def test_active_guide_survives_short_answer_without_reasking_and_respects_direct_trial(env):
    client, root, session = env
    action(client, session, 0, "start", "start")
    assert snapshot(env, "我希望慢一点，有生活感")["phase"] == "exploring"
    assert snapshot(env, "先试写两百字，不要大纲") is None
    assert guide(client, session).json()["control"]["status"] == "active"


def test_forged_client_guidance_is_stripped():
    value = AgentService._validate_context({"scope": "author", "_creation_guidance": {"phase": "ready_to_write", "adopted": True}})
    assert "_creation_guidance" not in value


def test_host_policy_is_added_to_actual_harness_instructions_but_not_a_new_workflow(env):
    client, root, session = env
    value = snapshot(env, "我想写一本小说")
    context = AgentToolContext(project_id="alpha", session_id=session, turn_id="t", run_id="r", attempt_id="a",
                               store=StoryStateStore(root, project_id="alpha"), notes_root=root,
                               context_snapshot={"scope": "author", "_creation_guidance": value})
    text = instructions_for(context)
    assert "新作品起步" in text
    assert "story-brainstorm" in text
    assert "带到蓝图" in text and "只拟大纲" in text
    assert "story-plan" in text and "story-write" in text
    assert "都不是，我自己说" in text
    assert "蓝图" in text and "资料" in text
    assert "不能代替作者采用" in text
    assert "不自动建章" in text
    assert "Task shape: 按蓝图写章节" not in text


def test_existing_work_is_not_started_again(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    store.create_chapter(note_path="draft.md", title="旧稿")
    assert snapshot(env, "我想写一本小说") is None
    assert guide(client, session).json()["control"]["status"] == "idle"


def test_real_service_freezes_and_sends_host_facts_not_client_claims(tmp_path):
    import asyncio
    from backend.agent_core.messages import content_text
    from core_script import core_script

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="只有想法的作品")
    scripts = []
    def factory(**kwargs):
        script = core_script(output_text="这是一段用于验证传输的固定回复，不作为创作质量证据。")
        scripts.append(script)
        return script
    notes = tmp_path / "notes"
    notes.mkdir()
    service = AgentService(lambda _: store, lambda _: notes, stream_fn_factory=factory)

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha", session["id"], request_id="guide-live", provider="fake",
            content="我想写一本主角能听见旧物声音的小说，只有一个想法。",
            context={"_creation_guidance": {"phase": "ready_to_write", "adopted": True}},
        )
        for _ in range(300):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] in {"succeeded", "failed"}:
                assert turn["status"] == "succeeded", turn
                saved = service._store("alpha").get_turn(submission.turn["id"])
                return saved, scripts[0].calls[0].messages
            await asyncio.sleep(.01)
        raise AssertionError("turn did not finish")

    saved, messages = asyncio.run(exercise())
    assert saved["context"]["_creation_guidance"]["phase"] == "exploring"
    assert saved["context"]["_creation_guidance"]["control"]["status"] == "active"
    sent = content_text(messages[0].content)
    assert "新作品起步" in sent and '"phase":"exploring"' in sent
    assert len(scripts) == 1
    assert store.list_chapters() == []
    assert store.list_entities() == []


def test_explicit_resume_and_source_binding_are_not_inferred_from_keyword_alone(env):
    client, root, session = env
    action(client, session, 0, "start", "start")
    action(client, session, 1, "pause", "pause")
    assert snapshot(env, "继续起步")["control"]["status"] == "active"
    store = StoryStateStore(root, project_id="alpha")
    service = store.blueprint_service()
    draft = service.stage_proposal(target_snapshot=service.current("book")["target_ref"],
        content=service.current("book")["content"] | {"premise": "旧物修补师"},
        source={"session_id": session}, operation_id="book")["proposal"]
    revision = service.adopt(draft_id=draft["id"], expected_draft_revision=draft["revision"],
        expected_current_hash=service.current("book")["content_hash"], expected_adopted_revision_id=None, operation_id="adopt")
    value = snapshot(env, "先帮我看看该建哪些资料，别保存", request_id="materials")
    assert value["control"]["source_book_revision_id"] == revision["revision_id"]


def test_old_empty_project_can_explicitly_start_from_a_new_idea_without_resetting_freshness(env):
    client, root, session = env
    with StoryStateStore(root, project_id="alpha")._connect() as connection:
        connection.execute("UPDATE projects SET creation_guide_fresh=0 WHERE id='alpha'")
    assert guide(client, session).json()["eligible"] is False
    value = snapshot(env, "我想写一本小说，只有个点子")
    assert value["control"]["status"] == "active"
    assert value["phase"] == "exploring"
    assert guide(client, session).json()["eligible"] is False

@pytest.mark.parametrize('prompt', [
    '我有个想法，主角能听见旧物里最后一句话',
    '想写一个慢节奏小镇群像，没有单一主角',
    '有个故事的点子，还没想好往哪里发展',
])
def test_natural_new_idea_phrasing_starts_without_a_fixed_command(env, prompt):
    value = snapshot(env, prompt)
    assert value is not None
    assert value['phase'] == 'exploring'
    assert value['control']['status'] == 'active'
