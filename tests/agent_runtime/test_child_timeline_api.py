"""SA04：作者侧数据面——有界长结论 + 按需读全、单孩子取消、公开投影不泄漏。

服务端要证明的事实：

* 长结论不再整段塞进关系行/事件/DTO：行里是有界预览 + `sha256:` 引用，按需分片读回；
* 单孩子取消只在服务端核对 project/session/turn/child 四层归属后动手，幂等，且不伤兄弟与父任务；
* 公开投影里没有 scope fact、父/子内部身份、原始参数或凭据。
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
from pathlib import Path

import pytest

from backend.agent_child_runner import CHILD_RESULT_INLINE_CHARS
from backend.agent_contracts import public_child_run
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402

from tests.agent_runtime.test_child_run_identity import (  # noqa: E402
    _child_runner,
    _parent_fixture,
)
from tests.agent_runtime.test_child_product_chain import (  # noqa: E402
    DELEGATION,
    _scene,
    _TaskScript,
    _service as _product_service,
)

LONG_BODY = ("灯塔档案摘录：" + "守塔人的日志逐日记录了灯座的磨损与潮汐变化。" * 300)


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=60)

    return asyncio.run(guard())


def _fixture(tmp_path: Path, *, findings: str):
    story, journal, session, turn, entity, context, attempt = _parent_fixture(tmp_path)
    runner = _child_runner(journal, story, context.notes_root, context, entity)
    runner.stream_fn = core_script(output_text=findings)
    started = _run(
        runner.start(
            {
                "instruction": "整理一条很长的结论",
                "material_refs": (entity["id"],),
                "budget": 4.0,
                "call_id": "long-call-1",
                "model_action_id": "long-action-1",
            }
        )
    )
    assert started["status"] == "waiting", started
    payload = _run(runner.execute(str(started["child_run_id"])))
    assert payload["status"] == "succeeded", payload
    return story, journal, session, turn, entity, str(started["child_run_id"]), payload


def test_a_long_child_result_is_bounded_in_the_row_and_readable_in_slices(tmp_path):
    story, journal, session, turn, entity, child_run_id, payload = _fixture(tmp_path, findings=LONG_BODY)

    row = journal.get_child_run(child_run_id)
    result = row["result"]
    assert result["truncated"] is True, result.keys()
    assert len(result["findings"]) == CHILD_RESULT_INLINE_CHARS, len(result["findings"])
    assert str(result["result_ref"]).startswith("sha256:"), result["result_ref"]
    assert int(result["result_chars"]) == len(LONG_BODY)
    # 关系行里的正文有界（不是把整篇结论塞进列里）。
    assert len(str(result["findings"])) < len(LONG_BODY)

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text=""),
        registry_factory=build_story_tool_registry,
    )
    first = _run(
        service.read_child_result("alpha", session["id"], turn["id"], child_run_id, offset=0, limit=5_000)
    )
    assert first["text"] == LONG_BODY[:5000]
    assert first["complete"] is False and first["next_offset"] == 5000
    assert first["sha256"] == hashlib.sha256(LONG_BODY.encode("utf-8")).hexdigest()
    assert first["char_length"] == len(LONG_BODY)

    tail = _run(
        service.read_child_result(
            "alpha", session["id"], turn["id"], child_run_id, offset=int(first["next_offset"]), limit=200_000
        )
    )
    assert tail["complete"] is True and tail["next_offset"] is None
    assert first["text"] + tail["text"] == LONG_BODY

    # 公开投影：预览 + 引用 + 字符数，且没有内部身份/范围事实。
    projected = public_child_run(row)
    assert projected["result"]["truncated"] is True
    assert projected["result"]["result_ref"].startswith("sha256:")
    assert projected["result"]["result_chars"] == len(LONG_BODY)
    for forbidden in ("result_source", "scope_fact", "spawn_identity", "parent_run_id", "call_id"):
        assert forbidden not in projected, forbidden


def test_a_short_child_result_stays_inline(tmp_path):
    findings = "短结论：两条资料不冲突。"
    story, journal, session, turn, entity, child_run_id, payload = _fixture(tmp_path, findings=findings)
    row = journal.get_child_run(child_run_id)
    assert row["result"]["truncated"] is False
    assert row["result"]["findings"] == findings
    assert not row["result"].get("result_ref")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text=""),
        registry_factory=build_story_tool_registry,
    )
    inline = _run(service.read_child_result("alpha", session["id"], turn["id"], child_run_id))
    assert inline["text"] == findings and inline["complete"] is True


def test_reading_a_result_checks_ownership_and_digest(tmp_path):
    story, journal, session, turn, entity, child_run_id, payload = _fixture(tmp_path, findings=LONG_BODY)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text=""),
        registry_factory=build_story_tool_registry,
    )
    # 别的回合 / 别的会话：不是「读不到」，而是不归这个回合。
    with pytest.raises(KeyError):
        _run(service.read_child_result("alpha", session["id"], "turn-someone-else", child_run_id))
    with pytest.raises(KeyError):
        _run(service.read_child_result("alpha", "session-someone-else", turn["id"], child_run_id))

    # 摘要被篡改：明确冲突，而不是交回一份「看起来像原文」的字节。
    ref = str(journal.get_child_run(child_run_id)["result"]["result_ref"])
    with journal._connect() as connection:  # noqa: SLF001 - 直接涂改证据表以验证摘要门
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_tool_outputs SET content = ? WHERE project_id = ? AND session_id = ? AND artifact_id = ?",
            (b"tampered", journal.project_id, session["id"], ref),
        )
    with pytest.raises(Exception) as raised:
        _run(service.read_child_result("alpha", session["id"], turn["id"], child_run_id))
    assert "协作助手的完整答复与保存时的记录不符，无法显示。" in str(raised.value)


def test_cancelling_one_child_over_http_is_idempotent_and_leaves_siblings_alone(tmp_path, monkeypatch):
    from backend.http.routers import agent as agent_routes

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
    service = _product_service(tmp_path, scene, stream)
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    journal = scene["journal"]

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha", scene["session"]["id"], request_id="single-cancel", content="整理资料"
        )
        turn_id = submitted.turn["id"]
        for _ in range(900):
            rows = journal.list_child_runs(turn_id)
            if len(rows) == 2 and all(row["status"] == "succeeded" for row in rows):
                break
            await asyncio.sleep(0.01)
        # 两个都已经成功：取消其中一个（终态的孩子是幂等回读，不改写终态）。
        first_id = str(rows[0]["child_run_id"])
        result = await agent_routes.cancel_agent_child_run(
            session_id=scene["session"]["id"], turn_id=turn_id, child_run_id=first_id, project_id="alpha"
        )
        again = await agent_routes.cancel_agent_child_run(
            session_id=scene["session"]["id"], turn_id=turn_id, child_run_id=first_id, project_id="alpha"
        )
        return {"result": result, "again": again, "rows": journal.list_child_runs(turn_id), "turn_id": turn_id}

    outcome = _run(drive())
    assert outcome["result"]["changed"] is False, "终态的孩子不能被改写"
    assert outcome["again"]["changed"] is False
    statuses = {row["child_run_id"]: row["status"] for row in outcome["rows"]}
    assert statuses[str(outcome["result"]["child"]["child_run_id"])] == "succeeded"
    assert set(statuses.values()) == {"succeeded"}

    # 归属核对：别的回合 / 不存在的孩子 → 明确找不到，而不是取消别人的。
    with pytest.raises(KeyError):
        _run(
            service.cancel_child_run(
                "alpha", scene["session"]["id"], "turn-someone-else", str(outcome["rows"][0]["child_run_id"])
            )
        )
    with pytest.raises(KeyError):
        _run(service.cancel_child_run("alpha", scene["session"]["id"], outcome["turn_id"], "child-nope"))


def test_the_http_routes_expose_single_child_cancel_and_result_reads(tmp_path, monkeypatch):
    """路由存在且把归属错误变成 4xx（不是 500），成功路径回读服务端结果。"""

    from backend.http.routers import agent as agent_routes

    scene = _scene(tmp_path)
    refs = [scene["refs"]["legal_fact"]]
    stream = _TaskScript(
        delegations=[
            {"instruction": "核对第一条", "material_refs": refs, "tools": ["get_story_fact"], "budget": 3.0}
        ],
        parent_answer="汇总",
        child_note="按引用核对",
    )
    service = _product_service(tmp_path, scene, stream)
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    journal = scene["journal"]

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha", scene["session"]["id"], request_id="http-routes", content="整理资料"
        )
        turn_id = submitted.turn["id"]
        for _ in range(900):
            rows = journal.list_child_runs(turn_id)
            if rows and rows[0]["status"] == "succeeded":
                return {"turn_id": turn_id, "child_id": str(rows[0]["child_run_id"])}
            await asyncio.sleep(0.01)
        raise AssertionError("child did not finish")

    ids = _run(drive())
    sliced = _run(
        agent_routes.read_agent_child_result(
            session_id=scene["session"]["id"],
            turn_id=ids["turn_id"],
            child_run_id=ids["child_id"],
            project_id="alpha",
            offset=0,
            limit=100,
        )
    )
    assert sliced["text"] and sliced["complete"] is True
    with pytest.raises(Exception):
        _run(
            agent_routes.read_agent_child_result(
                session_id=scene["session"]["id"],
                turn_id="turn-someone-else",
                child_run_id=ids["child_id"],
                project_id="alpha",
            )
        )


def test_the_recovery_snapshot_carries_child_runs_too(tmp_path):
    """SA04：页面每次打开/刷新会话读的是**恢复快照**（`after` 未给时），子任务事实必须在那份里。

    这条钉住的是真实回归：快照路径原先只挂 attempts/usage，没挂 `child_runs`，于是作者在
    刷新之后看不到只读子任务（服务端行里一直有）。
    """

    story, journal, session, turn, entity, child_run_id, payload = _fixture(tmp_path, findings="短结论。")

    snapshot = journal.get_event_recovery_snapshot(session["id"])
    turns = snapshot["timeline"]["turns"]
    assert turns, snapshot["timeline"].keys()
    row = next(item for item in turns if item["id"] == turn["id"])
    children = row.get("child_runs") or []
    assert [item["child_run_id"] for item in children] == [child_run_id], children
    assert children[0]["status"] == "succeeded"
    assert children[0]["result"]["findings"] == "短结论。"
    # 内部身份仍然不外发。
    for forbidden in ("result_source", "scope_fact", "spawn_identity", "parent_run_id"):
        assert forbidden not in children[0], forbidden
