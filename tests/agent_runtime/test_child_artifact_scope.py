"""RB02：子任务的读回依赖闭包与**精确**引用授权。

三个缺口里的第一个（见 `docs/implementation/reviews/2026-10-19-child-budget-and-age-audit.md`）：
`get_story_rules` 返回 88,060 字符的有界视图并给出 `artifact_ref`，而孩子的工具集里没有
`artifact.read` —— 引用指向一段孩子永远读不回的原文。修复不是"把 hash 当通行证"，而是：

1. 服务端按最小闭包把**只读的协议依赖**装进孩子的注册表、持久计划与实际声明（RB-AC01）；
2. 引用签发与授权绑定 `project / child run / attempt / call / 内容 hash / 来源版本 / 范围`
   （RB-AC03–06）—— 同一个 session 里的父/兄弟引用默认读不到。

这一组用**真** `ReadonlyChildRunner` + 真账本 + 真工具注册表 + 脚本流跑，不调真实 Provider。
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import sys
from pathlib import Path

import pytest

from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from subagent_readback_fixtures import (  # noqa: E402
    ARTIFACT_READ_TOOL,
    MIDDLE_MARK,
    READBACK_DEPENDENCY_REASON,
    SIX_CHILD_BUSINESS_TOOLS,
    ReadbackScript,
    declared_tool_names,
    last_bounded_output,
    tool_result_messages,
    tool_result_text,
    write_readback_rules,
)

_CHILD_IDS = itertools.count(1)


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=60))


def _setup(tmp_path: Path, *, project_id: str = "alpha"):
    notes = tmp_path / "notes"
    fixture = write_readback_rules(notes)
    story = StoryStateStore(tmp_path / "vault", project_id=project_id)
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="readback", prompt="核对年龄口径")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id=project_id,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        worker_id="worker",
        lease_token=attempt["lease_token"],
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    return fixture, story, journal, turn, context


def _runner(journal, context, stream, **overrides):
    kwargs = {
        "registry": build_story_tool_registry(),
        "journal": journal,
        "story_store": context.store,
        "notes_root": context.notes_root,
        "stream_fn": stream,
        "model": None,
        "parent_context": context,
        "scope_refs": (),
        "parent_remaining_budget": 8.0,
        "visible_tool_names": SIX_CHILD_BUSINESS_TOOLS,
        "child_run_id_factory": lambda: f"child-readback-{next(_CHILD_IDS)}",
        "material_reader": lambda ref: None,
        "call_id": "call-readback-1",
        "model_action_id": "action-readback-1",
    }
    kwargs.update(overrides)
    return ReadonlyChildRunner(**kwargs)


def _request(**overrides):
    payload = {
        "instruction": "核对顾宁的年龄口径，资料很大时按引用读回中段。",
        "material_refs": (),
        "tools": SIX_CHILD_BUSINESS_TOOLS,
        # 4 次：读规则 + 按引用读回 + 收尾共 3 次，剩一格余量 —— 这一组验的是**读回闭包**，
        # 收尾窗口的语义归 RB03 的用例管。
        "budget": 4.0,
    }
    payload.update(overrides)
    return payload


def test_the_six_tool_child_gets_the_readback_dependency_without_asking_for_it(tmp_path):
    """RB-AC01：六个业务工具之外的读回依赖由**服务端**装进闭包，来源理由可查。"""

    _fixture, _story, journal, _turn, context = _setup(tmp_path)
    stream = ReadbackScript()
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))

    assert payload["status"] == "succeeded", payload
    tools = tuple(payload["authorization"]["tools"])
    assert set(SIX_CHILD_BUSINESS_TOOLS) <= set(tools), tools
    assert ARTIFACT_READ_TOOL in tools, (
        "孩子拿到了指向原文的 artifact_ref，却没有读回工具：这个引用永远读不回来"
    )
    dependencies = dict(payload["authorization"].get("dependency_tools") or {})
    assert dependencies.get(ARTIFACT_READ_TOOL) == READBACK_DEPENDENCY_REASON, (
        "依赖是服务端加的，来源理由必须机器可读，不能只写在提示词里"
    )

    # 模型第一次请求就应当看到这条声明 —— 「计划里加了、wire 上没有」等于没加。
    first_declared = declared_tool_names(stream.calls[0])
    assert ARTIFACT_READ_TOOL in first_declared, sorted(first_declared)

    # 六工具里没有被请求的写工具照旧不进闭包（依赖没有顺带放宽业务范围）。
    assert "write_chapter" not in tools
    # 依赖不是业务读权限：它读回的只是这一趟已经签发过的引用。
    assert payload["authorization"]["dropped_tools"] == []


def test_the_child_reads_the_middle_of_an_eighty_kilo_material_through_the_reference(tmp_path):
    """RB-AC03：88K 资料的中部内容靠 offset 读回，且读到的就是那一份原文。"""

    fixture, _story, journal, _turn, context = _setup(tmp_path)
    stream = ReadbackScript()
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))

    assert payload["status"] == "succeeded", payload
    # 有界视图把中段句挡在 head/tail 之外 —— 不读回就看不到它（判别力来自这一步）。
    view_texts = "\n".join(
        tool_result_text(message)
        for message in tool_result_messages(stream.calls[-2] if len(stream.calls) >= 2 else stream.calls[-1])
    )
    assert MIDDLE_MARK not in view_texts, "中段句出现在有界视图里，这条用例就没有判别力了"

    readbacks = [
        message
        for message in tool_result_messages(stream.calls[-1])
        if str(getattr(message, "tool_name", "")) == ARTIFACT_READ_TOOL
    ]
    assert readbacks, "脚本没有发出任何读回调用"
    read_text = tool_result_text(readbacks[-1])
    assert MIDDLE_MARK in read_text, "按 offset 读回的窗口里没有中段关键句"
    assert str(int(fixture["world_chars"])) in read_text or "characters total" in read_text, (
        "读回结果没有说明它是从多久的原文里取回哪一段"
    )
    # 恰好三次请求：读规则、读回、收尾。
    assert payload["budget"]["charged"] == 3.0, payload["budget"]
    assert journal.child_charged_requests(str(payload["source"]["child_run_id"])) == 3.0


def test_a_sibling_reference_in_the_same_session_cannot_be_read(tmp_path):
    """RB-AC04：同一个 session 里的未授权引用（父/兄弟）仍然读不到 —— 同 session 不是凭据。"""

    _fixture, _story, journal, _turn, context = _setup(tmp_path)
    from backend.agent_runtime.tool_output_store import AgentToolOutputStore

    # 父任务自己往同一个 session 里存了一份原文，并得到一个合法引用。
    parent_store = AgentToolOutputStore(journal, session_id=context.session_id, turn_id=context.turn_id)
    parent_ref = parent_store.put(b"parent-only bytes " * 100, source_call_id="parent-call").artifact_id
    assert parent_store.get(parent_ref), "父任务读不回自己刚存的原文，夹具已经坏了"

    # 另一个孩子（同项目、同 session）拿着这个引用去读：必须读不到。
    child_store = AgentToolOutputStore(
        journal,
        session_id=context.session_id,
        turn_id=context.turn_id,
        child={"child_run_id": "child-sibling", "attempt_id": "attempt-sibling", "call_id": "call-sibling"},
    )
    assert child_store.get(parent_ref) is None, "孩子读到了父任务/兄弟的引用：同 session 被当成了凭据"
    assert child_store.holds(parent_ref) is False
    # 工具面看到的也是明确的拒绝，且不会变成空结果（“读不到”不等于“原文里没有”）。
    tools = {definition.name: definition for definition in build_story_tool_registry().definitions()}
    readback = tools[ARTIFACT_READ_TOOL]
    child_context = dataclasses.replace(
        context,
        context_snapshot={
            **dict(context.context_snapshot),
            "_child_artifact_scope": {
                "child_run_id": "child-sibling",
                "attempt_id": "attempt-sibling",
            },
        },
    )
    with pytest.raises(Exception) as refusal:
        readback.handler(child_context, readback.args_model(artifact_ref=parent_ref, offset=0))
    message = str(refusal.value)
    assert parent_ref not in message or "not" in message.lower() or "找不到" in message or "artifact" in message.lower()


def test_an_unreadable_reference_never_becomes_a_silent_empty_success(tmp_path):
    """RB-AC05：读不回来必须是明确的拒绝，不能翻成空结果被模型当成"原文里没有"。"""

    _fixture, _story, journal, _turn, context = _setup(tmp_path)
    tools = {definition.name: definition for definition in build_story_tool_registry().definitions()}
    readback = tools[ARTIFACT_READ_TOOL]
    missing = "sha256:" + "0" * 64
    with pytest.raises(Exception) as refusal:
        readback.handler(context, readback.args_model(artifact_ref=missing, offset=0))
    assert "artifact" in str(refusal.value).lower() or missing in str(refusal.value)


def test_a_deployment_without_the_readback_tool_does_not_promise_a_reference(tmp_path):
    """RB-AC02：部署里根本没有读回依赖时，要么不签发引用，要么在派发前明确报告缺少能力。"""

    _fixture, _story, journal, _turn, context = _setup(tmp_path)
    stream = ReadbackScript()
    registry = build_story_tool_registry()
    # 把这个部署里唯一能读回原文的工具拿掉：模型再拿到 88K 的有界视图就等于拿到一个死引用。
    stripped = type(registry)(
        [definition for definition in registry.definitions() if definition.name != ARTIFACT_READ_TOOL]
    )
    runner = _runner(journal, context, stream, registry=stripped)
    payload = _run(runner.delegate(_request()))

    tools = tuple(payload.get("authorization", {}).get("tools") or ())
    if payload.get("status") == "succeeded":
        # 允许"不签发读回承诺"这条路：那它就不能把 88K 的资料截成视图后只说已读全。
        result_text = str(payload.get("findings") or "")
        assert MIDDLE_MARK in result_text or payload.get("missing_capability"), (
            "部署读不回原文，却给出一个没有缺项的完成结论"
        )
    else:
        assert payload.get("code") in {"child-readback-dependency-unavailable", "no-readonly-tools-available"}, payload


def test_a_cross_project_reference_is_not_readable_by_hash(tmp_path):
    """RB-AC05：跨项目/跨会话的引用在这一台 store 里根本不存在（结构隔离，不是额外判断）。"""

    _fixture, story, journal, _turn, context = _setup(tmp_path)
    from backend.agent_runtime.tool_output_store import AgentToolOutputStore

    store = AgentToolOutputStore(journal, session_id=context.session_id, turn_id=context.turn_id)
    ref = store.put(b"alpha bytes " * 50, source_call_id="alpha-call").artifact_id

    other = AgentStore(StoryStateStore(tmp_path / "vault", project_id="beta"))
    other_session = other.create_session(authorization_mode="auto")
    foreign = AgentToolOutputStore(other, session_id=other_session["id"], turn_id="")
    assert foreign.get(ref) is None, "换个项目读到了别的项目的原文"
    # 同一个项目、另一个会话：同样读不到（引用是按会话隔离的）。
    another = journal.create_session(authorization_mode="auto")
    elsewhere = AgentToolOutputStore(journal, session_id=another["id"], turn_id="")
    assert elsewhere.get(ref) is None


def test_a_scope_change_invalidates_previously_granted_references(tmp_path):
    """RB-AC05：引用仍按**原范围**核验 —— 范围指纹变了，旧引用不再可信。"""

    _fixture, _story, journal, _turn, context = _setup(tmp_path)
    from backend.agent_runtime.tool_output_store import AgentToolOutputStore

    child = journal.register_child_run_admitted(
        child_run_id="child-scope-1",
        parent_turn_id=context.turn_id,
        parent_attempt_id=context.attempt_id,
        parent_run_id=context.run_id,
        parent_task_id=context.turn_id,
        spawn_identity="spawn-scope-1",
        call_id="call-scope-1",
        instruction="核对",
        profile="readonly-analysis",
        tools=("get_story_rules",),
        scope_fact={"scope": "author", "version": 1, "fingerprint": "fp-before"},
    )[0]
    assert child["scope_fingerprint"] == "fp-before"
    child_store = AgentToolOutputStore(
        journal,
        session_id=context.session_id,
        turn_id=context.turn_id,
        child={"child_run_id": "child-scope-1", "attempt_id": "attempt-1", "scope_fingerprint": "fp-before"},
    )
    ref = child_store.put("读到的原文 ".encode("utf-8") * 100, source_call_id="call-1", source_tool_name="get_story_rules").artifact_id
    assert child_store.get(ref), "同一个孩子读不回自己刚读到的引用"

    # 范围事实变了（例如换了一个知识时点）：旧签发的引用必须失效。
    with journal._connect() as connection:  # noqa: SLF001
        connection.execute(
            "UPDATE agent_v2_child_runs SET scope_fingerprint = 'fp-after' "
            "WHERE project_id = ? AND child_run_id = 'child-scope-1'",
            (journal.project_id,),
        )
        connection.commit()
    changed = AgentToolOutputStore(
        journal,
        session_id=context.session_id,
        turn_id=context.turn_id,
        child={"child_run_id": "child-scope-1", "attempt_id": "attempt-1", "scope_fingerprint": "fp-after"},
    )
    assert changed.get(ref) is None, "范围换了之后旧引用仍然读得到"


def test_the_grant_survives_a_restart_and_is_not_issued_twice(tmp_path):
    """RB-AC06：签发记录跨进程可恢复、同一份字节不会重复发放。"""

    _fixture, story, journal, _turn, context = _setup(tmp_path)
    from backend.agent_runtime.tool_output_store import AgentToolOutputStore

    child_scope = {
        "child_run_id": "child-grant-1",
        "attempt_id": "attempt-1",
        "scope_fingerprint": "fp-1",
        "call_id": "call-1",
    }
    store = AgentToolOutputStore(
        journal, session_id=context.session_id, turn_id=context.turn_id, child=child_scope
    )
    first = store.put(b"same bytes " * 200, source_call_id="call-1", source_tool_name="get_story_rules")
    second = store.put(b"same bytes " * 200, source_call_id="call-2", source_tool_name="get_story_rules")
    assert first.artifact_id == second.artifact_id

    with journal._connect() as connection:  # noqa: SLF001
        grants = connection.execute(
            """SELECT owner_kind, owner_id, child_run_id, attempt_id, call_id, tool_name,
                      scope_fingerprint, source_version
            FROM agent_v2_child_artifact_grants
            WHERE project_id = ? AND artifact_id = ?""",
            (journal.project_id, first.artifact_id),
        ).fetchall()
        outputs = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_tool_outputs WHERE project_id = ? AND artifact_id = ?",
            (journal.project_id, first.artifact_id),
        ).fetchone()[0]
    assert outputs == 1, "同一份字节存了两份"
    child_grants = [dict(row) for row in grants if str(row["owner_kind"]) == "child"]
    assert len(child_grants) == 1, "同一份字节给同一个孩子发了两次授权"
    grant = child_grants[0]
    assert grant["owner_id"] == "child-grant-1"
    assert grant["child_run_id"] == "child-grant-1" and grant["attempt_id"] == "attempt-1"
    assert grant["tool_name"] == "get_story_rules" and grant["scope_fingerprint"] == "fp-1"

    # 新进程（新的 store 实例、同一份库）仍能按同一条签发记录读到，且不需要重发。
    reopened = AgentToolOutputStore(
        AgentStore(StoryStateStore(tmp_path / "vault", project_id="alpha")),
        session_id=context.session_id,
        turn_id=context.turn_id,
        child=child_scope,
    )
    assert reopened.get(first.artifact_id) == b"same bytes " * 200
