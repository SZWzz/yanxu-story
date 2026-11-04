"""H50-13（后端）：步骤级投影——界面要显示"哪一步在跑、哪一步过了"。

状态来源全部是控制事实，不猜：

* `accepted` / `rejected` / `inconclusive` 来自 `read_plan_acceptances`（最近一条）；
* `claimed` 来自存在执行绑定（`read_plan_bindings`）；
* `ready` 来自 `read_ready_steps` 候选；
* 其余为 `pending`。
"""

from __future__ import annotations

from typing import Any

_RESULT_TO_STATE = {
    "accepted": "accepted",
    "AcceptanceResult.ACCEPTED": "accepted",
    "rejected": "rejected",
    "AcceptanceResult.REJECTED": "rejected",
    "inconclusive": "inconclusive",
    "AcceptanceResult.INCONCLUSIVE": "inconclusive",
}


async def plan_steps_projection(store: Any, namespace: str, plan_id: str) -> list[dict[str, Any]]:
    snapshot = await store.read_plan(namespace, plan_id)
    if snapshot is None:
        return []
    bindings = {str(getattr(item, "step_id", "")): item for item in await store.read_plan_bindings(namespace, plan_id)}
    page = await store.read_ready_steps(namespace)
    ready = {item.step_id for item in page.candidates if item.plan_id == plan_id}
    latest: dict[str, Any] = {}
    for record in await store.read_plan_acceptances(namespace, plan_id):
        step_id = str(getattr(record, "step_id", ""))
        if step_id:
            latest[step_id] = record

    rows: list[dict[str, Any]] = []
    for step in getattr(snapshot.definition, "steps", ()) or ():
        step_id = str(getattr(step, "step_id", ""))
        record = latest.get(step_id)
        binding = bindings.get(step_id)
        run_state: dict[str, Any] = {}
        if binding is not None and str(getattr(binding, "run_id", "")):
            run = await store.load_run(str(binding.run_id))
            if run is not None:
                run_state = dict(run.state or {})
        if record is not None:
            state = _RESULT_TO_STATE.get(str(getattr(record, "result", "")), "inconclusive")
        elif step_id in bindings:
            state = "claimed"
        elif step_id in ready:
            state = "ready"
        else:
            state = "pending"
        rows.append(
            {
                "step_id": step_id,
                "title": str(getattr(step, "title", "")),
                "depends_on": list(getattr(step, "depends_on", ()) or ()),
                "state": state,
                "reason_code": str(getattr(record, "reason_code", "")) if record is not None else "",
                # HUP-11：界面要能把"这一步的产物/来源/运行状态"指回真实事实。
                "binding_status": str(getattr(binding, "binding_status", "")) if binding else "",
                "binding_id": str(getattr(binding, "binding_id", "")) if binding else "",
                "run_id": str(getattr(binding, "run_id", "")) if binding else "",
                "run_status": str(run_state.get("status") or ""),
                "artifact_id": str(run_state.get("artifact_id") or ""),
                "evidence_refs": list(getattr(record, "evidence_refs", ()) or ())
                if record is not None
                else [],
                # 来源与取舍来自已提交的渲染记录（run 快照），不是重新读一遍资料。
                "material_decisions": list(run_state.get("material_decisions") or ())[:32],
                # AC20：挂起的具体工具审批（供 Plan 卡显示预览并批准/拒绝）。
                "pending_approvals": [
                    {
                        "interaction_id": str(item.get("interaction_id") or ""),
                        "tool_call_id": str(item.get("tool_call_id") or ""),
                        "tool_name": str(item.get("tool_name") or ""),
                        "kind": str(item.get("kind") or ""),
                        "preview": dict(item.get("preview") or {})
                        if isinstance(item.get("preview"), dict)
                        else {},
                    }
                    for item in (run_state.get("pending_interaction") or {}).get("items") or ()
                    if isinstance(item, dict)
                ][:16],
            }
        )
    return rows


__all__ = ["plan_steps_projection"]
