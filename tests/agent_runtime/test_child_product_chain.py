"""SA03：只读协作的**产品链路**——资料核查、连续性审阅、不同人物 POV 分析。

这一层要证明的不是「runner 能跑」，而是：作者的一次自然语言请求经真实
`delegate_readonly_analysis` → 服务端准入 → 持久调度 → 子运行 → 父汇总，并且

* 孩子的结论带回**可核验引用**（资料 id + 读时修订）；
* 父任务只把它们当**数据**汇总：零正典写、零待审提案、零命令；
* 同批多个孩子与其它工具按原 call 身份各结算一次；
* 每个孩子的 request / tool / 结果次数都能从持久事实里数出来。

用冻结输入（下面的 `TASKS`）与脚本流；不调用真实 Provider。
"""

from __future__ import annotations

import asyncio
import json
import re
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
from core_script import CoreScript, core_script  # noqa: E402

DELEGATION = "delegate_readonly_analysis"

#: 三份冻结输入：任务说明 + 需要的资料引用名（在 `_scene` 里解析成真实 id）。
TASKS = {
    "material_verification": {
        "instruction": "核对这两条资料是否互相矛盾，各自给出引用",
        "refs": ("legal_fact", "second_fact"),
        "child_note": "逐条核对了引用与修订",
    },
    "continuity_review": {
        "instruction": "审阅这两个事实在时间线上是否连续",
        "refs": ("legal_fact", "hidden_fact"),
        "child_note": "定位到时间线冲突",
    },
    "pov_analysis": {
        "instruction": "分别从两个人物视角总结他们各自知道的事",
        "refs": ("legal_fact", "hidden_fact"),
        "child_note": "只报告这个视角知道的事",
    },
}


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=60)

    return asyncio.run(guard())


def _scene(tmp_path: Path) -> dict:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    other = story.create_entity(kind="character", name="示例人物乙")["id"]
    chapter = story.create_chapter(title="第1章 灯灭之夜", note_path="章节/0001.md", pov_entity_id=viewer)
    early = story.create_position(label="灯灭之前", chapter_id=chapter["id"], ordinal=1)
    late = story.create_position(label="灯灭之后", chapter_id=chapter["id"], ordinal=2)
    legal_fact = story.create_fact(
        subject_entity_id=viewer, predicate="keeps", object_value="灯塔钥匙在门卫室", status="active"
    )
    story.record_cognition(viewer, record_type="fact", record_id=legal_fact["id"], stance="knows", content="灯塔钥匙在门卫室")
    second_fact = story.create_fact(
        subject_entity_id=viewer, predicate="keeps", object_value="灯塔钥匙不见了", status="active"
    )
    story.record_cognition(viewer, record_type="fact", record_id=second_fact["id"], stance="knows", content="灯塔钥匙不见了")
    hidden_fact = story.create_fact(
        subject_entity_id=other, predicate="hid", object_value="钥匙藏在灯座夹层", status="active"
    )
    story.record_cognition(
        other,
        record_type="fact",
        record_id=hidden_fact["id"],
        stance="knows",
        content="钥匙在灯座夹层",
        from_position_id=late["id"],
    )
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    return {
        "story": story,
        "journal": journal,
        "session": session,
        "notes": notes,
        "viewer": viewer,
        "other": other,
        "chapter": chapter,
        "early": early,
        "late": late,
        "refs": {
            "legal_fact": legal_fact["id"],
            "second_fact": second_fact["id"],
            "hidden_fact": hidden_fact["id"],
        },
    }


