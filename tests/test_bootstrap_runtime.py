from __future__ import annotations

from pathlib import Path

import asyncio
import pytest


def _snapshot(root: Path, name: str, project_id: str, *, environ_overrides=None):
    from backend.bootstrap.config import load_config_snapshot

    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        f"app:\n  name: {name}\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {root / 'vault'}\n  plugins_dir: {root / 'plugins'}\n"
        "authentication:\n  enabled: false\n  password: ''\n  api_key: ''\n  secret_key: ''\n"
        f"story:\n  project_id: {project_id}\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("8.0.0-test\n", encoding="utf-8")
    return load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={"STORYIDE_CONFIG_FILE": str(config_path), **(environ_overrides or {})},
    )


def test_two_app_instances_keep_config_and_project_state_in_separate_vaults(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    first_snapshot = _snapshot(
        tmp_path / "first",
        "First Story",
        "first-project",
        environ_overrides={
            "AUTOSAVE_DELAY_MS": "2400",
            "DEFAULT_THEME": "dark",
            "SHARE_PUBLIC_ORIGIN": "https://first.example/path?from=story",
            "UPLOAD_MAX_NOTE_MB": "6",
            "ALREADY_DONATED": "true",
        },
    )
    second_snapshot = _snapshot(tmp_path / "second", "Second Story", "second-project")
    first_app = main.create_app(first_snapshot)
    second_app = main.create_app(second_snapshot)

    with TestClient(first_app) as first_client:
        first_response = first_client.get("/api/config")
    with TestClient(second_app) as second_client:
        second_response = second_client.get("/api/config")

    assert first_response.status_code == second_response.status_code == 200
    assert first_response.json()["name"] == "First Story"
    assert first_response.json()["story"]["projectId"] == "first-project"
    assert first_response.json()["autosaveDelayMs"] == 2400
    assert first_response.json()["defaultTheme"] == "dark"
    assert first_response.json()["sharePublicOrigin"] == "https://first.example"
    assert first_response.json()["uploadMaxNoteMb"] == 6
    assert first_response.json()["alreadyDonated"] is True
    assert second_response.json()["name"] == "Second Story"
    assert second_response.json()["story"]["projectId"] == "second-project"
    assert second_response.json()["autosaveDelayMs"] == 1000
    assert second_response.json()["defaultTheme"] == "light"
    assert second_response.json()["sharePublicOrigin"] == ""
    assert second_response.json()["uploadMaxNoteMb"] == 10
    assert second_response.json()["alreadyDonated"] is False
    assert first_app.state.runtime is not second_app.state.runtime
    assert first_app.state.runtime.project_contexts is not second_app.state.runtime.project_contexts
    assert (tmp_path / "first" / "vault" / ".storyide" / "story.sqlite3").is_file()
    assert (tmp_path / "second" / "vault" / ".storyide" / "story.sqlite3").is_file()

    with TestClient(first_app) as first_client:
        restarted_response = first_client.get("/api/config")
    assert restarted_response.json() == first_response.json()
    assert first_app.state.runtime.started is False


def test_two_app_instances_keep_api_authentication_credentials_isolated(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    first_snapshot = _snapshot(
        tmp_path / "first-auth",
        "First Auth Story",
        "first-auth-project",
        environ_overrides={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_API_KEY": "first-secret-token",
            "AUTHENTICATION_SECRET_KEY": "first-session-secret-that-is-long-enough",
        },
    )
    second_snapshot = _snapshot(
        tmp_path / "second-auth",
        "Second Auth Story",
        "second-auth-project",
        environ_overrides={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_API_KEY": "second-secret-token",
            "AUTHENTICATION_SECRET_KEY": "second-session-secret-that-is-long-enough",
        },
    )
    first_app = main.create_app(first_snapshot)
    second_app = main.create_app(second_snapshot)

    with TestClient(first_app) as first_client, TestClient(second_app) as second_client:
        first_auth = first_client.get(
            "/api/config", headers={"Authorization": "Bearer first-secret-token"}
        )
        first_rejects_second = first_client.get(
            "/api/config", headers={"Authorization": "Bearer second-secret-token"}
        )
        second_auth = second_client.get(
            "/api/config", headers={"Authorization": "Bearer second-secret-token"}
        )
        second_rejects_first = second_client.get(
            "/api/config", headers={"Authorization": "Bearer first-secret-token"}
        )

    assert first_auth.status_code == second_auth.status_code == 200
    assert first_rejects_second.status_code == second_rejects_first.status_code == 401
    assert "api_key" not in first_auth.json()["authentication"]


def test_context_routes_keep_global_rag_settings_inside_each_app_runtime(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    first_app = main.create_app(_snapshot(tmp_path / "first-rag", "First", "first-project"))
    second_app = main.create_app(_snapshot(tmp_path / "second-rag", "Second", "second-project"))

    with TestClient(first_app) as first_client, TestClient(second_app) as second_client:
        first_updated = first_client.put("/api/story/rag-settings", json={"max_results": 7})
        second_settings = second_client.get("/api/story/rag-settings")

    assert first_updated.status_code == second_settings.status_code == 200
    assert first_updated.json()["max_results"] == 7
    assert second_settings.json()["max_results"] == 20


def test_two_app_instances_mount_routes_from_their_own_plugin_directories(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    first_snapshot = _snapshot(
        tmp_path / "first-plugin",
        "First",
        "first-plugin-project",
        environ_overrides={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_API_KEY": "first-plugin-token",
            "AUTHENTICATION_SECRET_KEY": "first-plugin-session-secret-long-enough",
        },
    )
    second_snapshot = _snapshot(
        tmp_path / "second-plugin",
        "Second",
        "second-plugin-project",
        environ_overrides={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_API_KEY": "second-plugin-token",
            "AUTHENTICATION_SECRET_KEY": "second-plugin-session-secret-long-enough",
        },
    )

    def write_plugin(snapshot, marker):
        plugins_dir = Path(snapshot.as_dict()["storage"]["plugins_dir"])
        plugins_dir.mkdir(parents=True)
        (plugins_dir / "probe.py").write_text(
            "from fastapi import APIRouter\n"
            "class Plugin:\n"
            "    enabled = True\n"
            "    def get_routes(self):\n"
            "        router = APIRouter()\n"
            "        @router.get('/origin')\n"
            f"        async def origin(): return {{'marker': '{marker}'}}\n"
            "        return router\n",
            encoding="utf-8",
        )

    write_plugin(first_snapshot, "first")
    write_plugin(second_snapshot, "second")
    first_app = main.create_app(first_snapshot)
    second_app = main.create_app(second_snapshot)

    with TestClient(first_app) as first_client:
        first_unauthenticated = first_client.get("/api/plugins/probe/origin")
        first = first_client.get(
            "/api/plugins/probe/origin",
            headers={"Authorization": "Bearer first-plugin-token"},
        )
        first_rejects_second = first_client.get(
            "/api/plugins/probe/origin",
            headers={"Authorization": "Bearer second-plugin-token"},
        )
    with TestClient(second_app) as second_client:
        second = second_client.get(
            "/api/plugins/probe/origin",
            headers={"Authorization": "Bearer second-plugin-token"},
        )

    with TestClient(first_app) as first_client:
        restarted_first = first_client.get(
            "/api/plugins/probe/origin",
            headers={"Authorization": "Bearer first-plugin-token"},
        )

    assert first_unauthenticated.status_code == first_rejects_second.status_code == 401
    assert first.status_code == second.status_code == 200
    assert first.json() == {"marker": "first"}
    assert second.json() == {"marker": "second"}
    assert restarted_first.json() == {"marker": "first"}


@pytest.mark.asyncio
async def test_agent_service_shutdown_awaits_and_clears_owned_background_tasks():
    from backend.agent_service import AgentService

    service = AgentService(lambda _project_id: None, lambda _project_id: "")
    started = asyncio.Event()
    hold = asyncio.Event()

    async def owned_work():
        started.set()
        await hold.wait()

    task = asyncio.create_task(owned_work())
    service._tasks["owned-turn"] = task
    await started.wait()

    await service.shutdown(grace_seconds=0.01)

    assert task.done()
    assert task.cancelled()
    assert service._tasks == {}


def test_demo_rate_limits_are_owned_by_each_app_runtime(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    first_demo = main.create_app(
        _snapshot(
            tmp_path / "first-demo",
            "First Demo",
            "first-demo-project",
            environ_overrides={"DEMO_MODE": "true"},
        )
    )
    second_demo = main.create_app(
        _snapshot(
            tmp_path / "second-demo",
            "Second Demo",
            "second-demo-project",
            environ_overrides={"DEMO_MODE": "true"},
        )
    )
    self_hosted = main.create_app(
        _snapshot(tmp_path / "self-hosted", "Self Hosted", "self-hosted-project")
    )

    with TestClient(first_demo) as first_client:
        first_demo_responses = [first_client.get("/api/archive") for _ in range(11)]
    with TestClient(second_demo) as second_client:
        second_demo_responses = [second_client.get("/api/archive") for _ in range(11)]
    with TestClient(self_hosted) as self_hosted_client:
        self_hosted_responses = [self_hosted_client.get("/api/archive") for _ in range(11)]

    assert [response.status_code for response in first_demo_responses] == [403] * 10 + [429]
    assert [response.status_code for response in second_demo_responses] == [403] * 10 + [429]
    assert [response.status_code for response in self_hosted_responses] == [404] * 11
