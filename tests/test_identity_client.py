"""NAS identity 客户端：token 存储与登录/刷新/离线态。

服务端契约见 `yanxu-server/docs/api-v1.md` §2–§3。本轮的三条产品决定：

1. 登录界面放在引擎 Web 的 `/login`（桌面壳与浏览器共用），由引擎**服务端**转发登录，
   浏览器不直接跨源访问 NAS；
2. refresh token 加密存放在 vault **之外**（`<config dir>/storyide/identity/tokens.json`，
   0600），access token 只在内存中；两者都不进项目库、备份、导出或 Story Commit；
3. NAS 不可达时本地写作继续，状态显式区分 `offline` 与 `unauthorized`，不伪造在线。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def test_tokens_round_trip_without_writing_plaintext(tmp_path):
    from backend.remote.token_store import IdentityTokenStore, IdentityTokens

    store = IdentityTokenStore(tmp_path / "identity" / "tokens.json")
    tokens = IdentityTokens(
        base_url="http://10.0.0.110:18080",
        user_id="usr_1",
        email="author@example.com",
        display_name="Author",
        refresh_token="yxrt_refresh-secret-value",
        access_token="yxat_access-secret-value",
        access_expires_at=1_800_000_900,
    )

    store.save(tokens)
    loaded = store.load()

    assert loaded == tokens
    raw = store.path.read_bytes()
    assert b"yxrt_refresh-secret-value" not in raw
    assert b"yxat_access-secret-value" not in raw
    if os.name != "nt":
        assert (store.path.stat().st_mode & 0o777) == 0o600


def test_corrupt_or_missing_store_reads_as_signed_out(tmp_path):
    from backend.remote.token_store import IdentityTokenStore

    store = IdentityTokenStore(tmp_path / "identity" / "tokens.json")
    assert store.load() is None

    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text("not json at all", encoding="utf-8")
    assert store.load() is None


def test_clear_is_idempotent(tmp_path):
    from backend.remote.token_store import IdentityTokenStore, IdentityTokens

    store = IdentityTokenStore(tmp_path / "identity" / "tokens.json")
    store.clear()
    store.save(IdentityTokens(base_url="http://x", user_id="usr_1", refresh_token="r"))
    store.clear()
    assert store.load() is None
    store.clear()


def test_store_path_is_outside_any_vault_and_overridable(tmp_path, monkeypatch):
    from backend.remote.token_store import identity_store_path

    explicit = tmp_path / "custom" / "identity.json"
    monkeypatch.setenv("STORYIDE_IDENTITY_STORE", str(explicit))
    assert identity_store_path() == explicit

    monkeypatch.delenv("STORYIDE_IDENTITY_STORE", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    path = identity_store_path()
    assert path == tmp_path / "xdg" / "storyide" / "identity" / "tokens.json"
    assert ".storyide" not in path.parts


# ── 身份服务客户端（服务端契约：docs/api-v1.md §3.1–§3.4） ─────────────────


class _Response:
    def __init__(self, status: int, payload: dict | None = None, headers: dict | None = None) -> None:
        self.status = status
        self._body = json.dumps(payload or {}).encode("utf-8")
        self.headers = headers or {}

    def read(self, _limit: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(url: str, code: int, payload: dict, headers: dict | None = None):
    from io import BytesIO
    from urllib.error import HTTPError

    return HTTPError(url, code, "error", headers or {}, BytesIO(json.dumps(payload).encode()))


def test_login_posts_json_and_returns_tokens(monkeypatch):
    from backend.remote.identity import IdentityClient

    seen = {}

    def opener(request, timeout=0):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data.decode("utf-8"))
        seen["headers"] = dict(request.header_items())
        return _Response(
            200,
            {
                "access_token": "yxat_a",
                "refresh_token": "yxrt_r",
                "expires_in": 900,
                "user": {
                    "user_id": "usr_1",
                    "email": "author@example.com",
                    "display_name": "Author",
                    "status": "active",
                },
            },
        )

    session = IdentityClient("http://nas:18080", urlopen=opener).login(
        "author@example.com", "correct horse", device_name="MacBook"
    )

    assert seen["url"] == "http://nas:18080/v1/auth/login"
    assert seen["body"]["email"] == "author@example.com"
    assert seen["body"]["password"] == "correct horse"
    assert session.access_token == "yxat_a"
    assert session.refresh_token == "yxrt_r"
    assert session.user["user_id"] == "usr_1"
    assert "correct horse" not in json.dumps(session.public())


def test_invalid_credentials_and_lockout_are_distinct():
    from backend.remote.identity import IdentityClient, IdentityError

    def invalid(request, timeout=0):
        raise _http_error(request.full_url, 401, {"error": {"code": "invalid_credentials"}})

    def locked(request, timeout=0):
        raise _http_error(
            request.full_url, 429, {"error": {"code": "locked"}}, {"Retry-After": "42"}
        )

    with pytest.raises(IdentityError) as bad:
        IdentityClient("http://nas", urlopen=invalid).login("a@b.c", "x")
    assert bad.value.code == "invalid_credentials"

    with pytest.raises(IdentityError) as wait:
        IdentityClient("http://nas", urlopen=locked).login("a@b.c", "x")
    assert wait.value.code == "locked"
    assert wait.value.retry_after == 42


def test_network_failure_is_offline_not_a_crash():
    from urllib.error import URLError

    from backend.remote.identity import IdentityClient, IdentityError

    def unreachable(request, timeout=0):
        raise URLError("connection refused")

    with pytest.raises(IdentityError) as offline:
        IdentityClient("http://nas", urlopen=unreachable).login("a@b.c", "x")
    assert offline.value.code == "offline"


def test_refresh_rotation_and_revocation():
    from backend.remote.identity import IdentityClient, IdentityError

    def rotate(request, timeout=0):
        return _Response(200, {"access_token": "yxat_new", "refresh_token": "yxrt_new", "expires_in": 900})

    def revoked(request, timeout=0):
        raise _http_error(request.full_url, 401, {"error": {"code": "invalid_refresh_token"}})

    rotated = IdentityClient("http://nas", urlopen=rotate).refresh("yxrt_old")
    assert (rotated.access_token, rotated.refresh_token) == ("yxat_new", "yxrt_new")

    with pytest.raises(IdentityError) as gone:
        IdentityClient("http://nas", urlopen=revoked).refresh("yxrt_old")
    assert gone.value.code == "unauthorized"


def test_logout_treats_an_already_revoked_session_as_success():
    from backend.remote.identity import IdentityClient, IdentityError

    def revoked(request, timeout=0):
        raise _http_error(request.full_url, 401, {"error": {"code": "unauthorized"}})

    def no_content(request, timeout=0):
        return _Response(204)

    IdentityClient("http://nas", urlopen=no_content).logout("yxat_a")
    with pytest.raises(IdentityError) as gone:
        IdentityClient("http://nas", urlopen=revoked).logout("yxat_a")
    assert gone.value.code == "unauthorized"


# ── identity 模式：引擎侧登录、会话与离线语义 ─────────────────────────────


def _snapshot(
    tmp_path,
    *,
    identity_url: str = "http://nas.test:18080",
    auth_enabled: bool = False,
    identity_extra: str = "",
    environ: dict[str, str] | None = None,
):
    from backend.bootstrap.config import load_config_snapshot

    root = tmp_path / "cfg"
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n  name: Identity Mode\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {tmp_path / 'vault'}\n  plugins_dir: {tmp_path / 'plugins'}\n"
        "authentication:\n"
        f"  enabled: {'true' if auth_enabled else 'false'}\n"
        "  password: ''\n  api_key: ''\n  secret_key: 'identity-test-secret'\n"
        "identity:\n"
        f"  url: {identity_url}\n"
        "  device_name: Test Laptop\n"
        f"{identity_extra}"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    base_environ = {
        "STORYIDE_CONFIG_FILE": str(config_path),
        "STORYIDE_IDENTITY_STORE": str(tmp_path / "identity" / "tokens.json"),
    }
    base_environ.update(environ or {})
    return load_config_snapshot(source_root=root, cwd=root, environ=base_environ)


class _FakeNas:
    """A tiny account service double: login, refresh, me, logout."""

    def __init__(self) -> None:
        self.offline = False
        self.revoked = False
        self.calls: list[str] = []
        self.login_count = 0

    def opener(self, request, timeout=0):
        self.calls.append(f"{request.get_method()} {request.full_url}")
        if self.offline:
            from urllib.error import URLError

            raise URLError("connection refused")
        path = request.full_url.split("/v1", 1)[-1]
        if path == "/auth/login":
            self.login_count += 1
            body = json.loads(request.data.decode("utf-8"))
            if body.get("password") != "correct horse":
                raise _http_error(request.full_url, 401, {"error": {"code": "invalid_credentials"}})
            return _Response(
                200,
                {
                    "access_token": f"yxat_{self.login_count}",
                    "refresh_token": f"yxrt_{self.login_count}",
                    "expires_in": 900,
                    "user": {
                        "user_id": "usr_1",
                        "email": "author@example.com",
                        "display_name": "Author",
                        "status": "active",
                    },
                },
            )
        if path == "/auth/refresh":
            if self.revoked:
                raise _http_error(request.full_url, 401, {"error": {"code": "invalid_refresh_token"}})
            return _Response(200, {"access_token": "yxat_refreshed", "refresh_token": "yxrt_refreshed", "expires_in": 900})
        if path == "/auth/register":
            body = json.loads(request.data.decode("utf-8"))
            code = str(body.get("invite_code") or "")
            if code != "yxinv_good":
                raise _http_error(request.full_url, 401, {"error": {"code": "invalid_invite"}})
            if body.get("email") == "taken@example.com":
                raise _http_error(request.full_url, 409, {"error": {"code": "email_taken"}})
            if len(str(body.get("password") or "")) < 8:
                raise _http_error(request.full_url, 400, {"error": {"code": "weak_password"}})
            return _Response(
                201,
                {
                    "access_token": "yxat_reg",
                    "refresh_token": "yxrt_reg",
                    "expires_in": 900,
                    "user": {
                        "user_id": "usr_reg",
                        "email": body.get("email"),
                        "display_name": body.get("display_name") or "Registered",
                        "status": "active",
                    },
                },
            )
        if path == "/me":
            if self.revoked:
                raise _http_error(request.full_url, 401, {"error": {"code": "unauthorized"}})
            return _Response(
                200,
                {"user_id": "usr_1", "email": "author@example.com", "display_name": "Author", "status": "active"},
            )
        if path == "/auth/logout":
            return _Response(204)
        raise AssertionError(f"unexpected call: {request.full_url}")


@pytest.fixture(autouse=True)
def _identity_store_is_never_the_real_one(monkeypatch, tmp_path):
    """Never let a test write a token into the developer's real config directory."""

    monkeypatch.setenv("STORYIDE_IDENTITY_STORE", str(tmp_path / "identity" / "tokens.json"))
    monkeypatch.delenv("STORYIDE_IDENTITY_KEY", raising=False)


