"""0.6.0 P09 3b 第 2 步：服务层按判据派发，core 会话真的由 Python core 跑完一整回合。

这一片的验收形状是「过服务面」，不是过内部函数：`submit_message` → 事件落库 →
`timeline` → 作者审批 → 续跑 → `finalize_success`。四件事各自有用例：

* **默认引擎是 core**：没跑过的新会话第一次派单就绑到 core 并留在 core；只有带着未迁移
  旧状态的会话才继续走旧 harness，两边各自落自己那份历史形状；
* **审批不退化**：core 的暂停要留下 durable interaction **和** checkpoint，作者批准之后
  由同一引擎续跑、写落地、账本 `applied`；
* **拒绝不是没问过**：作者点拒绝之后不能再弹第二张卡，模型看见的是那条拒绝；
* **判据说不能跑就是不能跑**：envelope 读不动时是显式 `engine_blocked` 终态，不是换个引擎重试。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.agent_runtime.checkpoint import load_checkpoint
from backend.agent_runtime.history import migrate_sessions
from backend.agent_runtime.runner import CoreHarness
from backend.agent_harness import HarnessEvent
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tool_outcomes import ToolDeferred
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_documents import ChapterDocumentAdapter
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from core_script import core_script, seed_legacy_history  # noqa: E402
from backend.agent_core.messages import content_text  # noqa: E402
from loop_helpers import ScriptedStream, assistant, stepping, tool_call  # noqa: E402

from backend.agent_core.types import StopReason, TextContent, ToolResultMessage  # noqa: E402

CORE = "storyide-agent-core"


def _said(*blocks: Any, stop: StopReason = StopReason.STOP, error: str | None = None) -> Any:
    message = assistant(*blocks, stop=stop)
    if error is not None:
        message.error_message = error
    return message


def _text(text: str) -> TextContent:
    return TextContent(text=text)


class _ReadArgs(BaseModel):
    path: str


class _WriteArgs(BaseModel):
    path: str
    content: str


def _registry(tmp_path: Path, asks: list[str] | None = None) -> AgentToolRegistry:
    async def read(_ctx: AgentToolContext, args: _ReadArgs) -> dict:
        return {"content": (tmp_path / args.path).read_text(encoding="utf-8")}

    async def write(_ctx: AgentToolContext, args: _WriteArgs) -> dict:
        (tmp_path / args.path).write_text(args.content, encoding="utf-8")
        return {"written": args.path, "bytes": len(args.content)}

    def preview_write(_ctx: AgentToolContext, args: _WriteArgs) -> dict:
        # 真实注册表里每个写工具都带 preview（P07 有用例钉住）；夹具必须一样，
        # 否则「计划要求先读」这道门会先拒掉这一笔，测不到审批那一格。
        return {"operation": "write_file", "path": args.path, "summary": f"覆盖 {args.path}", "risk": "medium", "valid": True}

    class _AskArgs(BaseModel):
        question: str

    async def ask(_ctx: AgentToolContext, args: _AskArgs):
        if asks is not None:
            asks.append(args.question)
        # 与真实提问工具同一形状：抛网关对外唯一承认的中立挂起类型（P10 起不再有框架异常，
        # 也不再有翻译点）。抛别的类型会被兜底成一次失败调用，那正是这条用例要避开的。
        raise ToolDeferred(metadata={"question": args.question, "options": []})

    return AgentToolRegistry(
        [
            ToolDefinition(
                name="ask_direction", description="Ask the author one question.", args_model=_AskArgs,
                category="core.ask", access="read", handler=ask,
            ),
            ToolDefinition(
                name="read_file", description="Read one workspace file.", args_model=_ReadArgs,
                category="core.read", access="read", handler=read,
            ),
            ToolDefinition(
                name="write_file", description="Write one workspace file.", args_model=_WriteArgs,
                category="core.write", access="mutate", requires_approval=True, handler=write,
                preview=preview_write,
            ),
        ]
    )


def _service(tmp_path: Path, *, stream: Any, calls: dict[str, int]):
    store = StoryStateStore(tmp_path, project_id="alpha")

    def stream_fn_factory(**_kwargs):
        calls["core"] += 1
        return stream

    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=stream_fn_factory,
        registry_factory=lambda: _registry(tmp_path),
        heartbeat_interval=0.02,
    )
    return service, AgentStore(store), store


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=10)

    return asyncio.run(guard())


async def _settle(service: AgentService, session_id: str, want: set[str], turn_id: str | None = None) -> dict[str, Any]:
    """必须在**同一个事件循环里**提交并等完：`submit_message` 把 worker 挂在当前 loop 上，
    一次 `asyncio.run` 结束就把它带走了，回合会永远停在 running。

    `turns` 是按 `created_at, id` 升序的，所以 `turns[0]` 是**最早**那一回合 —— 一个会话跑第二、
    第三个回合时按它等，等的是上一回合早就有的终态，于是「第二次有没有真跑模型」只能靠别的断言兜。
    给了 `turn_id` 就等它自己。
    """
    for _ in range(400):
        turns = service.timeline("alpha", session_id)["turns"]
        turn = next((item for item in turns if item["id"] == turn_id), turns[0]) if turn_id else turns[0]
        if turn["status"] in want:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError(f"回合没停在 {want}，现在是 {turn['status']}")


def _submit_and_wait(
    service: AgentService,
    session_id: str,
    request_id: str,
    content: str,
    want: set[str],
    *,
    context: dict[str, Any] | None = None,
):
    async def go():
        submission = await service.submit_message(
            "alpha",
            session_id,
            request_id=request_id,
            content=content,
            context=context or {"scope": "author"},
        )
        return await _settle(service, session_id, want, turn_id=submission.turn["id"])

    return _run(go())


def _resolve_and_wait(service: AgentService, session_id: str, turn_id: str, want: set[str], **decision):
    async def go():
        await service.resolve_interaction("alpha", session_id, turn_id, **decision)
        return await _settle(service, session_id, want)

    return _run(go())


def _type(event: dict[str, Any]) -> str:
    return str(event.get("type") or event.get("event_type") or "")


def test_recording_assistant_delta_reuses_one_store_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    story_store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="request-1", prompt="写一段")
    worker_id = "test-worker"
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id=worker_id)
    assert attempt is not None
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    service._stores["alpha"] = store
    service._recovered_projects.add("alpha")

    opened = 0
    open_connection = story_store._open_connection

    def count_open():
        nonlocal opened
        opened += 1
        return open_connection()

    monkeypatch.setattr(story_store, "_open_connection", count_open)

    _run(service._record_harness_event(
        "alpha",
        session["id"],
        turn["id"],
        attempt["run_id"],
        attempt["id"],
        HarnessEvent("assistant_message_delta", "running", {"text_delta": "灯塔亮了。"}),
        [],
        worker_id=worker_id,
        lease_token=attempt["lease_token"],
        store=store,
    ))

    assert opened == 1
    assert store.get_turn(turn["id"])["assistant_text"] == "灯塔亮了。"
    assert [event["type"] for event in store.list_events(session["id"])] == ["assistant_message_delta"]


def _events(service: AgentService, session_id: str) -> list[str]:
    # `timeline` 给的是公开投影（`type`），`list_events` 给的是库里的 `event_type`。
    return [_type(event) for event in service.timeline("alpha", session_id)["events"]]


def test_a_run_that_hits_the_turn_cap_fails_as_usage_limit_exceeded(tmp_path, monkeypatch):
    """轮数上限不许随着旧引擎一起消失，也不许被压成「模型没吐正文」。

    旧 harness 由 `UsageLimits(request=48)` 兜住，P10 删掉它之后 core 这边只剩
    `AgentLoopConfig.max_turns` —— 而它的默认值是 `None`（无界）。无界的循环不会红：
    作者看见的是「这一回合一直在跑」，所以这里同时钉三件事：服务确实递了上限、
    撞上限的那一跑有终态、终态代码是 `usage_limit_exceeded`。
    """
    import backend.agent_service as agent_service

    monkeypatch.setattr(agent_service, "DEFAULT_REQUEST_LIMIT", 3)
    (tmp_path / "notes.md").write_text("海边的信号塔", encoding="utf-8")
    calls = {"core": 0}
    for index in range(20):
        (tmp_path / f"note-{index}.md").write_text(f"第 {index} 段", encoding="utf-8")
    # 每轮读不同的文件：绕开「同样调用重复」那一格（熔断现在会停下整跑），
    # 这里要钉的只有轮数上限。
    forever = [
        assistant(
            tool_call(f"c{index}", "read_file", {"path": f"note-{index}.md"}),
            stop=StopReason.TOOL_USE,
        )
        for index in range(20)
    ]
    service, _journal, _store = _service(tmp_path, stream=stepping(*forever), calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")

    turn = _submit_and_wait(service, session["id"], "cap-1", "把每一段都读一遍", {"failed", "succeeded"})

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "usage_limit_exceeded", turn
    assert "assistant_message_completed" not in _events(service, session["id"]), "截断的循环不许报成功"
    events = _events(service, session["id"])
    assert events.count("tool_requested") == 3, f"上限没真的递进去（跑了 {events.count('tool_requested')} 轮工具）"
    assert events.count("tool_finished") == 3, "已完成的活必须留在时间线上，不能被截断一起抹掉"


def test_an_error_message_without_a_code_does_not_become_a_prose_code(tmp_path):
    """`error_message` 缺代码时落到 `agent_failed`，而不是把散文的前半截当代码。

    服务层的 `error_code` 是机器可读面：`"provider returned HTTP 503"` 这种带空格的
    「代码」会让前端的分支全部落到默认那一格，作者看见的是没有解释的失败。
    """
    calls = {"core": 0}
    service, _journal, _store = _service(
        tmp_path,
        stream=stepping(_said(_text("半句"), stop=StopReason.ERROR, error="上游毫无格式的一段错误文本")),
        calls=calls,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    turn = _submit_and_wait(service, session["id"], "nocode-1", "塔亮着吗？", {"failed", "succeeded"})

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "agent_failed", turn


def test_a_bound_core_session_answers_on_the_python_core(tmp_path):
    (tmp_path / "notes.md").write_text("海边的信号塔", encoding="utf-8")
    calls = {"core": 0}
    service, journal, _store = _service(tmp_path, stream=stepping(_said(_text("信号塔亮着。"))), calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)

    turn = _submit_and_wait(service, session["id"], "core-1", "塔亮着吗？", {"succeeded", "failed"})

    assert turn["status"] == "succeeded", turn
    assert calls == {"core": 1}, "绑过 core 就只跑一次，没有第二个引擎可退"
    assert "assistant_message_completed" in _events(service, session["id"])
    attempt = journal.list_attempts(turn["id"])[-1]
    stored = list(attempt.get("result_history") or [])
    assert [item["role"] for item in stored if item.get("role") != "system"] == ["user", "assistant"]
    assert "kind" not in stored[0], "core 落的是中立形状，不是 PydanticAI 的 wire JSON"


def test_a_new_session_is_bound_to_the_python_core_and_stays_there(tmp_path):
    """第 3 步：新会话第一次跑就绑到 core，之后每一趟还是 core。

    绑定的写入时机在派单之前 —— 跑完再绑会出现「这一回合属于哪个引擎」无人记账的窗口。
    """
    calls = {"core": 0}
    service, journal, _store = _service(
        tmp_path, stream=stepping(_said(_text("信号塔亮着。")), _said(_text("还在亮。"))), calls=calls
    )
    session = service.create_session("alpha", authorization_mode="ask")
    assert journal.bound_engine(session["id"]) == "", "还没跑过就不该有绑定"

    first = _submit_and_wait(service, session["id"], "new-1", "塔亮着吗？", {"succeeded", "failed"})
    assert first["status"] == "succeeded", first
    assert journal.bound_engine(session["id"]) == CORE
    assert calls == {"core": 1}

    second = _submit_and_wait(service, session["id"], "new-2", "还亮着吗？", {"succeeded", "failed"})
    assert second["status"] == "succeeded", second
    assert calls == {"core": 2}, "第二次跑不许悄悄换回旧引擎"


def test_a_core_failure_does_not_retry_on_the_old_engine(tmp_path):
    """失败要显式重试同一个引擎：自动换第二个引擎会把一次失败变成两次副作用。

    终态代码必须由**引擎给的那份事实**决定：provider 不可用被压成 `invalid_model_output`
    会把「稍后重试」变成「模型说胡话」，还会让 retryable 反了。时间线上也只能有一份终态事件。
    """
    calls = {"core": 0}
    service, journal, _store = _service(
        tmp_path,
        stream=stepping(_said(_text("半句"), stop=StopReason.ERROR, error="provider_unavailable: 上游 502")),
        calls=calls,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    turn = _submit_and_wait(service, session["id"], "fail-1", "塔亮着吗？", {"failed", "succeeded"})

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "provider_unavailable", turn
    assert journal.bound_engine(session["id"]) == CORE, "失败不许把会话退回旧引擎"
    assert calls == {"core": 1}
    terminals = [
        event["type"]
        for event in service.timeline("alpha", session["id"])["events"]
        if event["type"] in {"run_failed", "run_canceled", "run_finished"}
    ]
    assert terminals == ["run_failed"], f"作者读到两份终态事件：{terminals}"


def test_an_author_stop_on_a_core_turn_lands_as_canceled_once(tmp_path):
    """作者按下停止：core 的 ABORTED 终态落成 canceled，不是「模型没吐正文」。

    真适配器（P06）在读流时发现取消就交 ABORTED 消息；这里的 `waits_for_stop` 脚本流是同一
    个形状。停下的那一格如果没人接，服务会把它当成空正文的失败回合。
    """
    calls = {"core": 0}
    stream = core_script(waits_for_stop=True)
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")

    async def go():
        submission = await service.submit_message(
            "alpha", session["id"], request_id="stop-1", content="塔亮着吗？"
        )
        for _ in range(400):
            if stream.entered:
                break
            await asyncio.sleep(0.005)
        else:
            raise AssertionError("模型面没被进入，这条取消用例什么都没测到")
        await service.cancel("alpha", session["id"], submission.turn["id"])
        # 等 worker 真的退出再读时间线：`cancel()` 自己就把终态写下去了，不等就等于
        # 只验了「按下停止之后状态是 canceled」，验不到「引擎回来的那份事实被正确落库」。
        worker = service._tasks.get(submission.turn["id"])  # noqa: SLF001 - 用例要知道 worker 什么时候退出
        if worker is not None:
            await asyncio.wait_for(worker, timeout=5)
        turn = await _settle(service, session["id"], {"canceled", "failed", "succeeded"})
        return turn, service.timeline("alpha", session["id"])

    turn, timeline = _run(go())

    assert turn["status"] == "canceled", turn
    assert not turn["assistant_text"], "被停下的回合不许有正文"
    terminals = [
        event["type"]
        for event in timeline["events"]
        if event["type"] in {"run_failed", "run_canceled", "run_finished"}
    ]
    assert terminals == ["run_canceled"], f"取消之后时间线上的终态不止一份：{terminals}"
    assert journal.bound_engine(session["id"]) == CORE


def test_an_old_session_continues_on_the_core_engine_after_dispatch_migrates_it(tmp_path):
    """旧会话不必人工迁移：派单时先迁，迁完就在 Python core 上接着跑，并看得见自己的旧历史。

    P09 时这一格的答案是「留在旧引擎上」；P10 删掉那个引擎之后，作者仍能继续旧会话这件事
    只能靠「迁移即派单的前置动作」成立 —— 而且必须真的把旧原文带进新引擎的上下文，
    否则「续跑」只是新开一局。
    """
    calls = {"core": 0}
    script = core_script(output_text="记得那把蓝色钥匙。")
    service, journal, _store = _service(tmp_path, stream=script, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    seed_legacy_history(journal, session["id"])

    turn = _submit_and_wait(service, session["id"], "old-1", "我之前说过什么？", {"succeeded", "failed"})

    assert turn["status"] == "succeeded", turn
    assert calls == {"core": 1}, "旧会话也该由 Python core 跑：旧引擎已经不在这个构建里"
    assert journal.bound_engine(session["id"]) == CORE, "迁成之后才绑定，绑的就是实际跑的那个引擎"
    assert any("0.6.0 之前的一次提问" in content_text(message.content) for message in script.calls[0].messages), (
        "迁移完成却没把旧历史带进上下文，等于给作者开了新的一局"
    )


def test_a_session_whose_migration_is_blocked_is_stopped_rather_than_rehosted(tmp_path):
    """迁不动 ⇒ 显式停下来，不给任何引擎：没有兜底引擎可退的时候，「猜一个」就是丢数据。"""
    calls = {"core": 0}
    service, journal, _store = _service(
        tmp_path, stream=core_script(output_text="不该跑"), calls=calls
    )
    session = service.create_session("alpha", authorization_mode="ask")
    seed_legacy_history(journal, session["id"])
    # 让迁移器迁不动：旧回合里留一笔结果未知的写（codec 对此只能阻塞，不能猜成「没写过」）。
    old_turn = journal.create_turn(session["id"], request_id="old-write", prompt="旧引擎的那一笔")
    journal.create_operation(
        operation_id="op-unknown",
        turn_id=str(old_turn["id"]),
        attempt_id=str(old_turn["current_attempt_id"]),
        tool_call_id="call-unknown",
        tool_name="write_file",
        args_hash="sha",
        status="outcome_unknown",
    )

    stopped = _submit_and_wait(service, session["id"], "blocked-1", "继续", {"failed", "succeeded"})

    assert stopped["status"] == "failed", stopped
    assert stopped["error_code"] == "migration_blocked", stopped
    assert calls == {"core": 0}, "阻塞的会话不许被悄悄丢给新引擎"
    assert journal.bound_engine(session["id"]) == "", "没跑成的会话不留绑定：留了就把下一次判定锁死了"


def test_a_core_approval_round_trip_writes_once_and_resumes_on_the_same_engine(tmp_path):
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    calls = {"core": 0}
    args = {"path": "out.md", "content": "灯塔换成了新的。"}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("已经写好了。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)

    turn = _submit_and_wait(service, session["id"], "core-approve", "把结尾改掉", {"waiting_user", "failed"})

    assert turn["status"] == "waiting_user", turn
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "旧的一版。", "没批准就不许多写一个字"
    assert "approval_required" in _events(service, session["id"])
    interactions = journal.list_interactions(turn["id"])
    assert [item["kind"] for item in interactions] == ["approval"]
    checkpoint = load_checkpoint(journal, turn["id"])
    assert checkpoint is not None, "暂停没留 checkpoint，批准之后就没有可恢复的事实"
    assert checkpoint.unexecuted_tool_call_ids == ("call-write",), "未执行的那一笔必须被记下来，否则恢复时无从下手"

    done = _resolve_and_wait(service, session["id"], turn["id"], {"succeeded", "failed"}, approved=True)

    assert done["status"] == "succeeded", done
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == args["content"]
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied"]
    assert calls == {"core": 2}, "续跑必须还是 core：换引擎重跑是 §5.3 禁止的那件事"
    assert journal.bound_engine(session["id"]) == CORE


def test_a_declined_approval_does_not_ask_the_author_twice(tmp_path):
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    calls = {"core": 0}
    args = {"path": "out.md", "content": "别写这个。"}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("明白，我不写这一版。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)

    turn = _submit_and_wait(service, session["id"], "core-decline", "把结尾改掉", {"waiting_user", "failed"})
    assert turn["status"] == "waiting_user", turn

    done = _resolve_and_wait(
        service, session["id"], turn["id"], {"succeeded", "failed", "waiting_user"},
        approved=False, reason="这一版方向不对。",
    )

    assert done["status"] == "succeeded", done
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "旧的一版。"
    assert _events(service, session["id"]).count("approval_required") == 1, "拒绝之后又弹一张一模一样的卡"
    finished = [
        event for event in journal.list_events(session["id"], limit=500)
        if _type(event) == "tool_finished"
    ]
    assert finished and finished[-1]["status"] == "failed", "被拒的那一笔要以错误结果回到模型，而不是把回合炸掉"
    assert "这一版方向不对" in json.dumps(finished[-1]["payload"], ensure_ascii=False)
    # 模型看见的也必须是那一笔的失败结果：只把事件报红、却给模型一份成功，
    # 模型下一句就会说「已经写好了」。
    last_request = stream.calls[-1][1].messages
    settled = [item for item in last_request if isinstance(item, ToolResultMessage) and item.tool_name == "write_file"]
    assert settled and settled[-1].is_error is True, settled[-1]
    assert "这一版方向不对" in settled[-1].content[0].text


def test_a_resumed_tool_that_defers_again_returns_to_waiting_without_model_dispatch(tmp_path, monkeypatch):
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    args = {"path": "out.md", "content": "需要重新确认的版本。"}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("已经写好了。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls={"core": 0})
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    turn = _submit_and_wait(service, session["id"], "core-redefer", "把结尾改掉", {"waiting_user", "failed"})
    assert turn["status"] == "waiting_user", turn

    async def defer_again(*_args, **_kwargs):
        return {
            "content": [_text("需要重新确认审批。")],
            "details": {"storyide_suspend": {"kind": "approval", "args": args}},
            "is_error": False,
        }

    monkeypatch.setattr("backend.agent_runtime.checkpoint.run_gateway_tool", defer_again)
    done = _resolve_and_wait(
        service,
        session["id"],
        turn["id"],
        {"waiting_user", "failed", "succeeded"},
        approved=True,
    )

    assert done["status"] == "waiting_user", done
    assert len(stream.calls) == 2, "重新挂起后不应向模型发出续跑请求"
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "旧的一版。"
    assert [item["status"] for item in journal.list_interactions(turn["id"])] == ["pending"]
    assert done["pending_interaction"]["items"][0]["tool_call_id"] == "call-write"


def test_a_session_with_an_unreadable_envelope_is_blocked_not_rehosted(tmp_path):
    from backend.agent_runtime.history import HISTORY_SCHEMA_VERSION
    from backend.agent_runtime.selection import SUPPORTED_HISTORY_SCHEMA_VERSIONS

    calls = {"core": 0}
    service, journal, _store = _service(tmp_path, stream=stepping(_said(_text("不该跑"))), calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    newer = max(SUPPORTED_HISTORY_SCHEMA_VERSIONS) + 1
    assert newer > HISTORY_SCHEMA_VERSION
    journal.save_history_envelope(
        session_id=session["id"], schema_version=newer, source_engine=CORE, engine_id=CORE,
        status="migrated", reason="", payload={"messages": []},
    )

    turn = _submit_and_wait(service, session["id"], "core-blocked", "塔亮着吗？", {"failed", "succeeded"})

    assert turn["status"] == "failed", turn
    assert calls == {"core": 0}, "读不动的历史不许换成别的引擎绕过去"
    events = _events(service, session["id"])
    assert "run_failed" in events
    failed = [event for event in journal.list_events(session["id"], limit=500) if _type(event) == "run_failed"]
    assert failed[-1]["payload"]["code"] == "unsupported_schema_version", failed[-1]["payload"]


def test_the_core_run_does_not_ship_the_two_sentence_default_instructions(tmp_path):
    """服务必须把旧 harness 那份指令递给 core 引擎。

    `CoreHarness` 自带一个两句话的默认值（够单测，不够上线）：授权措辞、Agent 记忆块、
    Skill 索引都在 `AgentHarness.instructions_for` 那一份里。这条用例钉的就是「上线的组合
    不是那个默认值」—— 少递一次 `instructions_for` 就会在这里红，而不是悄悄换上一套提示词。
    """
    calls = {"core": 0}
    captured: dict[str, Any] = {}

    class _Capture(ScriptedStream):
        async def __call__(self, model, context, options=None):
            captured["messages"] = list(context.messages)
            return await super().__call__(model, context, options)

    service, journal, store = _service(tmp_path, stream=_Capture(_said(_text("答"))), calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)

    _submit_and_wait(service, session["id"], "core-instructions", "塔亮着吗？", {"succeeded", "failed"})

    system = [m for m in captured["messages"] if getattr(m, "role", None) == "system"][0]
    prompt = str(system.content)
    default = CoreHarness(_registry(tmp_path), stream_fn=None)._instructions(
        AgentToolContext(
            project_id="alpha", session_id=session["id"], turn_id="t", run_id="r", attempt_id="a",
            store=store, notes_root=tmp_path, workspace_root=tmp_path, authorization_mode="ask",
        ),
        None,
    )
    assert prompt != default, "core 拿的是 runner 自带的两句话默认，不是旧 harness 那一份"
    assert "Authorization mode: ask" in prompt, "授权措辞没递过来：作者看到的许可语义就变了"
    assert "Never claim a story change was applied" in prompt


class _MarkedStream:
    """把「模型第一次被调用」这一时刻记进共享的 mark，其余全部透传给真身。

    只代理 `__call__`：被返回去迭代的是真脚本流，代理它才不会有「特殊方法按类型查找」那类坑。
    """

    def __init__(self, inner: Any, mark: list[str]) -> None:
        self._inner = inner
        self._mark = mark

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self._mark.append("model")
        return await self._inner(*args, **kwargs)


def test_a_waiting_sse_client_is_served_before_the_model_is_called(tmp_path):
    """作者提交之后，等待中的 SSE 客户端要先被送达，然后才轮到模型被调用。

    p06 那条「durable 行落库 → 客户端读到」在本机要 38–53 ms，而同一结构在最小复刻里只要
    0.3 ms；逐格打点给出的解释是：回合 worker 从 `run_queued` 落库到模型调用之间，有一段
    **不交出事件循环**的同步工作（领取 + 前言 + 适配器起步），所以被 `_publish` 叫醒的 SSE
    发送任务要等它跑完才轮到 —— 作者的进度就是这么被推迟成一整坨的。这条用例钉的是那个次序，
    不需要计时器：摘掉协作点它就红。
    """
    mark: list[str] = []
    calls = {"core": 0}
    service, _journal, _store = _service(
        tmp_path, stream=_MarkedStream(core_script(output_text="信号塔亮着。"), mark), calls=calls
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def go() -> list[str]:
        async def consume() -> None:
            async for event in service.events_stream("alpha", session["id"], after=0):
                if event["type"] == "heartbeat":
                    continue
                mark.append(f"deliver:{event['type']}")
                if event["type"] == "run_started":
                    return

        reader = asyncio.create_task(consume())
        await asyncio.sleep(0.05)  # 让客户端真的挂到 queue.get() 上
        submission = await service.submit_message("alpha", session["id"], request_id="first-event", content="塔亮着吗？")
        await asyncio.wait_for(reader, timeout=5)
        await _settle(service, session["id"], {"succeeded"}, turn_id=submission.turn["id"])
        return mark

    observed = _run(go())

    assert "deliver:run_queued" in observed and "deliver:run_started" in observed, observed
    assert "model" in observed, "脚本流一次都没被调用，这条比较没有对象"
    assert observed.index("deliver:run_started") < observed.index("model"), (
        f"客户端被饿到回合前言跑完之后才拿到第一帧：{observed}"
    )


def test_a_plain_answer_turn_puts_the_expected_event_sequence_on_the_wire(tmp_path):
    """一条普通回答回合在 durable 表里留下的事件序列 —— 浏览器重连回放的就是这一串。

    P09 时这条是「两个引擎各跑一遍再比序列」；P10 删掉旧引擎后没有另一边可比，剩下的
    断言更硬：序列本身被钉住，少一段或多一段（尤其 `assistant_message_delta` 与收尾那条）
    都是失败。Y4（投影器不再映射 text_delta）就是它的变异证据。
    """
    calls = {"core": 0}
    service, _journal, _store = _service(
        tmp_path, stream=core_script(output_text="信号塔亮着。"), calls=calls
    )
    session = service.create_session("alpha", authorization_mode="ask")

    _submit_and_wait(service, session["id"], "sse-1", "塔亮着吗？", {"succeeded", "failed"})

    events = service.timeline("alpha", session["id"])["events"]
    types = [event["type"] for event in events]
    assert types[:4] == ["run_queued", "run_started", "model_started", "execution_plan"], types
    # 首段即时落库，后续不足 1,024 字符的批次在完成帧前刷新；重连仍应重建完整答案。
    deltas = [event for event in events if event["type"] == "assistant_message_delta"]
    assert [event["payload"]["text_delta"] for event in deltas] == ["信号塔", "亮着。"], deltas
    assert "".join(event["payload"]["text_delta"] for event in deltas) == "信号塔亮着。"
    assert types.index("assistant_message_completed") > types.index("assistant_message_delta"), types
    assert types[-1] == "run_finished", types
    assert types.count("run_finished") == 1, types


def test_small_assistant_deltas_flush_while_the_provider_is_still_waiting(tmp_path):
    """服务层的 durable coalescer 必须给小批次设置刷新期限。"""

    class PausingStream:
        def __init__(self):
            self.index = 0
            self.provider_waiting = asyncio.Event()
            self.release_provider = asyncio.Event()
            self.final = _said(_text("首段后续"))

        async def __call__(self, _model, _context, _options=None):
            await asyncio.sleep(0)
            return self

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.index == 0:
                self.index += 1
                return {"type": "start", "partial": _said(_text(""))}
            if self.index in {1, 2}:
                text = "首段" if self.index == 1 else "后续"
                self.index += 1
                return {
                    "type": "text_delta",
                    "text_delta": text,
                    "partial": _said(_text(text)),
                }
            if self.index == 3:
                self.index += 1
                self.provider_waiting.set()
                await self.release_provider.wait()
                return {"type": "done", "partial": self.final}
            raise StopAsyncIteration

        async def result(self):
            return self.final

    async def scenario():
        stream = PausingStream()
        service, _journal, _store = _service(
            tmp_path, stream=stream, calls={"core": 0}
        )
        session = service.create_session("alpha", authorization_mode="ask")
        submission = await service.submit_message(
            "alpha", session["id"], request_id="slow-small-deltas", content="写一段"
        )
        await asyncio.wait_for(stream.provider_waiting.wait(), timeout=5)
        for _ in range(40):
            deltas = [
                event
                for event in service.timeline("alpha", session["id"])["events"]
                if event["type"] == "assistant_message_delta"
            ]
            if len(deltas) >= 2:
                break
            await asyncio.sleep(0.01)
        stream.release_provider.set()
        await _settle(
            service,
            session["id"],
            {"succeeded", "failed"},
            turn_id=submission.turn["id"],
        )
        return deltas

    deltas = _run(scenario())
    assert [item["payload"]["text_delta"] for item in deltas[:2]] == ["首段", "后续"], deltas


def test_an_unreadable_history_column_blocks_the_turn_instead_of_forgetting_it(tmp_path):
    """会话列里躺着本构建读不懂的形状：停下来，不许当成「这会话没说过话」。

    认得的只有一种例外 —— 0.6.0 之前的旧引擎 wire JSON，那时权威在 envelope 里。
    其它任何读不懂的形状都被吞下来就等于新开一局：作者看得见的是「回合成功了」，
    看不见的是他之前说过的话没了。
    """
    calls = {"core": 0}
    service, journal, _store = _service(
        tmp_path, stream=core_script(output_text="不该跑"), calls=calls
    )
    session = service.create_session("alpha", authorization_mode="ask")
    with journal._connect() as connection:  # noqa: SLF001 - 造的就是「这一列不是本构建认得的形状」
        connection.execute(
            "UPDATE agent_v2_sessions SET message_history_json = ? WHERE id = ? AND project_id = ?",
            (json.dumps([{"role": "quantum", "content": "不是任何引擎的形状"}]), session["id"], "alpha"),
        )

    turn = _submit_and_wait(service, session["id"], "unreadable-1", "继续", {"failed", "succeeded"})

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "history_shape_unsupported", turn
    assert calls == {"core": 0}, "读不懂也要跑，就是拿空历史开新的一局"


def test_a_question_answered_by_the_author_reopens_the_run_without_reasking(tmp_path):
    """作者答完提问：恢复原批次，用唯一 ToolResult 承载答案，不再执行提问工具。

    题目调用和答案都以工具协议数据留在 checkpoint transcript；答案不是 system 指令，
    也不会因为 recovery prompt 再出现第二次。durable interaction 停在 resolved。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    asks: list[str] = []
    asking = core_script(
        call_tools=["ask_direction"],
        args_for={"ask_direction": {"question": "本章接下来走哪条线？"}},
    )
    answering = core_script(output_text="按作者选的线继续写。")
    scripts = [asking, answering]
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: scripts.pop(0),
        registry_factory=lambda: _registry(tmp_path, asks),
        heartbeat_interval=0.02,
    )
    journal = AgentStore(store)
    session = service.create_session("alpha", authorization_mode="ask")

    waiting = _submit_and_wait(service, session["id"], "ask-1", "继续本章", {"waiting_user", "failed"})

    assert waiting["status"] == "waiting_user", waiting
    interactions = journal.list_interactions(waiting["id"])
    assert [item["kind"] for item in interactions] == ["question"], interactions
    assert "user_question_required" in _events(service, session["id"])
    item = waiting["pending_interaction"]["items"][0]
    assert item["metadata"]["question"] == "本章接下来走哪条线？", item
    assert len(asking.calls) == 1, "提问工具被问过两次就不是一回合暂停的形状"
    answer = "让主角追查灯塔"

    done = _resolve_and_wait(
        service, session["id"], waiting["id"], {"succeeded", "failed"}, answer=answer
    )

    assert done["status"] == "succeeded", done
    assert done["assistant_text"] == "按作者选的线继续写。"
    assert [row["status"] for row in journal.list_interactions(waiting["id"])] == ["resolved"]
    assert not scripts, "第二次运行真的发生在了 core 引擎上"
    second = answering.calls[0].messages
    answer_results = [
        message for message in second
        if getattr(message, "tool_call_id", None) == item["tool_call_id"]
    ]
    assert len(answer_results) == 1
    assert any(answer in content_text(message.content) for message in answer_results), [
        content_text(message.content) for message in second
    ]
    roles = [message.role for message in second]
    assert roles == ["system", "user", "assistant", "toolResult"], roles
    assert content_text(answer_results[0].content).count(answer) == 1
    assert "继续本章" in content_text(second[1].content)
    assert asks == ["本章接下来走哪条线？"], f"提问被执行了 {len(asks)} 次：{asks}"

    repeated = _run(
        service.resolve_interaction(
            "alpha", session["id"], waiting["id"],
            interaction_id=item["interaction_id"], answer=answer,
        )
    )
    assert repeated["status"] == "succeeded", repeated
    assert len(answering.calls) == 1, "重复提交同一个作者答案不能再创建恢复尝试"


