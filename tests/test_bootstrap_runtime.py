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


def _write_plugin_package(plugins_dir: Path, plugin_id: str, name: str) -> None:
    import hashlib
    import json

    package = plugins_dir / "packages" / plugin_id
    (package / "plugin").mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": 1, "id": plugin_id, "name": name, "version": "1.0.0",
        "entry": "plugin.main:Plugin", "publisher": "Test", "description": "",
        "permissions": [], "python": ">=3.11",
    }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (package / "plugin" / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*") if path.is_file()
    }
    (package / ".installed.json").write_text(json.dumps({
        "schema": 1, "manifest": manifest, "fingerprint": "sha256:test",
        "public_key": "key", "archive_sha256": "archive", "files": files,
    }), encoding="utf-8")
    # Keep the plugin installed but stopped: these tests are about isolation, not runtime.
    (plugins_dir / "plugin_config.json").write_text(
        json.dumps({plugin_id: False}), encoding="utf-8"
    )


def test_two_app_instances_only_see_their_own_plugin_packages(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    first_snapshot = _snapshot(
        tmp_path / "first-plugin", "First", "first-plugin-project",
        environ_overrides={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_API_KEY": "first-plugin-token",
            "AUTHENTICATION_SECRET_KEY": "first-plugin-session-secret-long-enough",
        },
    )
    second_snapshot = _snapshot(
        tmp_path / "second-plugin", "Second", "second-plugin-project",
        environ_overrides={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_API_KEY": "second-plugin-token",
            "AUTHENTICATION_SECRET_KEY": "second-plugin-session-secret-long-enough",
        },
    )
    _write_plugin_package(Path(first_snapshot.as_dict()["storage"]["plugins_dir"]), "probe_first", "First probe")
    _write_plugin_package(Path(second_snapshot.as_dict()["storage"]["plugins_dir"]), "probe_second", "Second probe")
    first_app = main.create_app(first_snapshot)
    second_app = main.create_app(second_snapshot)

    with TestClient(first_app) as first_client:
        unauthenticated = first_client.get("/api/plugins")
        first = first_client.get(
            "/api/plugins", headers={"Authorization": "Bearer first-plugin-token"}
        )
        wrong_token = first_client.get(
            "/api/plugins", headers={"Authorization": "Bearer second-plugin-token"}
        )
    with TestClient(second_app) as second_client:
        second = second_client.get(
            "/api/plugins", headers={"Authorization": "Bearer second-plugin-token"}
        )
    with TestClient(first_app) as restarted_client:
        restarted = restarted_client.get(
            "/api/plugins", headers={"Authorization": "Bearer first-plugin-token"}
        )

    assert unauthenticated.status_code == wrong_token.status_code == 401
    assert [row["id"] for row in first.json()["plugins"]] == ["probe_first"]
    assert [row["id"] for row in second.json()["plugins"]] == ["probe_second"]
    assert [row["id"] for row in restarted.json()["plugins"]] == ["probe_first"]


def test_factory_app_does_not_inherit_plugins_from_a_started_default_app(tmp_path):
    """A factory app must build its plugin host from its own plugins dir, not main.app's."""
    import json
    import os

    from child_process import run_python_child

    first_root = tmp_path / "default-app"
    second_root = tmp_path / "factory-app"
    first = _snapshot(first_root, "Default", "default-project")
    second = _snapshot(second_root, "Factory", "factory-project")
    _write_plugin_package(Path(first.as_dict()["storage"]["plugins_dir"]), "private_probe", "Private probe")
    script = """
import json, os
from pathlib import Path
from fastapi.testclient import TestClient
from backend import main
from backend.bootstrap.config import load_config_snapshot
main._sweep_stale_archives = lambda: None
with TestClient(main.app) as first_client:
    first = first_client.get('/api/plugins').json()
    root = Path(os.environ['SECOND_CONFIG']).parent
    snapshot = load_config_snapshot(source_root=root, cwd=root,
        environ={'STORYIDE_CONFIG_FILE': os.environ['SECOND_CONFIG']})
    second_app = main.create_app(snapshot)
    with TestClient(second_app) as second_client:
        second = second_client.get('/api/plugins').json()
        print(json.dumps({'first': [row['id'] for row in first['plugins']],
                          'second': [row['id'] for row in second['plugins']]}))
"""
    env = dict(os.environ)
    env.update(
        STORYIDE_CONFIG_FILE=str(first_root / "config.yaml"),
        NOTES_DIR=str(first_root / "vault"),
        PLUGINS_DIR=str(Path(first.as_dict()["storage"]["plugins_dir"])),
        SECOND_CONFIG=str(second_root / "config.yaml"),
    )
    result = run_python_child(["-c", script], cwd=Path(__file__).resolve().parents[1], env=env, timeout=25)

    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout.strip().splitlines()[-1])
    assert output["first"] == ["private_probe"], output
    assert output["second"] == [], output