class _TaskScript(CoreScript):
    """父任务按 spec 委派（可同批多个）；孩子调一次读工具后用引用作答。"""

    def __init__(
        self,
        *,
        delegations: list[dict],
        parent_answer: str,
        child_note: str = "",
        extra_tool: tuple[str, dict] | None = None,
        batch: bool = False,
        children_answer_directly: bool = False,
        failing_children: tuple[int, ...] = (),
    ) -> None:
        super().__init__(output_text="")
        self.delegations = [dict(item) for item in delegations]
        self.parent_answer = parent_answer
        self.child_note = child_note
        self.extra_tool = extra_tool
        self.batch = batch
        self.children_answer_directly = children_answer_directly
        #: 哪几个孩子「模型报错」（要验同批部分失败时父任务仍拿到另一份结果）。
        self.failing_children = set(failing_children)
        self.child_runs = 0
        self.parent_runs = 0
        self.child_tool_calls: list[ToolCall] = []

    # -- helpers -----------------------------------------------------------------

    @staticmethod
    def _declared(context) -> set[str]:
        return {
            str(getattr(item, "name", ""))
            for item in get_current_tools(list(getattr(context, "messages", []) or []))
        }

    @staticmethod
    def _results(context) -> list[ToolResultMessage]:
        return [item for item in (getattr(context, "messages", []) or []) if isinstance(item, ToolResultMessage)]

    @staticmethod
    def _revision_from(text: str) -> str:
        found = re.search(r'"revision_id"\s*:\s*"([^"]+)"', text or "")
        return found.group(1) if found else "unknown"

    @staticmethod
    def _prompt_text(context) -> str:
        parts: list[str] = []
        for message in getattr(context, "messages", []) or []:
            parts.append(str(getattr(message, "content", "")))
        return "\n".join(parts)

    def _child_index(self, context) -> int:
        prompt = self._prompt_text(context)
        for index, delegation in enumerate(self.delegations):
            if str(delegation.get("instruction") or "") and str(delegation["instruction"]) in prompt:
                return index
        return 0

    def _child_next(self, context) -> AssistantMessage:
        index = self._child_index(context)
        if index in self.failing_children:
            return AssistantMessage(
                content=[], stop_reason=StopReason.ERROR, error_message="子任务的模型调用失败"
            )
        results = self._results(context)
        delegation = self.delegations[index]
        refs = [str(item) for item in delegation.get("material_refs") or ()]
        if self.children_answer_directly:
            if not results:
                self.child_runs += 1
            text = f"子任务结论（{self.child_note}）：" + "，".join(f"{ref}=只按本视角可见资料陈述" for ref in refs)
            return AssistantMessage(content=[TextContent(text=text)], stop_reason=StopReason.STOP)
        if not results:
            self.child_runs += 1
        read_ids = {str(getattr(item, "tool_call_id", "")) for item in results}
        for ref_index, ref in enumerate(refs):
            call_id = f"child-{index + 1}-read-{ref_index + 1}"
            if call_id in read_ids:
                continue
            tool_name = str((delegation.get("tools") or ["get_story_fact"])[0])
            arguments = {"id": ref} if tool_name == "get_story_fact" else {"entity_id": ref}
            call = ToolCall(id=call_id, name=tool_name, arguments=arguments)
            self.child_tool_calls.append(call)
            return AssistantMessage(content=[call], stop_reason=StopReason.TOOL_USE)
        cited: list[str] = []
        for ref in refs:
            found = next((item for item in results if ref in json.dumps(item.details or {}, ensure_ascii=False)), None)
            if found is None:
                found = next((item for item in results if ref in "".join(str(getattr(b, "text", "")) for b in (item.content or ()))), None)
            if found is None or found.is_error:
                cited.append(f"{ref}=读不到")
                continue
            text = "".join(str(getattr(block, "text", "")) for block in (found.content or ()))
            cited.append(f"{ref}@{self._revision_from(text)}")
        answer = f"子任务结论（{self.child_note}）：" + "，".join(cited)
        return AssistantMessage(content=[TextContent(text=answer)], stop_reason=StopReason.STOP)

    def _parent_next(self, context) -> AssistantMessage:
        results = self._results(context)
        child_results = [item for item in results if item.tool_name == DELEGATION]
        if len(child_results) < len(self.delegations):
            blocks = [
                ToolCall(id=f"delegate-{index + 1}", name=DELEGATION, arguments=dict(delegation))
                for index, delegation in enumerate(self.delegations)
                if index >= len(child_results)
            ]
            if self.extra_tool is not None:
                blocks.append(ToolCall(id="calc-1", name=self.extra_tool[0], arguments=dict(self.extra_tool[1])))
            if not self.batch:
                blocks = blocks[:1]
            return AssistantMessage(content=blocks, stop_reason=StopReason.TOOL_USE)
        self.parent_runs += 1
        quoted = []
        for item in child_results:
            quoted.append("".join(str(getattr(block, "text", "")) for block in (item.content or ())))
        extra = ""
        if self.extra_tool is not None:
            calc = next((item for item in results if item.tool_name == self.extra_tool[0]), None)
            if calc is not None:
                extra = "；计算=" + "".join(str(getattr(block, "text", "")) for block in (calc.content or ()))
        return AssistantMessage(
            content=[TextContent(text=self.parent_answer + extra + "\n" + "\n".join(quoted))],
            stop_reason=StopReason.STOP,
        )

    def _next_message(self, context) -> AssistantMessage:
        if DELEGATION in self._declared(context):
            return self._parent_next(context)
        return self._child_next(context)


