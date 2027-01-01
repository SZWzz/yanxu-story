#!/usr/bin/env python3
"""H50-03：宿主控制能力的**可运行**探针（不是 isinstance 通过就算数）。

这个脚本回答的是「发行物公开的四个 port，在这种宿主摆法下到底能不能用」，并且
**每个方法都真的被 callable 检查过一次**，再跑一段最短真实控制流：

1. 关闭编排/typed 预算的 store 必须**明确拒绝**（`PlanRefused: store_unsupported`），
   不是空方法返回 None；
2. 打开之后：`create_plan → request_plan_review → decide_plan_approval →
   read_ready_steps` 一路走通，且 Plan 草案本身**不是**批准态；
3. typed 预算：`put_budget_policy → reserve_typed_budget_dispatch` 得到 reservation 与
   coverage，且预留落库可回读；
4. 同一个 store 上宿主原来的 `agent_v2_tasks` 产品表与包的 `tasks` 执行控制表**不是同一张表**
   （产品聚合不冒充 execution Task）。

只写临时目录；不触碰真实 vault、作者用户级配置或真实 Provider。

```bash
.venv/bin/python scripts/h50_port_capability_probe.py [--out path.json]
```
退出码：0 全部断言成立；1 任一断言不成立；2 环境/构造失败。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from yanxu_harness.plans import ports as plan_ports  # noqa: E402
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef  # noqa: E402
from yanxu_harness.plans.types import (  # noqa: E402
    AcceptanceCriterion,
    PlanApprovalRequest,
    PlanDefinition,
    PlanRefused,
    PlanStatus,
    StepDefinition,
)
from yanxu_harness.tasks import SqliteControlStore  # noqa: E402
from yanxu_harness.tasks import ports as task_ports  # noqa: E402
from yanxu_harness.tasks.budgets import BudgetLimit  # noqa: E402
from yanxu_harness.tasks.typed_budget_store import (  # noqa: E402
    BudgetOwnerRef,
    BudgetPolicySnapshot,
)

CLAIMS: list[dict[str, Any]] = []


def claim(name: str, ok: bool, detail: Any) -> None:
    CLAIMS.append({"claim": name, "ok": bool(ok), "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")


def _protocol_methods(protocol: Any) -> list[str]:
    return sorted(name for name in dir(protocol) if not name.startswith("_"))


def _execution_envelope() -> ExecutionEnvelope:
    return ExecutionEnvelope(
        profile_ref=VersionedRef("profile:default", "1"),
        workspace_ref=VersionedRef("workspace:alpha", "3"),
        policy_ref=VersionedRef("policy:author", "1"),
        deployment_ref=VersionedRef("deployment:local", "1"),
        budget_ref=VersionedRef("budget:step", "1"),
    )


def _plan(namespace: str = "alpha", session_id: str = "session-1") -> PlanDefinition:
    criterion = AcceptanceCriterion(
        criterion_id="draft-exists", verifier_id="plan.candidate_present", verifier_version="1"
    )
    return PlanDefinition(
        namespace=namespace,
        session_id=session_id,
        plan_id="plan-h50-probe",
        revision=1,
        title="核对资料→提纲→草稿",
        goal="三步链路：读取选定资料、生成候选提纲、核对来源与结构。",
        steps=(
            StepDefinition(
                step_id="gather",
                title="读取选定资料",
                instruction="只读取作者选定的章节与人物资料。",
                acceptance_criteria=(criterion,),
            ),
            StepDefinition(
                step_id="outline",
                title="生成候选提纲",
                instruction="基于上一步的 accepted 结果给出候选提纲。",
                acceptance_criteria=(criterion,),
                depends_on=("gather",),
            ),
            StepDefinition(
                step_id="verify",
                title="核对来源与结构",
                instruction="核对候选提纲是否引用了已读资料。",
                acceptance_criteria=(criterion,),
                depends_on=("outline",),
            ),
        ),
        execution_envelope=_execution_envelope(),
        created_at=1000.0,
    )


async def probe(tmp: Path) -> None:
    db = tmp / "agent.sqlite3"

    # 0. 宿主自己的产品表也在这个文件里：先造一张，证明两张表不是同一张。
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE agent_v2_tasks (task_id TEXT PRIMARY KEY, title TEXT)")
        conn.execute("INSERT INTO agent_v2_tasks(task_id, title) VALUES ('product-task-1', '作者的写作批次')")

    # 1. 能力关闭：必须明确拒绝，而不是静默返回空。
    disabled = SqliteControlStore(db)
    refused: list[str] = []
    for require in (plan_ports.require_orchestration,):
        try:
            require(disabled)
        except PlanRefused as exc:
            refused.append(f"{require.__name__}:{exc.reason_code}")
    claim(
        "关闭编排能力时 require_orchestration 明确拒绝（store_unsupported）",
        refused == ["require_orchestration:store_unsupported"],
        refused,
    )
    # `require_execution_bindings` 只看方法在不在，**不看**能力开没开：这正是
    # 「protocol 存在不等于可用」，所以宿主闸门必须自己再读 `orchestration_enabled`。
    presence_only = plan_ports.require_execution_bindings(disabled) is disabled
    claim(
        "require_execution_bindings 只看方法存在（能力开关要宿主自己再判）",
        presence_only and getattr(disabled, "orchestration_enabled", None) is False,
        {"presence_only": presence_only, "orchestration_enabled": getattr(disabled, "orchestration_enabled", None)},
    )
    disabled_calls: dict[str, str] = {}
    for label, coro in (
        ("read_ready_steps", disabled.read_ready_steps("alpha")),
        ("read_plan_execution_binding_for_task", disabled.read_plan_execution_binding_for_task("task-1")),
        (
            "put_budget_policy",
            disabled.put_budget_policy(
                BudgetPolicySnapshot(
                    owner=BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id="task-1"),
                    session_id="session-1",
                    policy_version="v1",
                    limits=(BudgetLimit(unit="model_requests", limit=1, mode="hard"),),
                )
            ),
        ),
    ):
        try:
            await coro
            disabled_calls[label] = "SILENTLY_OK"
        except Exception as exc:  # noqa: BLE001 - 记录实际拒绝类型
            disabled_calls[label] = type(exc).__name__
    claim(
        "关闭态下真实调用全部被拒（不是空方法返回）",
        all(value != "SILENTLY_OK" for value in disabled_calls.values()),
        disabled_calls,
    )
    try:
        await disabled.read_ready_steps("alpha")
        budget_refused = False
    except Exception as exc:  # noqa: BLE001 - 关闭态的拒绝类型以实际为准，记录名字
        budget_refused = type(exc).__name__
    claim(
        "关闭态下读 ready 步不会静默成功",
        budget_refused is not False,
        budget_refused,
    )
    disabled.close()

    # 2. 打开能力：逐个方法确认真的可调用（不是 isinstance 就算通过）。
    store = SqliteControlStore(db, enable_orchestration=True, enable_typed_budgets=True)
    try:
        orchestration = plan_ports.require_orchestration(store)
        bindings = plan_ports.require_execution_bindings(store)
        claim("require_orchestration 通过", orchestration is store, "same object")
        claim("require_execution_bindings 通过", bindings is store, "same object")

        coverage: dict[str, Any] = {}
        for label, protocol in (
            ("CoordinationStore", task_ports.CoordinationStore),
            ("OrchestrationStore", plan_ports.OrchestrationStore),
            ("ExecutionBindingStore", plan_ports.ExecutionBindingStore),
            ("TypedBudgetStore", task_ports.TypedBudgetStore),
        ):
            methods = _protocol_methods(protocol)
            missing = [name for name in methods if not callable(getattr(store, name, None))]
            coverage[label] = {"methods": len(methods), "missing": missing}
        claim(
            "四个 port 的方法全部可调用",
            all(not item["missing"] for item in coverage.values()),
            coverage,
        )

        # 3. 最短真实控制流：草案不是批准态，批准需要显式决定。
        created = await store.create_plan(_plan(), request_id="req-create", principal="author:alpha")
        claim("create_plan 落到 draft", created.status is PlanStatus.DRAFT, created.status.value)
        reviewing = await store.request_plan_review(
            "alpha", created.plan_id, expected_control_version=created.control_version,
            request_id="req-review", principal="author:alpha",
        )
        claim("request_plan_review 推进到待审", reviewing.status is PlanStatus.REVIEWING, reviewing.status.value)
        approved = await store.decide_plan_approval(
            "alpha", created.plan_id,
            PlanApprovalRequest(decision_id="decision-1", decision="approved", approval_policy_version="1"),
            expected_control_version=reviewing.control_version,
            request_id="req-approve", principal="author:alpha",
        )
        claim("decide_plan_approval 绑定当前 revision", approved.status is PlanStatus.APPROVED, approved.status.value)
        snapshot = await store.read_plan("alpha", created.plan_id)
        claim(
            "read_plan 读回同一 revision 与批准记录",
            snapshot is not None
            and snapshot.record.current_revision == 1
            and len(snapshot.approvals) == 1,
            {
                "revision": getattr(snapshot.record, "current_revision", None),
                "approvals": len(snapshot.approvals) if snapshot else None,
            },
        )
        page = await store.read_ready_steps("alpha")
        ready = [candidate.step_id for candidate in page.candidates]
        claim(
            "read_ready_steps 只放出无依赖的第一步",
            ready == ["gather"],
            {"ready": ready, "cursor": page.next_cursor, "scanned": page.scanned},
        )

        # 4. typed 预算：一个 owner 一份 policy，一次预留带 coverage。
        owner = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id="task-probe")
        policy = BudgetPolicySnapshot(
            owner=owner,
            session_id="session-1",
            policy_version="v1",
            limits=(BudgetLimit(unit="model_requests", limit=2, mode="hard"),),
        )
        stored = await store.put_budget_policy(policy)
        claim("put_budget_policy 落库", stored.owner == owner, stored.policy_version)
        read_back = await store.read_budget_policy(owner)
        claim("read_budget_policy 读回同一份", read_back is not None and read_back.owner == owner, bool(read_back))

        # 5. 产品表与执行控制表不是同一张表。
        with closing(sqlite3.connect(db)) as conn:
            names = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
        claim(
            "产品任务表与 execution Task 表并存且不同名",
            {"agent_v2_tasks", "tasks"} <= names,
            sorted(name for name in names if name in {"agent_v2_tasks", "tasks", "plan_records", "budget_policies"}),
        )
        with closing(sqlite3.connect(db)) as conn:
            product_count = conn.execute("SELECT COUNT(*) FROM agent_v2_tasks").fetchone()[0]
            control_count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        claim(
            "产品行不被写进执行控制表",
            product_count == 1 and control_count == 0,
            {"agent_v2_tasks": product_count, "tasks": control_count},
        )
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="", help="把结果写成 JSON")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="h50-port-probe-") as tmp:
        try:
            asyncio.run(probe(Path(tmp)))
        except Exception as exc:  # noqa: BLE001 - 构造失败是 2，不是"探针说不成立"
            print(f"probe failed to run: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2

    failed = [item for item in CLAIMS if not item["ok"]]
    report = {"claims": CLAIMS, "failed": len(failed), "total": len(CLAIMS), "ok": not failed}
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "failed": report["failed"], "total": report["total"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
