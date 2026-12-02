"""模型侧只读委派（HA05 S3b）：工具登记孩子 + 父任务挂起，驱动跑完再唤醒父任务。

这是「模型可以在作者当前任务范围内显式委派只读分析」的端到端证据，一条事件循环里跑完：
提交 → 挂起（孩子在册 `planned`、父任务放掉执行槽）→ 驱动领取并执行 → 结果写回 → 唤醒父任务 →
模型**下一次请求里**看到的就是孩子带来源与版本的结果。

量具注意（契约差异表 §18 记过）：整条链必须在同一个 `asyncio.run` 里；判断「请求里有没有这个工具」
要读**声明**（`get_current_tools`），不要读 `AgentContext.tools`。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
)
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import CoreScript  # noqa: E402


class _DelegateThenAnswer(CoreScript):
    """一份脚本服务两种运行：**父任务**先委派再引用结果；**子任务**（看不到委派工具）直接给结论。

    为什么要按「声明里有没有委派工具」分叉：`stream_fn_factory` 是注入的，测试里父任务与子任务
    拿到的是**同一个**脚本对象（生产里每跑一次会新建一个适配器）。不按声明分叉的话，子任务那一跑
    会拿着父任务的剧本去调它根本没有的委派工具 —— 读数就变成 fixture 噪声（本轮第一版就是这样误判的）。
    每一跑的现场都记进 `requests`，供断言按「哪一跑的请求」取证。
    """

    CHILD_ANSWER = "两条资料的冲突在时间线。"
    DELEGATION_TOOL = "delegate_readonly_analysis"

    def __init__(self, entity_id: str) -> None:
        super().__init__(output_text="")
        self.entity_id = entity_id
        self.requested: list[str] = []
        self.requests: list[dict] = []

    def _next_message(self, context):
        declared = sorted(
            {str(getattr(item, "name", "")) for item in get_current_tools(list(getattr(context, "messages", []) or []))}
        )
        results = [item for item in context.messages if isinstance(item, ToolResultMessage)]
        self.requests.append({"tools": declared, "results": [item.tool_name for item in results]})
        if self.DELEGATION_TOOL not in declared:
            # 子任务那一跑：只读结论，不再委派。
            return AssistantMessage(content=[TextContent(text=self.CHILD_ANSWER)], stop_reason=StopReason.STOP)
        delegation = next(
            (item for item in results if item.tool_name == self.DELEGATION_TOOL), None
        )
        if delegation is None:
            self.requested.append(self.DELEGATION_TOOL)
            return AssistantMessage(
                content=[
                    ToolCall(
                        id="delegate-1",
                        name=self.DELEGATION_TOOL,
                        arguments={
                            "instruction": "整理这条资料的冲突点",
                            "material_refs": [self.entity_id],
                            "tools": ["get_material_detail"],
                            "budget": 2.0,
                        },
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
        text = "".join(str(getattr(block, "text", "")) for block in delegation.content)
        return AssistantMessage(
            content=[TextContent(text=f"子任务给了结论：{text[:200]}")], stop_reason=StopReason.STOP
        )


def _service(tmp_path: Path, stream: CoreScript) -> tuple[AgentService, StoryStateStore, AgentStore, Path]:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    return service, story, AgentStore(story), notes


def test_the_model_can_delegate_and_the_parent_sees_the_childs_result(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    stream = _DelegateThenAnswer(entity["id"])
    service, story, journal, notes = _service(tmp_path, stream)
    session = service.create_session("alpha", authorization_mode="auto")

    async def settle(turn_id: str, wanted: set[str], *, rounds: int = 800) -> dict:
        for _ in range(rounds):
            turn = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == turn_id
            )
            if turn["status"] in wanted:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError(f"turn {turn_id} did not settle in {sorted(wanted)}")

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="delegate-tool", content="整理林默的资料冲突"
        )
        turn_id = submitted.turn["id"]
        # SA02 之后生产接线会在父任务挂起时自动把在册的孩子领走，所以这里等的是**整链终态**；
        # 挂起这一格仍可从孩子的登记状态与交互行取证。
        settled = await settle(turn_id, {"succeeded", "failed", "cancelled"})
        assert settled["status"] == "succeeded", settled
        assert stream.requested == ["delegate_readonly_analysis"]

        rows = journal.list_child_runs(turn_id)
        assert len(rows) == 1, rows
        row = rows[0]
        # 孩子从头到尾只被创建一次，且父任务没有在自己的执行槽里跑它：它有自己的 run/attempt。
        assert row["status"] == "succeeded", row
        assert tuple(row["tools"]) == ("get_material_detail",)
        assert row["budget_reserved"] == 2.0
        assert row["spawn_identity"]
        assert [item["kind"] for item in journal.list_interactions(turn_id)] == ["child_wait"]
        attempts = journal.list_child_attempts(str(row["child_run_id"]))
        assert len(attempts) == 1 and attempts[0]["status"] == "succeeded", attempts
        # 恢复那一跑的声明里必须有委派工具（挂起的那一笔就是它）——数量与顺序都要对得上：
        # 第一次父任务请求、子任务那一跑、恢复后的父任务请求。
        assert stream.requests[-1]["results"] == [stream.DELEGATION_TOOL], stream.requests[-1]
        assert stream.DELEGATION_TOOL in stream.requests[-1]["tools"], stream.requests[-1]
        parent_requests = [item for item in stream.requests if stream.DELEGATION_TOOL in item["tools"]]
        assert len(parent_requests) >= 2, stream.requests
        return row

    row = asyncio.run(drive())

    # 父任务恢复时，模型看到的正是孩子带来源与版本的结果。
    resumed_requests = [
        call
        for call in stream.calls
        if stream.DELEGATION_TOOL
        in {str(getattr(item, "name", "")) for item in get_current_tools(list(call.messages))}
    ]
    child_results = [
        item
        for item in resumed_requests[-1].messages
        if isinstance(item, ToolResultMessage) and item.tool_name == "delegate_readonly_analysis"
    ]
    assert child_results, "恢复后的请求里没有那一笔委派的结果"
    assert child_results[0].is_error is False, child_results[0]
    text = "".join(str(getattr(block, "text", "")) for block in child_results[0].content)
    assert "冲突在时间线" in text, text
    assert text != "等待作者回答后继续。", "恢复请求里拿到的还是挂起占位文本"
    # 结果里带着来源与版本（父任务据此验收）。
    assert row["child_run_id"] in text
    assert str(story.get_entity(row["material_refs"][0])["revision_id"]) in text


def test_the_delegation_tool_refuses_cleanly_when_the_run_has_no_delegator(tmp_path):
    """没有配置委派能力的运行：工具**明确拒绝**，而不是假装派了活。"""

    import asyncio as _asyncio

    from backend.agent_tool_outcomes import ToolRejected
    from backend.agent_tools import AgentToolContext

    registry = build_story_tool_registry()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    journal = AgentStore(story)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="no-delegator", prompt="x")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id="run-1",
        attempt_id="attempt-1",
        store=story,
        notes_root=notes,
        workspace_root=notes,
        child_delegator=None,
    )
    try:
        _asyncio.run(
            registry.invoke_tool_neutral(
                "delegate_readonly_analysis",
                context,
                "delegate-call",
                {"instruction": "整理", "material_refs": [], "tools": [], "budget": 2.0},
            )
        )
    except ToolRejected as rejected:
        assert "不可用" in str(rejected)
    else:  # pragma: no cover - 拒不到就是产品缺陷
        raise AssertionError("没有委派能力时应当明确拒绝")


def test_the_timeline_shows_the_child_run_without_internal_identities(tmp_path):
    """界面的数据面：作者能看到子任务的状态/结果/用量，看不到内部身份与原始细节。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    stream = _DelegateThenAnswer(entity["id"])
    service, story, journal, notes = _service(tmp_path, stream)
    session = service.create_session("alpha", authorization_mode="auto")

    async def settle(turn_id: str, wanted: set[str], *, rounds: int = 800) -> dict:
        for _ in range(rounds):
            turn = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == turn_id
            )
            if turn["status"] in wanted:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError(f"turn {turn_id} did not settle in {sorted(wanted)}")

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="delegate-timeline", content="整理林默的资料冲突"
        )
        turn_id = submitted.turn["id"]
        await settle(turn_id, {"waiting_user", "failed", "succeeded", "cancelled"})
        await service.run_pending_child_runs("alpha")
        await settle(turn_id, {"succeeded", "failed", "waiting_user"})
        return next(
            row
            for row in service.timeline("alpha", session["id"])["turns"]
            if row["id"] == turn_id
        )

    turn = asyncio.run(drive())
    children = turn["child_runs"]
    assert len(children) == 1, children
    child = children[0]
    assert child["status"] == "succeeded"
    assert child["profile"] == "readonly-analysis"
    assert child["tools"] == ["get_material_detail"]
    assert child["budget_reserved"] == 2.0 and child["budget_used"] == 1.0
    assert child["result"]["findings"] == "两条资料的冲突在时间线。"
    assert child["result"]["sources"] == [entity["id"]]
    assert child["result_version"][entity["id"]] == str(story.get_entity(entity["id"])["revision_id"])
    # 内部身份与被挡的细节不进作者侧 DTO。
    for forbidden in ("spawn_identity", "parent_run_id", "parent_attempt_id", "model_action_id", "call_id"):
        assert forbidden not in child, f"{forbidden} 不该进作者侧投影"