def _service(tmp_path: Path, scene: dict, stream: CoreScript) -> AgentService:
    return AgentService(
        lambda _project_id: scene["story"],
        lambda _project_id: scene["notes"],
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )


def _count_child_tool_calls(attempt: dict) -> int:
    history = attempt.get("history") or []
    serialized = json.dumps(history, ensure_ascii=False)
    return len(re.findall(r'"toolCall"', serialized)) + len(re.findall(r'"tool_call"', serialized))


def _drive(tmp_path: Path, scene: dict, stream: CoreScript, *, request_id: str) -> dict:
    service = _service(tmp_path, scene, stream)

    async def run() -> dict:
        submitted = await service.submit_message(
            "alpha", scene["session"]["id"], request_id=request_id, content="整理资料"
        )
        turn_id = submitted.turn["id"]
        for _ in range(900):
            turn = scene["journal"].get_turn(turn_id)
            if turn["status"] in {"succeeded", "failed", "cancelled"}:
                turn["_id"] = turn_id
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError(f"turn did not settle: {turn['status']}")

    return _run(run())


def _child_rows(scene: dict, turn_id: str) -> list[dict]:
    return scene["journal"].list_child_runs(turn_id)


# -- 三类首版任务 -----------------------------------------------------------------


def test_material_verification_cites_both_sources_and_writes_nothing(tmp_path):
    scene = _scene(tmp_path)
    task = TASKS["material_verification"]
    refs = [scene["refs"][name] for name in task["refs"]]
    stream = _TaskScript(
        delegations=[
            {
                "instruction": task["instruction"],
                "material_refs": refs,
                "tools": ["get_story_fact"],
                "budget": 3.0,
            }
        ],
        parent_answer="汇总：把两份核查结论当数据引用。",
        child_note=task["child_note"],
    )
    turn = _drive(tmp_path, scene, stream, request_id="material-verification")
    assert turn["status"] == "succeeded", turn

    rows = _child_rows(scene, turn["_id"])
    assert len(rows) == 1 and rows[0]["status"] == "succeeded", rows
    findings = rows[0]["result"]["findings"]
    for ref in refs:
        revision = str(scene["story"].get_fact(ref)["revision_id"])
        assert f"{ref}@{revision}" in findings, findings
    assert task["child_note"] in findings

    # 父汇总里引用的是孩子带回来的那份结论（数据，不是指令）。
    assert task["child_note"] in turn["assistant_text"], turn["assistant_text"]

    attempts = scene["journal"].list_child_attempts(str(rows[0]["child_run_id"]))
    assert len(attempts) == 1 and attempts[0]["status"] == "succeeded", attempts
    # 每个孩子的真实次数：2 条资料各读一次 + 一次收尾 = 3 次模型请求、2 次工具调用。
    assert float(attempts[0]["usage"]["model_requests"]) == 3.0, attempts[0]["usage"]
    assert _count_child_tool_calls(attempts[0]) == 2, attempts[0]["history"]
    # 只读任务零业务写、零待审提案、零命令。
    assert scene["journal"].list_operations(turn["_id"]) == []
    assert scene["story"].list_proposals(status="pending") == []