def test_task_batch_pause_restart_resume_runs_each_queued_item_once(tmp_path):
    """Pause at the first finished item, restart, then explicitly resume the remaining items."""

    from threading import Event

    store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(store)
    chapters = [
        store.create_chapter(
            note_path=f"chapters/batch-{index}.md",
            title=f"合成章节 {index}",
            content_hash=f"chapter-body-{index}",
            content_length=14,
        )
        for index in range(3)
    ]
    task, _ = journal.create_task(
        request_id="batch-each-once-task",
        title="三项目批次",
        items=[
            {
                "target_kind": "chapter",
                "target_id": chapter["id"],
                "base_version": chapter["current_revision_id"],
                "label": chapter["title"],
            }
            for chapter in chapters
        ],
    )
    sessions = [journal.create_session(title=f"批次会话 {index}") for index in range(3)]
    for index, session in enumerate(sessions):
        journal.link_task_session(
            task["task_id"],
            request_id=f"batch-each-once-link-{index}",
            session_id=session["id"],
            item_id=task["items"][index]["item_id"],
        )
    batch, _ = journal.create_task_batch(
        task["task_id"],
        request_id="batch-each-once-batch",
        item_ids=[item["item_id"] for item in task["items"]],
    )
    turns = [
        journal.create_turn(
            session["id"],
            request_id=f"batch-each-once-turn-{index}",
            prompt=f"为合成章节 {index} 准备可审阅草稿。",
            task_id=task["task_id"],
            batch_id=batch["batch_id"],
            item_id=task["items"][index]["item_id"],
            config={"authorization_mode": "ask"},
            context={"context_version": 2, "knowledge_mode": "author", "work_scope": "project"},
        )
        for index, session in enumerate(sessions)
    ]

    started = Event()
    release = Event()
    first_factory_calls = []

    class GatedScript:
        def __init__(self):
            self.script = core_script(output_text="第一项目已完成，草稿待审。")

        async def __call__(self, model, context, options=None):
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.005)
            return await self.script(model, context, options)

    def first_stream_factory(**_kwargs):
        first_factory_calls.append(True)
        return GatedScript()

    first_service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=first_stream_factory,
        heartbeat_interval=0.02,
    )
    resumed_factory_calls = []

    def resumed_stream_factory(**_kwargs):
        index = len(resumed_factory_calls) + 2
        resumed_factory_calls.append(index)
        return core_script(output_text=f"第 {index} 项完成，草稿待审。")

    resumed_service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=resumed_stream_factory,
        heartbeat_interval=0.02,
    )

    async def scenario():
        first_service._schedule_queued_attempts("alpha")
        await asyncio.wait_for(asyncio.to_thread(started.wait, 5), timeout=6)
        requested, _ = journal.request_task_batch_pause(
            task["task_id"],
            batch["batch_id"],
            request_id="batch-each-once-pause",
            expected_control_version=2,
        )
        assert requested["status"] == "pause_requested"
        release.set()

        for _ in range(500):
            current = journal.get_task_batch(task["task_id"], batch["batch_id"])
            if current["status"] == "paused" and current["items"][0]["status"] == "succeeded":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the first item did not settle at a durable pause boundary")

        await first_service.shutdown(grace_seconds=1)
        await resumed_service.start(project_ids=["alpha"])
        await asyncio.sleep(0.05)
        paused = journal.get_task_batch(task["task_id"], batch["batch_id"])
        assert paused["status"] == "paused"
        assert [item["status"] for item in paused["items"]] == ["succeeded", "queued", "queued"]
        assert first_factory_calls == [True], "startup while paused must not dispatch another item"
        assert resumed_factory_calls == []

        resumed = resumed_service.resume_task_batch(
            "alpha",
            task["task_id"],
            batch["batch_id"],
            request_id="batch-each-once-resume",
            expected_control_version=3,
        )
        assert resumed["control_version"] == 4
        for _ in range(800):
            current = journal.get_task_batch(task["task_id"], batch["batch_id"])
            if current["status"] == "succeeded":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the resumed batch did not finish all queued items")
        await resumed_service.shutdown(grace_seconds=1)
        return current

    completed = asyncio.run(scenario())
    assert [item["status"] for item in completed["items"]] == ["succeeded"] * 3
    assert len(first_factory_calls) == 1
    assert resumed_factory_calls == [2, 3]
    assert [journal.get_turn(turn["id"])["attempt_count"] for turn in turns] == [1, 1, 1]


