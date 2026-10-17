"""C4 端到端（作者 2026-10-17 定：B 新表 + W1 执行时定形）。

三件事必须同时成立，缺一条就等于"原文丢了"或"引用读不回来"：

1. **执行那一刻**就把原文存进 `agent_v2_tool_outputs`，模型看到的是有界视图（头 + 尾 + 少掉多少 +
   `artifact_ref`），**不是** `payload_too_large`；
2. 视图里的 `artifact_ref` 能被 `artifact.read` **分步读完整個原文**（逐字符对上），并且
   **跨会话读不到**；
3. 原文**不进作者成果列表**（`list_artifacts` 看不到它），会话删除时随级联一起消失。

另有一条守"退路"：存不进去时退回宿主原来的 `payload_too_large`，**不发一个读不回来的引用**。
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from backend.agent_store import AgentStore
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_tools import AgentToolContext, ToolDefinition, build_story_tool_registry
from backend.agent_runtime.tool_output_store import (
    TOOL_OUTPUT_HEAD_CHARS,
    TOOL_OUTPUT_MAX_CHARS,
    TOOL_OUTPUT_TAIL_CHARS,
)
from backend.story_state import StoryStateStore

HUGE_TEXT = "".join(f"第{i:05d}行：灯塔的光每六秒扫过一次。\n" for i in range(2_000))


def _world(tmp_path, *, max_result_chars: int = 20_000):
    (tmp_path / "notes").mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="c4", prompt="读一下大文件")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="w")
    registry = build_story_tool_registry()

    from pydantic import BaseModel

    class _NoArgs(BaseModel):
        """fixture 工具不需要参数：这里量的是 C4 的落点，不是某个具体读工具的语义。"""

    def big_document(_ctx, _args):
        return {"text": HUGE_TEXT, "path": "notes/huge.md"}

    registry.register(
        ToolDefinition(
            name="read_big_document",
            description="fixture: returns a deliberately huge document",
            args_model=_NoArgs,
            category="workspace.read",
            access="read",
            handler=big_document,
            max_result_chars=max_result_chars,
        )
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path / "notes",
        operation_journal=journal,
        worker_id="w",
        lease_token=attempt["lease_token"],
        authorization_mode="auto",
        # 作者范围：这个 fixture 测的是 C4 的原文落点，不是 POV 过滤（POV 过滤有自己的用例）。
        context_snapshot={"scope": "author"},
    )
    return story, journal, session, registry, context


def _call(registry, context, name: str, call_id: str, **arguments):
    import asyncio

    return asyncio.run(
        run_gateway_tool(registry, context, name=name, tool_call_id=call_id, args=arguments)
    )


def _read_details(result) -> dict:
    """`artifact.read` 的结果同样被网关序列化进 `content[0].text`。"""

    text = _text(result)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return parsed.get("details") or {}


def _read_window(result) -> str:
    text = _text(result)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return ""
    content = parsed.get("content") or []
    if not content:
        return ""
    first = content[0]
    body = first.get("text") if isinstance(first, dict) else getattr(first, "text", "")
    return str(body or "").split("\n", 1)[1].split("\n[next offset: ", 1)[0]


def _payload(result) -> dict:
    """网关把宿主返回的 dict 序列化进 `content[0].text`；这里还原成模型真正读到的那一份。"""

    text = _text(result)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _text(result) -> str:
    if isinstance(result, str):
        return result
    content = result.get("content") if isinstance(result, dict) else None
    if isinstance(content, list) and content:
        first = content[0]
        if isinstance(first, dict):
            return str(first.get("text") or "")
        return str(getattr(first, "text", "") or "")
    return json.dumps(result, ensure_ascii=False)


def test_an_over_limit_result_is_offloaded_and_the_model_gets_a_reference(tmp_path):
    story, journal, session, registry, context = _world(tmp_path)

    result = _call(registry, context, "read_big_document", "call-big")
    text = _text(result)

    # 1. 模型拿到的是视图，不是 payload_too_large。
    assert "payload_too_large" not in text
    assert "artifact_ref=sha256:" in text, text[:400]
    assert "characters omitted" in text
    details = _payload(result)["details"]["bounded_output"]
    assert details["omitted_chars"] > 0
    assert details["store_durability"] == "durable"

    # 2. 结果整条仍在该工具自己的上限之内（否则宿主那道闸门会把引用行砍掉）。
    assert len(json.dumps(_payload(result), ensure_ascii=False)) <= 20_000

    # 3. 原文真的进了 B 表，且只在那个会话里。
    with sqlite3.connect(story.agent_db_path) as connection:
        row = connection.execute(
            "SELECT project_id, session_id, char_length, source_tool_name "
            "FROM agent_v2_tool_outputs WHERE artifact_id = ?",
            (details["artifact_id"],),
        ).fetchone()
    # 原文是**这条结果的完整 JSON 序列化**（模型本来会读到的那一份），不是裸文本。
    assert row[:2] == ("alpha", session["id"]) and row[3] == "read_big_document", row
    compact = json.dumps(
        {"text": HUGE_TEXT, "path": "notes/huge.md"}, ensure_ascii=False, separators=(",", ":")
    )
    assert row[2] == len(compact), (row[2], len(compact))

    # 4. 原文**不进作者成果列表**（它在自己的表里，不在 artifacts 里）。
    assert journal.list_artifacts(session["id"])["artifacts"] == []

    # 5. 用 artifact.read 分步读完整个原文，逐字符对上。
    # 原文是**这条结果的紧凑 JSON 序列化**（模型本来会读到的那一份），分步读回要逐字符对上它。
    original = json.dumps(
        {"text": HUGE_TEXT, "path": "notes/huge.md"}, ensure_ascii=False, separators=(",", ":")
    )
    seen = 0
    for _ in range(10):
        read = _call(
            registry, context, "artifact.read", "call-read",
            artifact_ref=details["artifact_id"], offset=seen,
        )
        body = _text(read)
        assert "artifact" in body
        window = _read_window(read)
        assert original[seen : seen + len(window)] == window, f"{seen} 起的这一段与原文不一致"
        seen += len(window)
        if not _read_details(read)["truncated"]:
            break
    assert seen == len(original), f"原文 {len(original)} 字符，只走完 {seen}"


def test_another_session_cannot_read_that_reference(tmp_path):
    _story, journal, _session, registry, context = _world(tmp_path)
    result = _call(registry, context, "read_big_document", "call-big")
    artifact_id = _payload(result)["details"]["bounded_output"]["artifact_id"]

    other = journal.create_session(authorization_mode="auto")
    elsewhere = AgentToolContext(
        project_id="alpha", session_id=other["id"], turn_id="", run_id="r", attempt_id="a",
        store=context.store, notes_root=context.notes_root, workspace_root=context.workspace_root,
        operation_journal=journal, worker_id="w", lease_token="l", authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    with pytest.raises(Exception) as refusal:
        _call(registry, elsewhere, "artifact.read", "call-read", artifact_ref=artifact_id)
    assert "does not hold" in str(refusal.value)


def test_the_original_disappears_with_the_session(tmp_path):
    story, journal, session, registry, context = _world(tmp_path)
    result = _call(registry, context, "read_big_document", "call-big")
    artifact_id = _payload(result)["details"]["bounded_output"]["artifact_id"]

    with sqlite3.connect(story.agent_db_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("DELETE FROM agent_v2_sessions WHERE id = ?", (session["id"],))
    with sqlite3.connect(story.agent_db_path) as connection:
        left = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_tool_outputs WHERE artifact_id = ?", (artifact_id,)
        ).fetchone()[0]
    assert left == 0, "会话删除后原文应当随级联一起消失（表上有 ON DELETE CASCADE）"


def test_when_the_result_does_not_fit_the_tools_cap_the_host_falls_back_too(tmp_path):
    """上限太小的工具放不下"头 + 尾 + 引用"：退回原来的 `payload_too_large`，不发读不回来的引用。"""

    _story, _journal, _session, registry, context = _world(tmp_path, max_result_chars=1_200)
    result = _call(registry, context, "read_big_document", "call-big")
    assert _payload(result).get("error") == "payload_too_large", result


def test_a_result_under_the_limit_is_untouched(tmp_path):
    _story, _journal, _session, registry, context = _world(tmp_path)
    result = _call(registry, context, "read_big_document", "call-small")
    small = _call(registry, context, "list_skills", "call-small-2")
    assert "bounded_output" not in _payload(small), "没超限的结果不许被动"
    assert "bounded_output" in _payload(result)["details"], "超限的那一条必须定形"


def test_the_retention_numbers_are_the_ones_the_author_picked() -> None:
    assert (TOOL_OUTPUT_HEAD_CHARS, TOOL_OUTPUT_TAIL_CHARS, TOOL_OUTPUT_MAX_CHARS) == (16_000, 1_500, 18_000)
