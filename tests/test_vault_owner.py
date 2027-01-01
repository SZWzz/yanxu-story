"""vault 与账号绑定：第一个登录的账号认领 vault，别的账号被明确拒绝。

设计见 `docs/superpowers/plans/2026-12-01-account-workspace-and-settings.md` §4。
三条产品决定：

1. 所有权记在 vault 的 `schema_meta` 里，**随 vault 走**（备份恢复、拷贝都能被检出）；
2. 异账号登录是 `403 vault_owned_by_another_account`，不是"密码错"；
3. 改绑只能在本机用 CLI，不能通过 HTTP。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest


# ── 测试装置 ─────────────────────────────────────────────────────────────


def _snapshot(
    tmp_path,
    *,
    identity_url: str = "http://nas.test:18080",
    vault: str = "vault",
    trusted_proxy: bool = False,
    auth_enabled: bool = False,
):
    from backend.bootstrap.config import load_config_snapshot

    root = tmp_path / "cfg"
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    proxy = (
        "  trusted_proxy: true\n  proxy_secret: 'vault-owner-proxy-secret'\n"
        if trusted_proxy
        else "  trusted_proxy: false\n  proxy_secret: ''\n"
    )
    config_path.write_text(
        "app:\n  name: Vault Owner\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {tmp_path / vault}\n  plugins_dir: {tmp_path / 'plugins'}\n"
        "authentication:\n"
        f"  enabled: {'true' if (auth_enabled or trusted_proxy) else 'false'}\n"
        "  password: ''\n  api_key: ''\n  secret_key: 'vault-owner-secret'\n"
        f"{proxy}"
        "identity:\n"
        f"  url: {identity_url}\n"
        "  device_name: Test\n"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    return load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={
            "STORYIDE_CONFIG_FILE": str(config_path),
            "STORYIDE_IDENTITY_STORE": str(tmp_path / "identity" / "tokens.json"),
        },
    )


class _Response:
    def __init__(self, status: int, payload: dict | None = None) -> None:
        self.status = status
        self._body = json.dumps(payload or {}).encode("utf-8")
        self.headers: dict[str, str] = {}

    def read(self, _limit: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeNas:
    """Signs in any email as ``usr_<local-part>``."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def opener(self, request, timeout=0):
        url = request.full_url
        self.calls.append(url)
        if url.endswith("/v1/auth/login"):
            email = json.loads(request.data.decode("utf-8"))["email"]
            account = email.split("@")[0]
            return _Response(
                200,
                {
                    "access_token": f"yxat_{account}",
                    "refresh_token": f"yxrt_{account}",
                    "expires_in": 900,
                    "user": {
                        "user_id": f"usr_{account}",
                        "email": email,
                        "display_name": account.title(),
                        "status": "active",
                    },
                },
            )
        if url.endswith("/v1/me"):
            token = str(request.get_header("Authorization", "")).replace("Bearer ", "")
            account = token.replace("yxat_", "")
            return _Response(
                200,
                {
                    "user_id": f"usr_{account}",
                    "email": f"{account}@example.com",
                    "display_name": account.title(),
                    "status": "active",
                },
            )
        return _Response(404, {"error": {"code": "not_found"}})


@pytest.fixture()
def nas(monkeypatch):
    from backend.remote import identity

    fake = _FakeNas()
    monkeypatch.setattr(identity.urlrequest, "urlopen", fake.opener)
    return fake


@pytest.fixture(autouse=True)
def _never_the_real_config_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("STORYIDE_IDENTITY_STORE", str(tmp_path / "identity" / "tokens.json"))
    monkeypatch.delenv("STORYIDE_IDENTITY_KEY", raising=False)


def _schema_meta(vault: Path) -> dict[str, str]:
    connection = sqlite3.connect(vault / ".storyide" / "story.sqlite3")
    try:
        return dict(connection.execute("SELECT key, value FROM schema_meta").fetchall())
    finally:
        connection.close()


def _audit(vault: Path) -> list[tuple[str, str, str]]:
    connection = sqlite3.connect(vault / ".storyide" / "auth.sqlite3")
    try:
        return [
            (str(row[0]), str(row[1]), str(row[2]))
            for row in connection.execute("SELECT event, outcome, detail FROM auth_audit ORDER BY id")
        ]
    finally:
        connection.close()


def _session_count(vault: Path) -> int:
    connection = sqlite3.connect(vault / ".storyide" / "auth.sqlite3")
    try:
        return int(connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0])
    finally:
        connection.close()


def _sign_in(client, email: str):
    return client.post(
        "/login", data={"email": email, "password": "whatever"}, follow_redirects=False
    )


# ── 认领与拒绝 ───────────────────────────────────────────────────────────


