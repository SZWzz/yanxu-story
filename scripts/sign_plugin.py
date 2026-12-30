#!/usr/bin/env python3
"""Create publisher keys and sign `.yxplugin` packages.

Usage::

    python scripts/sign_plugin.py keygen --out publisher-key.json
    python scripts/sign_plugin.py pack path/to/plugin-src \\
        --key publisher-key.json --out note_stats-1.0.0.yxplugin
    python scripts/sign_plugin.py inspect note_stats-1.0.0.yxplugin

`plugin-src/` must contain ``manifest.json`` and the ``plugin/`` package (plus optional
``wheels/``, README/LICENSE). The private key file is written with 0600 and must never
be committed or copied into a project vault.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.plugin_packages import (  # noqa: E402
    PACKAGE_SUFFIX,
    canonical_json,
    fingerprint_of,
    parse_manifest,
    verify_package,
)

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

# 仪器会打印中文：钉住自己的 stdout/stderr，避免中文 Windows 的 GBK 控制台崩在输出上。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")


def _key_material(private_key: Ed25519PrivateKey) -> dict[str, str]:
    raw_private = private_key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    raw_public = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    public_b64 = base64.b64encode(raw_public).decode("ascii")
    return {
        "algorithm": "ed25519",
        "private_key": base64.b64encode(raw_private).decode("ascii"),
        "public_key": public_b64,
        "fingerprint": fingerprint_of(public_b64),
    }


def keygen(out: Path) -> None:
    material = _key_material(Ed25519PrivateKey.generate())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(material, indent=2) + "\n", encoding="utf-8")
    os.chmod(out, 0o600)
    print(f"私钥：{out}")
    print(f"公钥指纹：{material['fingerprint']}")
    print("把私钥留在本机，不要提交；公钥指纹用于让作者确认发布者。")


def _read_key(path: Path) -> Ed25519PrivateKey:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("algorithm") != "ed25519" or not isinstance(data.get("private_key"), str):
        raise SystemExit("不是 sign_plugin.py keygen 生成的 ed25519 私钥文件")
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(data["private_key"]))


def pack(source: Path, key_path: Path, out: Path) -> None:
    manifest_path = source / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit(f"缺少 {manifest_path}")
    manifest_raw = manifest_path.read_bytes()
    manifest = parse_manifest(manifest_raw)  # validates schema/id/permissions/entry shape

    files: dict[str, bytes] = {}
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.name == "signature.json":
            continue
        relative = path.relative_to(source).as_posix()
        if relative.startswith(".") or "/." in relative:
            raise SystemExit(f"插件源不能包含隐藏文件：{relative}")
        if not relative.startswith(("plugin/", "wheels/", "skills/", "knowledge/")) and relative not in {
            "manifest.json", "README.md", "README.txt", "LICENSE", "LICENSE.md", "NOTICE",
        }:
            raise SystemExit(f"插件源里有不允许的顶层文件：{relative}")
        files[relative] = path.read_bytes()

    if not manifest.is_declarative:
        entry_path = manifest.entry.split(":", 1)[0].replace(".", "/")
        if f"{entry_path}.py" not in files and f"{entry_path}/__init__.py" not in files:
            raise SystemExit(f"entry 指向的模块不存在：{entry_path}")

    private_key = _read_key(key_path)
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    public_b64 = base64.b64encode(public_key).decode("ascii")
    fingerprint = fingerprint_of(public_b64)

    payload = {
        "schema": 1,
        "manifest": json.loads(manifest_raw.decode("utf-8")),
        "files": {
            relative: __import__("hashlib").sha256(content).hexdigest()
            for relative, content in files.items()
            if relative not in ("manifest.json", "signature.json")
        },
    }
    signature = private_key.sign(canonical_json(payload))
    signature_doc = {
        "algorithm": "ed25519",
        "key_id": fingerprint,
        "public_key": public_b64,
        "signature": base64.b64encode(signature).decode("ascii"),
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative, content in files.items():
            info = zipfile.ZipInfo(relative, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)
        archive.writestr(
            "signature.json",
            json.dumps(signature_doc, ensure_ascii=False, indent=2) + "\n",
        )

    blob = buffer.getvalue()
    verified = verify_package(blob)  # self-check: never emit a package we would refuse
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(blob)
    print(f"已生成：{out}（{len(blob)} bytes）")
    print(f"插件：{verified.manifest.id} {verified.manifest.version}")
    print(f"发布者指纹：{verified.fingerprint}")


def inspect(path: Path) -> None:
    verified = verify_package(path.read_bytes())
    print(json.dumps({
        "manifest": verified.manifest.as_dict(),
        "fingerprint": verified.fingerprint,
        "archive_sha256": verified.archive_sha256,
    }, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    keygen_parser = sub.add_parser("keygen")
    keygen_parser.add_argument("--out", required=True, type=Path)
    pack_parser = sub.add_parser("pack")
    pack_parser.add_argument("source", type=Path)
    pack_parser.add_argument("--key", required=True, type=Path)
    pack_parser.add_argument("--out", required=True, type=Path)
    inspect_parser = sub.add_parser("inspect")
    inspect_parser.add_argument("package", type=Path)

    args = parser.parse_args(argv)
    if args.command == "keygen":
        keygen(args.out)
    elif args.command == "pack":
        pack(args.source, args.key, args.out)
    else:
        inspect(args.package)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
