"""方案 A 安全加固的判据（A0-1…A0-6）。

这些用例量的是**部署安全性**，不是业务行为：它们必须能在临时 vault 上独立成立，
不碰作者真实的 `data/`，也不依赖运行中的服务。
"""

from __future__ import annotations

from pathlib import Path

import pytest


def _snapshot(
    root: Path,
    *,
    host: str = "127.0.0.1",
    auth: str | None = None,
    environ: dict[str, str] | None = None,
):
    """Build one isolated runtime snapshot without importing the app."""

    from backend.bootstrap.config import load_config_snapshot

    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    auth_block = auth if auth is not None else "  enabled: false\n  password: ''\n  api_key: ''\n  secret_key: ''\n"
    config_path.write_text(
        "app:\n  name: Auth Hardening\n"
        f"server:\n  host: {host}\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {root / 'vault'}\n  plugins_dir: {root / 'plugins'}\n"
        f"authentication:\n{auth_block}"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    return load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={"STORYIDE_CONFIG_FILE": str(config_path), **(environ or {})},
    )


AUTH_ON = (
    "  enabled: true\n"
    "  password: 'correct-horse-battery'\n"
    "  api_key: ''\n"
    "  secret_key: 'test-secret-key-for-sessions'\n"
)


# ── A0-1：Cookie 的 Secure 与 SameSite ──────────────────────────────────────


def test_cookie_secure_auto_follows_the_bind_host():
    """loopback 用明文 HTTP 也要能登录；非 loopback 必须强制 Secure。"""

    from backend.bootstrap.config import resolve_cookie_secure

    assert resolve_cookie_secure({"host": "127.0.0.1"}, {"cookie_secure": "auto"}) is False
    assert resolve_cookie_secure({"host": "localhost"}, {"cookie_secure": "auto"}) is False
    assert resolve_cookie_secure({"host": "::1"}, {"cookie_secure": "auto"}) is False
    assert resolve_cookie_secure({"host": "0.0.0.0"}, {"cookie_secure": "auto"}) is True
    assert resolve_cookie_secure({"host": "10.0.0.5"}, {"cookie_secure": "auto"}) is True


def test_cookie_secure_accepts_explicit_booleans_and_strings():
    from backend.bootstrap.config import resolve_cookie_secure

    assert resolve_cookie_secure({"host": "127.0.0.1"}, {"cookie_secure": True}) is True
    assert resolve_cookie_secure({"host": "0.0.0.0"}, {"cookie_secure": "false"}) is False
    # 未配置时按 auto 处理：公开绑定必须 Secure，否则等于把会话明文发出去。
    assert resolve_cookie_secure({"host": "0.0.0.0"}, {}) is True


def test_non_loopback_with_cookie_secure_false_refuses_to_start(tmp_path):
    from backend.bootstrap.config import load_config_snapshot

    with pytest.raises(RuntimeError, match="cookie_secure"):
        _snapshot(
            tmp_path,
            host="0.0.0.0",
            auth=AUTH_ON + "  cookie_secure: false\n",
        )


def test_login_cookie_is_secure_when_configured(tmp_path):
    """显式开启时，登录响应的 Set-Cookie 必须带 Secure。"""

    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path, auth=AUTH_ON + "  cookie_secure: true\n")
    app = main.create_app(snapshot)
    with TestClient(app) as client:
        response = client.post(
            "/login",
            data={"password": "correct-horse-battery"},
            follow_redirects=False,
        )

    assert response.status_code == 303
    cookie = response.headers.get("set-cookie", "")
    assert "session=" in cookie
    assert "secure" in cookie.lower()


# ── A0-2 / A0-4 / A0-5：登录冷却、会话撤销、登录审计 ──────────────────────


def _login_app(tmp_path, *, extra_auth: str = ""):
    """An app whose authentication is on and whose clock the test can move."""

    from backend import main

    return main.create_app(_snapshot(tmp_path, auth=AUTH_ON + extra_auth))


class _Clock:
    def __init__(self, start: int = 1_800_000_000) -> None:
        self.value = start

    def __call__(self) -> int:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += seconds


