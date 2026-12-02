"""H50-10（HTTP）：计划控制面经真实 FastAPI + TestClient 的闭环。

覆盖：

* 能力默认关闭 → 409 `plan_capability_disabled`（不是空列表，也不是 200）；
* 开启后：创建候选 → 送审 → 批准 → 读取 → 事件 → 暂停/恢复/取消；
* 冲突返回稳定机器码（过期 `expected_control_version` → `plan_control_conflict`）；
* 跨项目拒绝（URL 里的 project 与候选 namespace 不一致）；
* DTO 里没有 principal、路径或凭据。

认证沿用 `api_router` 上的 `require_auth`；本地测试未启用认证，所以这里不额外造 principal。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.project_context import ProjectContextRegistry


#: 真实会话 id 由 fixture 创建后填进来：HUP-08 起计划必须属于一个存在的会话
#: （浏览器不能凭空指向一个不存在的 session）。原用例的固定占位 id 因此不再成立。
_SESSION = {"id": "session-http-1"}


def _payload(**overrides):
    data = {
        "request_id": "req-http-plan",
        "session_id": _SESSION["id"],
        "plan_id": "plan-http-1",
        "title": "核对资料→提纲",
        "goal": "先读资料，再给提纲。",
        "steps": [
            {
                "step_id": "gather",
                "title": "读取选定资料",
                "instruction": "只读作者选定的资料。",
                "acceptance": [
                    {
                        "criterion_id": "draft-exists",
                        "verifier_id": "plan.candidate_present",
                        "verifier_version": "1",
                    }
                ],
            },
            {
                "step_id": "outline",
                "title": "生成候选提纲",
                "instruction": "基于上一步 accepted 结果。",
                "depends_on": ["gather"],
                "acceptance": [
                    {
                        "criterion_id": "draft-exists",
                        "verifier_id": "plan.candidate_present",
                        "verifier_version": "1",
                    }
                ],
            },
        ],
        "submit_for_review": False,
    }
    data.update(overrides)
    return data


@pytest.fixture()
def client(monkeypatch, tmp_path: Path):
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(notes))
    monkeypatch.setattr(main, "_project_contexts", ProjectContextRegistry(default_project_id="default"))
    with TestClient(main.app) as test_client:
        created = test_client.post("/api/agent/sessions?project_id=default", json={})
        assert created.status_code == 200, created.text
        _SESSION["id"] = created.json()["id"]
        yield test_client


def test_plans_are_refused_when_the_capability_is_off(client, monkeypatch) -> None:
    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", False)
    response = client.post("/api/projects/default/agent/plans", json=_payload())
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "plan_capability_disabled"


def test_author_can_enable_an_existing_control_schema_idempotently(client, monkeypatch) -> None:
    from backend.http.routers import agent_plans

    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    control = agent_plans._control("default")
    control.close()
    before = client.get("/api/projects/default/agent/plans/capability").json()["capability"]
    assert before["reason"] == "project_not_enabled"
    assert before["control_schema_version"] is not None
    for _ in range(2):
        enabled = client.post("/api/projects/default/agent/plans/enable")
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["capability"]["available"] is True


def test_the_full_control_round_trip_over_http(client, monkeypatch) -> None:
    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)

    created = client.post("/api/projects/default/agent/plans", json=_payload())
    assert created.status_code == 200, created.text
    plan = created.json()["plan"]
    assert plan["status"] == "draft"
    assert [step["step_id"] for step in plan["steps"]] == ["gather", "outline"]
    assert "principal" not in plan and "author:default" not in created.text

    reviewed = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/review",
        json={"expected_control_version": plan["control_version"], "request_id": "req-review"},
    )
    assert reviewed.status_code == 200, reviewed.text
    reviewed_plan = reviewed.json()["plan"]
    assert reviewed_plan["status"] == "reviewing"

    stale = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/review",
        json={"expected_control_version": plan["control_version"], "request_id": "req-review-stale"},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] in {"plan_control_conflict", "version_conflict"}

    approved = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/approve",
        json={
            "expected_control_version": reviewed_plan["control_version"],
            "request_id": "req-approve",
            "decision_id": "decision-http-1",
        },
    )
    assert approved.status_code == 200, approved.text
    approved_plan = approved.json()["plan"]
    assert approved_plan["status"] == "approved"
    assert approved_plan["active_approval_id"] == "decision-http-1"

    read_back = client.get(f"/api/projects/default/agent/plans/{plan['plan_id']}")
    assert read_back.status_code == 200
    assert read_back.json()["plan"]["status"] == "approved"

    events = client.get(f"/api/projects/default/agent/plans/{plan['plan_id']}/events")
    assert events.status_code == 200
    kinds = [event["type"] for event in events.json()["events"]]
    assert "approval_decided" in kinds

    paused = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/pause",
        json={
            "expected_control_version": approved_plan["control_version"],
            "request_id": "req-pause",
            "reason": "作者暂停",
        },
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["plan"]["status"] == "paused"

    resumed = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/resume",
        json={
            "expected_control_version": paused.json()["plan"]["control_version"],
            "request_id": "req-resume",
        },
    )
    assert resumed.status_code == 200, resumed.text

    canceled = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/cancel",
        json={
            "expected_control_version": resumed.json()["plan"]["control_version"],
            "request_id": "req-cancel",
            "reason": "作者取消",
        },
    )
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["plan"]["status"] in {"cancelling", "cancelled"}


def test_a_foreign_project_namespace_is_refused(client, monkeypatch) -> None:
    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    response = client.post("/api/projects/default/agent/plans", json=_payload(plan_id="plan-foreign"))
    assert response.status_code == 200, response.text
    foreign = client.get("/api/projects/beta/agent/plans/plan-foreign")
    assert foreign.status_code in {404, 409}, foreign.text
    assert foreign.json()["detail"]["code"] in {"unknown_plan", "cross_project", "project_not_found"}


def test_budget_and_acceptances_project_only_real_control_facts(client, monkeypatch) -> None:
    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    created = client.post("/api/projects/default/agent/plans", json=_payload(plan_id="plan-budget-1"))
    assert created.status_code == 200, created.text

    budget = client.get("/api/projects/default/agent/plans/plan-budget-1/budget")
    assert budget.status_code == 200, budget.text
    body = budget.json()
    assert body["owner"] == {"kind": "plan", "namespace": "default", "owner_id": "plan-budget-1"}
    assert [unit["unit"] for unit in body["units"]] == [
        "tokens",
        "model_requests",
        "dispatches",
        "cost_micros",
    ]
    assert body["open_reservations"] == []

    acceptances = client.get("/api/projects/default/agent/plans/plan-budget-1/acceptances")
    assert acceptances.status_code == 200
    assert acceptances.json() == {"acceptances": []}


def test_revoking_an_approval_blocks_further_approval(client, monkeypatch) -> None:
    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    created = client.post("/api/projects/default/agent/plans", json=_payload(plan_id="plan-revoke-1"))
    assert created.status_code == 200, created.text
    plan = created.json()["plan"]
    reviewed = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/review",
        json={"expected_control_version": plan["control_version"], "request_id": "req-rev-review"},
    ).json()["plan"]
    approved = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/approve",
        json={
            "expected_control_version": reviewed["control_version"],
            "request_id": "req-rev-approve",
            "decision_id": "decision-revoke-1",
        },
    )
    assert approved.status_code == 200, approved.text
    approved_plan = approved.json()["plan"]

    revoked = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/revoke",
        json={
            "expected_control_version": approved_plan["control_version"],
            "request_id": "req-revoke",
            "decision_id": "decision-revoke-1",
            "reason": "作者撤销",
        },
    )
    assert revoked.status_code == 200, revoked.text
    # 实测：撤销批准后计划进入 `paused`（不是回到 draft/reviewing）。
    assert revoked.json()["plan"]["status"] == "paused"

    again = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/approve",
        json={
            "expected_control_version": revoked.json()["plan"]["control_version"],
            "request_id": "req-approve-again",
            "decision_id": "decision-revoke-1",
        },
    )
    # 实测：对 paused 计划 approve 会被存储层静默忽略（记录返回、状态不变）——这是"伪成功"。
    # 路由层显式判后置条件后必须给 409，而不是 200 + 状态没变。
    assert again.status_code == 409, again.text
    assert again.json()["detail"]["code"] == "plan_not_approvable"
    still = client.get(f"/api/projects/default/agent/plans/{plan['plan_id']}").json()["plan"]
    assert still["status"] == "paused"


def test_an_approval_that_is_already_expired_cannot_be_executed(client, monkeypatch) -> None:
    """带过期时间的批准：到期后不能再推进（这里只在授予时就已过期）。"""

    import time

    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    created = client.post("/api/projects/default/agent/plans", json=_payload(plan_id="plan-expire-1"))
    plan = created.json()["plan"]
    reviewed = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/review",
        json={"expected_control_version": plan["control_version"], "request_id": "req-exp-review"},
    ).json()["plan"]

    expired = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/approve",
        json={
            "expected_control_version": reviewed["control_version"],
            "request_id": "req-exp-approve",
            "decision_id": "decision-expired",
            "expires_at_ms": int(time.time() * 1000) - 60_000,
        },
    )
    assert expired.status_code in {200, 409}, expired.text
    if expired.status_code == 200:
        # 若存储层接受"已过期"的批准，计划也不能真的进入可执行状态。
        assert expired.json()["plan"]["status"] != "approved"


def test_step_projection_reports_control_state(client, monkeypatch) -> None:
    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    created = client.post("/api/projects/default/agent/plans", json=_payload(plan_id="plan-steps-1"))
    assert created.status_code == 200, created.text
    plan = created.json()["plan"]
    reviewed = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/review",
        json={"expected_control_version": plan["control_version"], "request_id": "req-steps-review"},
    ).json()["plan"]
    approved = client.post(
        f"/api/projects/default/agent/plans/{plan['plan_id']}/approve",
        json={
            "expected_control_version": reviewed["control_version"],
            "request_id": "req-steps-approve",
            "decision_id": "decision-steps-1",
        },
    )
    assert approved.status_code == 200, approved.text

    steps = client.get(f"/api/projects/default/agent/plans/plan-steps-1/steps")
    assert steps.status_code == 200, steps.text
    rows = steps.json()["steps"]
    assert [row["step_id"] for row in rows] == ["gather", "outline"]
    # 批准后：无绑定的 gather 是 ready，依赖它的 outline 仍是 pending。
    assert rows[0]["state"] == "ready"
    assert rows[1]["state"] == "pending"
    assert rows[1]["depends_on"] == ["gather"]


def test_min_chars_criterion_is_accepted_and_step_reject_is_cas_guarded(client, monkeypatch) -> None:
    """AC21：作者可拒绝判据经 HTTP 建计划；拒绝端点走 CAS，非法步骤给稳定机器码。"""

    monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
    payload = _payload(plan_id="plan-http-minchars")
    payload["steps"] = [
        {
            "step_id": "draft",
            "title": "写候选",
            "instruction": "写一段至少 500 字的候选。",
            "acceptance": [
                {
                    "criterion_id": "long-enough",
                    "verifier_id": "plan.candidate_min_chars",
                    "verifier_version": "1",
                    "config": {"min_chars": 500},
                }
            ],
        }
    ]
    created = client.post("/api/projects/default/agent/plans", json=payload)
    assert created.status_code == 200, created.text
    plan = created.json()["plan"]
    assert plan["steps"][0]["acceptance"][0]["config"] == {"min_chars": 500}, plan

    stale = client.post(
        "/api/projects/default/agent/plans/plan-http-minchars/steps/draft/reject",
        json={
            "expected_control_version": int(plan["control_version"]) + 1,
            "request_id": "reject-stale",
        },
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "plan_control_conflict"

    missing = client.post(
        "/api/projects/default/agent/plans/plan-http-minchars/steps/nope/reject",
        json={
            "expected_control_version": int(plan["control_version"]),
            "request_id": "reject-missing",
        },
    )
    assert missing.status_code == 409, missing.text
    assert missing.json()["detail"]["code"] == "unknown_reference"
