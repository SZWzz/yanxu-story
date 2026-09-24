"""`storyide` 这条命令本身的启动行为：装出去的形态不能 reload，也不许联网补资源。

这些用例钉的是 `backend/cli.py`（#24 的落点）。静态那条「每条 console script 都得装得出去」
在 `tests/test_agent_core_boundaries.py::test_declared_console_scripts_are_all_installable`，
两边管的是两件不同的事：那边管**入口点存不存在**，这边管**点下去做什么**。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend import cli

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def fake_server_config(monkeypatch):
    """把 `backend.main` 换成一个只带 config 的替身，避免真的去读仓库 config.yaml。"""
    from backend import main as backend_main

    def _patch(server: dict) -> dict:
        monkeypatch.setattr(backend_main, "config", {"server": server}, raising=False)
        return server

    return _patch


def test_resolve_bind_prefers_env_then_config_then_default(monkeypatch, fake_server_config):
    fake_server_config({"host": "0.0.0.0", "port": 9000})
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("STORYIDE_HOST", raising=False)
    assert cli.resolve_bind() == ("0.0.0.0", 9000)

    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setenv("STORYIDE_HOST", "10.0.0.5")
    assert cli.resolve_bind() == ("10.0.0.5", 8123)

    fake_server_config({})
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("STORYIDE_HOST", raising=False)
    assert cli.resolve_bind() == ("127.0.0.1", 8000)


def test_installed_layout_never_asks_uvicorn_for_reload(monkeypatch, fake_server_config, capsys):
    """装进 site-packages 之后 reload 既没意义也会让 uvicorn 报错（reload 要导入字符串）。"""
    from backend import main as backend_main

    calls: list[tuple] = []
    monkeypatch.setattr(backend_main, "__file__", "/tmp/x/site-packages/backend/main.py")
    fake_server_config({"host": "127.0.0.1", "port": 8000, "reload": True})
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(backend_main, "_ui_index", lambda: Path("/tmp/index.html"))
    monkeypatch.setattr(backend_main, "_vendored_assets_ready", lambda: True)

    cli.main()

    assert len(calls) == 1, calls
    (args, kwargs) = calls[0]
    assert args == (backend_main.app,), "装的形态必须直接交 app 对象，不是导入字符串"
    assert "reload" not in kwargs and kwargs.get("host") == "127.0.0.1", kwargs
    assert kwargs.get("port") == 8000
    assert "WARNING" not in capsys.readouterr().out


def test_source_checkout_keeps_the_old_reload_behaviour(monkeypatch, fake_server_config):
    """仓库里 `python -m backend.cli` 还该保留 run.py 那套 --reload 行为（作者要求不丢命令行能力）。"""
    from backend import main as backend_main

    calls: list[tuple] = []
    monkeypatch.setattr(backend_main, "__file__", str(REPO_ROOT / "backend" / "main.py"))
    fake_server_config({"host": "127.0.0.1", "port": 8000, "reload": True})
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(backend_main, "_ui_index", lambda: Path("/tmp/index.html"))
    monkeypatch.setattr(backend_main, "_vendored_assets_ready", lambda: True)

    cli.main()

    (args, kwargs) = calls[0]
    assert args[0] == "backend.main:app" and kwargs.get("reload") is True


def test_missing_assets_are_reported_not_downloaded(monkeypatch, fake_server_config, capsys):
    """`scripts/` 不在 wheel 里，所以缺资源只能报；顺手钉住「不 subprocess、不联网」。"""
    from backend import main as backend_main

    def _boom(*a, **k):
        raise AssertionError("启动路径不许起子进程或下载东西")

    monkeypatch.setattr(subprocess, "call", _boom)
    monkeypatch.setattr(subprocess, "run", _boom)
    monkeypatch.setattr(backend_main, "__file__", "/tmp/x/site-packages/backend/main.py")
    fake_server_config({"host": "127.0.0.1", "port": 8000})
    monkeypatch.setattr(backend_main, "_ui_index", lambda: None)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)

    cli.main()

    out = capsys.readouterr().out
    assert "npm --prefix frontend run build" in out


def test_vendored_library_gap_gets_its_own_hint(monkeypatch, fake_server_config, capsys):
    from backend import main as backend_main

    monkeypatch.setattr(backend_main, "__file__", "/tmp/x/site-packages/backend/main.py")
    fake_server_config({"host": "127.0.0.1", "port": 8000})
    monkeypatch.setattr(backend_main, "_ui_index", lambda: Path("/tmp/index.html"))
    monkeypatch.setattr(backend_main, "_vendored_assets_ready", lambda: False)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)

    cli.main()

    assert "vendor_assets.py" in capsys.readouterr().out
