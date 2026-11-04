"""AC31/32：普通回合的根预算权威是 typed 账，`agent_v2_root_budgets` 不再是第二本可写账。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.agent_control_store import AgentControlStore
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from core_script import core_script
from yanxu_harness.tasks.budgets import BudgetOwnerRef


def _service(tmp_path: Path, scripts: list, *, root_limit: float = 32):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)

    def factory(**_kwargs):
        if not scripts:
            raise AssertionError("unexpected extra provider call")
        return scripts.pop(0)

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
        agent_root_request_limit=root_limit,
    )
    return service, journal, story


async def _run_turn(service: AgentService, session_id: str, content: str) -> dict:
    preview = service.preview_context(
        "alpha", session_id, context={"query": content, "scope": "author"}
    )
    submitted = await service.submit_message(
        "alpha",
        session_id,
        request_id=f"req-{content}",
        content=content,
        context={
            "query": content,
            "scope": "author",
            "context_preparation_id": preview["preparation_id"],
            "context_fingerprint": preview["fingerprint"],
        },
    )
    for _ in range(1500):
        turn = next(
            row for row in service.timeline("alpha", session_id)["turns"]
            if row["id"] == submitted.turn["id"]
        )
        if turn["status"] in {"succeeded", "failed", "waiting_user"}:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError("turn did not settle")


def _typed_usage(service: AgentService, story: StoryStateStore, root_task_id: str):
    ledger = asyncio.run(service._budget_ledger("alpha"))
    return asyncio.run(
        ledger.balance(root_task_id=root_task_id, limit=float(service.agent_root_request_limit))
    )


def test_a_real_turn_is_charged_on_the_typed_root_ledger(tmp_path: Path) -> None:
    service, journal, story = _service(tmp_path, [core_script(output_text="答完了。")])
    session = service.create_session("alpha")

    done = asyncio.run(asyncio.wait_for(_run_turn(service, session["id"], "写一句"), timeout=60))
    assert done["status"] == "succeeded", done
    balance = _typed_usage(service, story, done["id"])
    assert balance["used"] == 1, balance
    assert balance["reserved"] == 0, balance
    # 旧的宿主表不再是生产写入方。
    legacy = journal.get_root_budget(done["id"])
    assert legacy is None or float(legacy.get("used") or 0.0) == 0.0, legacy


def test_the_typed_root_limit_refuses_before_the_second_provider_call(tmp_path: Path) -> None:
    script = core_script(
        call_tools=["calculate"],
        args_for={"calculate": {"expression": "1+1"}},
        output_text="算完了。",
    )
    service, _journal, story = _service(tmp_path, [script], root_limit=1)
    session = service.create_session("alpha")

    done = asyncio.run(asyncio.wait_for(_run_turn(service, session["id"], "算一下"), timeout=60))
    assert done["status"] == "failed", done
    assert (done.get("error_code") or done.get("errorCode")) == "root_budget_exhausted", done
    balance = _typed_usage(service, story, done["id"])
    assert balance["used"] == 1, balance
    assert balance["reserved"] == 0, balance


def _typed_unit(service, root_task_id: str, unit: str) -> dict:
    ledger = asyncio.run(service._budget_ledger("alpha"))
    return asyncio.run(
        ledger.balance(
            root_task_id=root_task_id,
            limit=float(service.agent_root_request_limit),
            unit=unit,
        )
    )


def test_an_ordinary_tool_dispatch_is_metered_on_the_same_ledger(tmp_path: Path) -> None:
    script = core_script(
        call_tools=["calculate"],
        args_for={"calculate": {"expression": "1+1"}},
        output_text="算完了。",
    )
    service, _journal, _story = _service(tmp_path, [script])
    session = service.create_session("alpha")

    done = asyncio.run(asyncio.wait_for(_run_turn(service, session["id"], "算一下"), timeout=60))
    assert done["status"] == "succeeded", done
    dispatches = _typed_unit(service, done["id"], "dispatches")
    assert dispatches["used"] == 1, dispatches
    assert dispatches["reserved"] == 0, dispatches
    models = _typed_unit(service, done["id"], "model_requests")
    # 工具调用需要两轮模型请求（先要工具、再收尾）。
    assert models["used"] == 2, models


def test_a_service_side_cancel_releases_the_typed_child_grant(tmp_path: Path) -> None:
    """取消/范围不可证这类服务端收尾也要收掉 typed 划拨（不再只写旧行）。"""

    from backend.agent_runtime.typed_budget import TypedBudgetLedger

    service, _journal, story = _service(tmp_path, [])
    control = AgentControlStore(story, enable_typed_budgets=True)
    ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")
    service._budget_ledgers["alpha"] = (control, ledger)
    root = "agent_turn_grant"
    asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=4))
    reservation = asyncio.run(
        ledger.reserve(root_task_id=root, dispatch_identity="grant:spawn-1", amount=2)
    )
    assert reservation is not None

    asyncio.run(
        service._settle_typed_grant(
            "alpha", root_task_id=root, spawn_identity="spawn-1", state="released"
        )
    )

    assert asyncio.run(
        ledger.find_reserved(root_task_id=root, dispatch_identity="grant:spawn-1")
    ) is None
    balance = asyncio.run(ledger.balance(root_task_id=root, limit=4))
    assert balance["used"] == 0 and balance["reserved"] == 0, balance
