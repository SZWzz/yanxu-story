"""HUP-03（AC07–08）：执行计划能力的身份/装配合同与拒绝语义。

这一格不测“某个 helper 能返回什么”，测四件生产事实：

* 能力关闭时是**显式拒绝**（200 的能力事实 + 409 的控制面），不是空列表/静默成功；
* 关闭态不顺手迁移：项目的 `agent.sqlite3` 里不会冒出 `plan_*` 控制表；
* schema 版本读不懂（未来版本/损坏元数据）是 `schema_unsupported`，不假装可用；
* 普通对话路径不受 Plan 能力开关影响（同一次 TestClient 里照常开会话/读时间线）。

真实入口是 `backend.main:app` 与 `backend/agent_plan_capability.py`；不启动作者服务、不读真实 vault。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_plan_capability import (
    REASON_DISABLED,
    REASON_SCHEMA_UNSUPPORTED,
    describe_plan_capability,
)
from backend.project_context import ProjectContextRegistry


def _client(monkeypatch, tmp_path: Path) -> TestClient:
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(notes))
    monkeypatch.setattr(main, "_project_contexts", ProjectContextRegistry(default_project_id="default"))
    return TestClient(main.app)


def _plan_payload() -> dict:
    return {
        "request_id": "req-hup03",
        "session_id": "session-hup03",
        "plan_id": "plan-hup03",
        "title": "读资料再提纲",
        "goal": "先读选定资料，再给待审提纲。",
        "steps": [
            {
                "step_id": "gather",
                "title": "读取选定资料",
                "instruction": "只读作者选定的资料。",
                "acceptance": [
                    {
                        "criterion_id": "draft",
                        "verifier_id": "plan.candidate_present",
                        "verifier_version": "1",
                    }
                ],
            }
        ],
    }


def test_a_disabled_capability_is_explicit_and_does_not_migrate(monkeypatch, tmp_path: Path) -> None:
    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", False)

        capability = client.get("/api/projects/default/agent/plans/capability")
        assert capability.status_code == 200, capability.text
        body = capability.json()["capability"]
        assert body["available"] is False
        assert body["reason"] == REASON_DISABLED
        assert body["code"] == "plan_capability_disabled"

        refused = client.post("/api/projects/default/agent/plans", json=_plan_payload())
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "plan_capability_disabled"

        # 普通对话不受能力开关影响：开会话 / 读时间线都照常。
        created = client.post("/api/agent/sessions?project_id=default", json={})
        assert created.status_code == 200, created.text
        session_id = created.json()["id"]
        timeline = client.get(f"/api/agent/sessions/{session_id}?project_id=default")
        assert timeline.status_code == 200, timeline.text

    # 关闭态不建控制表：能力判定不能顺手迁移数据。
    database = tmp_path / "notes" / ".storyide" / "agent.sqlite3"
    if database.is_file():
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        try:
            tables = {
                str(row[0])
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        finally:
            connection.close()
        assert not {name for name in tables if name.startswith(("plan_", "budget_"))}, tables


def test_an_unknown_control_schema_is_reported_as_unsupported(tmp_path: Path) -> None:
    database = tmp_path / "agent.sqlite3"
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE control_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute(
            "INSERT INTO control_meta (key, value) VALUES ('control_schema_version', '999')"
        )
        connection.commit()
    finally:
        connection.close()

    capability = describe_plan_capability(
        {"agent_plans_enabled": True},
        project_id="default",
        agent_db_path=database,
    )
    assert capability.available is False
    assert capability.reason == REASON_SCHEMA_UNSUPPORTED
    assert capability.to_dto()["control_schema_version"] == 999


def test_an_enabled_deployment_without_a_control_schema_refuses_readably(
    monkeypatch, tmp_path: Path
) -> None:
    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
        capability = client.get("/api/projects/default/agent/plans/capability")
        assert capability.status_code == 200, capability.text
        body = capability.json()["capability"]
        # 能力事实是只读的：还没建立控制 schema 时明确说“缺”，不自动建表。
        assert body["available"] is False
        assert body["reason"] in {"schema_missing", "database_missing"}


def test_the_author_plan_list_is_session_scoped_and_strips_internal_fields(
    monkeypatch, tmp_path: Path
) -> None:
    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
        session = client.post("/api/agent/sessions?project_id=default", json={}).json()["id"]
        other = client.post("/api/agent/sessions?project_id=default", json={}).json()["id"]

        for request_id in ("req-list-1", "req-list-2"):
            created = client.post(
                "/api/projects/default/agent/plans",
                json={**_plan_payload(), "session_id": session, "request_id": request_id},
            )
            assert created.status_code == 200, created.text
            body = created.json()["plan"]
            # 服务端分配身份与执行边界：浏览器没有提交 plan_id / envelope。
            assert body["plan_id"]
            assert body["steps"][0]["acceptance"][0]["verifier_id"] == "plan.candidate_present"

        first = client.get(
            f"/api/projects/default/agent/plans?session_id={session}&limit=1"
        )
        assert first.status_code == 200, first.text
        page = first.json()
        assert len(page["plans"]) == 1
        assert page["next_before"] is not None
        summary = page["plans"][0]
        assert summary["session_id"] == session
        assert summary["step_count"] == 1
        assert not {"principal", "path", "api_key", "envelope"} & set(summary)

        empty = client.get(f"/api/projects/default/agent/plans?session_id={other}")
        assert empty.status_code == 200
        assert empty.json()["plans"] == []


def test_execute_refuses_before_approval_and_never_claims_success(monkeypatch, tmp_path: Path) -> None:
    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
        session = client.post("/api/agent/sessions?project_id=default", json={}).json()["id"]
        created = client.post(
            "/api/projects/default/agent/plans",
            json={**_plan_payload(), "session_id": session},
        )
        assert created.status_code == 200, created.text
        plan_id = created.json()["plan"]["plan_id"]

        executed = client.post(f"/api/projects/default/agent/plans/{plan_id}/execute")
        assert executed.status_code == 409
        assert executed.json()["detail"]["code"] == "plan_not_approved"


def _draft_json() -> str:
    import json as _json

    return _json.dumps(
        {
            "title": "读资料 → 提纲",
            "goal": "先读选定资料，再给待审提纲。",
            "steps": [
                {"title": "读取选定资料", "instruction": "只读资料，复述关键事实。"},
                {"title": "生成待审提纲", "instruction": "给三行提纲。", "depends_on": [1]},
            ],
        },
        ensure_ascii=False,
    )


def test_the_model_draft_route_returns_a_candidate_and_persists_nothing(
    monkeypatch, tmp_path: Path
) -> None:
    from backend import main
    from core_script import core_script

    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
        session = client.post("/api/agent/sessions?project_id=default", json={}).json()["id"]
        service = main.get_story_agent_service()
        service.stream_fn_factory = lambda **_kwargs: core_script(output_text=_draft_json())

        drafted = client.post(
            "/api/projects/default/agent/plans/draft",
            json={"session_id": session, "goal": "先读资料再给提纲"},
        )
        assert drafted.status_code == 200, drafted.text
        candidate = drafted.json()["candidate"]
        assert candidate["steps"][1]["depends_on"] == ["step-1"]
        assert candidate["steps"][0]["acceptance"][0]["verifier_id"] == "plan.candidate_present"
        assert not {"principal", "execution_envelope", "api_key"} & set(candidate)

        listed = client.get(f"/api/projects/default/agent/plans?session_id={session}")
        assert listed.status_code == 200
        assert listed.json()["plans"] == [], "候选生成不能让计划先落库"


def test_the_model_draft_route_reports_bad_output_and_missing_provider(
    monkeypatch, tmp_path: Path
) -> None:
    from backend import main
    from core_script import core_script

    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
        session = client.post("/api/agent/sessions?project_id=default", json={}).json()["id"]
        service = main.get_story_agent_service()

        service.stream_fn_factory = lambda **_kwargs: core_script(output_text="不是 JSON")
        bad = client.post(
            "/api/projects/default/agent/plans/draft",
            json={"session_id": session, "goal": "给提纲"},
        )
        assert bad.status_code == 409
        assert bad.json()["detail"]["code"] == "plan_draft_invalid_output"

        service.stream_fn_factory = None
        missing = client.post(
            "/api/projects/default/agent/plans/draft",
            json={"session_id": session, "goal": "给提纲"},
        )
        assert missing.status_code == 409
        assert missing.json()["detail"]["code"] == "provider_unavailable"


def test_a_project_must_be_opened_explicitly_before_plans_are_available(
    monkeypatch, tmp_path: Path
) -> None:
    """AC08：部署开关只是允许；项目第一次写计划才真正开启，读能力不迁移也不开启。"""

    with _client(monkeypatch, tmp_path) as client:
        monkeypatch.setitem(main.config["storage"], "agent_plans_enabled", True)
        session = client.post("/api/agent/sessions?project_id=default", json={}).json()["id"]

        created = client.post(
            "/api/projects/default/agent/plans",
            json={**_plan_payload(), "session_id": session},
        )
        assert created.status_code == 200, created.text
        plan_id = created.json()["plan"]["plan_id"]

        capability = client.get("/api/projects/default/agent/plans/capability").json()["capability"]
        assert capability["available"] is True
        assert capability["reason"] == ""

        # 开启是项目级事实，不是"部署开关一开就等于全项目自动执行"：
        # 计划仍是 draft，零步骤派发。
        steps = client.get(f"/api/projects/default/agent/plans/{plan_id}/steps")
        assert steps.status_code == 200
        assert all(row["state"] == "pending" for row in steps.json()["steps"])
