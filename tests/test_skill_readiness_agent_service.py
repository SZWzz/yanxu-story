from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

from backend.agent_service import AgentService
from backend.agent_core.messages import get_current_system_prompt, get_current_tools
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from core_script import CoreScript, core_script


def _service(tmp_path: Path, script: CoreScript) -> tuple[AgentService, StoryStateStore, dict[str, Any]]:
    notes_root = tmp_path / "notes"
    workspace_root = tmp_path / "workspace"
    notes_root.mkdir()
    workspace_root.mkdir()
    store = StoryStateStore(notes_root, project_id="sr20")
    store.create_project(project_id="sr20", name="SR20")

    chapter_text = "顾宁走进城门，发现示例人物留下的药方。"
    chapter_path = notes_root / "chapter-3.md"
    chapter_path.write_text(chapter_text, encoding="utf-8")
    chapter = store.create_chapter(
        note_path=chapter_path.name,
        title="第三章",
        content_hash=hashlib.sha256(chapter_text.encode("utf-8")).hexdigest(),
        content_length=len(chapter_text),
    )
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes_root,
        workspace_root_provider=lambda _project_id: workspace_root,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        tool_routing_mode="routed",
        tool_routing_strategy="rules",
        heartbeat_interval=0.01,
    )
    session = service.create_session("sr20", chapter_id=chapter["id"])
    return service, store, {"chapter": chapter, "session": session, "notes_root": notes_root}