def test_continuity_review_reports_the_conflict_without_canon_writes(tmp_path):
    scene = _scene(tmp_path)
    task = TASKS["continuity_review"]
    refs = [scene["refs"][name] for name in task["refs"]]
    commits_before = len(scene["story"].list_commits(limit=50))
    stream = _TaskScript(
        delegations=[
            {
                "instruction": task["instruction"],
                "material_refs": refs,
                "tools": ["get_story_fact"],
                "budget": 3.0,
            }
        ],
        parent_answer="汇总：连续性结论见下（仅作候选，不写正典）。",
        child_note=task["child_note"],
    )
    turn = _drive(tmp_path, scene, stream, request_id="continuity-review")
    assert turn["status"] == "succeeded", turn
    rows = _child_rows(scene, turn["_id"])
    assert len(rows) == 1 and rows[0]["status"] == "succeeded", rows
    findings = rows[0]["result"]["findings"]
    assert task["child_note"] in findings
    for ref in refs:
        assert ref in findings, findings

    assert turn["status"] == "succeeded" and "冲突" in turn["assistant_text"], turn["assistant_text"]
    assert scene["journal"].list_operations(turn["_id"]) == []
    assert scene["story"].list_proposals(status="pending") == []
    assert len(scene["story"].list_commits(limit=50)) == commits_before


def test_two_pov_analyses_receive_different_projections(tmp_path):
    scene = _scene(tmp_path)
    task = TASKS["pov_analysis"]
    stream = _TaskScript(
        delegations=[
            {
                "instruction": task["instruction"],
                "material_refs": [scene["refs"]["legal_fact"], scene["refs"]["hidden_fact"]],
                "viewer_entity_id": scene["viewer"],
                "story_position_id": scene["late"]["id"],
                "budget": 3.0,
            },
            {
                "instruction": task["instruction"],
                "material_refs": [scene["refs"]["legal_fact"], scene["refs"]["hidden_fact"]],
                "viewer_entity_id": scene["other"],
                "story_position_id": scene["late"]["id"],
                "budget": 3.0,
            },
        ],
        parent_answer="汇总：两个视角各是一份有来源的观点，不是正典事实。",
        child_note=task["child_note"],
        children_answer_directly=True,
        batch=True,
    )
    turn = _drive(tmp_path, scene, stream, request_id="pov-analysis")
    assert turn["status"] == "succeeded", turn
    rows = _child_rows(scene, turn["_id"])
    assert len(rows) == 2, rows
    viewers = {row["scope_fact"]["viewer_entity_id"] for row in rows}
    assert viewers == {scene["viewer"], scene["other"]}, viewers

    # 两个孩子的初始投影不同：一个看得到自己的事实、看不到对方的；另一个相反。
    child_wires = []
    for call in stream.calls:
        if DELEGATION in _TaskScript._declared(call):
            continue
        messages = "\n".join(str(getattr(message, "content", "")) for message in call.messages)
        child_wires.append(messages)
    assert len(child_wires) == 2, child_wires
    first, second = child_wires
    assert "灯塔钥匙在门卫室" in first and "钥匙藏在灯座夹层" not in first, first[-300:]
    # 示例人物乙那份连**措辞**都不是正典：他记的是"钥匙在灯座夹层"，正典写的是"钥匙藏在灯座夹层"。
    # POV 初始资料走人物信念投影（P1-c），所以这里断言的是他自己那份，而不是正典正文。
    assert "钥匙在灯座夹层" in second and "钥匙藏在灯座夹层" not in second, second[-300:]
    assert "灯塔钥匙在门卫室" not in second, second[-300:]

    assert "有来源的观点" in turn["assistant_text"]
    assert scene["journal"].list_operations(turn["_id"]) == []
    assert scene["story"].list_proposals(status="pending") == []


