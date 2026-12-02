"""界面必须能说出「你看到的是旧行为」（P0-3 的用户可见那一半）。

`/health` 现在会报 `code.stale`（上一轮做的），但**作者不看 `/health`** ——
他看的是界面。于是「跑的是旧代码」这件事仍然只有运维知道。

这一文件守的是「界面说的 == 服务器算的」这一层：服务器说代码旧了，
界面就得说一句人话，而不是让作者对着一个行为不对的界面猜。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_config_reports_whether_the_running_code_is_stale(tmp_path, monkeypatch):
    """`/api/config` 要带上代码新鲜度 —— 界面读的是它，不是 `/health`。"""

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    payload = TestClient(main.app).get("/api/config").json()

    assert "codeStale" in payload, f"/api/config 没说代码新不新：{sorted(payload)}"
    assert isinstance(payload["codeStale"], bool)


def test_a_stale_process_is_visible_in_the_config_payload(tmp_path, monkeypatch):
    """旧进程时 `codeStale` 必须为真，且带一句人话。"""

    from fastapi.testclient import TestClient

    from backend import main
    from backend.http.routers import system as system_router

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(system_router, "describe_process_code", lambda started: {
        "digest": "0" * 64, "current_digest": "1" * 64, "started_at": started,
        "stale": True, "detail": "后端源码在进程启动之后改过。",
    })
    payload = TestClient(main.app).get("/api/config").json()

    assert payload["codeStale"] is True
    assert payload["codeStaleDetail"], "说了旧却没说为什么"


def test_a_fresh_process_reports_no_staleness(tmp_path, monkeypatch):
    """反方向看守：刚启动的进程不许被误报。"""

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    payload = TestClient(main.app).get("/api/config").json()

    assert payload["codeStale"] is False
    assert not payload.get("codeStaleDetail")


def test_the_frontend_type_declares_the_field():
    """前端类型必须声明它，否则 `tsc` 读不到、界面也就不会画。"""

    source = (ROOT / "frontend" / "src" / "services" / "config.ts").read_text(encoding="utf-8")
    assert "codeStale" in source, "前端 AppConfig 没声明 codeStale"


def test_the_shell_renders_a_visible_notice_when_the_code_is_stale():
    """界面要真的画出来 —— 一个只进类型不画面的字段等于没做。"""

    shell = (ROOT / "frontend" / "src" / "shell" / "AgentWorkspace.tsx").read_text(encoding="utf-8")
    assert "codeStale" in shell, "外壳没有读 codeStale"
    assert "code-stale-notice" in shell, "外壳没有渲染那条提示"
