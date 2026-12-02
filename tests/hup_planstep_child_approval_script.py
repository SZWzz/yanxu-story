"""第二张具体审批的**跨进程**夹具：新进程批准并恢复同一个挂起步骤。

父进程先跑完第一笔批准写入、再让同一步挂起第二次具体写入；本脚本由
`tests/child_process.py` 以真实子进程启动，重新打开同一个 vault：

1. 内存里的 `_planstep_turns` 为空，必须从已提交的 Run 快照找回 planstep turn；
2. 批准第二张卡 → `run_plan` → `resume` 沿同一 checkpoint 续跑；
3. 第一笔写入**不能**重做，第二笔写入恰好落盘一次。

stdout 最后一行是 JSON 结果；失败以非零退出码如实返回。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(REPO_ROOT / "tests"), str(REPO_ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from backend.agent_control_store import AgentControlStore  # noqa: E402
from backend.agent_plan_projection import plan_steps_projection  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def _service(story: StoryStateStore, vault: Path, calls: list) -> AgentService:
    def factory(**_kwargs):
        calls.append(1)
        return core_script(output_text="second write approved")

    return AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )


async def _run(vault: Path, plan_id: str, step_id: str) -> dict:
    story = StoryStateStore(vault, project_id="alpha")
    journal = AgentStore(story)
    calls: list[int] = []
    service = _service(story, vault, calls)
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    try:
        port = control.require_orchestration()
        steps = await plan_steps_projection(port, "alpha", plan_id)
        step = next(item for item in steps if item.get("step_id") == step_id)
        pending = list(step.get("pending_approvals") or ())
        if not pending:
            raise RuntimeError("the second approval card is not persisted")
        resolved = await service.resolve_plan_step_interaction(
            "alpha",
            plan_id,
            step_id,
            approved=True,
            interaction_id=pending[0]["interaction_id"],
            schedule=False,
        )
        outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
        snapshot = await port.read_plan("alpha", plan_id)
        bindings = await port.read_plan_bindings("alpha", plan_id)
        run = await port.load_run(bindings[0].run_id) if bindings else None
        turn_id = str((run.state or {}).get("planstep_turn_id") or "") if run else ""
        interactions = journal.list_interactions(turn_id) if turn_id else []
        operations = [
            item for item in journal.list_operations(turn_id=turn_id) if turn_id
        ]
        target = vault / "notes" / "plan-step.md"
        return {
            "worker_id": service.worker_id,
            "resolved": resolved,
            "outcomes": [item.to_dto() for item in outcomes],
            "plan_status": snapshot.record.status.value,
            "bindings": [item.binding_status for item in bindings],
            "provider_calls": len(calls),
            "file": target.read_text(encoding="utf-8") if target.exists() else None,
            "interactions": [
                {"status": item.get("status"), "approved": (item.get("decision") or {}).get("approved")}
                for item in interactions
            ],
            "applied_writes": [
                item.get("status")
                for item in operations
                if str(item.get("tool_name") or "") == "write_file"
            ],
        }
    finally:
        control.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vault", required=True)
    parser.add_argument("--plan-id", required=True)
    parser.add_argument("--step-id", default="draft")
    args = parser.parse_args()
    payload = asyncio.run(_run(Path(args.vault), str(args.plan_id), str(args.step_id)))
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