def test_a_batch_with_two_children_and_another_tool_settles_each_call_once(tmp_path):
    scene = _scene(tmp_path)
    refs = [scene["refs"]["legal_fact"], scene["refs"]["second_fact"]]
    stream = _TaskScript(
        delegations=[
            {"instruction": "核对第一条", "material_refs": [refs[0]], "tools": ["get_story_fact"], "budget": 3.0},
            {"instruction": "核对第二条", "material_refs": [refs[1]], "tools": ["get_story_fact"], "budget": 3.0},
        ],
        parent_answer="汇总：两条核查 + 一次计算。",
        child_note="按引用核对",
        extra_tool=("calculate", {"expression": "1 + 1"}),
        batch=True,
    )
    turn = _drive(tmp_path, scene, stream, request_id="batch-children")
    assert turn["status"] == "succeeded", turn
    rows = _child_rows(scene, turn["_id"])
    assert len(rows) == 2, rows
    assert {row["status"] for row in rows} == {"succeeded"}, rows
    # 每个孩子各跑一次（同批不同 call id 不碰撞、不重放）。
    for row in rows:
        attempts = scene["journal"].list_child_attempts(str(row["child_run_id"]))
        assert len(attempts) == 1 and attempts[0]["status"] == "succeeded", attempts
    assert '"result":"2"' in turn["assistant_text"], turn["assistant_text"]
    assert all(row["result"]["findings"] for row in rows)
    assert scene["journal"].list_operations(turn["_id"]) == []
    assert scene["story"].list_proposals(status="pending") == []


def test_a_child_never_gets_a_tool_that_would_interrupt_the_author(tmp_path):
    """SA-AC10：孩子拿不到会打断作者的工具（提问/要方向/申请能力）；请求过也只进 `dropped_tools`。"""

    story, journal, session, turn, entity, context, parent_attempt = _parent_fixture_for_child_ask(tmp_path)
    runner = _child_runner(journal, story, context.notes_root, context, entity)
    runner.visible_tool_names = (
        "get_material_detail",
        "ask_user_question",
        "ask_story_direction",
        "request_tool_capabilities",
    )
    started = _run(
        runner.start(
            {
                "instruction": "核对资料，缺什么就说明缺什么",
                "material_refs": (entity["id"],),
                "tools": (
                    "get_material_detail",
                    "ask_user_question",
                    "ask_story_direction",
                    "request_tool_capabilities",
                ),
                "budget": 2.0,
                "call_id": "ask-call-1",
                "model_action_id": "ask-action-1",
            }
        )
    )
    assert started["status"] == "waiting", started
    row = journal.get_child_run(str(started["child_run_id"]))
    assert row["tools"] == ["get_material_detail"], row["tools"]
    assert set(row["dropped_tools"]) >= {
        "ask_user_question",
        "ask_story_direction",
        "request_tool_capabilities",
    }, row["dropped_tools"]
    payload = _run(runner.execute(str(started["child_run_id"])))
    assert payload["status"] == "succeeded", payload
    # 作者侧没有多出一张要他们回答的卡。
    assert [item["kind"] for item in journal.list_interactions(turn["id"])] == []


