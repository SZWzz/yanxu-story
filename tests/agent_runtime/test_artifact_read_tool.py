"""`artifact.read` 宿主适配器：形状对得上、引用不放宽、读得回原文、错误不炸回合。

C4 的另一半（投影侧 `bounded_tool_output`）随包而来，视图最后一句让模型去读原文；这个文件钉的是
宿主这一半 —— **视图与工具必须互相认得**（视图给出的 `artifact_ref` 真的能被这张工具读回来），
以及三种模型侧错误（把路径当引用、引用不属于本 store、offset 越界）都变成模型看得见的错误结果，
而不是把整回合炸掉、也不是假装读到了东西。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from yanxu_harness.context.artifacts import (
    InMemoryArtifactStore,
    ToolOutputPolicy,
    bounded_tool_output,
)

from backend.agent_runtime.artifact_read_tool import (
    ARTIFACT_READ_CATEGORY,
    ARTIFACT_READ_RESULT_HEADROOM,
    ARTIFACT_READ_TOOL_NAME,
    ArtifactReadArgs,
    artifact_read_tool,
)
from backend.agent_tool_outcomes import ToolArgsInvalid


class _ContextStub:
    """包的 handler 不看 context（读取策略由调用方围着它做），这里只当占位。"""


def _store() -> InMemoryArtifactStore:
    return InMemoryArtifactStore(max_bytes=64 * 1024 * 1024)


def _bounded(store, original: str, *, head: int = 1_200, tail: int = 800):
    policy = ToolOutputPolicy(max_chars=4_000, head_chars=head, tail_chars=tail)
    return bounded_tool_output(
        original, policy=policy, store=store, call_id="call-1", tool_name="read_file"
    )


def _text(result) -> str:
    return result["content"][0]["text"]


def test_the_view_the_package_prints_can_be_read_back_with_this_tool() -> None:
    """端到端形状：包给出的视图 → 视图里的引用 → 这张工具读回原文（C4 的连接处）。"""

    store = _store()
    original = "".join(f"第{i}段。" for i in range(6_000))
    view = _bounded(store, original)
    assert "artifact_ref=" in view.text, "包的视图里没有引用，那这个用例就没有对象"
    reference = re.search(r"artifact_ref=(sha256:[0-9a-f]+)", view.text).group(1)

    tool = artifact_read_tool(store)
    first = tool.handler(_ContextStub(), ArtifactReadArgs(artifact_ref=reference, offset=0))
    text = _text(first)
    assert text.startswith(f"[artifact {reference}: {len(original)} characters total")
    assert original[:200] in text, "读回来的不是原文开头"
    assert first["details"]["truncated"] is True, "原文比一次读取窗口大，必须说还有更多"

    # 按工具给的 next offset 分步走，能把原文**完整**取回来（不是"只能读一次"，
    # 也不是"读到一半少一截"）：每一步都逐字符对上原文。
    seen = 0
    for _ in range(10):
        read = tool.handler(
            _ContextStub(), ArtifactReadArgs(artifact_ref=reference, offset=seen)
        )
        body = _text(read)
        window = body.split("\n", 1)[1].split("\n[next offset: ", 1)[0]
        assert original[seen : seen + len(window)] == window, f"第 {seen} 字符起的这一段和原文不一致"
        assert read["details"]["returned_from"] == seen
        seen += len(window)
        if not read["details"]["truncated"]:
            break
    else:  # pragma: no cover - 走 10 步还没读完说明窗口小得离谱
        raise AssertionError("分步读取十次还没到末尾")
    assert seen == len(original), f"原文 {len(original)} 字符，只走完了 {seen}"


def test_a_path_is_not_a_reference() -> None:
    """模型台词里出现过的路径不能变成一次读取：连参数模型都过不去。"""

    for bad in ("a.md", "/tmp/notes/a.md", "https://example.invalid/a", "sha256:", "路径"):
        with pytest.raises(ValidationError):
            ArtifactReadArgs(artifact_ref=bad)


def test_a_reference_from_another_store_is_an_error_result_not_a_crash() -> None:
    """跨项目/跨会话读不到：靠"这台 store 里没有这个 id"，翻成模型看得见的参数错误。"""

    mine = _store()
    other = _store()
    view = _bounded(other, "别处的原文。" * 2_000)

    tool = artifact_read_tool(mine)
    with pytest.raises(ToolArgsInvalid) as refusal:
        tool.handler(_ContextStub(), ArtifactReadArgs(artifact_ref=view.ref.artifact_id))
    assert view.ref.artifact_id in str(refusal.value), "错误里要说清是哪个引用读不到"


def test_an_offset_past_the_end_is_an_error_result() -> None:
    store = _store()
    view = _bounded(store, "短。" * 3_000)
    tool = artifact_read_tool(store)
    with pytest.raises(ToolArgsInvalid) as refusal:
        tool.handler(
            _ContextStub(),
            ArtifactReadArgs(artifact_ref=view.ref.artifact_id, offset=len("短。" * 3_000) + 1),
        )
    assert "past the end" in str(refusal.value)


def test_the_read_result_stays_inside_the_hosts_own_per_tool_limit() -> None:
    """宿主在**工具执行那一刻**还有一道自己的上限（`max_result_chars`）。

    读取结果必须整条（正文 + 段标注 + `next offset` 行）留在上限之内：那道老闸门要是把
    `next offset` 行砍掉，模型就只能读到一半而且**不知道还有下一段** —— 静默的原文丢失。
    """

    store = _store()
    tool = artifact_read_tool(store, max_chars=20_000)
    assert tool.max_result_chars == 20_000 + ARTIFACT_READ_RESULT_HEADROOM

    original = "字" * 60_000
    view = _bounded(store, original)
    result = tool.handler(_ContextStub(), ArtifactReadArgs(artifact_ref=view.ref.artifact_id))
    import json

    serialized = len(json.dumps(result, ensure_ascii=False))
    assert serialized <= tool.max_result_chars, (
        f"一次读取的完整结果有 {serialized} 字符，超过这张工具自己的上限 {tool.max_result_chars}"
    )
    assert "next offset" in _text(result), "提示下一段的行必须在上限之内"


def test_the_tool_is_read_only_and_registered_in_the_production_catalog() -> None:
    """只读工具（不需要批准），并且**已经进生产目录**（作者 2026-10-17 拍定 C4 = B 表 + W1）。

    注册的是"按调用时会话现造 store"的那一版（`session_artifact_read_tool`），所以这一步之所以能
    安全注册，前提正是原文落点已经定成 `agent_v2_tool_outputs`：有表、有 store，引用读得回来。
    """

    store = _store()
    tool = artifact_read_tool(store)
    assert tool.name == ARTIFACT_READ_TOOL_NAME == "artifact.read"
    assert tool.access == "read"
    assert tool.requires_approval is False
    assert tool.model_visible is True
    assert tool.side_effects == ()

    from backend.agent_tools import build_story_tool_registry

    registered = build_story_tool_registry().get("artifact.read")
    assert registered.access == "read"
    assert registered.requires_approval is False
    assert registered.category == ARTIFACT_READ_CATEGORY


def test_the_registered_tool_builds_its_store_from_the_calling_session(tmp_path) -> None:
    """注册版按 `AgentToolContext` 现造 store：本会话写进去的原文读得回，**另一个会话读不到**。"""

    from backend.agent_runtime.artifact_read_tool import session_artifact_read_tool
    from backend.agent_runtime.tool_output_store import AgentToolOutputStore, bounded_view_for
    from backend.agent_store import AgentStore
    from backend.story_state import StoryStateStore
    from backend.agent_tools import AgentToolContext

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    mine = journal.create_session(authorization_mode="ask")
    other = journal.create_session(authorization_mode="ask")
    store = AgentToolOutputStore(journal, session_id=mine["id"])
    view = bounded_view_for(
        store, "字" * 30_000, call_id="call-1", tool_name="read_file",
        head_chars=16_000, tail_chars=1_500, max_chars=18_000,
    )

    def context_for(session_id: str) -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha", session_id=session_id, turn_id="", run_id="run-1",
            attempt_id="attempt-1", store=story, notes_root=tmp_path / "notes",
            workspace_root=tmp_path / "notes", operation_journal=journal,
            worker_id="worker", lease_token="lease", authorization_mode="auto",
        )

    tool = session_artifact_read_tool()
    read = tool.handler(context_for(mine["id"]), ArtifactReadArgs(artifact_ref=view.ref.artifact_id))
    assert view.ref.artifact_id in _text(read)
    assert "字" in _text(read), "本会话应当读得回原文"

    with pytest.raises(ToolArgsInvalid) as refusal:
        tool.handler(context_for(other["id"]), ArtifactReadArgs(artifact_ref=view.ref.artifact_id))
    assert "does not hold" in str(refusal.value), str(refusal.value)


def test_a_context_without_a_journal_is_refused_instead_of_reading_anything() -> None:
    from backend.agent_runtime.artifact_read_tool import session_artifact_read_tool
    from backend.agent_tools import AgentToolContext

    tool = session_artifact_read_tool()
    bare = AgentToolContext(
        project_id="alpha", session_id="s", turn_id="", run_id="r", attempt_id="a",
        store=object(), notes_root=Path("/tmp"), workspace_root=Path("/tmp"),
        operation_journal=None, worker_id="w", lease_token="l", authorization_mode="ask",
    )
    with pytest.raises(ToolArgsInvalid):
        tool.handler(bare, ArtifactReadArgs(artifact_ref="sha256:" + "a" * 64))
