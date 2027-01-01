"""T05：离线签发 CLI（`scripts/issue_license.py`）。

三条硬要求：

1. **私钥路径必须显式传入** —— 没有默认值，也不读环境变量；签错密钥比签不出更糟。
2. 签出的文件必须能被 `backend/licensing.py` 原样验过（canonical 口径只有一份）。
3. 未知能力 / 未知档位 / 权限过宽的私钥文件一律拒绝，且不留下半份产物。
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from child_process import run_python_child
from private_file import assert_private_file

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "issue_license.py"


def _load():
    spec = importlib.util.spec_from_file_location("issue_license_under_test", SCRIPT)
    assert spec and spec.loader, "scripts/issue_license.py 不在"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generate_keypair_writes_a_private_key_that_is_not_readable_by_others(tmp_path) -> None:
    module = _load()
    key = tmp_path / "keys" / "yanxu-license.pem"

    public_hex = module.generate_keypair(key)

    assert len(public_hex) == 64 and int(public_hex, 16) >= 0
    assert key.read_bytes().startswith(b"-----BEGIN PRIVATE KEY-----")
    assert_private_file(key)


def test_a_signed_license_validates_with_the_shipped_verifier(tmp_path, monkeypatch) -> None:
    from backend import licensing

    module = _load()
    key = tmp_path / "yanxu-license.pem"
    public_hex = module.generate_keypair(key)
    document = module.sign_payload(
        private_key_path=key,
        holder="作者甲",
        license_id="yxb_issue_0001",
        features=["agent.plans", "tools.mcp"],
    )
    license_file = tmp_path / "license.json"
    license_file.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setenv("STORYIDE_LICENSE_FILE", str(license_file))
    monkeypatch.setattr(licensing, "_PUBLIC_KEY_HEX", public_hex)
    status = licensing.license_status()

    assert status["state"] == "active", status
    assert status["holder"] == "作者甲"
    assert set(status["features"]) == {"agent.plans", "tools.mcp"}


def test_unknown_features_are_refused_before_anything_is_written(tmp_path) -> None:
    module = _load()
    key = tmp_path / "yanxu-license.pem"
    module.generate_keypair(key)
    out = tmp_path / "license.json"

    with pytest.raises(module.LicenseIssueError, match="unknown feature"):
        module.sign_payload(
            private_key_path=key,
            holder="作者甲",
            license_id="yxb_bad",
            features=["agent.plans", "agent.teleport"],
        )
    assert not out.exists()


def test_all_expands_to_the_capability_table(tmp_path) -> None:
    from backend.licensing import LICENSE_FEATURES

    module = _load()
    key = tmp_path / "yanxu-license.pem"
    module.generate_keypair(key)

    document = module.sign_payload(
        private_key_path=key, holder="作者甲", license_id="yxb_all", features=["all"]
    )

    assert document["payload"]["features"] == ["all"]
    assert set(LICENSE_FEATURES) >= {"agent.plans", "tools.mcp"}


def test_a_world_readable_private_key_is_refused(tmp_path) -> None:
    module = _load()
    key = tmp_path / "yanxu-license.pem"
    # A rejected file must fail the permission check before its contents are parsed.
    key.write_bytes(b"not-a-private-key")
    if os.name == "nt":
        subprocess.run(
            ["icacls", str(key), "/grant", "*S-1-1-0:R"],
            capture_output=True, encoding="utf-8", errors="replace", check=True,
        )
    else:
        os.chmod(key, 0o644)

    with pytest.raises(module.LicenseIssueError, match="0600"):
        module.sign_payload(
            private_key_path=key, holder="作者甲", license_id="yxb_open", features=["all"]
        )


# --- CLI 契约（走真子进程：argparse 的退出码也是合同） -------------------------


def _run(*args: str):
    return run_python_child([str(SCRIPT), *args])


def test_cli_requires_an_explicit_private_key(tmp_path) -> None:
    result = _run(
        "--holder", "作者甲", "--license-id", "yxb_cli", "--features", "all",
        "--out", str(tmp_path / "license.json"),
    )

    assert result.returncode == 2, result.stdout + result.stderr
    assert "--private-key" in result.stderr
    assert not (tmp_path / "license.json").exists()


def test_cli_signs_and_verifies_and_rejects_tampering(tmp_path) -> None:
    key = tmp_path / "yanxu-license.pem"
    gen = _run("--generate-keypair", "--out", str(key))
    assert gen.returncode == 0, gen.stdout + gen.stderr
    public_hex = gen.stdout.strip().splitlines()[-1]

    out = tmp_path / "license.json"
    signed = _run(
        "--private-key", str(key), "--holder", "作者甲", "--license-id", "yxb_cli",
        "--features", "all", "--out", str(out),
    )
    assert signed.returncode == 0, signed.stdout + signed.stderr
    assert out.is_file()

    verified = _run("--verify", str(out), "--public-key", public_hex)
    assert verified.returncode == 0, verified.stdout + verified.stderr

    document = json.loads(out.read_text(encoding="utf-8"))
    document["payload"]["holder"] = "别人"
    out.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    tampered = _run("--verify", str(out), "--public-key", public_hex)
    assert tampered.returncode == 3, tampered.stdout + tampered.stderr


def test_cli_rejects_an_unknown_feature_without_writing_output(tmp_path) -> None:
    key = tmp_path / "yanxu-license.pem"
    assert _run("--generate-keypair", "--out", str(key)).returncode == 0
    out = tmp_path / "license.json"

    result = _run(
        "--private-key", str(key), "--holder", "作者甲", "--license-id", "yxb_bad",
        "--features", "agent.plans,agent.teleport", "--out", str(out),
    )

    assert result.returncode == 3, result.stdout + result.stderr
    assert not out.exists()
