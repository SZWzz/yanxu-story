"""A1 判据：引擎只信任网关注入的身份，并拒绝伪造。

签名格式与 `yanxu-server` 的 `server/gateway.py#_injection_headers` 完全一致：
``HMAC-SHA256(secret, f"{user_id}\\n{ts}\\n{METHOD}\\n{path}")``，十六进制小写，
时间戳是整数 UTC 秒，``path`` 只含路径、不含查询串。
"""

from __future__ import annotations

import hashlib
import hmac
import time
from pathlib import Path

import pytest


def _snapshot(
    root: Path,
    *,
    trusted_proxy: str = "  trusted_proxy: true\n  proxy_secret: 'gateway-shared-secret'\n",
    extra_auth: str = "",
    password: str = "",
):
    from backend.bootstrap.config import load_config_snapshot

    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n  name: Proxy Test\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {root / 'vault'}\n  plugins_dir: {root / 'plugins'}\n"
        "authentication:\n"
        "  enabled: true\n"
        f"  password: '{password}'\n"
        "  api_key: ''\n"
        "  secret_key: 'test-secret-key-for-sessions'\n"
        f"{trusted_proxy}{extra_auth}"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    return load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={"STORYIDE_CONFIG_FILE": str(config_path)},
    )


def _signed(
    user_id: str,
    *,
    secret: str = "gateway-shared-secret",
    method: str = "GET",
    path: str = "/api/config",
    ts: int | None = None,
) -> dict[str, str]:
    stamp = str(int(time.time()) if ts is None else ts)
    message = f"{user_id}\n{stamp}\n{method}\n{path}".encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return {"X-Storyide-User": user_id, "X-Storyide-Ts": stamp, "X-Storyide-Sig": signature}


def _client(app, host: str = "127.0.0.1"):
    from fastapi.testclient import TestClient

    return TestClient(app, client=(host, 50000))


def test_a_correctly_signed_gateway_request_is_accepted(tmp_path):
    from backend import main

    app = main.create_app(_snapshot(tmp_path))
    with _client(app) as client:
        response = client.get("/api/config", headers=_signed("user-42"))

    assert response.status_code == 200


def test_a_forged_signature_is_rejected(tmp_path):
    from backend import main

    app = main.create_app(_snapshot(tmp_path))
    headers = _signed("user-42", secret="the-wrong-secret")
    with _client(app) as client:
        response = client.get("/api/config", headers=headers)

    assert response.status_code == 401


def test_a_stale_timestamp_is_rejected(tmp_path):
    """Replay 窗口只有一分钟，过期签名不能再用。"""

    from backend import main

    app = main.create_app(_snapshot(tmp_path))
    headers = _signed("user-42", ts=int(time.time()) - 120)
    with _client(app) as client:
        response = client.get("/api/config", headers=headers)

    assert response.status_code == 401


def test_the_signature_is_bound_to_method_and_path(tmp_path):
    from backend import main

    app = main.create_app(_snapshot(tmp_path))
    headers = _signed("user-42", method="POST", path="/api/config")
    with _client(app) as client:
        response = client.get("/api/config", headers=headers)

    assert response.status_code == 401


def test_identity_headers_are_ignored_until_the_proxy_is_enabled(tmp_path):
    from backend import main

    app = main.create_app(
        _snapshot(tmp_path, trusted_proxy="  trusted_proxy: false\n", password="correct-horse-battery")
    )
    headers = _signed("user-42")
    with _client(app) as client:
        response = client.get("/api/config", headers=headers)

    assert response.status_code == 401


def test_headers_from_a_non_loopback_source_are_ignored(tmp_path):
    """只有本机反代可以断言身份；来自网络的请求即使签名正确也不认。"""

    from backend import main

    app = main.create_app(_snapshot(tmp_path))
    with _client(app, host="203.0.113.9") as client:
        response = client.get("/api/config", headers=_signed("user-42"))

    assert response.status_code == 401


def test_health_stays_reachable_for_the_supervisor(tmp_path):
    from backend import main

    app = main.create_app(_snapshot(tmp_path))
    with _client(app) as client:
        response = client.get("/health")

    assert response.status_code == 200


def test_trusted_proxy_requires_a_secret_and_enabled_authentication(tmp_path):
    from backend.bootstrap.config import load_config_snapshot

    with pytest.raises(RuntimeError, match="proxy_secret"):
        _snapshot(tmp_path, trusted_proxy="  trusted_proxy: true\n  proxy_secret: ''\n")

    assert load_config_snapshot  # keep the import used for the explicit failure above


def test_the_engine_login_form_is_not_a_second_way_in(tmp_path):
    """网关模式下本地登录页不该再造一个永远无效的会话。"""

    from fastapi.testclient import TestClient

    from backend import main

    app = main.create_app(_snapshot(tmp_path, password="correct-horse-battery"))
    with _client(app) as client:
        page = client.get("/login", follow_redirects=False)
        attempt = client.post(
            "/login",
            data={"password": "correct-horse-battery"},
            headers={"Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )

    assert page.status_code == 303
    assert attempt.status_code == 403
    assert attempt.json()["code"] == "proxy_identity_only"


# ── 与真实网关的联调缺口（2026-11-30） ─────────────────────────────────────


def _signed_headers(method: str, path: str) -> dict[str, str]:
    return _signed("user-42", method=method, path=path)


def test_a_write_through_the_gateway_keeps_its_public_origin(tmp_path):
    """浏览器在网关的公开域名下 POST：Origin 不在引擎的 loopback 白名单里也必须放行。

    网关会剥掉客户端自带的 `X-Forwarded-*` 再用自己的值重写；peer 是 loopback 且身份头
    签名正确，所以 `proto://host` 是可核对的公开来源。
    """

    from fastapi.testclient import TestClient

    from backend import main

    app = main.create_app(_snapshot(tmp_path, password="correct-horse-battery"))
    headers = {
        **_signed_headers("POST", "/api/auth/logout-all"),
        "Origin": "https://story.example.com",
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "story.example.com",
    }
    with _client(app) as client:
        response = client.post("/api/auth/logout-all", headers=headers)

    assert response.status_code == 200, response.text


def test_a_forged_browser_origin_is_still_rejected_through_the_gateway(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    app = main.create_app(_snapshot(tmp_path, password="correct-horse-battery"))
    headers = {
        **_signed_headers("POST", "/api/auth/logout-all"),
        "Origin": "https://evil.example",
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "story.example.com",
    }
    with _client(app) as client:
        response = client.post("/api/auth/logout-all", headers=headers)

    assert response.status_code == 403


def test_forwarded_headers_do_not_widen_origins_without_the_gateway(tmp_path):
    """没开 trusted_proxy 时，X-Forwarded-* 不是可信来源。"""

    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(
        tmp_path,
        trusted_proxy="  trusted_proxy: false\n",
        password="correct-horse-battery",
    )
    app = main.create_app(snapshot)
    with _client(app) as client:
        login = client.post(
            "/login", data={"password": "correct-horse-battery"}, follow_redirects=False
        )
        assert login.status_code == 303
        response = client.post(
            "/api/auth/logout-all",
            headers={
                "Origin": "https://story.example.com",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "story.example.com",
            },
        )

    assert response.status_code == 403
