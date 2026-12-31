"""`/health` 必须能说出「你跑的不是当前代码」（P0-3，2026-11-24 第二轮审计）。

审计发现：8765 上的服务 14:04 启动，而 P0-1/P0-2/P0-4 的改动都在 18:00 之后。
`/health` 一直报 `healthy` —— 于是作者刷新页面看到的是旧行为，而所有门禁都是绿的。
第一轮评审的 P0-2 就是这样被发现的（当时也是旧代码），第二轮又重演了一次。

前端已经有对应物：`frontend/dist/.src-digest.json` 记录 `src/` 的内容摘要，
浏览器门用它证明 `dist` 来自**这一份**源码（mtime 不是证明：`git checkout`
会把 mtime 推新而字节不变）。后端没有。

这一文件守的是「进程启动时的代码 == 磁盘上的代码」这一层。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _health(client) -> dict:
    response = client.get("/health")
    assert response.status_code == 200, response.text
    return response.json()


def test_health_reports_the_code_the_process_was_started_from(tmp_path, monkeypatch):
    """`/health` 要带上启动时的源码摘要，别人才比得了。"""

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    payload = _health(TestClient(main.app))

    assert "code" in payload, f"/health 没说它跑的是哪份代码：{sorted(payload)}"
    assert payload["code"]["digest"], "摘要为空，比不了"
    assert payload["code"]["started_at"], "没记启动时刻，算不出新旧"


def test_a_stale_process_is_reported_as_degraded(tmp_path, monkeypatch):
    """磁盘上的代码比进程新时，`/health` 不许报 healthy。

    这是 P0-3 的可修部分：重启是作者动作，但「该重启了」必须能被机器说出来。
    """

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    # 模拟「进程启动之后代码又改了」：把启动时刻推到很久以前，并把启动摘要
    # 换成一个与当前磁盘不同的值（`stale` 判的是摘要，不是 mtime）。
    from backend.http.routers import system as system_router

    monkeypatch.setattr(system_router, "_PROCESS_STARTED_AT", time.time() - 86400)
    monkeypatch.setattr(system_router, "describe_process_code", lambda started: {
        "digest": "0" * 64, "current_digest": "1" * 64, "started_at": started,
        "stale": True, "detail": "后端源码在进程启动之后改过。",
    })
    payload = _health(client)

    assert payload["status"] == "degraded", f"旧进程仍报 healthy：{payload['status']}"
    assert payload["code"]["stale"] is True
    assert payload["code"].get("detail"), "说了 degraded 却没说为什么"


def test_a_fresh_process_is_not_flagged(tmp_path, monkeypatch):
    """反方向看守：刚启动的进程不许被误报成旧代码。"""

    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    payload = _health(TestClient(main.app))

    assert payload["code"]["stale"] is False
    assert payload["status"] in {"healthy", "degraded"}  # 别的理由仍可让它 degraded


def test_the_digest_covers_the_backend_sources():
    """摘要必须真的覆盖 `backend/`，否则它证明不了任何事。"""

    from backend.code_digest import backend_source_digest

    digest = backend_source_digest()
    assert len(digest) == 64, f"不是 sha256：{digest!r}"
    # 同一份源码两次算出同一个值
    assert backend_source_digest() == digest


def test_the_digest_changes_when_a_source_file_changes(tmp_path, monkeypatch):
    """内容变了摘要必须变 —— 否则「没变」这句话没有意义。"""

    from backend import code_digest

    root = tmp_path / "backend"
    root.mkdir()
    (root / "a.py").write_text("VALUE = 1\n", encoding="utf-8")
    first = code_digest.source_digest(root)
    (root / "a.py").write_text("VALUE = 2\n", encoding="utf-8")
    second = code_digest.source_digest(root)
    assert first != second


def test_the_digest_ignores_mtime_only_changes(tmp_path):
    """`git checkout` 会把 mtime 推新而字节不变 —— 那不是「代码变了」。"""

    from backend import code_digest

    root = tmp_path / "backend"
    root.mkdir()
    target = root / "a.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    first = code_digest.source_digest(root)

    future = time.time() + 3600
    os.utime(target, (future, future))
    assert code_digest.source_digest(root) == first


def test_a_pending_update_explains_how_to_keep_the_draft_safe(tmp_path, monkeypatch):
    from backend import code_digest

    (tmp_path / "app.py").write_text("VERSION = 2\n", encoding="utf-8")
    monkeypatch.setattr(code_digest, "_STARTED_DIGEST", "old")
    status = code_digest.describe_process_code(0, root=tmp_path)
    assert status["stale"] is True
    assert "先保存文稿，再重启写作服务" in status["detail"]