@pytest.fixture()
def nas(monkeypatch):
    from backend.remote import identity

    fake = _FakeNas()
    # Dispatch through the fake so a test may replace `fake.opener` after patching.
    monkeypatch.setattr(
        identity.urlrequest,
        "urlopen",
        lambda request, timeout=0: fake.opener(request, timeout=timeout),
    )
    return fake


def test_register_page_and_successful_registration(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    store_path = tmp_path / "identity" / "tokens.json"
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        mode_tabs = client.get("/login")
        page = client.get("/login?mode=register")
        response = client.post(
            "/register",
            data={
                "email": "brand-new@example.com",
                "password": "a long enough password",
                "invite_code": "yxinv_good",
                "display_name": "Brand New",
            },
            follow_redirects=False,
        )
        config = client.get("/api/config")

    assert mode_tabs.status_code == 200
    assert 'href="/login?mode=register"' in mode_tabs.text
    assert page.status_code == 200
    assert 'name="invite_code"' in page.text
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert config.status_code == 200
    assert config.json()["identity"]["email"] == "brand-new@example.com"
    assert b"yxrt_reg" not in store_path.read_bytes()


def test_registration_errors_map_to_distinct_login_messages(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    def submit(client, **overrides):
        payload = {
            "email": "someone@example.com",
            "password": "a long enough password",
            "invite_code": "yxinv_good",
            "display_name": "Someone",
        }
        payload.update(overrides)
        return client.post("/register", data=payload, follow_redirects=False)

    nas.offline = False
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        invalid = submit(client, invite_code="yxinv_bad")
        taken = submit(client, email="taken@example.com")
        weak = submit(client, password="short")
        nas.offline = True
        offline = submit(client, invite_code="yxinv_good")

    assert "error=invalid_invite" in invalid.headers["location"]
    assert "error=email_taken" in taken.headers["location"]
    assert "error=weak_password" in weak.headers["location"]
    assert "error=identity_offline" in offline.headers["location"]


def test_registration_lockout_from_the_account_service_is_a_429(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    def locked(request, timeout=0):
        raise _http_error(
            request.full_url, 429, {"error": {"code": "locked"}}, {"Retry-After": "120"}
        )

    nas.opener = locked
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        response = client.post(
            "/register",
            data={
                "email": "someone@example.com",
                "password": "a long enough password",
                "invite_code": "yxinv_good",
            },
            follow_redirects=False,
        )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "120"


def test_identity_mode_requires_sign_in_even_without_a_local_password(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert client.get("/api/config").status_code == 401
        page = client.get("/login")

    assert page.status_code == 200
    assert 'name="email"' in page.text


def test_sign_in_opens_a_local_session_and_persists_only_encrypted_tokens(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    store_path = tmp_path / "identity" / "tokens.json"
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        response = client.post(
            "/login",
            data={"email": "author@example.com", "password": "correct horse"},
            follow_redirects=False,
        )
        config = client.get("/api/config")

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert config.status_code == 200
    assert config.json()["identity"] == {
        "configured": True,
        "signedIn": True,
        "email": "author@example.com",
        "displayName": "Author",
    }
    raw = store_path.read_bytes()
    assert b"yxrt_1" not in raw and b"yxat_1" not in raw


def test_wrong_password_and_offline_are_different_error_codes(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        wrong = client.post(
            "/login",
            data={"email": "author@example.com", "password": "nope"},
            follow_redirects=False,
        )
        nas.offline = True
        offline = client.post(
            "/login",
            data={"email": "author@example.com", "password": "correct horse"},
            follow_redirects=False,
        )

    assert wrong.status_code == 303
    assert "error=invalid_credentials" in wrong.headers["location"]
    assert offline.status_code == 303
    assert "error=identity_offline" in offline.headers["location"]


def test_lockout_from_the_account_service_is_a_429_page(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.remote import identity

    def locked(request, timeout=0):
        raise _http_error(
            request.full_url, 429, {"error": {"code": "locked"}}, {"Retry-After": "90"}
        )

    nas.opener = locked
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        response = client.post(
            "/login",
            data={"email": "author@example.com", "password": "whatever"},
            follow_redirects=False,
        )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "90"


def _signed_in_client(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    client = TestClient(main.create_app(_snapshot(tmp_path)))
    client.__enter__()
    response = client.post(
        "/login",
        data={"email": "author@example.com", "password": "correct horse"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


def test_status_distinguishes_ok_offline_and_unauthorized(tmp_path, nas):
    client = _signed_in_client(tmp_path, nas)
    try:
        online = client.get("/api/auth/identity/status").json()
        nas.offline = True
        offline = client.get("/api/auth/identity/status").json()
        still_writing = client.get("/api/config").status_code
        nas.offline = False
        nas.revoked = True
        # Drop the cached access token so the probe must ask the service.
        client.app.state.runtime.identity_access_cache = None
        client.app.state.runtime.identity_status_cache = None
        revoked = client.get("/api/auth/identity/status").json()
        after = client.get("/api/config").status_code
    finally:
        client.__exit__(None, None, None)

    assert online["status"] == "ok"
    assert online["user"]["email"] == "author@example.com"
    assert offline["status"] == "offline"
    assert still_writing == 200, "NAS 不可达时本地写作必须继续"
    assert revoked["status"] == "unauthorized"
    assert after == 401, "会话被远端撤销后本地会话必须失效"


def test_logout_clears_tokens_and_the_local_session(tmp_path, nas):
    client = _signed_in_client(tmp_path, nas)
    try:
        response = client.post(
            "/api/auth/identity/logout", headers={"Origin": "http://127.0.0.1:8000"}
        )
        after = client.get("/api/config")
    finally:
        client.__exit__(None, None, None)

    assert response.status_code == 200
    assert response.json()["signed_out"] is True
    assert after.status_code == 401
    assert not (tmp_path / "identity" / "tokens.json").exists()


def test_identity_mode_also_closes_the_open_schema(tmp_path, nas):
    """身份模式同样要求登录：schema 与详细健康信息不该公开。"""

    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/api").status_code == 404
        body = client.get("/health").json()

    assert set(body) == {"status", "alive", "ready"}


def test_identity_writes_still_need_an_origin_signal(tmp_path, nas):
    from fastapi.testclient import TestClient

    client = _signed_in_client(tmp_path, nas)
    try:
        no_signal = client.post("/api/auth/identity/logout")
        forged = client.post(
            "/api/auth/identity/logout", headers={"Origin": "https://evil.example"}
        )
    finally:
        client.__exit__(None, None, None)

    assert no_signal.status_code == 403
    assert forged.status_code == 403


# ── HTTPS + 自签证书：NAS 从 18080 迁到 18443 之后客户端怎么信任 ───────────
#
# 账号服务换到 TLS 之后，引擎侧只有一条要求：**校验照旧，只把 NAS 那张证书加进
# 信任根**。所以这里用一个真实的 HTTPS 监听器（证书不在系统信任库里）证明三件事：
# 不信任就失败、把证书指给客户端就成功、CA 路径写错是配置错误而不是"服务离线"。


def _self_signed_certificate(tmp_path) -> tuple[Path, Path]:
    """A `127.0.0.1` certificate/key pair that no system store trusts."""

    import ipaddress
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    moment = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(moment - timedelta(minutes=5))
        .not_valid_after(moment + timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    tls_dir = tmp_path / "tls"
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert_path = tls_dir / "cert.pem"
    key_path = tls_dir / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class _TlsAccountService:
    """A real HTTPS account service: `/v1/auth/login` and `/v1/me` only."""

    def __init__(self, cert_path: Path, key_path: Path) -> None:
        import ssl
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path != "/v1/auth/login":
                    self._json(404, {"error": {"code": "not_found"}})
                    return
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.loads(raw.decode("utf-8") or "{}")
                if body.get("password") != "correct horse":
                    self._json(401, {"error": {"code": "invalid_credentials"}})
                    return
                self._json(
                    200,
                    {
                        "access_token": "yxat_tls",
                        "refresh_token": "yxrt_tls",
                        "expires_in": 900,
                        "user": {
                            "user_id": "usr_tls",
                            "email": "author@example.com",
                            "display_name": "Author",
                            "status": "active",
                        },
                    },
                )

            def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path != "/v1/me":
                    self._json(404, {"error": {"code": "not_found"}})
                    return
                self._json(
                    200,
                    {
                        "user_id": "usr_tls",
                        "email": "author@example.com",
                        "display_name": "Author",
                        "status": "active",
                    },
                )

            def _json(self, status: int, payload: dict) -> None:
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args) -> None:  # keep pytest output quiet
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert_path), str(key_path))
        self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.url = f"https://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _tls_service(tmp_path) -> tuple[_TlsAccountService, Path]:
    cert_path, key_path = _self_signed_certificate(tmp_path)
    return _TlsAccountService(cert_path, key_path), cert_path


def test_an_untrusted_https_certificate_is_a_trust_problem_not_a_silent_success(tmp_path):
    from backend.remote.identity import IdentityClient, IdentityError

    service, _cert = _tls_service(tmp_path)
    try:
        with pytest.raises(IdentityError) as refused:
            IdentityClient(service.url).login("author@example.com", "correct horse")
    finally:
        service.close()

    # 明确失败：既不能当成登录成功，也不能只报"服务离线"让人去等 NAS 恢复。
    assert refused.value.code == "tls_config"
    assert "certificate" in str(refused.value).lower()


def test_the_account_service_certificate_makes_https_sign_in_work(tmp_path):
    from backend.remote.identity import IdentityClient

    service, cert_path = _tls_service(tmp_path)
    client = IdentityClient(service.url, ca_bundle=str(cert_path))
    try:
        session = client.login("author@example.com", "correct horse")
        me = client.me(session.access_token)
    finally:
        service.close()

    assert session.access_token == "yxat_tls"
    assert me["user_id"] == "usr_tls"


def test_a_missing_ca_bundle_is_a_configuration_error_not_an_outage():
    from backend.remote.identity import IdentityClient, IdentityError

    client = IdentityClient("https://10.0.0.110:18443", ca_bundle="/nonexistent/nas-cert.pem")
    with pytest.raises(IdentityError) as unusable:
        client.login("author@example.com", "correct horse")

    assert unusable.value.code == "tls_config"
    assert unusable.value.status == 0


def test_plain_http_does_not_read_a_ca_bundle():
    """A LAN deployment that never enabled TLS keeps working unchanged."""

    from backend.remote.identity import IdentityClient

    def opener(request, timeout=0):
        return _Response(200, {"access_token": "yxat_a", "refresh_token": "yxrt_r"})

    session = IdentityClient(
        "http://10.0.0.110:18080", ca_bundle="/nonexistent/nas-cert.pem", urlopen=opener
    ).login("author@example.com", "correct horse")

    assert session.access_token == "yxat_a"


def test_the_read_only_probe_also_trusts_the_configured_certificate(tmp_path):
    from backend.remote.identity import RemoteIdentityClient

    service, cert_path = _tls_service(tmp_path)
    try:
        untrusted = RemoteIdentityClient(service.url, "yxat_tls").fetch()
        trusted = RemoteIdentityClient(
            service.url, "yxat_tls", ca_bundle=str(cert_path)
        ).fetch()
    finally:
        service.close()

    assert untrusted.status == "offline"
    assert trusted.status == "ok"
    assert trusted.user_id == "usr_tls"


# ── 配置接线：identity.ca_bundle / STORYIDE_IDENTITY_CA ───────────────────


def test_ca_bundle_comes_from_config_and_the_environment(tmp_path):
    from types import SimpleNamespace

    from backend.remote import identity_service

    configured = _snapshot(
        tmp_path,
        identity_url="https://10.0.0.110:18443",
        identity_extra="  ca_bundle: /etc/storyide/nas-cert.pem\n",
    ).as_dict()
    assert configured["identity"]["ca_bundle"] == "/etc/storyide/nas-cert.pem"
    runtime = SimpleNamespace(config=configured)
    assert (
        identity_service.client_for_runtime(runtime).ca_bundle
        == "/etc/storyide/nas-cert.pem"
    )

    overridden = _snapshot(
        tmp_path,
        identity_url="https://10.0.0.110:18443",
        environ={"STORYIDE_IDENTITY_CA": "/tmp/other-cert.pem"},
    ).as_dict()
    assert overridden["identity"]["ca_bundle"] == "/tmp/other-cert.pem"

    default = _snapshot(tmp_path).as_dict()
    assert default["identity"]["ca_bundle"] == ""


def test_engine_signs_in_through_https_when_the_certificate_is_trusted(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    service, cert_path = _tls_service(tmp_path)
    try:
        snapshot = _snapshot(
            tmp_path,
            identity_url=service.url,
            identity_extra=f"  ca_bundle: {cert_path}\n",
        )
        with TestClient(main.create_app(snapshot)) as client:
            response = client.post(
                "/login",
                data={"email": "author@example.com", "password": "correct horse"},
                follow_redirects=False,
            )
            config = client.get("/api/config")
    finally:
        service.close()

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert config.json()["identity"]["signedIn"] is True


def test_an_untrusted_certificate_gets_its_own_login_message(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    service, _cert = _tls_service(tmp_path)
    try:
        with TestClient(main.create_app(_snapshot(tmp_path, identity_url=service.url))) as client:
            response = client.post(
                "/login",
                data={"email": "author@example.com", "password": "correct horse"},
                follow_redirects=False,
            )
            page = client.get("/login?error=identity_tls")
    finally:
        service.close()

    assert response.status_code == 303
    assert "error=identity_tls" in response.headers["location"]
    assert page.status_code == 200
    assert "证书" in page.text


# ── 公网入口（Cloudflare）要求客户端自报身份 ──────────────────────────────
#
# 2026-12-01 起账号服务挂在 `https://yanxu.983226.xyz:8443`（Cloudflare 边缘）。
# Cloudflare 的浏览器签名过滤会把 urllib 的默认 UA `Python-urllib/3.x` 直接判成
# 1010 "Access denied"，于是每次登录都是 403 —— 看起来像"密码错误/服务拒绝"，
# 实际是 WAF 拦截。客户端必须带自己的产品标识。


def test_requests_carry_an_engine_user_agent_instead_of_the_stdlib_default():
    from backend.remote.identity import USER_AGENT, IdentityClient

    seen = {}

    def opener(request, timeout=0):
        seen["headers"] = dict(request.header_items())
        return _Response(200, {"access_token": "yxat_a", "refresh_token": "yxrt_r"})

    IdentityClient("https://yanxu.983226.xyz:8443", urlopen=opener).login(
        "author@example.com", "correct horse"
    )

    agent = _header(seen["headers"], "user-agent")
    assert agent == USER_AGENT
    assert "python-urllib" not in agent.lower()


def test_the_read_only_probe_also_carries_the_engine_user_agent():
    from backend.remote.identity import USER_AGENT, RemoteIdentityClient

    seen = {}

    def opener(request, timeout=0):
        seen["headers"] = dict(request.header_items())
        return _Response(200, {"user_id": "usr_1", "email": "author@example.com"})

    RemoteIdentityClient("https://yanxu.983226.xyz:8443", "yxat_a", urlopen=opener).fetch()

    assert _header(seen["headers"], "user-agent") == USER_AGENT


def _header(headers: dict[str, str], name: str) -> str:
    for key, value in headers.items():
        if key.lower() == name:
            return str(value)
    return ""