def test_repeated_wrong_passwords_lock_the_author_out(tmp_path, monkeypatch):
    """第 6 次错误密码必须被冷却挡住，而不是继续 303 让人无限试。"""

    from backend.auth import store as auth_store

    clock = _Clock()
    monkeypatch.setattr(auth_store, "now_epoch", clock)
    from fastapi.testclient import TestClient

    app = _login_app(tmp_path)
    with TestClient(app) as client:
        codes = [
            client.post("/login", data={"password": "wrong"}, follow_redirects=False).status_code
            for _ in range(5)
        ]
        locked = client.post("/login", data={"password": "wrong"}, follow_redirects=False)
        correct_while_locked = client.post(
            "/login", data={"password": "correct-horse-battery"}, follow_redirects=False
        )
        clock.advance(301)
        recovered = client.post(
            "/login", data={"password": "correct-horse-battery"}, follow_redirects=False
        )

    assert codes == [303] * 5
    assert locked.status_code == 429
    assert correct_while_locked.status_code == 429, "冷却期内正确密码也必须被拒"
    assert int(correct_while_locked.headers.get("retry-after", "0")) > 0
    assert recovered.status_code == 303


def test_throttle_counters_are_independent_per_identity(tmp_path):
    """不同身份（不同引擎进程里的用户）各自计数，互不牵连。"""

    from backend.auth.store import AuthStore

    store = AuthStore(tmp_path / "vault")
    now = 1_800_000_000
    store.record_failure(["ip:203.0.113.9"], now, max_attempts=3, lockout_seconds=300)
    store.record_failure(["ip:203.0.113.9"], now, max_attempts=3, lockout_seconds=300)
    store.record_failure(["ip:203.0.113.9"], now, max_attempts=3, lockout_seconds=300)

    allowed_a, retry_a = store.attempt_allowed(["ip:203.0.113.9"], now + 1)
    allowed_b, retry_b = store.attempt_allowed(["ip:198.51.100.4"], now + 1)

    assert (allowed_a, retry_a) == (False, 299)
    assert (allowed_b, retry_b) == (True, 0)


def test_login_is_audited_without_ever_storing_the_password(tmp_path, monkeypatch):
    from backend.auth import store as auth_store

    clock = _Clock()
    monkeypatch.setattr(auth_store, "now_epoch", clock)
    from fastapi.testclient import TestClient

    probe = "probe-password-must-not-be-stored"
    app = _login_app(tmp_path)
    with TestClient(app) as client:
        client.post("/login", data={"password": probe}, follow_redirects=False)
        login = client.post(
            "/login", data={"password": "correct-horse-battery"}, follow_redirects=False
        )
        assert login.status_code == 303
        audit = client.get("/api/auth/audit", params={"limit": 10})

    assert audit.status_code == 200
    events = audit.json()["events"]
    outcomes = [(item["event"], item["outcome"]) for item in events]
    assert ("login", "ok") in outcomes
    assert ("login", "bad_password") in outcomes

    raw = (tmp_path / "vault" / ".storyide" / "auth.sqlite3").read_bytes()
    assert probe.encode() not in raw, "审计/会话库里不得出现密码原文"


def test_revocable_sessions_end_immediately(tmp_path, monkeypatch):
    """改密与 logout-all 都必须让旧 cookie 的下一个请求 401。"""

    from backend.auth import store as auth_store

    clock = _Clock()
    monkeypatch.setattr(auth_store, "now_epoch", clock)
    from fastapi.testclient import TestClient

    app = _login_app(tmp_path)
    with TestClient(app) as client:
        client.post("/login", data={"password": "correct-horse-battery"}, follow_redirects=False)
        assert client.get("/api/config").status_code == 200

        revoked = client.post(
            "/api/auth/logout-all", headers={"Origin": "http://127.0.0.1:8000"}
        )
        after = client.get("/api/config")

    assert revoked.status_code == 200
    assert revoked.json()["revoked"] >= 1
    assert after.status_code == 401