async def _submit_and_wait(
    service: AgentService,
    session_id: str,
    *,
    request_id: str,
    prompt: str,
    chapter_id: str,
    skills: list[dict[str, str]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    submission = await service.submit_message(
        "sr20",
        session_id,
        request_id=request_id,
        content=prompt,
        context={"scope": "author", "chapter_id": chapter_id, "query": prompt},
        skills=skills,
        provider="scripted",
    )
    assert submission.turn is not None
    for _ in range(500):
        timeline = service.timeline("sr20", session_id)
        turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
        if turn["status"] in {"succeeded", "failed", "waiting_user"}:
            return turn, timeline
        await asyncio.sleep(0.01)
    raise AssertionError("scripted AgentService turn did not settle")


def _messages_text(context: Any) -> str:
    parts: list[str] = []
    for message in getattr(context, "messages", ()) or ():
        content = getattr(message, "content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, (list, tuple)):
            parts.extend(str(getattr(block, "text", "")) for block in content)
        else:
            parts.append(str(content))
    return "\n".join(parts)


def _requested_tool_names(script: CoreScript) -> list[str]:
    names: list[str] = []
    for context in script.calls:
        for message in getattr(context, "messages", ()) or ():
            content = getattr(message, "content", ()) or ()
            for block in content if isinstance(content, (list, tuple)) else ():
                if getattr(block, "type", None) == "toolCall":
                    name = getattr(block, "name", None)
                    if isinstance(name, str):
                        names.append(name)
    return names


def _system_prompt(context: Any) -> str:
    return get_current_system_prompt(context.messages)


def _declared_tool_names(context: Any) -> set[str]:
    return {tool.name for tool in get_current_tools(context.messages)}


def test_agent_service_injects_selected_builtin_prose_skill_into_installed_harness(tmp_path: Path):
    script = core_script(output_text="已按原有叙述声音完成润色。")
    service, _store, scope = _service(tmp_path, script)
    session_id = scope["session"]["id"]
    chapter_id = scope["chapter"]["id"]

    catalog = service.list_project_skills(
        "sr20", session_id, context={"scope": "author", "chapter_id": chapter_id}
    )
    selected = next(item for item in catalog["items"] if item["name"] == "humanized-chinese-prose")

    async def run():
        try:
            turn, _timeline = await _submit_and_wait(
                service,
                session_id,
                request_id="sr20-selected-prose",
                prompt="请润色第三章，保留顾宁的叙述声音。",
                chapter_id=chapter_id,
                skills=[{"name": selected["name"], "fingerprint": selected["fingerprint"]}],
            )
            return turn
        finally:
            await service.shutdown(grace_seconds=1)

    turn = asyncio.run(run())
    assert turn["status"] == "succeeded", turn
    assert script.calls
    system_prompt = _system_prompt(script.calls[0])
    assert "<selected-agent-skills>" in system_prompt
    assert "humanized-chinese-prose" in system_prompt
    assert "Change how the text says something, not what happened" in system_prompt
    assert "does not grant tools, permissions, or authority" in system_prompt
    assert "not a cleanup applied only when the author complains" in system_prompt


def test_agent_service_loads_anti_ai_reference_only_on_explicit_prose_request(tmp_path: Path):
    script = core_script(
        call_tools=["view_skill"],
        args_for={
            "view_skill": {
                "name": "humanized-chinese-prose",
                "path": "references/anti-ai-patterns-zh.md",
            }
        },
        output_text="已按参考检查具体表达。",
    )
    service, _store, scope = _service(tmp_path, script)

    async def run():
        try:
            turn, _timeline = await _submit_and_wait(
                service,
                scope["session"]["id"],
                request_id="sr20-anti-ai-reference",
                prompt="请把这段正文去AI味，检查空泛拔高和模板化连接。",
                chapter_id=scope["chapter"]["id"],
            )
            return turn
        finally:
            await service.shutdown(grace_seconds=1)

    turn = asyncio.run(run())
    assert turn["status"] == "succeeded", turn
    assert _requested_tool_names(script) == ["view_skill"]
    assert "view_skill" in _declared_tool_names(script.calls[0])
    assert "模板化连接和老师腔" in _messages_text(script.calls[1])
    assert "机械禁用词" in _messages_text(script.calls[1])


def test_agent_service_ordinary_chapter_question_does_not_load_prose_skill_body(tmp_path: Path):
    script = core_script(
        call_tools=["read_chapter"],
        output_text="只依据章节正文回答。",
    )
    service, _store, scope = _service(tmp_path, script)
    script.args_for["read_chapter"] = {"chapter_id": scope["chapter"]["id"]}

    async def run():
        try:
            turn, _timeline = await _submit_and_wait(
                service,
                scope["session"]["id"],
                request_id="sr20-ordinary-question",
                prompt="只根据第三章原文，说说顾宁现在在做什么。",
                chapter_id=scope["chapter"]["id"],
            )
            return turn
        finally:
            await service.shutdown(grace_seconds=1)

    turn = asyncio.run(run())
    assert turn["status"] == "succeeded", turn
    assert _requested_tool_names(script) == ["read_chapter"]
    system_prompt = _system_prompt(script.calls[0])
    assert "<selected-agent-skills>" not in system_prompt
    assert "Change how the text says something, not what happened" not in system_prompt


def test_agent_service_reads_chapter_and_relationship_in_first_provider_batch(tmp_path: Path):
    script = core_script(
        call_tools=["read_chapter", "list_story_relationships"],
        args_for={
            "read_chapter": {"chapter_id": "chapter-3"},
            "list_story_relationships": {"entity_id": "gu-ning", "limit": 10},
        },
        output_text="关系结果以本章正文和故事资料为准。",
    )
    service, store, scope = _service(tmp_path, script)
    gu_ning = store.create_entity(kind="character", name="顾宁", summary="矿工")
    shen_yan = store.create_entity(kind="character", name="示例人物", summary="药师")
    script.args_for["read_chapter"] = {"chapter_id": scope["chapter"]["id"]}
    store.create_relationship(
        source_entity_id=gu_ning["id"],
        target_entity_id=shen_yan["id"],
        relation_type="friend",
    )
    script.args_for["list_story_relationships"]["entity_id"] = gu_ning["id"]

    async def run():
        try:
            turn, _timeline = await _submit_and_wait(
                service,
                scope["session"]["id"],
                request_id="sr20-relationship-read",
                prompt="帮我查下第三章人物关系，只读，不要改。",
                chapter_id=scope["chapter"]["id"],
            )
            return turn
        finally:
            await service.shutdown(grace_seconds=1)

    turn = asyncio.run(run())
    assert turn["status"] == "succeeded", turn
    assert script.calls
    declared = _declared_tool_names(script.calls[0])
    assert {"read_chapter", "list_story_relationships", "get_story_relationship"} <= declared
    assert not ({"write_chapter", "write_entity_change", "write_relationship_change"} & declared)
    assert _requested_tool_names(script) == ["read_chapter", "list_story_relationships"]
    later_text = _messages_text(script.calls[-1])
    assert "顾宁" in later_text and "示例人物" in later_text and "friend" in later_text