def test_n10_batch_review_apply_and_backup_restore_chain(tmp_path):
    """Empty project → multi-target batch → pause/restart/resume → review/apply → restore."""

    from threading import Event

    project_id = "alpha"
    store = StoryStateStore(tmp_path, project_id=project_id)
    journal = AgentStore(store)
    documents = ChapterDocumentAdapter(tmp_path, store)
    chapters = [
        documents.create(
            note_path=f"chapters/n10-{index}.md",
            title=f"N10 章节 {index}",
            content=f"第 {index} 章的初稿。",
            status="drafting",
            operation_id=f"n10-chapter-{index}",
        )
        for index in range(3)
    ]
    assert journal.list_project_artifacts()["artifacts"] == []
    task, _ = journal.create_task(
        request_id="n10-multi-target-task",
        title="三章续写验收",
        items=[
            {
                "target_kind": "chapter",
                "target_id": chapter["id"],
                "base_version": chapter["current_revision_id"],
                "label": chapter["title"],
            }
            for chapter in chapters
        ],
    )
    preparer = AgentService(lambda _project_id: store, lambda _project_id: tmp_path)
    sessions = []
    contexts_by_session = {}
    for index, chapter in enumerate(chapters):
        context = {
            "context_version": 2,
            "work_scope": "chapter",
            "knowledge_mode": "author",
            "workflow": "continue_chapter",
            "scene": "chapter_generation",
            "chapter_id": chapter["id"],
            "query": f"续写第 {index} 章。",
        }
        session = journal.create_session(
            chapter_id=chapter["id"],
            context=context,
            title=f"N10 批次会话 {index}",
            authorization_mode="ask",
        )
        preview = preparer.preview_context(project_id, session["id"], context=context)
        sessions.append(session)
        contexts_by_session[session["id"]] = {
            **context,
            "context_preparation_id": preview["preparation_id"],
            "context_fingerprint": preview["fingerprint"],
        }
    for index, session in enumerate(sessions):
        journal.link_task_session(
            task["task_id"],
            request_id=f"n10-session-link-{index}",
            session_id=session["id"],
            item_id=task["items"][index]["item_id"],
        )
    batch, _ = journal.create_task_batch(
        task["task_id"],
        request_id="n10-multi-target-batch",
        item_ids=[item["item_id"] for item in task["items"]],
    )
    turns = [
        journal.create_turn(
            session["id"],
            request_id=f"n10-turn-{index}",
            prompt=f"续写第 {index} 章。",
            chapter_id=chapter["id"],
            context=contexts_by_session[session["id"]],
            task_id=task["task_id"],
            batch_id=batch["batch_id"],
            item_id=task["items"][index]["item_id"],
            config={"authorization_mode": "ask"},
        )
        for index, (session, chapter) in enumerate(zip(sessions, chapters))
    ]

    started = Event()
    release = Event()
    first_factory_calls: list[bool] = []

    class GatedScript:
        def __init__(self):
            self.script = core_script(output_text="第一章续写已完成。")

        async def __call__(self, model, run_context, options=None):
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.005)
            return await self.script(model, run_context, options)

    def first_stream_factory(**_kwargs):
        first_factory_calls.append(True)
        return GatedScript()

    first_service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=first_stream_factory,
        heartbeat_interval=0.02,
    )

    async def first_run():
        first_service._schedule_queued_attempts(project_id)
        await asyncio.wait_for(asyncio.to_thread(started.wait, 5), timeout=6)
        requested, _ = journal.request_task_batch_pause(
            task["task_id"],
            batch["batch_id"],
            request_id="n10-batch-pause",
            expected_control_version=2,
        )
        assert requested["status"] == "pause_requested"
        release.set()
        for _ in range(500):
            current = journal.get_task_batch(task["task_id"], batch["batch_id"])
            if current["status"] == "paused" and current["items"][0]["status"] == "succeeded":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("N10 batch did not stop at the durable pause boundary")
        await first_service.shutdown(grace_seconds=1)
        return current

    paused = asyncio.run(first_run())
    assert [item["status"] for item in paused["items"]] == ["succeeded", "queued", "queued"]
    assert first_factory_calls == [True]

    # Reopen the project from disk so the resume is a genuine runtime restart.
    restarted_store = StoryStateStore(tmp_path, project_id=project_id)
    restarted_journal = AgentStore(restarted_store)
    resumed_factory_calls: list[int] = []

    def resumed_stream_factory(**_kwargs):
        number = len(resumed_factory_calls) + 2
        resumed_factory_calls.append(number)
        return core_script(output_text=f"第 {number} 章续写已完成。")

    resumed_service = AgentService(
        lambda _project_id: restarted_store,
        lambda _project_id: tmp_path,
        stream_fn_factory=resumed_stream_factory,
        heartbeat_interval=0.02,
    )

    async def resume_after_restart():
        await resumed_service.start(project_ids=[project_id])
        await asyncio.sleep(0.05)
        still_paused = restarted_journal.get_task_batch(task["task_id"], batch["batch_id"])
        assert still_paused["status"] == "paused"
        assert resumed_factory_calls == [], "startup must not implicitly resume the paused batch"
        resumed = resumed_service.resume_task_batch(
            project_id,
            task["task_id"],
            batch["batch_id"],
            request_id="n10-batch-resume",
            expected_control_version=3,
        )
        assert resumed["control_version"] == 4
        for _ in range(800):
            current = restarted_journal.get_task_batch(task["task_id"], batch["batch_id"])
            if current["status"] == "succeeded":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("N10 resumed batch did not finish")
        await resumed_service.shutdown(grace_seconds=1)
        return current

    completed = asyncio.run(resume_after_restart())
    assert [item["status"] for item in completed["items"]] == ["succeeded"] * 3
    assert resumed_factory_calls == [2, 3]
    assert [restarted_journal.get_turn(turn["id"])["attempt_count"] for turn in turns] == [1, 1, 1]

    first_session_id = sessions[0]["id"]
    staged_rows = resumed_service.list_artifacts(project_id, first_session_id, status="staged")["artifacts"]
    assert len(staged_rows) == 1
    artifact = resumed_service.get_artifact(project_id, first_session_id, staged_rows[0]["artifact_id"])
    assert artifact is not None and artifact["status"] == "staged"
    assert artifact["content"] == "第一章续写已完成。"
    assert artifact["task_id"] == task["task_id"]
    assert artifact["item_id"] == task["items"][0]["item_id"]
    assert artifact["target_chapter_id"] == chapters[0]["id"]

    preview = resumed_service.preview_artifact_apply(
        project_id,
        first_session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        target_version=artifact["base_fingerprint"],
    )
    assert preview["status"] == "ready"
    assert preview["placement"] == "append"
    assert preview["written_text"] == "第 0 章的初稿。\n\n第一章续写已完成。"
    assert (tmp_path / chapters[0]["note_path"]).read_text(encoding="utf-8") == "第 0 章的初稿。"

    # Applying is the explicit author authorization step; the model only produced a staged artifact.
    applied = resumed_service.apply_artifact(
        project_id,
        first_session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        request_id="n10-author-apply",
        target_version=preview["target_version"],
    )
    assert applied["status"] == "applied"
    assert (tmp_path / chapters[0]["note_path"]).read_text(encoding="utf-8") == preview["written_text"]
    applied_artifact = resumed_service.get_artifact(project_id, first_session_id, artifact["artifact_id"])
    assert applied_artifact is not None and applied_artifact["status"] == "applied"
    assert applied_artifact["applied_result"]["chapter_revision_id"] == applied["chapter_revision_id"]

    archive = create_story_backup(restarted_store, tmp_path, tmp_path / "n10-accepted-project.zip")
    restored_root = tmp_path / "n10-restored-project"
    restore_story_backup(archive, restored_root, project_id=project_id)
    restored_store = StoryStateStore(restored_root, project_id=project_id)
    restored_journal = AgentStore(restored_store)
    restored_documents = ChapterDocumentAdapter(restored_root, restored_store)
    restored_batch = restored_journal.get_task_batch(task["task_id"], batch["batch_id"])
    restored_artifact = restored_journal.get_artifact(artifact["artifact_id"], session_id=first_session_id)
    restored_chapter = restored_documents.get(chapters[0]["id"])
    assert restored_batch is not None and restored_batch["status"] == "succeeded"
    assert restored_artifact is not None and restored_artifact["status"] == "applied"
    assert restored_artifact["applied_result"]["chapter_revision_id"] == applied["chapter_revision_id"]
    assert restored_chapter is not None and restored_chapter["current_revision_id"] == applied["chapter_revision_id"]
    assert restored_chapter["content"] == preview["written_text"]


