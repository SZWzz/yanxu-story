"""YMC30：`GET .../operations` 的真实响应里必须带着外部核对依据。

审计打回的正是这一段缝：服务层和单元用例都写好了，但 `public_operation` 的 preview 白名单
把 `mcp_binding` 裁掉，于是 Timeline 的「核对服务端证据」分支在真实产品里永远不渲染。
这一条走真实 HTTP + 真实 `public_operation` 投影，断言按钮需要的两个事实都在：
`preview.mcp_binding.kind == "mcp"` 与 `preview.mcp_binding.verification.remote_name`。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore

MCP_TOOL = "mcp.demo.bump.544657016b3b"


@pytest.fixture()
def seeded(tmp_path, monkeypatch):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(tmp_path / "agent" / "mcp-servers.json"))
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(tmp_path / "agent" / "mcp-secrets.json"))
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "vault"))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as client:
        created = client.post(
            "/api/story/projects", json={"project_id": "alpha", "name": "alpha"}
        )
        assert created.status_code == 200, created.text
        # Seed through the **app's own** store: a separate StoryStateStore pointed at the
        # same path is a different SQLite connection set and would trip the FK checks.
        from backend.bootstrap.runtime import current_runtime
        from backend.project_context import story_store_for_runtime

        store = story_store_for_runtime(current_runtime(), "alpha")
        agent = AgentStore(store)
        session = agent.create_session()
        turn = agent.create_turn(session["id"], request_id="ops-dto", prompt="外部写入")
        binding = {
            "kind": "mcp",
            "server_id": "demo",
            "remote_tool": "bump",
            "alias": MCP_TOOL,
            "tool_version": "sha256:frozen",
            "effects": ["write"],
            "policy_revision": "1",
            "protocol": "2025-11-25",
            "transport": "stdio",
            "config_revision": "1.0",
            "authorization_scope": "project:alpha",
            # A literal argument must not be echoed back to the browser.
            "verification": {
                "remote_name": "read_counter",
                "arguments": {"key": {"from_argument": "key"}, "fixed": {"literal": "do-not-echo"}},
                "applied_when": {"field": "count", "at_least": 1},
            },
        }
        agent.create_operation(
            operation_id="op-ext",
            turn_id=turn["id"],
            attempt_id=turn["current_attempt_id"],
            tool_call_id="call-bump",
            tool_name=MCP_TOOL,
            args_hash="sha256:abc",
            status="outcome_unknown",
            preview={
                "operation": "external_action",
                "summary": "调用外部工具 bump",
                "target": "bump",
                "mcp_binding": binding,
            },
        )
        yield client, session, turn


def test_the_operations_response_carries_the_verification_recipe(seeded) -> None:
    client, session, turn = seeded

    # The URL-scoped project: request JSON can never override it, and the app default
    # project is not "alpha" here.
    response = client.get(
        f"/api/agent/sessions/{session['id']}/turns/{turn['id']}/operations",
        params={"project_id": "alpha"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    row = next(item for item in body["operations"] if item["operation_id"] == "op-ext")
    binding = row["preview"]["mcp_binding"]
    assert binding["kind"] == "mcp"
    assert binding["remote_tool"] == "bump"
    assert binding["verification"]["remote_name"] == "read_counter"
    assert binding["verification"]["applied_when"] == {"field": "count", "at_least": 1}
    assert binding["verification"]["arguments"] == {
        "key": "from_argument:key",
        "fixed": "literal",
    }
    # 秘密/字面值/连接细节都不进这个 DTO。
    assert "do-not-echo" not in response.text
    assert "headers" not in json.dumps(binding)
    assert "env" not in json.dumps(binding)


def test_an_operation_without_a_recipe_has_no_verification_key(seeded) -> None:
    """没有配方的外部操作：只有 kind，没有 verification —— UI 据此显示「保持结果未知」。"""

    client, session, turn = seeded
    from backend.bootstrap.runtime import current_runtime
    from backend.project_context import story_store_for_runtime

    store = story_store_for_runtime(current_runtime(), "alpha")
    agent = AgentStore(store)
    agent.create_operation(
        operation_id="op-plain",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-plain",
        tool_name=MCP_TOOL,
        args_hash="sha256:def",
        status="outcome_unknown",
        preview={
            "operation": "external_action",
            "target": "bump",
            "mcp_binding": {"kind": "mcp", "server_id": "demo", "remote_tool": "bump"},
        },
    )

    body = client.get(
        f"/api/agent/sessions/{session['id']}/turns/{turn['id']}/operations",
        params={"project_id": "alpha"},
    ).json()

    row = next(item for item in body["operations"] if item["operation_id"] == "op-plain")
    assert row["preview"]["mcp_binding"]["kind"] == "mcp"
    assert "verification" not in row["preview"]["mcp_binding"]