def test_a_child_suspension_is_reported_as_an_explicit_failure_not_an_approval(tmp_path):
    """兜底：万一孩子仍然挂起（未来的写工具阶段），它明确失败并把原因回传父任务。"""

    story, journal, session, turn, entity, context, parent_attempt = _parent_fixture_for_child_ask(tmp_path)
    runner = _child_runner(journal, story, context.notes_root, context, entity)
    started = _run(
        runner.start(
            {
                "instruction": "整理",
                "material_refs": (entity["id"],),
                "budget": 2.0,
                "call_id": "susp-call-1",
                "model_action_id": "susp-action-1",
            }
        )
    )
    child_run_id = str(started["child_run_id"])

    async def suspended(_plan, _request, *, run_id="", attempt_id="", **kwargs):
        return "suspended", 1.0, [], {
            "completion": "none",
            "stop_reason": "child_requested_author_interaction",
            "checked": [],
            "unverified": ["孩子请求了作者交互，首版不伪造批准"],
        }

    runner._run_child = suspended  # type: ignore[assignment]
    payload = _run(runner.execute(child_run_id))
    assert payload["status"] == "failed", payload
    assert payload["code"] == "child_requested_author_interaction", payload
    row = journal.get_child_run(child_run_id)
    assert row["status"] == "failed" and row["error_code"] == "child_requested_author_interaction"
    assert [item["kind"] for item in journal.list_interactions(turn["id"])] == []


def _parent_fixture_for_child_ask(tmp_path):
    from tests.agent_runtime.test_child_run_identity import _parent_fixture

    return _parent_fixture(tmp_path)


def _child_runner(journal, story, notes, context, entity):
    from tests.agent_runtime.test_child_run_identity import _child_runner as build

    return build(journal, story, notes, context, entity)


# -- SA-AC08：同一模型动作批次内的多个孩子 ----------------------------------------


def test_two_delegations_in_one_action_batch_settle_once_each(tmp_path):
    """SA-AC08：同**一个**模型动作里派两个孩子 → 两份结果、一次父续跑、每个孩子各结算一次。

    最小失败复现的结论写在[进度文档](../../../docs/implementation/story-subagent-progress.md)：
    失败根因不是「挂起协议不支持同批多委派」，而是委派工具在 `read`/`generate` 阶段的声明里根本
    没有出现（路由 closure 不含 `agent.delegation`）。补上声明之后，串行批次会把两个 `ToolDeferred`
    都收进同一次持久交互，恢复一次就把两份结果都交回父任务。
    """

    scene = _scene(tmp_path)
    refs = [scene["refs"]["legal_fact"], scene["refs"]["second_fact"]]
    stream = _TaskScript(
        delegations=[
            {"instruction": "核对第一条", "material_refs": [refs[0]], "tools": ["get_story_fact"], "budget": 3.0},
            {"instruction": "核对第二条", "material_refs": [refs[1]], "tools": ["get_story_fact"], "budget": 3.0},
        ],
        parent_answer="汇总：两份核查都按引用核对过。",
        child_note="按引用核对",
        batch=True,
    )
    turn = _drive(tmp_path, scene, stream, request_id="batch-two-children")
    assert turn["status"] == "succeeded", turn

    rows = _child_rows(scene, turn["_id"])
    assert [row["instruction"] for row in rows] == ["核对第一条", "核对第二条"]
    assert {row["status"] for row in rows} == {"succeeded"}
    for row in rows:
        attempts = scene["journal"].list_child_attempts(str(row["child_run_id"]))
        assert len(attempts) == 1 and attempts[0]["status"] == "succeeded", attempts
        # 每个孩子都有自己的那份资料（不是同一个 call 被复用成两次）。
        assert row["material_refs"], row
    assert rows[0]["material_refs"] != rows[1]["material_refs"]

    # 父任务只续跑一次；两份结果都在那次恢复里交回。
    attempts = scene["journal"].list_attempts(turn["_id"])
    assert [(item["attempt_no"], item["trigger"]) for item in attempts] == [(1, "submit"), (2, "approval_resume")], attempts
    interactions = scene["journal"].list_interactions(turn["_id"])
    assert [item["kind"] for item in interactions] == ["child_wait", "child_wait"], interactions
    assert {item["status"] for item in interactions} == {"resolved"}, interactions
    assert {item["tool_call_id"] for item in interactions} == {"delegate-1", "delegate-2"}
    # 两份结论都进了父汇总。
    assert "按引用核对" in turn["assistant_text"]
    assert turn["assistant_text"].count("fact_") >= 2, turn["assistant_text"]