def test_cancelling_a_suspended_core_batch_leaves_nothing_to_approve(tmp_path):
    """按下停止之后那张没批的卡必须真的作废，而不是「批了也还能把写落下去」。

    这条守的是取消与审批两条终态之间的缝：worker 已经退出，interaction 行却还停在 pending，
    时间线上也还挂着 `approval_required`。少一次显式拒绝，作者事后点批准就会在一个早就
    结束的回合之后又执行一次副作用。
    """
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    calls = {"core": 0}
    args = {"path": "out.md", "content": "灯塔换成了新的。"}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("已经写好了。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    turn = _submit_and_wait(service, session["id"], "cancel-batch", "把结尾改掉", {"waiting_user"})
    assert turn["pending_interaction"]["items"][0]["tool_name"] == "write_file"

    async def go():
        await service.cancel("alpha", session["id"], turn["id"])
        worker = service._tasks.get(turn["id"])  # noqa: SLF001 - 等 worker 真退出再读账本
        if worker is not None:
            await asyncio.wait_for(worker, timeout=5)
        return await _settle(service, session["id"], {"canceled"})

    canceled = _run(go())
    assert canceled["status"] == "canceled", canceled

    with pytest.raises(ValueError, match="not waiting for user input"):
        _run(service.resolve_interaction("alpha", session["id"], turn["id"], approved=True))
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "旧的一版。"
    stuck = [
        row["status"]
        for row in journal.list_operations(turn_id=turn["id"])
        if row["status"] in {"planned", "running"}
    ]
    assert stuck == [], f"取消之后账本里还留着待对账的写：{stuck}"
    assert calls == {"core": 1}, "取消之后不许再问模型一次"


def test_the_resumed_request_carries_exactly_one_result_per_approved_call(tmp_path):
    """批准之后那一次模型请求里，一笔调用只能有一份结果。

    差分量具（两棵树对同一份桩）实测：旧引擎发 `[system,user,assistant,tool]`，
    Python core 发 `[...,tool,tool]` —— 同一个 `call-write` 的结果出现两遍。OpenAI 形状
    的端点要么直接拒（一个 tool_call_id 对应多条 tool 消息），要么让模型看见两份互相
    矛盾的结局；而两侧单测都绿，因为它们看的是账本与事件，不是发出去的历史。
    """
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    args = {"path": "out.md", "content": "灯塔换成了新的。"}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("已经写好了。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls={"core": 0})
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    turn = _submit_and_wait(service, session["id"], "core-once-result", "把结尾改掉", {"waiting_user", "failed"})
    _resolve_and_wait(service, session["id"], turn["id"], {"succeeded", "failed"}, approved=True)

    assert len(stream.calls) >= 3, f"没走到续跑那一次请求：{len(stream.calls)} 次"
    resumed = stream.calls[-1][1].messages
    results = [message for message in resumed if getattr(message, "tool_call_id", None)]
    duplicates = {call_id for call_id in (m.tool_call_id for m in results)
                  if [x.tool_call_id for x in results].count(call_id) > 1}
    assert not duplicates, (
        f"续跑请求里这些调用被回了多遍：{sorted(duplicates)}；"
        f"每条结果的 details={[(m.tool_call_id, m.details) for m in results]}"
    )


def test_a_stored_legacy_wire_history_is_not_handed_to_core_as_neutral_history(tmp_path):
    """attempt/turn 级那一格历史在 0.6.0 之前是旧引擎的 wire JSON（`kind`/`parts`，没有 `role`）。

    旧数据实测（`scripts/p10_legacy_vault_proof.py` 读侧）：这一格没有任何形状校验，直接被
    `runner._as_core_messages` 送进 `message_from_json`，抛 `ValueError: 未知 message role None` ——
    作者看到的是一条通用 `agent_failed`，日志里才看得到原因。函数自己的注释写了规矩：读不懂的
    wire JSON 权威在 envelope；那条规矩当时只落在了会话列那一支。
    """
    from typing import Mapping as _Mapping

    from backend.agent_runtime.history import HISTORY_SCHEMA_VERSION, LEGACY_SOURCE_ENGINE
    from backend.agent_runtime.envelope import ENGINE_ID

    service, journal, _store = _service(tmp_path, stream=stepping(_said(_text("答"))), calls={"core": 0})
    session = service.create_session("alpha")
    neutral = [
        {"role": "user", "content": [{"type": "text", "text": "旧问题"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "旧回答"}], "usage": None, "stop_reason": "stop"},
    ]
    journal.save_history_envelope(
        session_id=session["id"], schema_version=HISTORY_SCHEMA_VERSION,
        source_engine=LEGACY_SOURCE_ENGINE, engine_id=ENGINE_ID,
        status="migrated", reason="", payload={"messages": neutral},
    )
    wire = [
        {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "旧问题"}]},
        {"kind": "response", "parts": [{"part_kind": "text", "content": "旧回答"}]},
    ]

    payload = service._core_history_payload(  # noqa: SLF001 - 测的就是这台来源选择的规矩
        journal, session["id"], {"result_history": wire}, {}, {"message_history": []}
    )

    assert payload, "旧库里的历史不许被读成「这会话没说过话」"
    assert all(isinstance(item, _Mapping) and item.get("role") for item in payload), (
        f"递给 core 的历史里有不认识的一格：{payload}"
    )
    assert payload == neutral


