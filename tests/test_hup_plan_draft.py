"""HUP-08/AC17：模型只拟候选，服务端严格解析且不落计划。

RED 起点：`AgentService.draft_plan` 尚不存在。实现后这里钉住：

* 合法 JSON → 服务端归一化 step id / 依赖 / 验收预设，**不**创建任何 plan_records；
* 坏输出/超步数/向前依赖 → `plan_draft_invalid_output`，不返回半个计划；
* Provider 不可用 → 明确失败（不伪造候选）；
* 模型调用走宿主根预算，一次真实请求只记一次。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_draft import PlanDraftError, parse_plan_draft
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.provider_contracts import ProviderUnavailable
from backend.story_state import StoryStateStore
from core_script import core_script

VALID = json.dumps(
    {
        "title": "读资料 → 提纲",
        "goal": "先读选定资料，再给一份待审提纲。",
        "steps": [
            {"title": "读取选定资料", "instruction": "只读资料，复述关键事实。"},
            {
                "title": "生成待审提纲",
                "instruction": "基于上一步给三行提纲。",
                "depends_on": [1],
            },
        ],
    },
    ensure_ascii=False,
)


def _service(tmp_path, scripts, *, stream: bool = True):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)

    def factory(**_kwargs):
        if not scripts:
            raise AssertionError("unexpected extra provider call")
        return scripts.pop(0)

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path,
        stream_fn_factory=factory if stream else None,
        registry_factory=build_story_tool_registry,
    )
    session = service.create_session("alpha")
    return service, session, story


def test_a_valid_draft_is_normalized_and_never_persisted(tmp_path) -> None:
    scripts = [core_script(output_text=VALID)]
    service, session, story = _service(tmp_path, scripts)

    async def scenario():
        return await service.draft_plan("alpha", session["id"], "先读资料再给提纲")

    candidate = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    assert candidate["steps"][0]["step_id"] == "step-1"
    assert candidate["steps"][1]["step_id"] == "step-2"
    assert candidate["steps"][1]["depends_on"] == ["step-1"]
    assert candidate["steps"][0]["acceptance"][0]["verifier_id"] == "plan.candidate_present"
    assert scripts == [], "一次候选生成只允许一次真实模型调用"

    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    try:
        assert control.list_plan_records("alpha") == [], "候选生成不能偷偷落一张计划"
    finally:
        control.close()


def test_invalid_output_is_an_explicit_failure_not_a_half_plan(tmp_path) -> None:
    scripts = [core_script(output_text="这不是 JSON，也不会变成计划。")]
    service, session, _story = _service(tmp_path, scripts)

    with pytest.raises(PlanDraftError) as excinfo:
        asyncio.run(
            asyncio.wait_for(
                service.draft_plan("alpha", session["id"], "给一份提纲"), timeout=60
            )
        )
    assert excinfo.value.code == "plan_draft_invalid_output"


def test_a_forward_dependency_is_rejected_by_the_server(tmp_path) -> None:
    broken = json.dumps(
        {
            "title": "坏依赖",
            "goal": "依赖前面",
            "steps": [
                {"title": "第一步", "instruction": "做", "depends_on": [2]},
                {"title": "第二步", "instruction": "做"},
            ],
        },
        ensure_ascii=False,
    )
    scripts = [core_script(output_text=broken)]
    service, session, _story = _service(tmp_path, scripts)
    with pytest.raises(PlanDraftError) as excinfo:
        asyncio.run(
            asyncio.wait_for(
                service.draft_plan("alpha", session["id"], "依赖前面"), timeout=60
            )
        )
    assert excinfo.value.code == "plan_draft_invalid_output"


def test_the_parser_rejects_more_steps_than_the_limit() -> None:
    too_many = json.dumps(
        {
            "title": "太长",
            "goal": "太多步",
            "steps": [{"title": f"步骤{i}", "instruction": "做"} for i in range(9)],
        },
        ensure_ascii=False,
    )
    with pytest.raises(PlanDraftError) as excinfo:
        parse_plan_draft(too_many, goal="太多步", max_steps=8)
    assert excinfo.value.code == "plan_draft_invalid_output"


def test_an_unavailable_provider_is_reported_without_a_fake_candidate(tmp_path) -> None:
    service, session, _story = _service(tmp_path, [], stream=False)
    with pytest.raises(ProviderUnavailable):
        asyncio.run(
            asyncio.wait_for(
                service.draft_plan("alpha", session["id"], "没有模型"), timeout=60
            )
        )


def test_a_draft_is_charged_on_the_typed_root_ledger(tmp_path) -> None:
    """AC32 第一片：计划候选不再只记宿主根预算，而是落在 typed 账本上。"""

    from yanxu_harness.tasks.budgets import BudgetOwnerRef

    scripts = [core_script(output_text=VALID)]
    service, session, story = _service(tmp_path, scripts)

    async def scenario():
        await service.draft_plan("alpha", session["id"], "先读资料再给提纲")
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        try:
            owner = BudgetOwnerRef(
                kind="task_root", namespace="alpha", owner_id=f"plan-draft:{session['id']}"
            )
            return await control.require_typed_budgets().read_typed_budget_usage(
                owner, "model_requests"
            )
        finally:
            control.close()

    usage = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    assert usage.actual == 1, usage
    assert usage.reserved == 0, usage