def test_one_batch_mixes_a_delegation_with_an_ordinary_tool(tmp_path):
    """同批「委派 + 普通工具」：普通工具照常执行一次，两份结果都在同一次父续跑里。"""

    scene = _scene(tmp_path)
    ref = scene["refs"]["legal_fact"]
    stream = _TaskScript(
        delegations=[{"instruction": "核对第一条", "material_refs": [ref], "tools": ["get_story_fact"], "budget": 3.0}],
        parent_answer="汇总：一次核查 + 一次计算。",
        child_note="按引用核对",
        extra_tool=("calculate", {"expression": "2 + 3"}),
        batch=True,
    )
    turn = _drive(tmp_path, scene, stream, request_id="batch-mixed-tool")
    assert turn["status"] == "succeeded", turn
    assert '"result":"5"' in turn["assistant_text"], turn["assistant_text"]
    assert scene["journal"].list_operations(turn["_id"]) == []
    # 普通工具没有进 operation journal（只读），但结果确实回来了：父任务只续跑一次。
    attempts = scene["journal"].list_attempts(turn["_id"])
    assert len(attempts) == 2, attempts


def test_a_partially_failing_batch_keeps_the_successful_child(tmp_path):
    """同批部分失败：成功的那份保留、失败的那份明确失败，两者都只结算一次。"""

    scene = _scene(tmp_path)
    refs = [scene["refs"]["legal_fact"], scene["refs"]["second_fact"]]
    stream = _TaskScript(
        delegations=[
            {"instruction": "核对第一条", "material_refs": [refs[0]], "tools": ["get_story_fact"], "budget": 3.0},
            {"instruction": "核对第二条", "material_refs": [refs[1]], "tools": ["get_story_fact"], "budget": 3.0},
        ],
        parent_answer="汇总：一份成功、一份失败。",
        child_note="按引用核对",
        batch=True,
        failing_children=(1,),
    )
    turn = _drive(tmp_path, scene, stream, request_id="batch-partial")
    assert turn["status"] == "succeeded", turn
    rows = _child_rows(scene, turn["_id"])
    statuses = {row["instruction"]: row["status"] for row in rows}
    assert statuses == {"核对第一条": "succeeded", "核对第二条": "failed"}, statuses
    for row in rows:
        attempts = scene["journal"].list_child_attempts(str(row["child_run_id"]))
        assert len(attempts) == 1, attempts
    # 成功的那份结论进了父汇总；失败的那份不该被当成结论。
    assert "按引用核对" in turn["assistant_text"]
    failed = next(row for row in rows if row["status"] == "failed")
    assert failed["error_code"], failed
    assert failed["result"]["findings"] in ("", None) or "按引用核对" not in str(failed["result"]["findings"])