def test_password_rotation_invalidates_existing_sessions(tmp_path, monkeypatch):
    import bcrypt
    from backend.auth import store as auth_store

    clock = _Clock()
    monkeypatch.setattr(auth_store, "now_epoch", clock)
    from fastapi.testclient import TestClient

    app = _login_app(tmp_path)
    with TestClient(app) as client:
        client.post("/login", data={"password": "correct-horse-battery"}, follow_redirects=False)
        assert client.get("/api/config").status_code == 200

        rotated = bcrypt.hashpw(b"a-brand-new-password", bcrypt.gensalt()).decode()
        app.state.runtime.config["authentication"]["password_hash"] = rotated

        assert client.get("/api/config").status_code == 401


# ── A0-3：CSRF 来源校验 ────────────────────────────────────────────────────


def _logged_in(tmp_path, *, extra_auth: str = ""):
    from fastapi.testclient import TestClient

    app = _login_app(tmp_path, extra_auth=extra_auth)
    client = TestClient(app)
    client.__enter__()
    response = client.post("/login", data={"password": "correct-horse-battery"}, follow_redirects=False)
    assert response.status_code == 303
    return client


def test_cross_site_post_with_a_session_cookie_is_rejected(tmp_path):
    client = _logged_in(tmp_path)
    try:
        response = client.post(
            "/api/auth/logout-all",
            headers={"Origin": "https://evil.example"},
        )
    finally:
        client.__exit__(None, None, None)

    assert response.status_code == 403
    assert response.json()["code"] == "csrf_origin_rejected"


def test_same_origin_post_is_allowed(tmp_path):
    client = _logged_in(tmp_path)
    try:
        response = client.post(
            "/api/auth/logout-all",
            headers={"Origin": "http://127.0.0.1:8000"},
        )
    finally:
        client.__exit__(None, None, None)

    assert response.status_code == 200


def test_cookie_post_without_any_origin_signal_needs_the_csrf_header(tmp_path):
    """没有 Origin / Referer / Sec-Fetch 的浏览器式请求不能凭 cookie 直接写。"""

    client = _logged_in(tmp_path)
    try:
        blocked = client.post("/api/auth/logout-all")
        allowed = client.post(
            "/api/auth/logout-all",
            headers={"Sec-Fetch-Site": "same-origin"},
        )
    finally:
        client.__exit__(None, None, None)

    assert blocked.status_code == 403
    assert allowed.status_code == 200


def test_new_share_and_import_writes_accept_same_origin_and_reject_cross_site(tmp_path):
    """The new direct-fetch dialogs (share link, manuscript import) must keep the
    same CSRF boundary as the rest of the cookie-authenticated UI."""

    client = _logged_in(tmp_path)
    try:
        vault = tmp_path / "vault"
        (vault / "note.md").write_text("# 标题\n\n正文\n", encoding="utf-8")
        allowed = client.post(
            "/api/share/note.md?project_id=default",
            json={"theme": "light"},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        blocked = client.post(
            "/api/share/note.md?project_id=default",
            json={"theme": "light"},
            headers={"Origin": "https://evil.example"},
        )
        allowed_import = client.post(
            "/api/notes/import/preview?project_id=default",
            files={"file": ("novel.txt", "第一章 雨夜\n正文\n".encode("utf-8"), "text/plain")},
            data={"split_mode": "auto"},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        blocked_import = client.post(
            "/api/notes/import/preview?project_id=default",
            files={"file": ("novel.txt", "第一章 雨夜\n正文\n".encode("utf-8"), "text/plain")},
            data={"split_mode": "auto"},
            headers={"Origin": "https://evil.example"},
        )
    finally:
        client.__exit__(None, None, None)

    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["success"] is True
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "csrf_origin_rejected"
    assert allowed_import.status_code == 200, allowed_import.text
    assert allowed_import.json()["items"], allowed_import.text
    assert blocked_import.status_code == 403
    assert blocked_import.json()["code"] == "csrf_origin_rejected"


def test_api_key_writes_are_not_treated_as_browser_sessions(tmp_path):
    """MCP 之类的非浏览器客户端不带 Origin，也不该被 CSRF 规则误伤。"""

    from fastapi.testclient import TestClient

    snapshot = _snapshot(
        tmp_path,
        auth="  enabled: true\n  password: ''\n  api_key: 'machine-key'\n"
        "  secret_key: 'test-secret-key-for-sessions'\n",
    )
    from backend import main

    with TestClient(main.create_app(snapshot)) as client:
        response = client.post("/api/auth/logout-all", headers={"X-API-Key": "machine-key"})

    assert response.status_code == 200


def test_get_requests_are_unaffected_by_csrf_rules(tmp_path):
    client = _logged_in(tmp_path)
    try:
        response = client.get("/api/config", headers={"Origin": "https://evil.example"})
    finally:
        client.__exit__(None, None, None)

    assert response.status_code == 200


# ── A0-6：收敛未鉴权的暴露面 ──────────────────────────────────────────────


def test_openapi_and_swagger_are_closed_when_authentication_is_on(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path, auth=AUTH_ON))) as client:
        schema = client.get("/openapi.json")
        swagger = client.get("/api")

    assert schema.status_code == 404
    assert swagger.status_code == 404