def test_an_approved_card_left_without_its_checkpoint_refuses_to_finish_as_success(tmp_path):
    """批准了、可这一批没有可恢复的事实 —— 不许当成一次成功的回合把批准吞掉。

    旧数据实测：0.6.0 之前挂起的回合不写 checkpoint 表（只有 `turns.pending_json` 与 interaction
    行），所以作者批准之后新引擎既不续跑（`_core_resume_ready` 判 False），也不告诉他这一笔没执行 ——
    读侧报告里 `tool_finished` 0 次。历史修得可读之后更糟：这一回合会**成功收尾**，
    作者看到「已写好」，文件却一个字没动。宁可显式失败，不可伪造成功。
    """
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    args = {"path": "out.md", "content": "灯塔换成了新的。"}
    calls = {"core": 0}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("已经写好了。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    turn = _submit_and_wait(service, session["id"], "legacy-orphan", "把结尾改掉", {"waiting_user", "failed"})
    assert turn["status"] == "waiting_user", turn

    with journal._connect() as connection:  # noqa: SLF001 - 就是要把库做成「旧引擎留下的样子」
        connection.execute("DELETE FROM agent_v2_checkpoints WHERE turn_id = ?", (turn["id"],))
    assert load_checkpoint(journal, turn["id"]) is None, "夹具没做成：还在 checkpoint 就走的是一条真续跑"

    done = _resolve_and_wait(service, session["id"], turn["id"], {"succeeded", "failed"}, approved=True)

    assert done["status"] == "failed", (
        f"批准的那一笔没有可恢复的事实，却收尾成 {done['status']}：作者会以为改动已落地"
    )
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "旧的一版。"
    assert len(stream.calls) == 2, (
        f"挡住之后不该再问模型一次：脚本流被调了 {len(stream.calls)} 次（前两格是挂起前的 read+write）"
    )
    assert journal.list_operations(turn_id=turn["id"]) == []
    failed = [event for event in journal.list_events(session["id"], limit=500) if _type(event) == "run_failed"]
    assert failed, _events(service, session["id"])
    code = str((failed[-1].get("payload") or {}).get("code") or "")
    assert code and code != "agent_failed", f"通用失败码把可行动的原因吞了：{code!r}"


def test_a_legacy_suspended_approval_executes_when_the_author_answers(tmp_path):
    """旧库留下的挂起审批：作者点批准，那一笔写必须真的落地一次。

    §21/§23 实测的形状：0.6.0 之前挂起的回合**没有 checkpoint**，历史是旧引擎的 wire JSON
    （`kind`/`parts`，没有 `role`），会话列没绑引擎，审批卡还挂着。批准之后新引擎要么把它当
    「重开一跑」（伪成功），要么显式拒（`approved_batch_without_checkpoint`）—— 两种都不是
    「不退化」：旧引擎会执行。这一条钉的就是补齐之后的事实。
    """
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    args = {"path": "out.md", "content": "灯塔换成了新的。"}
    calls = {"core": 0}
    stream = stepping(
        _said(tool_call("call-read", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("call-write", "write_file", args), stop=StopReason.TOOL_USE),
        _said(_text("已经写好了。")),
    )
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    turn = _submit_and_wait(service, session["id"], "legacy-resume", "把结尾改掉", {"waiting_user", "failed"})
    assert turn["status"] == "waiting_user", turn
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "旧的一版。"

    wire = [
        {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "把结尾改掉"}]},
        {"kind": "response", "parts": [{"part_kind": "tool-call", "tool_call_id": "call-read",
                                        "tool_name": "read_file", "args": {"path": "out.md"}}]},
        {"kind": "request", "parts": [{"part_kind": "tool-return", "tool_call_id": "call-read",
                                       "tool_name": "read_file", "content": "旧的一版。",
                                       "outcome": "success"}]},
        {"kind": "response", "parts": [{"part_kind": "tool-call", "tool_call_id": "call-write",
                                        "tool_name": "write_file", "args": args}]},
    ]
    blob = json.dumps(wire, ensure_ascii=False)
    with journal._connect() as connection:  # noqa: SLF001 - 把库改成「旧引擎留下的那四件事」
        connection.execute("DELETE FROM agent_v2_checkpoints WHERE turn_id = ?", (turn["id"],))
        connection.execute("UPDATE agent_v2_attempts SET result_history_json = ? WHERE turn_id = ?",
                           (blob, turn["id"]))
        connection.execute("UPDATE agent_v2_turns SET message_history_json = ? WHERE id = ?",
                           (blob, turn["id"]))
        connection.execute("UPDATE agent_v2_sessions SET engine = '' WHERE id = ?", (session["id"],))
    assert load_checkpoint(journal, turn["id"]) is None
    assert journal.bound_engine(session["id"]) == "", "旧库的会话没写过引擎列"

    done = _resolve_and_wait(service, session["id"], turn["id"], {"succeeded", "failed"}, approved=True)

    assert done["status"] == "succeeded", (done["status"], done.get("error_code"), done.get("error_message"))
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == args["content"], "批准的那一笔必须落地"
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied"], "只许落一次"
    assert journal.bound_engine(session["id"]) == CORE, "迁好了就要绑到 core，不许每次派单都重判一遍"


