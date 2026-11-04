"""H50-13（后端投影）：把控制事实读成界面能直接渲染的只读 DTO。

只读、不结算、不创建：视图层拿到的是"现在控制库里的事实"，不是估算。
预算按 `BudgetOwnerKind.plan` 读 typed 账本（H50-07 的唯一账），验收按 plan 读
`read_plan_acceptances`（H50-11 的记录）。两者都缺省为"没有"，不编造。
"""

from __future__ import annotations

from typing import Any

from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef

PLAN_BUDGET_UNITS: tuple[str, ...] = ("tokens", "model_requests", "dispatches", "cost_micros")


async def _usage_rows(store: Any, owner: BudgetOwnerRef) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for unit in PLAN_BUDGET_UNITS:
        try:
            usage = await store.read_typed_budget_usage(owner, unit)
        except Exception as exc:  # noqa: BLE001 - 没有账本条目时按 0 报，不伪造
            rows.append({"unit": unit, "used": 0, "available": None, "unreadable": type(exc).__name__})
            continue
        limit = getattr(usage, "limit", None)
        actual = int(getattr(usage, "actual", 0) or 0)
        reserved = int(getattr(usage, "reserved", 0) or 0)
        unknown = int(getattr(usage, "unknown", 0) or 0)
        available = (
            max(0, int(limit) - actual - reserved) if limit is not None else None
        )
        rows.append(
            {
                "unit": unit,
                "limit": int(limit) if limit is not None else None,
                "mode": str(getattr(getattr(usage, "mode", ""), "value", getattr(usage, "mode", ""))),
                "used": actual,
                "reserved": reserved,
                "unknown": unknown,
                "available": available,
            }
        )
    return rows


async def plan_budget_summary(store: Any, namespace: str, plan_id: str) -> dict[str, Any]:
    owner = BudgetOwnerRef(kind=BudgetOwnerKind.PLAN, namespace=namespace, owner_id=plan_id)
    try:
        reservations = await store.read_typed_budget_reservations_for_owner(owner)
    except Exception:  # noqa: BLE001
        reservations = ()
    open_rows = [
        {
            "unit": str(getattr(item, "unit", "")),
            "amount": getattr(item, "amount", None),
            "state": str(getattr(item, "state", "")),
        }
        for item in reservations
        if str(getattr(item, "state", "")) not in {"settled", "released"}
    ]
    return {
        "owner": {"kind": "plan", "namespace": namespace, "owner_id": plan_id},
        "units": await _usage_rows(store, owner),
        "open_reservations": open_rows,
    }


async def plan_acceptances(store: Any, namespace: str, plan_id: str) -> list[dict[str, Any]]:
    try:
        records = await store.read_plan_acceptances(namespace, plan_id)
    except Exception:  # noqa: BLE001
        return []
    rows: list[dict[str, Any]] = []
    for record in records:
        to_record = getattr(record, "to_record", None)
        payload = to_record() if callable(to_record) else {}
        if not isinstance(payload, dict):
            payload = {}
        rows.append(
            {
                "binding_id": payload.get("binding_id", getattr(record, "binding_id", "")),
                "step_id": payload.get("step_id", getattr(record, "step_id", "")),
                "result": payload.get("result", getattr(record, "result", "")),
                "reason_code": payload.get("reason_code", getattr(record, "reason_code", "")),
            }
        )
    return rows


__all__ = ["PLAN_BUDGET_UNITS", "plan_acceptances", "plan_budget_summary"]