def test_the_first_sign_in_binds_the_vault_to_the_account(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path)
    with TestClient(main.create_app(snapshot)) as client:
        response = _sign_in(client, "alice@example.com")

    vault = tmp_path / "vault"
    meta = _schema_meta(vault)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert meta["vault_owner_user_id"] == "usr_alice"
    assert meta["vault_owner_account"] == "http://nas.test:18080"
    assert meta["vault_owner_source"] == "first_sign_in"
    assert meta["vault_owner_bound_at"].endswith("+00:00")
    assert ("vault_bind", "ok", "account=usr_alice") in _audit(vault)


def test_a_second_account_cannot_open_a_claimed_vault(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path)
    store = tmp_path / "identity" / "tokens.json"
    with TestClient(main.create_app(snapshot)) as client:
        assert _sign_in(client, "alice@example.com").status_code == 303
        tokens_after_alice = store.read_bytes()
        sessions_after_alice = _session_count(tmp_path / "vault")
        owner_session = dict(client.cookies)

        client.cookies.clear()
        refused = _sign_in(client, "bob@example.com")
        # 被拒绝之后也不能把 alice 的会话顶掉
        assert client.get("/api/config").status_code == 401
        client.cookies.update(owner_session)
        still_owner = client.get("/api/config").status_code

    vault = tmp_path / "vault"
    assert refused.status_code == 303
    assert "error=vault_owned_by_another_account" in refused.headers["location"]
    assert store.read_bytes() == tokens_after_alice, "被拒绝的账号不能改写 token 存储"
    assert _session_count(vault) == sessions_after_alice, "被拒绝的账号不能新建本地会话"
    assert _schema_meta(vault)["vault_owner_user_id"] == "usr_alice"
    assert (
        "login",
        "refused",
        "vault_owner_mismatch:current=usr_bob,owner=usr_alice",
    ) in _audit(vault)
    assert still_owner == 200


def test_the_owner_can_sign_in_again_after_a_restart(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path)
    with TestClient(main.create_app(snapshot)) as client:
        assert _sign_in(client, "alice@example.com").status_code == 303
    with TestClient(main.create_app(snapshot)) as client:
        owner = _sign_in(client, "alice@example.com")
        client.cookies.clear()
        other = _sign_in(client, "bob@example.com")

    vault = tmp_path / "vault"
    assert owner.status_code == 303
    assert owner.headers["location"] == "/"
    assert "error=vault_owned_by_another_account" in other.headers["location"]
    assert _schema_meta(vault)["vault_owner_source"] == "first_sign_in", "辨认过程不能重写来源"


def test_a_copied_vault_refuses_the_new_account(tmp_path, nas):
    """备份恢复到另一个账号的目录：登录即拒，不是"看起来能用"。"""

    import shutil

    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path, vault="alice-vault")
    with TestClient(main.create_app(snapshot)) as client:
        assert _sign_in(client, "alice@example.com").status_code == 303

    shutil.copytree(tmp_path / "alice-vault", tmp_path / "bob-vault")
    other = _snapshot(tmp_path, vault="bob-vault")
    with TestClient(main.create_app(other)) as client:
        refused = _sign_in(client, "bob@example.com")

    assert "error=vault_owned_by_another_account" in refused.headers["location"]


@pytest.mark.parametrize("identity_url", [""])
def test_local_password_mode_never_checks_the_marker(tmp_path, identity_url):
    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path, identity_url=identity_url)
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)

    # 手工写一个"属于别人"的标记：没有账号服务时它不该影响本地使用
    from backend.vault_owner import OWNER_USER_KEY, bind_owner_in_vault

    bind_owner_in_vault(vault, user_id="usr_someone-else", account="", source="test")

    with TestClient(main.create_app(snapshot)) as client:
        config = client.get("/api/config")

    assert config.status_code == 200
    assert _schema_meta(vault)[OWNER_USER_KEY] == "usr_someone-else"


def test_trusted_proxy_identity_is_checked_against_the_owner(tmp_path):
    """网关注入的身份也要过所有权这一关；别人的 id 不能读写这个 vault 的数据。"""

    import hashlib
    import hmac
    import time

    from fastapi.testclient import TestClient

    from backend import main
    from backend.vault_owner import bind_owner_in_vault

    snapshot = _snapshot(tmp_path, trusted_proxy=True)
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    from backend.story_state import StoryStateStore

    StoryStateStore(vault)  # 建库，让标记写得进去
    bind_owner_in_vault(vault, user_id="usr_alice", account="", source="test")

    secret = "vault-owner-proxy-secret"

    def signed(user_id: str) -> dict[str, str]:
        stamp = str(int(time.time()))
        message = f"{user_id}\n{stamp}\nGET\n/api/config".encode("utf-8")
        return {
            "X-Storyide-User": user_id,
            "X-Storyide-Ts": stamp,
            "X-Storyide-Sig": hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest(),
        }

    app = main.create_app(snapshot)
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        owner = client.get("/api/config", headers=signed("usr_alice"))
        intruder = client.get("/api/config", headers=signed("usr_bob"))

    assert owner.status_code == 200
    assert intruder.status_code == 403
    assert intruder.json()["detail"]["code"] == "vault_owned_by_another_account"


