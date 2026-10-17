"""性能决定（作者 2026-10-17）：只缓存**静态声明**，动态资格每轮现算。

三条判据，分别对应作者那句话的三个分句：

1. **静态形状缓存命中**：同一份 args 模型第二次取 schema 不再调用 pydantic（否则缓存等于没有）；
2. **共享对象不可被改**：拿到的必须是一份隔离副本，就地改它不影响下一次（否则"缓存"会变成
   跨回合的脏数据源）；
3. **动态判定不许缓存**：可见集、授权资格每一轮都重新算 —— 同一个工具在 A 轮可见、B 轮被藏起来，
   声明缓存命中不能把它带回来。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.agent_runtime import tools as runtime_tools
from backend.agent_runtime.tool_exposure import _tool_declaration_record_from_definition
from backend.agent_tools import build_story_tool_registry


def _definition(name: str = "read_document"):
    return build_story_tool_registry().get(name)


def test_the_second_read_of_one_schema_does_not_ask_pydantic_again(monkeypatch) -> None:
    """缓存必须真的命中：第二次取 schema 时 pydantic 的 `model_json_schema` 不再被调用。"""

    definition = _definition()
    calls: list[int] = []
    original = definition.args_model.model_json_schema

    def counted(*args, **kwargs):  # noqa: ANN001 - 只是包一层计数
        calls.append(1)
        return original(*args, **kwargs)

    runtime_tools._cached_args_schema.cache_clear()
    monkeypatch.setattr(definition.args_model, "model_json_schema", counted)
    first = runtime_tools.args_schema_for_projection(definition.args_model)
    second = runtime_tools.args_schema_for_projection(definition.args_model)
    assert first == second
    assert len(calls) == 1, f"同一份 schema 被生成了 {len(calls)} 次，缓存没命中"


def test_each_caller_gets_an_isolated_copy_so_mutation_cannot_leak(monkeypatch) -> None:
    """作者要求"避免共享对象被修改"：改到手的那份，下一次必须还是干净的。"""

    definition = _definition()
    runtime_tools._cached_args_schema.cache_clear()
    first = runtime_tools.args_schema_for_projection(definition.args_model)
    first["properties"] = {"tampered": True}
    second = runtime_tools.args_schema_for_projection(definition.args_model)
    assert "tampered" not in second.get("properties", {}), "缓存被调用方就地改脏了"
    # 声明记录也走同一条路：它拿到的同样是副本。
    record = _tool_declaration_record_from_definition(definition)
    record["parameters"]["properties"] = {"tampered": True}
    assert "tampered" not in _tool_declaration_record_from_definition(definition)["parameters"]["properties"]


def test_the_visible_set_is_recomputed_each_turn_even_though_declarations_are_cached(tmp_path) -> None:
    """动态资格不许被缓存：可见集每轮现算（`run_bash` 由授权模式决定，`model_visible` 之外）。

    `Registry.visible_definitions(context)` 是"模型能看见哪些工具"的唯一判定处（它自己写着这句话）。
    这一格用**授权模式**当动态输入：`ask` 下命令工具不露面、`full` 下同一个工具露面 —— 两次调用之间
    它的 schema 早已在缓存里，如果缓存把资格一起固定住，第二次就拿不回它。
    """

    from backend.agent_store import AgentStore
    from backend.agent_tools import AgentToolContext, build_story_tool_registry as _registry
    from backend.story_state import StoryStateStore

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="ask")
    registry = _registry()

    def context(mode: str) -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha", session_id=session["id"], turn_id="t", run_id="r",
            attempt_id="a", store=story, notes_root=Path(tmp_path), workspace_root=Path(tmp_path),
            operation_journal=journal, worker_id="w", lease_token="l",
            authorization_mode=mode, context_snapshot={"scope": "author"},
        )

    runtime_tools._cached_args_schema.cache_clear()
    asked = {item.name for item in registry.visible_definitions(context("ask"))}
    full = {item.name for item in registry.visible_definitions(context("full"))}
    assert "run_bash" in full, "夹具前提不成立：full 模式下命令工具应当露面"
    assert "run_bash" not in asked, "动态判定被缓存了：ask 模式下仍看得见 full 才该出现的工具"
    # 顺带证明这条通路根本没碰 schema 缓存：资格判定是纯过滤，缓存只服务声明正文。
    assert runtime_tools._cached_args_schema.cache_info().currsize == 0


def test_cached_and_fresh_schemas_are_equal_for_every_registered_tool() -> None:
    """缓存不能改变任何一条声明的内容：逐个与"现算一份"比对。"""

    runtime_tools._cached_args_schema.cache_clear()
    registry = build_story_tool_registry()
    for definition in registry.definitions():
        cached = _tool_declaration_record_from_definition(definition)
        fresh = {
            "name": definition.name,
            "description": definition.description,
            "parameters": definition.args_model.model_json_schema(),
        }
        assert cached == fresh, definition.name
