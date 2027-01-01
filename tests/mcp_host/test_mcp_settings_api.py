"""YMC01：MCP 设置/绑定 HTTP 合同。

作者能通过设置 API 管理服务与项目绑定，但：

* 响应只含有界白名单，秘密值从不回读（只有 saved/missing）；
* 写入用 ``expected_revision`` 做 CAS，冲突是 409 而不是覆盖；
* 项目绑定按路径里的 ``project_id`` 隔离，未知项目 404；
* 删除服务时同一请求里撤掉已有项目 grant。
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from child_process import child_is_alive

STDIO_PAYLOAD = {
    "server_id": "files",
    "display_name": "Files",
    "transport": "stdio",
    "protocol": "2025-11-25",
    "enabled": True,
    "command": "python3",
    "args": ["-m", "demo_server"],
    "env": {"DEMO_MODE": "readonly"},
    "secret_env": ["DEMO_TOKEN"],
    "secrets": {"DEMO_TOKEN": "api-sentinel-value-88b1"},
}


@contextmanager
def _open_client(monkeypatch, tmp_path):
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
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture()
def client(monkeypatch, tmp_path):
    with _open_client(monkeypatch, tmp_path) as test_client:
        yield test_client


def _create_project(client: TestClient, project_id: str) -> None:
    response = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": project_id}
    )
    assert response.status_code == 200, response.text


def test_server_crud_round_trip_never_echoes_a_secret(client: TestClient) -> None:
    created = client.post("/api/mcp/servers", json=STDIO_PAYLOAD)
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["server_id"] == "files"
    assert body["revision"] == 1
    assert body["store_revision"] == 1
    assert body["secret_present"] == {"DEMO_TOKEN": True}
    assert "api-sentinel-value-88b1" not in created.text
    assert body["secrets"] if "secrets" in body else True

    listed = client.get("/api/mcp/servers")
    assert listed.status_code == 200
    servers = listed.json()["servers"]
    assert [item["server_id"] for item in servers] == ["files"]
    assert "api-sentinel-value-88b1" not in listed.text
    assert servers[0]["secret_present"] == {"DEMO_TOKEN": True}

    updated = client.put(
        "/api/mcp/servers/files",
        json={"display_name": "Files v2", "expected_revision": 1},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2

    deleted = client.delete("/api/mcp/servers/files", params={"expected_revision": 2})
    assert deleted.status_code == 200, deleted.text
    assert client.get("/api/mcp/servers").json()["servers"] == []


def test_a_stale_revision_is_a_conflict_not_an_overwrite(client: TestClient) -> None:
    assert client.post("/api/mcp/servers", json=STDIO_PAYLOAD).status_code == 200

    stale = client.put("/api/mcp/servers/files", json={"enabled": False, "expected_revision": 0})

    assert stale.status_code == 409
    assert client.get("/api/mcp/servers").json()["servers"][0]["enabled"] is True


def test_an_invalid_payload_is_refused_without_creating_a_server(client: TestClient) -> None:
    bad = {**STDIO_PAYLOAD, "transport": "streamable_http", "url": "http://example.com/mcp"}

    response = client.post("/api/mcp/servers", json=bad)

    assert response.status_code == 400
    assert client.get("/api/mcp/servers").json()["servers"] == []


def test_project_bindings_are_project_scoped(client: TestClient) -> None:
    _create_project(client, "alpha")
    _create_project(client, "beta")
    assert client.post("/api/mcp/servers", json=STDIO_PAYLOAD).status_code == 200

    binding = {
        "remote_name": "read_file",
        "effects": ["read"],
        "execution_mode": "parallel",
        "policy_revision": "1",
    }
    put = client.put(
        "/api/projects/alpha/mcp-bindings",
        json={"server_id": "files", "enabled": True, "bindings": [binding], "expected_revision": 0},
    )
    assert put.status_code == 200, put.text
    assert put.json()["servers"][0]["server_id"] == "files"

    alpha = client.get("/api/projects/alpha/mcp-bindings").json()
    beta = client.get("/api/projects/beta/mcp-bindings").json()
    assert [item["server_id"] for item in alpha["servers"]] == ["files"]
    assert beta["servers"] == []


def test_bindings_for_an_unknown_project_or_server_are_refused(client: TestClient) -> None:
    binding = {"remote_name": "read_file", "effects": ["read"]}
    unknown_project = client.put(
        "/api/projects/ghost/mcp-bindings",
        json={"server_id": "files", "enabled": True, "bindings": [binding], "expected_revision": 0},
    )
    assert unknown_project.status_code == 404

    _create_project(client, "alpha")
    unknown_server = client.put(
        "/api/projects/alpha/mcp-bindings",
        json={"server_id": "nope", "enabled": True, "bindings": [binding], "expected_revision": 0},
    )
    assert unknown_server.status_code == 400


def test_deleting_a_server_revokes_existing_project_grants(client: TestClient) -> None:
    _create_project(client, "alpha")
    assert client.post("/api/mcp/servers", json=STDIO_PAYLOAD).status_code == 200
    binding = {"remote_name": "read_file", "effects": ["read"]}
    assert (
        client.put(
            "/api/projects/alpha/mcp-bindings",
            json={"server_id": "files", "enabled": True, "bindings": [binding], "expected_revision": 0},
        ).status_code
        == 200
    )

    deleted = client.delete("/api/mcp/servers/files", params={"expected_revision": 1})

    assert deleted.status_code == 200, deleted.text
    grants = client.get("/api/projects/alpha/mcp-bindings").json()["servers"]
    assert [(item["server_id"], item["enabled"]) for item in grants] == [("files", False)]


def test_the_settings_endpoints_only_touch_the_user_level_files(client: TestClient, tmp_path) -> None:
    """配置管理是零网络/零进程入口：请求只写用户级配置与秘密文件，且该路径没有连接器。"""

    import ast

    from backend import mcp_secrets, mcp_settings

    before = {path for path in tmp_path.rglob("*") if path.is_file()}
    created = client.post("/api/mcp/servers", json=STDIO_PAYLOAD)
    assert created.status_code == 200
    assert client.get("/api/mcp/servers").status_code == 200
    status = client.get("/api/mcp/servers/files/status")
    assert status.status_code == 200
    assert status.json()["state"] == "idle", "enabled + SDK present, but no request may hold a connection"
    assert client.put(
        "/api/mcp/servers/files", json={"enabled": False, "expected_revision": 1}
    ).status_code == 200

    settings_path = mcp_settings.mcp_settings_path()
    secrets_path = mcp_secrets.mcp_secrets_path()
    assert settings_path.is_file() and secrets_path.is_file()
    after = {path for path in tmp_path.rglob("*") if path.is_file()}
    allowed = {settings_path, secrets_path, *mcp_secrets.mcp_secret_file_paths()}
    unexpected = {
        path
        for path in (after - before)
        if path not in allowed
        and not (path.parent == settings_path.parent and path.name.endswith(".lock"))
    }
    assert unexpected == set(), f"settings requests created unexpected state: {sorted(map(str, unexpected))}"

    # 静态桁：设置面根本没有连接器可调。这比“跑一次没连上”更稳 —— 它不会因为另一条
    # 路径先导入了 SDK 而失效。真正带连接的用例在 YMC02 的 mcp_runtime 里。
    connector_names = {"McpClientManager", "discover_catalog", "McpToolAdapter", "subprocess", "socket"}
    for module_path in (
        Path(__file__).resolve().parents[2] / "backend" / "mcp_settings.py",
        Path(__file__).resolve().parents[2] / "backend" / "http" / "routers" / "mcp.py",
    ):
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        referenced = {
            node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
        } | {
            node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
        } | {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        assert not (referenced & connector_names), (
            f"{module_path.name} references a connector: {sorted(referenced & connector_names)}"
        )


def test_secret_values_are_not_written_into_the_project_database(monkeypatch, tmp_path) -> None:
    sentinel = "api-sentinel-value-88b1"
    with _open_client(monkeypatch, tmp_path) as test_client:
        _create_project(test_client, "alpha")
        assert test_client.post("/api/mcp/servers", json=STDIO_PAYLOAD).status_code == 200

    # Scan the entire vault after shutdown, including instance.lock which is
    # exclusively locked by the running backend on Windows.
    database = tmp_path / "vault" / ".storyide"
    assert database.is_dir(), "project creation must have provisioned the vault state"
    files = [path for path in database.rglob("*") if path.is_file()]
    assert files, "the project database must exist for this sentinel scan to mean anything"
    for path in files:
        assert sentinel.encode() not in path.read_bytes(), f"secret leaked into {path.name}"


def test_a_missing_sdk_is_reported_as_a_dependency_state_with_an_install_hint(
    client: TestClient, monkeypatch
) -> None:
    """启用但缺 SDK：status 说 `dependency_missing` + 安装提示，不说 ready。"""

    from backend.agent_runtime import mcp_runtime as mcp_runtime_module

    assert client.post("/api/mcp/servers", json=STDIO_PAYLOAD).status_code == 200
    # The runtime is the gate that would import the SDK, so the switch belongs there.
    monkeypatch.setattr(mcp_runtime_module, "sdk_available", lambda: False)

    status = client.get("/api/mcp/servers/files/status")

    assert status.status_code == 200
    body = status.json()
    assert body["state"] == "dependency_missing"
    assert body["sdk_available"] is False
    assert "yanxu-harness[mcp]" in body["install_hint"]
    assert "not installed" in body["reason"]


def test_a_disabled_server_is_not_reported_as_ready(client: TestClient) -> None:
    assert client.post("/api/mcp/servers", json={**STDIO_PAYLOAD, "enabled": False}).status_code == 200

    body = client.get("/api/mcp/servers/files/status").json()

    assert body["state"] == "disabled"
    assert "disabled" in body["reason"]


DEMO_SERVER = str(Path(__file__).resolve().parent / "fixtures" / "demo_mcp_server.py")
REPO_ROOT = Path(__file__).resolve().parents[2]


def _demo_payload(state_dir: Path, server_id: str = "demo") -> dict:
    return {
        "server_id": server_id,
        "display_name": "Demo",
        "transport": "stdio",
        "protocol": "2025-11-25",
        "command": __import__("sys").executable,
        "args": [DEMO_SERVER, "--stdio"],
        "cwd": str(REPO_ROOT),
        "env": {"DEMO_STATE": str(state_dir)},
    }


def test_explicit_discovery_lists_tools_and_never_runs_one(client: TestClient, tmp_path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    assert client.post("/api/mcp/servers", json=_demo_payload(state)).status_code == 200

    discovered = client.post("/api/mcp/servers/demo/discover")

    assert discovered.status_code == 200, discovered.text
    body = discovered.json()
    assert [tool["name"] for tool in body["tools"]] == [
        "echo",
        "add",
        "bump",
        "fail",
        "hang",
        "payload",
        "leak",
        "read_counter",
        "error_rpc",
        "probe_env",
        "noisy",
    ]
    assert body["complete"] is True
    assert body["fingerprint"] == "", "an unbound discovery freezes nothing"
    assert not (state / "bump").exists() and not (state / "bump.calls").exists()

    status = client.get("/api/mcp/servers/demo/status").json()
    assert status["state"] == "live", "discovery goes through the app's single MCP owner"


def test_the_app_lifespan_closes_the_stdio_child(monkeypatch, tmp_path) -> None:
    """TestClient 退出 = app shutdown：连接与子进程都要真的没了，并留下可解释的状态。"""

    from backend import main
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
    state = tmp_path / "state"
    state.mkdir()
    with TestClient(main.app) as test_client:
        assert test_client.post("/api/mcp/servers", json=_demo_payload(state)).status_code == 200
        assert test_client.post("/api/mcp/servers/demo/discover").status_code == 200
        pid = int((state / "server.pid").read_text(encoding="utf-8").strip())
        assert child_is_alive(pid)

    deadline = __import__("time").monotonic() + 5
    while child_is_alive(pid) and __import__("time").monotonic() < deadline:
        __import__("time").sleep(0.05)
    assert not child_is_alive(pid), "app shutdown left the stdio child running"


def test_discovery_of_a_dead_server_is_a_502_and_leaves_a_failed_status(
    client: TestClient, tmp_path
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    payload = _demo_payload(state)
    payload["env"] = {**payload["env"], "DEMO_DIE_ON_START": "1"}
    assert client.post("/api/mcp/servers", json=payload).status_code == 200

    failed = client.post("/api/mcp/servers/demo/discover")

    assert failed.status_code == 502
    assert failed.json()["detail"].startswith("connect_failed:")
    status = client.get("/api/mcp/servers/demo/status").json()
    assert status["state"] == "failed"
    # The transport reports "the server's stdout ended" as a protocol error; which
    # exception class wins is the adapter's detail, but it must be a bounded, named error.
    assert status["last_error"]
    assert status["last_error"].split(":", 1)[0].endswith("Error")