# ── 本机改绑 ─────────────────────────────────────────────────────────────


def test_rebinding_is_an_explicit_local_command(tmp_path):
    from backend.vault_owner import (
        VaultOwnerError,
        bind_owner_in_vault,
        read_owner_in_vault,
        rebind_owner_in_vault,
    )

    vault = tmp_path / "vault"
    from backend.story_state import StoryStateStore

    StoryStateStore(vault)
    bind_owner_in_vault(vault, user_id="usr_alice", account="", source="test")

    with pytest.raises(VaultOwnerError):
        rebind_owner_in_vault(vault, "usr_bob", reason="")  # 没有理由不许改

    with pytest.raises(VaultOwnerError):
        rebind_owner_in_vault(vault, "usr_alice", reason="no change")  # 没变化不算改绑

    rebind_owner_in_vault(vault, "usr_bob", reason="alice 换了账号")

    owner = read_owner_in_vault(vault)
    assert owner.user_id == "usr_bob"
    assert owner.source == "rebind"
    assert ("vault_rebound", "ok", "old=usr_alice,new=usr_bob,reason=alice 换了账号") in _audit(vault)


def test_rebinding_refuses_while_an_engine_holds_the_vault(tmp_path):
    from backend.vault_lock import vault_instance_lock
    from backend.story_state import StoryStateStore
    from backend.vault_owner import bind_owner_in_vault, rebind_owner_in_vault

    vault = tmp_path / "vault"
    StoryStateStore(vault)
    bind_owner_in_vault(vault, user_id="usr_alice", account="", source="test")

    with vault_instance_lock(vault):
        with pytest.raises(RuntimeError, match="running"):
            rebind_owner_in_vault(vault, "usr_bob", reason="engine is up")


def test_there_is_no_http_endpoint_for_rebinding(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _snapshot(tmp_path)
    with TestClient(main.create_app(snapshot)) as client:
        assert _sign_in(client, "alice@example.com").status_code == 303
        # 不存在任何能把 vault 改归别人的 HTTP 路径：请求要么 404，要么被写保护挡掉，
        # 但绝不能成功——所以断言的是"标记没被改"，而不是某个具体状态码。
        attempts = [
            client.post("/api/vault-owner/rebind", json={"user_id": "usr_bob"}),
            client.post("/api/auth/vault-owner", json={"user_id": "usr_bob"}),
            client.put("/api/vault-owner", json={"user_id": "usr_bob"}),
        ]

    assert [r.status_code for r in attempts].count(200) == 0
    assert not any(r.is_redirect for r in attempts)
    assert _schema_meta(tmp_path / "vault")["vault_owner_user_id"] == "usr_alice"


def test_the_cli_can_show_bind_and_rebind_a_vault(tmp_path, capsys):
    from backend.cli import cli_main
    from backend.story_state import StoryStateStore
    from backend.vault_owner import read_owner_in_vault

    vault = tmp_path / "vault"
    StoryStateStore(vault)

    assert cli_main(["vault-owner", "--vault-root", str(vault)]) == 0
    assert '"user_id": ""' in capsys.readouterr().out

    assert cli_main(["vault-owner", "--vault-root", str(vault), "--bind", "--user", "usr_alice"]) == 0
    assert read_owner_in_vault(vault).user_id == "usr_alice"

    # 改绑没有理由 → 拒绝，退出码非 0，标记不动
    assert cli_main(["vault-owner", "--vault-root", str(vault), "--rebind", "--user", "usr_bob"]) == 2
    assert read_owner_in_vault(vault).user_id == "usr_alice"

    assert (
        cli_main(
            [
                "vault-owner",
                "--vault-root",
                str(vault),
                "--rebind",
                "--user",
                "usr_bob",
                "--reason",
                "moved account",
            ]
        )
        == 0
    )
    owner = read_owner_in_vault(vault)
    assert owner.user_id == "usr_bob"
    assert owner.source == "rebind"


def test_the_owner_is_readable_through_the_api(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client, "alice@example.com").status_code == 303
        body = client.get("/api/auth/identity/vault").json()

    assert body["bound"] is True
    assert body["user_id"] == "usr_alice"
    assert body["source"] == "first_sign_in"
