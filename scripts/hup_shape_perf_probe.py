"""HUP-18/AC38：固定形状的**进程内**耗时对照（普通回合 vs Plan 步骤）。

只替换 Provider 传输（scripted stream），调度/预算/存储/验收走真实代码。测的是同一台机器、
同一进程里的相对形状，不是 Provider 延迟，也不是 P06 的网络预算；样本薄，只作对照记录。

用法：PYTHONPATH=tests:. .venv/bin/python scripts/hup_shape_perf_probe.py --out /tmp/shape.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for entry in (str(REPO / "tests"), str(REPO)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from backend.agent_control_store import AgentControlStore  # noqa: E402
from backend.agent_plan_service import AgentPlanService, PlanActor  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402
from yanxu_harness.plans.types import (  # noqa: E402
    AcceptanceCriterion,
    PlanDefinition,
    ResourceRef,
    StepDefinition,
)

CHAPTER_TEXT = "雨落在旧站台，丙示例没有撑伞。"


def _plan_definition(envelope, *, namespace, session_id, chapter_id, chapter_version, steps, plan_id):
    return PlanDefinition(
        namespace=namespace,
        session_id=session_id,
        plan_id=plan_id,
        revision=1,
        title="形状对照",
        goal="按固定形状执行。",
        execution_envelope=envelope,
        steps=tuple(
            StepDefinition(
                step_id=f"step-{index}",
                title=f"第 {index} 步",
                instruction="只读资料并给出结果。",
                acceptance_criteria=(
                    AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                ),
                depends_on=((f"step-{index - 1}",) if index > 1 else ()),
                input_refs=(
                    (
                        ResourceRef(
                            namespace=namespace,
                            owner_kind="chapter",
                            owner_id=chapter_id,
                            version=chapter_version,
                            kind="chapter",
                            digest="sha256:" + "0" * 64,
                        ),
                    )
                    if index == 1
                    else ()
                ),
            )
            for index in range(1, steps + 1)
        ),
    )


async def _ordinary(tmp: Path) -> float:
    story = StoryStateStore(tmp / "vault", project_id="alpha")
    AgentStore(story)
    scripts = [core_script(output_text="答完了。")]

    def factory(**_kwargs):
        return scripts.pop(0)

    service = AgentService(
        lambda _pid: story,
        lambda _pid: tmp,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha")
    preview = service.preview_context("alpha", session["id"], context={"query": "写一句", "scope": "author"})
    started = time.perf_counter()
    submitted = await service.submit_message(
        "alpha",
        session["id"],
        request_id="shape-ordinary",
        content="写一句",
        context={
            "query": "写一句",
            "scope": "author",
            "context_preparation_id": preview["preparation_id"],
            "context_fingerprint": preview["fingerprint"],
        },
    )
    for _ in range(2000):
        turn = next(
            row for row in service.timeline("alpha", session["id"])["turns"]
            if row["id"] == submitted.turn["id"]
        )
        if turn["status"] in {"succeeded", "failed", "waiting_user"}:
            break
        await asyncio.sleep(0.005)
    elapsed = time.perf_counter() - started
    await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
    return elapsed


async def _plan(tmp: Path, *, steps: int) -> float:
    story = StoryStateStore(tmp / "vault", project_id="alpha")
    AgentStore(story)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章")
    note = tmp / "vault" / "chapters" / "ch-1.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(CHAPTER_TEXT, encoding="utf-8")
    scripts = [core_script(output_text=f"第 {index} 步完成。") for index in range(1, steps + 1)]

    def factory(**_kwargs):
        return scripts.pop(0)

    service = AgentService(
        lambda _pid: story,
        lambda _pid: tmp,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    try:
        envelope = await service.build_plan_execution_envelope("alpha")
        session = AgentStore(story).create_session(authorization_mode="ask")
        planner = AgentPlanService(
            control, actor=PlanActor(principal="author:alpha", project_id="alpha")
        )
        created = await planner.create_candidate(
            _plan_definition(
                envelope,
                namespace="alpha",
                session_id=session["id"],
                chapter_id=chapter["id"],
                chapter_version=chapter["updated_at"],
                steps=steps,
                plan_id=f"plan-shape-{steps}",
            ),
            request_id=f"create-{steps}",
        )
        reviewed = await planner.request_review(
            created.record.plan_id,
            expected_control_version=created.record.control_version,
            request_id=f"review-{steps}",
        )
        await planner.decide_approval(
            created.record.plan_id,
            decision="approved",
            decision_id=f"approval-{steps}",
            expected_control_version=reviewed.record.control_version,
            request_id=f"approve-{steps}",
            draft=reviewed,
        )
        started = time.perf_counter()
        await service.run_plan("alpha", created.record.plan_id, max_steps=steps)
        elapsed = time.perf_counter() - started
        await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
        return elapsed
    finally:
        control.close()


async def _child(tmp: Path) -> float:
    """只读子任务形状：一次委派批次（2 个孩子）→ 父任务汇总，走真实持久驱动。"""

    from agent_runtime.test_child_product_chain import _TaskScript, _drive, _scene

    scene = _scene(tmp)
    refs = [scene["refs"]["legal_fact"], scene["refs"]["second_fact"]]
    stream = _TaskScript(
        delegations=[
            {
                "instruction": "核对第一条",
                "material_refs": [refs[0]],
                "tools": ["get_story_fact"],
                "budget": 3.0,
            },
            {
                "instruction": "核对第二条",
                "material_refs": [refs[1]],
                "tools": ["get_story_fact"],
                "budget": 3.0,
            },
        ],
        parent_answer="汇总",
        child_note="按引用核对",
        batch=True,
    )
    started = time.perf_counter()
    # `_drive` 自带 asyncio.run；放进线程里跑，避免和探针自己的事件循环冲突。
    turn = await asyncio.to_thread(
        _drive, tmp, scene, stream, request_id=f"shape-child-{time.time_ns()}"
    )
    elapsed = time.perf_counter() - started
    if str(turn.get("status") or "") != "succeeded":
        raise RuntimeError(f"child shape did not settle: {turn.get('status')!r}")
    return elapsed


def _p50(values: list[float]) -> float:
    return statistics.median(values)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--turns", type=int, default=5)
    args = parser.parse_args()
    ordinary: list[float] = []
    plan1: list[float] = []
    plan3: list[float] = []
    child: list[float] = []
    for _ in range(args.turns):
        with tempfile.TemporaryDirectory() as raw:
            ordinary.append(await _ordinary(Path(raw)))
        with tempfile.TemporaryDirectory() as raw:
            plan1.append(await _plan(Path(raw), steps=1))
        with tempfile.TemporaryDirectory() as raw:
            plan3.append(await _plan(Path(raw), steps=3))
        with tempfile.TemporaryDirectory() as raw:
            child.append(await _child(Path(raw)))
    report = {
        "conditions": {
            "shape": "in-process scripted provider; no network; no budget decision",
            "turns": args.turns,
        },
        "shapes_ms": {
            "ordinary_turn": {"n": len(ordinary), "p50": round(_p50(ordinary) * 1000, 1)},
            "plan_1_step": {"n": len(plan1), "p50": round(_p50(plan1) * 1000, 1)},
            "plan_3_steps": {"n": len(plan3), "p50": round(_p50(plan3) * 1000, 1)},
            "child_batch_2": {"n": len(child), "p50": round(_p50(child) * 1000, 1)},
        },
    }
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