def test_failed_project_file_removal_can_resume_after_runtime_restart(tmp_path, monkeypatch):
    """文件清理失败后保留持久删除意图，新 runtime 可幂等完成清理。"""
    import backend.project_service as project_service
    from backend.bootstrap.runtime import AppRuntime
    from backend.project_context import context_for_runtime
    from backend.story_state import StoryStateError

    snapshot = _snapshot(tmp_path / "delete-restart", "Delete", "default")
    runtime = AppRuntime(snapshot)
    project_service.create_project(runtime, {"project_id": "novel", "name": "小说"})
    context = context_for_runtime(runtime, "novel")
    context.notes_root.mkdir(parents=True, exist_ok=True)
    (context.notes_root / "chapter.md").write_text("正文", encoding="utf-8")

    original_rmtree = project_service.shutil.rmtree

    def fail_removal(*_args, **_kwargs):
        raise PermissionError("injected sharing violation")

    monkeypatch.setattr(project_service.shutil, "rmtree", fail_removal)
    with pytest.raises(PermissionError, match="sharing violation"):
        project_service.delete_project(runtime, "novel", {"confirm": True})
    assert context.notes_root.joinpath("chapter.md").is_file()

    monkeypatch.setattr(project_service.shutil, "rmtree", original_rmtree)
    restarted_runtime = AppRuntime(snapshot)
    with pytest.raises(StoryStateError, match="deletion cleanup is pending"):
        project_service.create_project(
            restarted_runtime, {"project_id": "novel", "name": "新的小说"}
        )
    resumed = project_service.delete_project(restarted_runtime, "novel", {"confirm": True})

    assert resumed["storage_removed"] is True
    assert resumed["project_id"] == "novel"
    assert not context.notes_root.exists()
    recreated = project_service.create_project(
        restarted_runtime, {"project_id": "novel", "name": "新小说"}
    )
    assert recreated["id"] == "novel"


def test_project_delete_recovery_marks_database_counts_unknown_after_commit_crash(
    tmp_path, monkeypatch
):
    """SQLite 已提交但 journal 尚未记下行数时，恢复结果明确标记未知。"""
    import backend.project_service as project_service
    from backend.bootstrap.runtime import AppRuntime
    from backend.project_context import context_for_runtime

    snapshot = _snapshot(tmp_path / "delete-commit-crash", "Delete", "default")
    runtime = AppRuntime(snapshot)
    project_service.create_project(runtime, {"project_id": "novel", "name": "小说"})
    context = context_for_runtime(runtime, "novel")
    context.notes_root.mkdir(parents=True, exist_ok=True)
    (context.notes_root / "chapter.md").write_text("正文", encoding="utf-8")

    original_write = project_service._write_project_deletion_journal
    writes = 0

    def fail_database_deleted_state(directory, path, value):
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError("injected crash after SQLite commit")
        return original_write(directory, path, value)

    monkeypatch.setattr(project_service, "_write_project_deletion_journal", fail_database_deleted_state)
    with pytest.raises(OSError, match="after SQLite commit"):
        project_service.delete_project(runtime, "novel", {"confirm": True})

    monkeypatch.setattr(project_service, "_write_project_deletion_journal", original_write)
    restarted_runtime = AppRuntime(snapshot)
    resumed = project_service.delete_project(restarted_runtime, "novel", {"confirm": True})

    assert resumed["deleted_rows"] is None
    assert resumed["storage_removed"] is True
    assert not context.notes_root.exists()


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
    service._tasks["alpha", "owned-turn"] = task
    await started.wait()

    await service.shutdown(grace_seconds=0.01)

    assert task.done()
    assert task.cancelled()
    assert service._tasks == {}


@pytest.mark.asyncio
async def test_agent_service_shutdown_closes_budget_ledgers_after_tasks_drain():
    from backend.agent_service import AgentService

    class FakeControl:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    service = AgentService(lambda _project_id: None, lambda _project_id: "")
    control = FakeControl()
    service._budget_ledgers["alpha"] = (control, object())
    started = asyncio.Event()
    closed_during_task = None

    async def settling_work():
        nonlocal closed_during_task
        started.set()
        await asyncio.sleep(0.01)
        closed_during_task = control.closed

    task = asyncio.create_task(settling_work())
    service._tasks["alpha", "settling-turn"] = task
    await started.wait()

    await service.shutdown(grace_seconds=0.2)

    assert task.done()
    assert closed_during_task is False
    assert control.closed is True
    assert service._budget_ledgers == {}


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