def test_a_legacy_batch_from_another_turn_is_never_worn_as_this_turns_authority(tmp_path):
    """补 checkpoint 只准用**属于这一回合**的那一批批准。

    envelope 的 `pending` 是迁移那一刻的快照。若不加这道限制，会话里后起的另一回合（自己的
    恢复事实丢了）会拿上一回合的批次补出一份 checkpoint —— 那是把作者对 A 的批准接到 B 的执行上。
    """
    (tmp_path / "out.md").write_text("旧的一版。", encoding="utf-8")
    calls = {"core": 0}
    stream = stepping(_said(_text("答")))
    service, journal, _store = _service(tmp_path, stream=stream, calls=calls)
    session = service.create_session("alpha")
    turn = _submit_and_wait(service, session["id"], "foreign-batch", "塔亮着吗？", {"succeeded", "failed"})
    assert turn["status"] == "succeeded", turn

    journal.save_history_envelope(
        session_id=session["id"], schema_version=1, source_engine="pydantic-ai", engine_id=CORE,
        status="migrated", reason="",
        payload={
            # transcript 必须非空，否则 `_materialize_legacy_checkpoint` 在「读不出这一回合现场」
            # 那一步就返回了，回合归属那道上等于没被测试过（第一版就是这么假绿的）。
            "messages": [{"role": "user", "content": [{"type": "text", "text": "上一回合的问题"}]},
                         {"role": "assistant", "content": [{"type": "text", "text": "上一回合的回答"}],
                          "usage": None, "stop_reason": "stop"}],
            "pending": {"batch_id": "b-foreign", "kind": "approval", "unexecuted_tool_call_ids": ["call-old"],
                        "items": [{"interaction_id": "i-old", "tool_call_id": "call-old",
                                   "tool_name": "write_file", "kind": "approval", "args": {"path": "out.md"},
                                   "args_hash": "deadbeef", "preview": {}, "metadata": {}, "version": 1,
                                   "status": "resolved", "attempt_id": "a-old", "turn_id": "turn-someone-else",
                                   "landed": []}]},
        },
    )

    # 用**真存在**的 attempt/run：否则外键会先炸，红的是夹具而不是判据（第一版就是这样假红的）。
    row = journal.get_turn(turn["id"]) or {}
    attempt = journal.get_attempt(str(row.get("current_attempt_id") or "")) or {}
    service._materialize_legacy_checkpoint(  # noqa: SLF001 - 测的就是这台补写的边界
        journal, session["id"], turn["id"],
        {"id": attempt.get("id"), "run_id": str(attempt.get("run_id") or ""), "result_history": []},
        {"message_history": []},
    )

    assert load_checkpoint(journal, turn["id"]) is None, "别回合的批次不许拿来当这一回合的恢复事实"