def test_the_http_cancel_route_stops_the_child_and_wakes_the_parent(tmp_path, monkeypatch):
    """界面取消入口的服务端那一半：孩子在跑 → 路由取消 → 孩子停 → 父任务收尾。"""

    from backend.http.routers import agent as agent_routes

    class _SlowChild(_DelegateThenAnswer):
        """子任务那一跑先卡一下，给取消留一个确定的窗口（第一次调用是父任务，第二次是孩子）。"""

        def __init__(self, entity_id: str, *, child_delay: float = 0.6) -> None:
            super().__init__(entity_id)
            self._calls = 0
            self.child_delay = child_delay

        async def __call__(self, model, context, options=None):  # type: ignore[override]
            self._calls += 1
            if self._calls == 2:
                await asyncio.sleep(self.child_delay)
            return await super().__call__(model, context, options)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    stream = _SlowChild(entity["id"])
    service, story, journal, notes = _service(tmp_path, stream)
    # 路由拿的是进程级服务；这一跑用临时 vault，所以把解析器指向它（不碰全局实例本身）。
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    session = service.create_session("alpha", authorization_mode="auto")

    async def drive() -> tuple[dict, dict]:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="delegate-http", content="整理林默的资料冲突"
        )
        turn_id = submitted.turn["id"]
        # 等孩子被真正领走（在生产接线里由共享执行池里的驱动领取）。
        for _ in range(800):
            rows = journal.list_child_runs(turn_id)
            running = rows and rows[0]["status"] == "running"
            if running and journal.list_child_attempts(str(rows[0]["child_run_id"])):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError(f"孩子一直没被领走：{journal.list_child_runs(turn_id)}")

        cancelled = await agent_routes.cancel_agent_turn_child_runs(
            session_id=session["id"], turn_id=turn_id, project_id="alpha"
        )
        for _ in range(800):
            current = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == turn_id
            )
            if current["status"] in {"succeeded", "failed", "cancelled"}:
                return cancelled, current
            await asyncio.sleep(0.02)
        raise AssertionError(f"parent did not settle: {current['status']}")

    cancelled, current = asyncio.run(drive())
    assert cancelled["cancelled"] == 1, cancelled
    assert current["status"] in {"succeeded", "failed"}, current
    children = current["child_runs"]
    assert [item["status"] for item in children] == ["cancelled"]
    assert children[0]["budget_reserved"] == 0.0
