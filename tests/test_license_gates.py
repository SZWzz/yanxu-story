"""P1-T03：能力闸门（HTTP 中间件 + 工具网关）与"默认零变化"的约定。

判据分三层：

1. **默认不生效**：`licensing.enforce` 缺省 false 时，七个能力的入口与今天完全相同；
2. **挡调用不挡数据**：开启后，未授权访问能力入口得到 403 `license_required`，
   而 `/api/config` 这类基础面照常 200；
3. **按能力逐项解锁**：license 只解锁它列出的能力，没列出的仍然 403。
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend import licensing, main
from backend.agent_plan_capability import plan_capability_config_enabled
from backend.licensing_gate import (
    capability_denied,
    capability_for_tool,
    enforce_enabled,
    feature_for_path,
)

ALL_FEATURES = list(licensing.LICENSE_FEATURES)


def _keypair() -> tuple[Ed25519PrivateKey, str]:
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    return private, public_hex


def _license_document(private: Ed25519PrivateKey, features: list[str]) -> dict:
    payload = {
        "v": 1,
        "license_id": "yxb_gate_0001",
        "product": "yanxu-story",
        "plan": "buyout",
        "issued_at": "2026-12-03T00:00:00Z",
        "holder": "作者甲",
        "features": features,
        "nonce": "n-gate",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    sig = base64.urlsafe_b64encode(private.sign(canonical.encode("utf-8"))).decode().rstrip("=")
    return {"payload": payload, "sig": sig}


@pytest.fixture()
def env(monkeypatch, tmp_path):
    private, public_hex = _keypair()
    path = tmp_path / "config" / "license.json"
    monkeypatch.setenv("STORYIDE_LICENSE_FILE", str(path))
    monkeypatch.setattr(licensing, "_PUBLIC_KEY_HEX", public_hex)

    def write(features: list[str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(_license_document(private, features), ensure_ascii=False), encoding="utf-8"
        )

    return write


@pytest.fixture()
def enforced(monkeypatch):
    monkeypatch.setitem(main.config["licensing"], "enforce", True)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


CAPABILITY_PATHS = {
    "agent.plans": "/api/projects/alpha/agent/plans",
    "agent.child_runs": "/api/agent/sessions/s/turns/t/child-runs/c/result",
    "agent.long_tasks": "/api/agent/tasks",
    "agent.memory": "/api/agent/memory/long-term",
    "retrieval.local_rag": "/api/story/rag/index/status",
    "tools.mcp": "/api/mcp/servers",
}


# --- 路线表与总开关 ---------------------------------------------------------


def test_every_route_maps_to_exactly_one_capability() -> None:
    for feature, path in CAPABILITY_PATHS.items():
        assert feature_for_path(path) == feature, (feature, path)
    # 基础面不受牵连
    assert feature_for_path("/api/config") == ""
    assert feature_for_path("/api/story/projects") == ""


def test_unknown_tool_names_mcp_prefix_maps_to_tools_mcp() -> None:
    assert capability_for_tool("get_agent_memory") == "agent.memory"
    assert capability_for_tool("open_story_knowledge") == "knowledge.cross_project"
    assert capability_for_tool("mcp.tavily.search") == "tools.mcp"
    assert capability_for_tool("read_chapter") == ""


def test_default_is_not_enforced(monkeypatch) -> None:
    monkeypatch.setitem(main.config["licensing"], "enforce", False)
    assert enforce_enabled() is False
    assert capability_denied("agent.long_tasks") is False
    # 显式传入配置时同样遵守 false
    assert capability_denied("agent.long_tasks", config={"licensing": {"enforce": False}}) is False


def test_enforced_without_a_license_denies(monkeypatch) -> None:
    monkeypatch.setitem(main.config["licensing"], "enforce", True)
    assert capability_denied("agent.long_tasks") is True
    assert capability_denied("agent.long_tasks", features=frozenset()) is True


def test_enforced_with_a_license_unlocks_only_listed_features(monkeypatch, env) -> None:
    env(["agent.long_tasks"])
    monkeypatch.setitem(main.config["licensing"], "enforce", True)
    assert capability_denied("agent.long_tasks") is False
    assert capability_denied("tools.mcp") is True


# --- HTTP 面 --------------------------------------------------------------


def test_enforcement_is_off_by_default(client) -> None:
    for feature, path in CAPABILITY_PATHS.items():
        response = client.get(path)
        assert response.status_code != 403 or response.json().get("detail", {}).get("code") != "license_required", (
            feature,
            path,
            response.text,
        )


def test_every_capability_route_is_403_with_code_when_enforced(client, enforced) -> None:
    for feature, path in CAPABILITY_PATHS.items():
        response = client.get(path)
        assert response.status_code == 403, (feature, path, response.text)
        detail = response.json()["detail"]
        assert detail["code"] == "license_required", detail
        assert detail["capability"] == feature, detail


def test_data_surfaces_stay_available_when_enforced(client, enforced) -> None:
    response = client.get("/api/config")
    assert response.status_code == 200, response.text
    assert response.json()["licenseState"] == "none"


def test_an_active_license_opens_only_its_features(client, enforced, env) -> None:
    env(["agent.long_tasks"])
    assert client.get("/api/agent/tasks").status_code != 403
    blocked = client.get("/api/mcp/servers")
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["capability"] == "tools.mcp"


# --- 计划能力的"未写开关"三态 ------------------------------------------------


def test_plans_keep_the_old_default_when_enforcement_is_off(monkeypatch) -> None:
    monkeypatch.setitem(main.config["licensing"], "enforce", False)
    assert plan_capability_config_enabled({}) is False


def test_plans_follow_the_license_when_the_flag_is_absent(monkeypatch, env) -> None:
    env(["agent.plans"])
    monkeypatch.setitem(main.config["licensing"], "enforce", True)
    assert plan_capability_config_enabled({}) is True
    assert plan_capability_config_enabled({"agent_plans_enabled": "true"}) is True


def test_an_explicit_false_still_hard_stops_plans(monkeypatch, env) -> None:
    env(["agent.plans"])
    monkeypatch.setitem(main.config["licensing"], "enforce", True)
    assert plan_capability_config_enabled({"agent_plans_enabled": False}) is False
    assert plan_capability_config_enabled({"agent_plans_enabled": "false"}) is False


# --- 工具网关 --------------------------------------------------------------


def _tool_context(tmp_path):
    from backend.agent_tools import AgentToolContext
    from backend.story_state import StoryStateStore

    return AgentToolContext(
        project_id="alpha",
        session_id="session-gate",
        turn_id="turn-gate",
        run_id="run-gate",
        attempt_id="attempt-gate",
        store=StoryStateStore(tmp_path / "vault", project_id="alpha"),
        notes_root=tmp_path,
    )


def test_the_single_tool_gateway_denies_before_authorization(monkeypatch, tmp_path, enforced) -> None:
    """工具面也只有一个网关：免费档点不动记忆/检索/知识类工具。"""

    import asyncio

    from backend.agent_tool_outcomes import ToolRejected
    from backend.agent_tools import build_story_tool_registry

    registry = build_story_tool_registry()
    definition = registry.get("get_agent_memory")

    with pytest.raises(ToolRejected, match="license_required"):
        asyncio.run(
            registry._invoke_definition(definition, _tool_context(tmp_path), "call-1", {})
        )


def test_the_same_tool_is_not_blocked_when_enforcement_is_off(monkeypatch, tmp_path) -> None:
    import asyncio

    from backend.agent_tools import build_story_tool_registry

    monkeypatch.setitem(main.config["licensing"], "enforce", False)
    registry = build_story_tool_registry()
    definition = registry.get("get_agent_memory")

    try:
        asyncio.run(
            registry._invoke_definition(definition, _tool_context(tmp_path), "call-2", {})
        )
    except Exception as exc:  # 例行校验会先拒（缺 memory_id），但不能是 license_required
        assert "license_required" not in str(exc)


def test_a_full_license_opens_every_gated_surface(client, enforced, env) -> None:
    """P1 退出条件：买断态下逐个能力都能通过 HTTP 闸门（知识库只有工具面）。"""

    env(["all"])

    assert client.get("/api/config").json()["licenseState"] == "active"
    for feature, path in CAPABILITY_PATHS.items():
        response = client.get(path)
        blocked = (
            response.status_code == 403
            and response.json().get("detail", {}).get("code") == "license_required"
        )
        assert not blocked, (feature, path, response.text)
    assert capability_denied("knowledge.cross_project") is False