# ── 评审 astra 2026-09-24 第 1 条（P1）：失败信息里的凭据不许进库、不许进时间线 ──────

HOST_SIDE_SECRET = "sk-SYNTHETIC-host-side-leak-9f3a"


def _everything_the_author_can_read(service: AgentService, journal: AgentStore, session_id: str,
                                    turn: dict[str, Any]) -> str:
    """作者能看见的全部面：durable 事件（含公开投影）、时间线、回合行。

    为什么要一次串起来查：泄漏点是分散的 —— 事件 payload、`error_message` 列、回合行的
    `error_message` 是三处落点，只查其中一处会留下「测了但没堵住」的假绿。
    """
    durable = journal.list_events(session_id, limit=500)
    public = service.timeline("alpha", session_id)["events"]
    return json.dumps({"durable": durable, "public": public, "turn": turn},
                      ensure_ascii=False, default=str)


def test_a_failure_message_cannot_carry_a_credential_into_events_timeline_or_the_turn_row(tmp_path):
    """适配器已经红过一遍了，这一条钉的是**宿主自己那道闸**。

    理由不是信不过适配器，是这两件事本来就分开：适配器只管它生成的那三种文本，而 `message`
    还能从别处来（`AgentEngineBlocked.detail`、工具事件带回来的正文）。宿主是把这句话
    写进 durable 日志的那一层，所以它必须自己也会红一次。
    """
    calls = {"core": 0}
    service, journal, _store = _service(
        tmp_path,
        stream=stepping(_said(_text("半句"), stop=StopReason.ERROR,
                              error=f"provider_auth_failed: 认证失败：Invalid API key: {HOST_SIDE_SECRET}")),
        calls=calls,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    turn = _submit_and_wait(service, session["id"], "leak-1", "塔亮着吗？", {"failed", "succeeded"})

    assert turn["status"] == "failed", turn
    blob = _everything_the_author_can_read(service, journal, session["id"], turn)
    assert HOST_SIDE_SECRET not in blob, "凭据形状的串落进了作者能读到的面"
    assert "[redacted" in blob, "红过要留下痕迹，不能静默吞字（吞了字就等于丢了诊断）"
    # 代码那一位仍然要在：前端按它挑解释与按钮，红脱敏不许把它一起洗掉
    assert "provider_auth_failed" in blob


def test_redaction_at_the_host_boundary_does_not_touch_author_content(tmp_path):
    """红只在**失败文本**那一条路上；正文、工具结果、审批预览都不该被动。

    这条看起来多余，其实是防一种很容易犯的修法：把 `redact_secrets` 挂到 `bounded_value`
    或公开投影那一层 —— 那会顺手改坏时间线上所有内容，还正好是「测试全绿、内容被悄悄改写」
    那种退化（作者可见文稿的一致性比这个闸重要得多）。
    """
    calls = {"core": 0}
    service, journal, _store = _service(
        tmp_path, stream=stepping(_said(_text("塔灯每六秒扫过一次"))), calls=calls)
    session = service.create_session("alpha", authorization_mode="ask")

    turn = _submit_and_wait(service, session["id"], "clean-1", "塔亮着吗？", {"succeeded", "failed"})

    assert turn["status"] == "succeeded", turn
    text = _everything_the_author_can_read(service, journal, session["id"], turn)
    assert "塔灯每六秒扫过一次" in text, "正文被顺手改写了"
    assert "[redacted" not in text