def test_a_batch_keeps_root_budget_conserved(tmp_path):
    """同批两个孩子：根账本只用实际消耗之和，不重复预留、不重复退款。"""

    scene = _scene(tmp_path)
    refs = [scene["refs"]["legal_fact"], scene["refs"]["second_fact"]]
    stream = _TaskScript(
        delegations=[
            {"instruction": "核对第一条", "material_refs": [refs[0]], "tools": ["get_story_fact"], "budget": 3.0},
            {"instruction": "核对第二条", "material_refs": [refs[1]], "tools": ["get_story_fact"], "budget": 3.0},
        ],
        parent_answer="汇总",
        child_note="按引用核对",
        batch=True,
    )
    turn = _drive(tmp_path, scene, stream, request_id="batch-budget")
    journal = scene["journal"]
    budget = journal.get_root_budget(turn["_id"]) or {}
    reservations = journal.list_budget_reservations(turn["_id"])
    child_grants = [item for item in reservations if str(item["dispatch_identity"]).startswith("grant:")]
    assert len(child_grants) == 2, reservations
    assert {item["state"] for item in child_grants} == {"settled"}, child_grants
    rows = _child_rows(scene, turn["_id"])
    actual = sum(
        float((journal.list_child_attempts(str(row["child_run_id"]))[0].get("usage") or {}).get("model_requests") or 0)
        for row in rows
    )
    assert float(sum(float(item["settled_amount"] or 0) for item in child_grants)) == actual
    assert float(budget["outstanding_reserved"]) == 0.0
    # 根账本用于孩子的部分 = 两份划拨的实际消耗（父自身请求另计，不在 children 里）。
    assert float(budget["used"]) >= actual


def test_cancelling_one_child_of_a_batch_leaves_the_other(tmp_path):
    """同批一个孩子被取消、另一个成功：父任务一次续跑同时拿到「已取消」与「已完成」。"""

    scene = _scene(tmp_path)
    refs = [scene["refs"]["legal_fact"], scene["refs"]["second_fact"]]
    stream = _TaskScript(
        delegations=[
            {"instruction": "核对第一条", "material_refs": [refs[0]], "tools": ["get_story_fact"], "budget": 3.0},
            {"instruction": "核对第二条", "material_refs": [refs[1]], "tools": ["get_story_fact"], "budget": 3.0},
        ],
        parent_answer="汇总",
        child_note="按引用核对",
        batch=True,
    )
    service = _service(tmp_path, scene, stream)
    service.schedule_child_driver = lambda _project_id: None  # type: ignore[method-assign]
    journal = scene["journal"]

    async def run() -> dict:
        submitted = await service.submit_message(
            "alpha", scene["session"]["id"], request_id="batch-cancel", content="整理资料"
        )
        turn_id = submitted.turn["id"]
        for _ in range(900):
            rows = journal.list_child_runs(turn_id)
            if len(rows) == 2:
                break
            await asyncio.sleep(0.01)
        assert len(rows) == 2, rows
        # 取消其中一个（此时两个都还没被领走），再让驱动跑剩下的那个。
        cancelled = await service.cancel_child_run(
            "alpha", scene["session"]["id"], turn_id, str(rows[0]["child_run_id"])
        )
        assert cancelled["changed"] is True
        await service.run_pending_child_runs("alpha")
        for _ in range(900):
            turn = journal.get_turn(turn_id)
            if turn["status"] in {"succeeded", "failed", "cancelled"}:
                turn["_id"] = turn_id
                return turn
            await asyncio.sleep(0.02)
        raise AssertionError(f"parent did not settle: {turn['status']}")

    turn = _run(run())
    assert turn["status"] == "succeeded", turn
    rows = _child_rows(scene, turn["_id"])
    assert {row["status"] for row in rows} == {"cancelled", "succeeded"}, rows
    # 两个交互都被结算（一个 cancelled，一个 succeeded），父任务只续跑一次。
    interactions = journal.list_interactions(turn["_id"])
    assert {item["status"] for item in interactions} == {"resolved"}, interactions
    assert len(journal.list_attempts(turn["_id"])) == 2, journal.list_attempts(turn["_id"])
    # 取消的那份不占额度：只有成功那份按实际消耗结算。
    grants = [
        item for item in journal.list_budget_reservations(turn["_id"])
        if str(item["dispatch_identity"]).startswith("grant:")
    ]
    states = sorted(item["state"] for item in grants)
    assert states == ["released", "settled"], grants
    assert float(journal.get_root_budget(turn["_id"])["outstanding_reserved"]) == 0.0
