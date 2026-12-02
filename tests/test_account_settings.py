"""账号级设置同步：非密、白名单、离线可编辑、冲突显式。

作者裁定：**NAS 不存作者 API key**。所以这里同步的只有"服务商/模型/超时/上下文/路由策略"
这类非密设置，而且载荷在序列化层就被白名单卡住 —— 密钥根本没有一条能走到网络上的路径。

四种状态必须可区分（不伪造成功）：
`synced` / `pending`（本地有未推送）/ `conflict`（另一台机器改过）/ `unsupported`（老版本 NAS）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _snapshot(tmp_path, *, vault: str = "vault"):
    from backend.bootstrap.config import load_config_snapshot

    root = tmp_path / "cfg"
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n  name: Account Settings\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {tmp_path / vault}\n  plugins_dir: {tmp_path / 'plugins'}\n"
        "authentication:\n  enabled: false\n  password: ''\n  api_key: ''\n  secret_key: 'acct-secret'\n"
        "identity:\n  url: http://nas.test:18080\n  device_name: Test\n"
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


def _http_error(url: str, code: int, payload: dict):
    """What urllib gives the client for a real 4xx (not a returned response object)."""

    from io import BytesIO
    from urllib.error import HTTPError

    return HTTPError(url, code, "error", {}, BytesIO(json.dumps(payload).encode()))


class _Response:
    def __init__(self, status: int, payload: dict | None = None):
        self.status = status
        self._body = json.dumps(payload or {}).encode("utf-8")
        self.headers: dict[str, str] = {}

    def read(self, _limit: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeAccountService:
    """Signs in any email; serves a stateful `/v1/me/settings` with revisions."""

    def __init__(self) -> None:
        self.revision = 0
        self.settings: dict = {}
        self.unsupported = False
        self.offline = False
        self.pushed: list[dict] = []
        self.accounts: dict[str, dict] = {}

    def _state(self, account: str) -> dict:
        return self.accounts.setdefault(account, {"revision": 0, "settings": {}})

    def opener(self, request, timeout=0):
        if self.offline:
            from urllib.error import URLError

            raise URLError("connection refused")
        if self.unsupported and request.full_url.endswith("/v1/me/settings"):
            # 只让设置端点不存在：老版本账号服务仍然能登录
            raise _http_error(request.full_url, 404, {"error": {"code": "not_found"}})
        url = request.full_url
        account = self._account_from(request)
        if url.endswith("/v1/auth/login"):
            return _Response(
                200,
                {
                    "access_token": f"yxat_{account}",
                    "refresh_token": f"yxrt_{account}",
                    "expires_in": 900,
                    "user": {
                        "user_id": f"usr_{account}",
                        "email": f"{account}@example.com",
                        "status": "active",
                    },
                },
            )
        if url.endswith("/v1/me"):
            return _Response(200, {"user_id": f"usr_{account}", "email": f"{account}@example.com"})
        if url.endswith("/v1/me/settings") and request.get_method() == "GET":
            state = self._state(account)
            return _Response(200, {"revision": state["revision"], "settings": state["settings"]})
        if url.endswith("/v1/me/settings") and request.get_method() == "PUT":
            body = json.loads(request.data.decode("utf-8"))
            state = self._state(account)
            if int(body.get("base_revision", -1)) != state["revision"]:
                raise _http_error(request.full_url, 409, {"error": {"code": "stale_revision"}})
            state["settings"] = dict(body.get("settings") or {})
            state["revision"] += 1
            self.pushed.append(dict(body))
            return _Response(200, {"revision": state["revision"], "settings": state["settings"]})
        return _Response(404, {"error": {"code": "not_found"}})

    @staticmethod
    def _account_from(request) -> str:
        token = ""
        if request.get_header("Authorization"):
            token = str(request.get_header("Authorization")).replace("Bearer ", "")
        if token.startswith("yxat_"):
            return token[len("yxat_") :]
        body = request.data or b"{}"
        try:
            email = json.loads(body.decode("utf-8")).get("email", "")
        except (ValueError, AttributeError):
            email = ""
        return str(email).split("@")[0] or "alice"

    def set_remote(self, account: str, settings: dict, *, revision: int | None = None) -> None:
        state = self._state(account)
        state["settings"] = dict(settings)
        if revision is None:
            state["revision"] += 1
        else:
            state["revision"] = revision


@pytest.fixture()
def nas(monkeypatch):
    from backend.remote import identity

    fake = _FakeAccountService()
    monkeypatch.setattr(identity.urlrequest, "urlopen", fake.opener)
    return fake


@pytest.fixture(autouse=True)
def _isolated_store(monkeypatch, tmp_path):
    monkeypatch.setenv("STORYIDE_IDENTITY_STORE", str(tmp_path / "identity" / "tokens.json"))
    monkeypatch.delenv("STORYIDE_IDENTITY_KEY", raising=False)


def _sign_in(client, email: str = "alice@example.com"):
    return client.post(
        "/login", data={"email": email, "password": "whatever"}, follow_redirects=False
    )


def _settings_dir(account: str) -> Path:
    from backend.account_settings import settings_dir

    return settings_dir(account)


# ── 序列化白名单 ─────────────────────────────────────────────────────────


def test_unknown_keys_and_credential_shapes_are_refused():
    from backend.account_settings import AccountSettingsError, sanitize

    assert sanitize({"model.provider": "typesafe", "model.timeout_seconds": "30"}) == {
        "model.provider": "typesafe",
        "model.timeout_seconds": 30,
    }
    with pytest.raises(AccountSettingsError):
        sanitize({"openai.api_key": "sk-live"})
    with pytest.raises(AccountSettingsError):
        sanitize({"model.api_key": "sk-live"})
    with pytest.raises(AccountSettingsError):
        # 看起来像密钥的值即使挂在允许的键上也要拒绝
        sanitize({"model.model": "sk-1234567890abcdef"})


def test_loopback_base_url_is_machine_bound():
    from backend.account_settings import (
        for_sync,
        is_machine_bound_base_url,
        merge_account_over_machine,
    )

    assert is_machine_bound_base_url("http://127.0.0.1:8080/v1")
    assert is_machine_bound_base_url("http://localhost:11434")
    assert not is_machine_bound_base_url("https://api.example.com/v1")

    outgoing = for_sync({"model.base_url": "http://127.0.0.1:8080", "model.provider": "local"})
    assert outgoing["model.base_url"] == ""

    kept = merge_account_over_machine(
        {"model.base_url": "", "model.provider": "local"},
        {"model.base_url": "http://127.0.0.1:8080", "model.provider": "local"},
    )
    assert kept["model.base_url"] == "http://127.0.0.1:8080", "机器上的本地端口不能被账号值清掉"


# ── 拉取 / 推送 / 降级 / 冲突 ────────────────────────────────────────────


def test_sign_in_pulls_the_account_settings(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    nas.set_remote("alice", {"model.provider": "typesafe", "model.model": "deepseek-v4-pro"}, revision=3)
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client).status_code == 303
        state = client.get("/api/auth/identity/settings").json()

    assert state["state"] == "synced"
    assert state["revision"] == 3
    assert state["settings"]["model.model"] == "deepseek-v4-pro"
    cached = json.loads((_settings_dir("usr_alice") / "settings.json").read_text(encoding="utf-8"))
    assert cached["settings"]["model.provider"] == "typesafe"


def test_a_missing_endpoint_degrades_to_local_only(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    nas.unsupported = True
    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        signed_in = _sign_in(client)
        state = client.get("/api/auth/identity/settings").json()

    assert signed_in.status_code == 303, "老版本账号服务不能挡住登录"
    assert state["state"] == "unsupported"
    assert state["pending"] is False


def test_an_offline_save_stays_pending_and_is_pushed_later(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client).status_code == 303
        nas.offline = True
        saved = client.put(
            "/api/auth/identity/settings",
            json={"settings": {"model.model": "offline-edit"}},
            headers={"Origin": "http://127.0.0.1:8000"},
        )

        assert saved.json()["state"] == "pending"
        assert saved.json()["pending"] is True
        assert saved.json()["settings"]["model.model"] == "offline-edit"

        nas.offline = False
        synced = client.post(
            "/api/auth/identity/settings/sync",
            headers={"Origin": "http://127.0.0.1:8000"},
        ).json()

    assert synced["state"] == "synced"
    assert synced["pending"] is False
    assert nas.accounts["alice"]["settings"]["model.model"] == "offline-edit"
    assert not (_settings_dir("usr_alice") / "settings.pending.json").exists()


def test_a_revision_clash_is_a_conflict_not_an_overwrite(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client).status_code == 303
        nas.offline = True
        client.put(
            "/api/auth/identity/settings",
            json={"settings": {"model.model": "mine"}},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        # 另一台机器把账号设置推到 revision 5
        nas.offline = False
        nas.set_remote("alice", {"model.model": "theirs"}, revision=5)
        conflicted = client.post(
            "/api/auth/identity/settings/sync",
            headers={"Origin": "http://127.0.0.1:8000"},
        ).json()

    assert conflicted["state"] == "conflict"
    assert conflicted["settings"]["model.model"] == "mine", "本地不会被静默覆盖"
    assert nas.accounts["alice"]["settings"]["model.model"] == "theirs", "服务端也不会被静默覆盖"
    conflicts = list(_settings_dir("usr_alice").glob("settings.conflict-*.json"))
    assert conflicts, "落败的一方必须留底，不能直接丢掉"


def test_credential_shaped_settings_never_reach_the_network(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client).status_code == 303
        rejected = client.put(
            "/api/auth/identity/settings",
            json={"settings": {"model.api_key": "sk-live-abcdef1234567890"}},
            headers={"Origin": "http://127.0.0.1:8000"},
        )

    assert rejected.status_code == 422
    assert rejected.json()["detail"]["code"] == "invalid_account_setting"
    assert all("api_key" not in pushed for pushed in nas.pushed)
    assert all(
        "sk-live" not in json.dumps(pushed) for pushed in nas.pushed
    ), "任何一次推送载荷里都不能出现密钥"


def test_switching_accounts_does_not_leak_settings(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    nas.set_remote("alice", {"model.model": "alice-model"}, revision=1)
    nas.set_remote("bob", {"model.model": "bob-model"}, revision=1)

    with TestClient(main.create_app(_snapshot(tmp_path, vault="alice-vault"))) as client:
        assert _sign_in(client, "alice@example.com").status_code == 303
        alice = client.get("/api/auth/identity/settings").json()

    # 同一台机器上的另一个账号有它自己的 vault（一作者一 vault 是部署形状）
    with TestClient(main.create_app(_snapshot(tmp_path, vault="bob-vault"))) as client:
        assert _sign_in(client, "bob@example.com").status_code == 303
        bob = client.get("/api/auth/identity/settings").json()

    assert alice["settings"]["model.model"] == "alice-model"
    assert bob["settings"]["model.model"] == "bob-model"
    assert alice["account"] != bob["account"]


def test_a_conflict_is_settled_only_as_a_whole(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client).status_code == 303
        nas.offline = True
        client.put(
            "/api/auth/identity/settings",
            json={"settings": {"model.model": "mine"}},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        nas.offline = False
        nas.set_remote("alice", {"model.model": "theirs"}, revision=5)
        client.post(
            "/api/auth/identity/settings/sync", headers={"Origin": "http://127.0.0.1:8000"}
        )

        adopted = client.post(
            "/api/auth/identity/settings/resolve",
            json={"choice": "remote"},
            headers={"Origin": "http://127.0.0.1:8000"},
        ).json()

    assert adopted["state"] == "synced"
    assert adopted["settings"]["model.model"] == "theirs"
    assert adopted["pending"] is False


def test_keeping_the_local_side_overwrites_the_account_copy(tmp_path, nas):
    from fastapi.testclient import TestClient

    from backend import main

    with TestClient(main.create_app(_snapshot(tmp_path))) as client:
        assert _sign_in(client).status_code == 303
        nas.offline = True
        client.put(
            "/api/auth/identity/settings",
            json={"settings": {"model.model": "mine"}},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        nas.offline = False
        nas.set_remote("alice", {"model.model": "theirs"}, revision=5)
        client.post(
            "/api/auth/identity/settings/sync", headers={"Origin": "http://127.0.0.1:8000"}
        )
        kept = client.post(
            "/api/auth/identity/settings/resolve",
            json={"choice": "local"},
            headers={"Origin": "http://127.0.0.1:8000"},
        ).json()

    assert kept["state"] == "synced"
    assert kept["settings"]["model.model"] == "mine"
    assert nas.accounts["alice"]["settings"]["model.model"] == "mine"
