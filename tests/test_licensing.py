"""T01/T02：本地离线买断授权（Ed25519 签名、无到期、不联网、不指纹）。

判据先于实现：`backend/licensing.py` 还不存在时这一份应当整体红。

设计口径（[计划 §4](../../docs/superpowers/plans/2026-12-02-p0-p1-remediation-plan.md)）：
* 状态三态：`none`（没有文件，免费档，不报错）/ `active` / `invalid`（校验不过 → 免费档 + 说明）；
* **绝不把 `invalid` 说成"过期"** —— 买断没有到期时间，撒谎会让排障变成猜谜；
* 文件住在用户配置目录，**不进 vault、不进备份、不进导出**；
* `/api/license` 不回签名；`/api/config.licenseState` 与它一致。
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend import licensing, main

FEATURES = ("agent.plans", "retrieval.local_rag")


def _keypair() -> tuple[Ed25519PrivateKey, str]:
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    return private, public_hex


def _payload(**overrides: object) -> dict:
    payload = {
        "v": 1,
        "license_id": "yxb_test_0001",
        "product": "yanxu-story",
        "plan": "buyout",
        "issued_at": "2026-12-03T00:00:00Z",
        "holder": "作者甲",
        "features": list(FEATURES),
        "nonce": "n-1",
    }
    payload.update(overrides)
    return payload


def _sign(private: Ed25519PrivateKey, payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return base64.urlsafe_b64encode(private.sign(canonical.encode("utf-8"))).decode().rstrip("=")


def _write(path: Path, payload: dict, private: Ed25519PrivateKey) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"payload": payload, "sig": _sign(private, payload)}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


@pytest.fixture()
def env(monkeypatch, tmp_path):
    private, public_hex = _keypair()
    path = tmp_path / "config" / "license.json"
    monkeypatch.setenv("STORYIDE_LICENSE_FILE", str(path))
    monkeypatch.setattr(licensing, "_PUBLIC_KEY_HEX", public_hex)
    return path, private


# --- 状态机 ---------------------------------------------------------------


def test_a_valid_license_is_active_and_exposes_only_public_facts(env) -> None:
    path, private = env
    _write(path, _payload(), private)

    status = licensing.license_status()

    assert status["state"] == "active"
    assert status["verified"] is True
    assert status["plan"] == "buyout"
    assert status["holder"] == "作者甲"
    assert status["license_id"] == "yxb_test_0001"
    assert set(status["features"]) == set(FEATURES)
    assert "sig" not in json.dumps(status)


def test_a_missing_file_is_the_free_tier_not_an_error(env) -> None:
    status = licensing.license_status()

    assert status["state"] == "none"
    assert status["verified"] is False
    assert status["features"] == []


def test_tampering_after_signing_is_invalid_never_expired(env) -> None:
    path, private = env
    document = json.loads(_write(path, _payload(), private).read_text(encoding="utf-8"))
    document["payload"]["holder"] = "别人"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

    status = licensing.license_status()

    assert status["state"] == "invalid"
    assert status["verified"] is False
    assert "expire" not in json.dumps(status).lower(), "买断没有到期时间，invalid 不许说成过期"


def test_truncated_or_non_json_is_invalid(env) -> None:
    path, _private = env
    path.parent.mkdir(parents=True, exist_ok=True)

    for text in ("{not json", "", '{"payload": {}, "sig": "AAAA"}'):
        path.write_text(text, encoding="utf-8")
        status = licensing.license_status()
        assert status["state"] == "invalid", text
        assert status["verified"] is False


def test_unknown_payload_fields_are_rejected(env) -> None:
    path, private = env
    _write(path, _payload(**{"unexpected": True}), private)

    status = licensing.license_status()

    assert status["state"] == "invalid"
    assert status["reason"] == "bad_schema"


def test_an_unknown_feature_or_plan_is_rejected(env) -> None:
    path, private = env
    _write(path, _payload(features=["agent.plans", "agent.teleport"]), private)
    assert licensing.license_status()["state"] == "invalid"

    _write(path, _payload(plan="subscription"), private)
    assert licensing.license_status()["state"] == "invalid"


def test_a_key_from_another_signer_is_invalid(env) -> None:
    path, _private = env
    other, _ = _keypair()
    _write(path, _payload(), other)

    status = licensing.license_status()

    assert status["state"] == "invalid"
    assert status["reason"] == "signature"


def test_without_a_configured_public_key_no_license_can_validate(env, monkeypatch) -> None:
    path, private = env
    monkeypatch.setattr(licensing, "_PUBLIC_KEY_HEX", "")
    _write(path, _payload(), private)

    status = licensing.license_status()

    assert status["state"] == "invalid"
    assert status["reason"] == "no_public_key"


def test_features_are_capability_ids_and_all_expands_to_the_table(env) -> None:
    path, private = env
    _write(path, _payload(features=["all"]), private)

    status = licensing.license_status()

    assert status["state"] == "active"
    assert set(status["features"]) == set(licensing.LICENSE_FEATURES)


def test_the_license_file_lives_outside_the_vault(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("STORYIDE_LICENSE_FILE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home" / ".config"))

    path = licensing.license_path()

    assert "storyide" in str(path).lower()
    assert "data" not in path.parts or path.parts[-1] == "license.json"
    assert not str(path).startswith(str(tmp_path / "vault"))


# --- HTTP 面 --------------------------------------------------------------


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def test_the_license_endpoint_never_returns_the_signature(env, client) -> None:
    path, private = env
    _write(path, _payload(), private)

    response = client.get("/api/license")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "active"
    assert body["holder"] == "作者甲"
    assert "sig" not in body
    assert "signature" not in json.dumps(body)


def test_config_exposes_the_same_state(env, client) -> None:
    path, private = env

    free = client.get("/api/config").json()
    assert free["licenseState"] == "none"
    assert free["licensePlan"] == ""
    # 默认可不锁定任何入口；前端靠这一格决定是否渲染锁定态。
    assert free["licenseEnforced"] is False

    _write(path, _payload(), private)
    paid = client.get("/api/config").json()
    assert paid["licenseState"] == "active"
    assert paid["licensePlan"] == "buyout"


def test_an_invalid_file_degrades_to_free_and_says_why(env, client) -> None:
    path, _private = env
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{bad", encoding="utf-8")

    body = client.get("/api/license").json()

    assert body["state"] == "invalid"
    assert body["verified"] is False
    assert body["reason"] == "bad_json"
    assert body["features"] == []


def test_import_license_endpoint_validates_and_persists(env, client) -> None:
    path, private = env
    doc = {"payload": _payload(holder="导入作者"), "sig": _sign(private, _payload(holder="导入作者"))}
    bad = client.post(
        "/api/license/import",
        files={"file": ("license.json", b"{not-json", "application/json")},
    )
    assert bad.status_code == 400

    res = client.post(
        "/api/license/import",
        files={"file": ("license.json", json.dumps(doc, ensure_ascii=False).encode("utf-8"), "application/json")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["state"] == "active"
    assert body["holder"] == "导入作者"
    assert path.is_file()