def test_openapi_stays_available_when_authentication_is_off(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert client.get("/openapi.json").status_code == 200


def test_health_reports_only_liveness_when_authentication_is_on(tmp_path):
    """版本、构建指纹与备份年龄不该对未鉴权者公开。"""

    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path, auth=AUTH_ON))) as client:
        body = client.get("/health").json()
        ready = client.get("/health/ready").json()

    assert set(body) == {"status", "alive", "ready"}
    assert set(ready) <= {"status", "alive", "ready"}


def test_config_publishes_a_csrf_token_for_cookie_clients(tmp_path):
    client = _logged_in(tmp_path)
    try:
        config = client.get("/api/config").json()
        token = config.get("csrfToken")
        accepted = client.post("/api/auth/logout-all", headers={"X-Storyide-CSRF": token})
    finally:
        client.__exit__(None, None, None)

    assert isinstance(token, str) and len(token) >= 32
    assert accepted.status_code == 200


# ── A3：远程身份客户端（离线态必须显式） ──────────────────────────────────


class _FakeResponse:
    def __init__(self, status: int, payload: bytes) -> None:
        self.status = status
        self._payload = payload

    def read(self, _limit: int = -1) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_remote_identity_reports_ok_without_leaking_the_token():
    from backend.remote.identity import RemoteIdentityClient

    captured = {}

    def opener(request, timeout=0):
        captured["url"] = request.full_url
        captured["auth"] = request.headers.get("Authorization")
        return _FakeResponse(200, b'{"user_id":"u-1","display_name":"A"}')

    identity = RemoteIdentityClient("https://accounts.example", "secret-token", urlopen=opener).fetch()

    assert identity.status == "ok"
    assert identity.user_id == "u-1"
    assert captured["url"] == "https://accounts.example/v1/me"
    assert captured["auth"] == "Bearer secret-token"
    assert "secret-token" not in str(identity.public())


def test_remote_identity_distinguishes_offline_from_unauthorized():
    from urllib.error import HTTPError, URLError

    from backend.remote.identity import RemoteIdentityClient

    def unauthorized(request, timeout=0):
        raise HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    def unreachable(request, timeout=0):
        raise URLError("connection refused")

    assert RemoteIdentityClient("https://a.example", "t", urlopen=unauthorized).fetch().status == "unauthorized"
    offline = RemoteIdentityClient("https://a.example", "t", urlopen=unreachable).fetch()
    assert offline.status == "offline"
    assert "token" not in offline.public()


def test_remote_identity_is_not_configured_by_default(monkeypatch):
    from backend.remote.identity import current_identity

    monkeypatch.delenv("STORYIDE_IDENTITY_URL", raising=False)
    monkeypatch.delenv("STORYIDE_IDENTITY_TOKEN", raising=False)

    identity = current_identity({})

    assert identity.status == "not_configured"


def test_remote_identity_route_is_served_and_says_not_configured(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    for name in ("STORYIDE_IDENTITY_URL", "STORYIDE_IDENTITY_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        response = client.get("/api/auth/remote-identity")

    assert response.status_code == 200
    assert response.json()["status"] == "not_configured"
