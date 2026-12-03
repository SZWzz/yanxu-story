#!/usr/bin/env python3
"""离线签发买断授权（T05）。

签发机持有私钥，产品里只编译公钥。三条硬约束：

* **私钥路径必须显式传入**（`--private-key`），没有默认值、不读环境变量 ——
  签错密钥比签不出来更糟；
* 私钥文件必须是 `0600`，否则拒绝（同一台机器上的其他账户能读走它就能自签授权）；
* 签出的 JSON 与 `backend/licensing.py` 的 canonical 口径只有一份实现（直接 import），
  避免"签发端能验、产品端不能验"这种最贵的错。

用法：

```bash
# 1) 生成密钥对：私钥留在签发机，公钥粘进 backend/licensing.py 的 _PUBLIC_KEY_HEX
python scripts/issue_license.py --generate-keypair --out ~/.yanxu/license-signing.pem

# 2) 签发（features 用逗号分隔；写 all 表示整张能力表）
python scripts/issue_license.py --private-key ~/.yanxu/license-signing.pem \
    --holder "作者名" --license-id yxb_01J... --features all \
    --out ~/license.json

# 3) 复核（只读；不需要私钥）
python scripts/issue_license.py --verify ~/license.json --public-key <64 位 hex>
```

退出码：0 = 成功；2 = 用法/私钥配置问题；3 = 授权内容或签名不合法。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

# 输出里全是中文：Windows 中文语言区的 stdout 默认 GBK，一个箭头就能让签发在打印
# 自己那条判据时崩掉（与 scripts/docs_anchor_check.py 同一个理）。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from backend.licensing import LICENSE_FEATURES, canonical_payload  # noqa: E402

PRODUCT = "yanxu-story"
PLAN = "buyout"
PAYLOAD_KEYS = {
    "v",
    "license_id",
    "product",
    "plan",
    "issued_at",
    "holder",
    "features",
    "nonce",
}


class LicenseIssueError(Exception):
    """签发/复核失败的人话原因；CLI 把它映射成退出码 3。"""


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except BaseException:
        # fdopen 已接管 fd；失败时不留半份密钥
        path.unlink(missing_ok=True)
        raise


def generate_keypair(path: Path) -> str:
    """生成一对 Ed25519 密钥，私钥写 `0600`，返回公钥 hex（64 字符）。"""

    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    _write_private(Path(path), pem)
    return private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()


def _load_private(path: Path) -> Ed25519PrivateKey:
    path = Path(path).expanduser()
    if not path.is_file():
        raise LicenseIssueError(f"private key file not found: {path}")
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode != 0o600:
        raise LicenseIssueError(
            f"private key file must be 0600 (it is {oct(mode)}); run chmod 600 {path}"
        )
    try:
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (ValueError, TypeError) as exc:
        raise LicenseIssueError(f"private key is not a readable Ed25519 key: {exc}") from exc


def _normalize_features(values: Sequence[str]) -> list[str]:
    features = [str(item).strip() for item in values if str(item).strip()]
    if not features:
        raise LicenseIssueError("at least one feature is required (or `all`)")
    if "all" in features:
        if len(features) != 1:
            raise LicenseIssueError("`all` cannot be combined with explicit features")
        return ["all"]
    unknown = sorted(set(features) - set(LICENSE_FEATURES))
    if unknown:
        raise LicenseIssueError(f"unknown feature(s): {', '.join(unknown)}")
    # 去重但保序
    return list(dict.fromkeys(features))


def build_payload(
    *,
    holder: str,
    license_id: str,
    features: Sequence[str],
    issued_at: str | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    holder = str(holder or "").strip()
    license_id = str(license_id or "").strip()
    if not holder:
        raise LicenseIssueError("holder is required")
    if not license_id:
        raise LicenseIssueError("license id is required")
    payload = {
        "v": 1,
        "license_id": license_id,
        "product": PRODUCT,
        "plan": PLAN,
        "issued_at": issued_at
        or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "holder": holder,
        "features": _normalize_features(features),
        "nonce": nonce or secrets.token_hex(8),
    }
    assert set(payload) == PAYLOAD_KEYS
    return payload


def sign_payload(
    *,
    private_key_path: Path,
    holder: str,
    license_id: str,
    features: Sequence[str],
    issued_at: str | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    """返回 `{"payload": …, "sig": …}`；内容校验在落盘之前完成。"""

    payload = build_payload(
        holder=holder,
        license_id=license_id,
        features=features,
        issued_at=issued_at,
        nonce=nonce,
    )
    private = _load_private(Path(private_key_path))
    signature = private.sign(canonical_payload(payload))
    return {
        "payload": payload,
        "sig": base64.urlsafe_b64encode(signature).decode("ascii").rstrip("="),
    }


def verify_document(document: Any, public_hex: str) -> None:
    """只读复核：结构 + 签名。失败抛 `LicenseIssueError`（CLI 映射成退出码 3）。"""

    if not isinstance(document, dict) or set(document) != {"payload", "sig"}:
        raise LicenseIssueError("license document must have exactly payload and sig")
    payload = document.get("payload")
    sig = document.get("sig")
    if not isinstance(payload, dict) or not isinstance(sig, str):
        raise LicenseIssueError("license payload/signature has the wrong type")
    if set(payload) != PAYLOAD_KEYS:
        raise LicenseIssueError("license payload has unknown or missing fields")
    if payload.get("product") != PRODUCT or payload.get("plan") != PLAN:
        raise LicenseIssueError("license is not a buyout license for this product")
    try:
        raw = bytes.fromhex(str(public_hex).strip())
        key = Ed25519PublicKey.from_public_bytes(raw)
    except (ValueError, TypeError) as exc:
        raise LicenseIssueError(f"public key is not 32 raw bytes in hex: {exc}") from exc
    try:
        signature = base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4))
        key.verify(signature, canonical_payload(payload))
    except Exception as exc:  # noqa: BLE001 - 统一成一句人话
        raise LicenseIssueError(f"signature verification failed: {exc}") from exc


def _write_license(path: Path, document: dict[str, Any]) -> None:
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        os.fchmod(fd, 0o600)
        handle.write(body)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="issue_license.py",
        description="离线签发/复核 Yanxu Story 买断授权（Ed25519，不联网）。",
    )
    parser.add_argument("--generate-keypair", action="store_true", help="生成密钥对并打印公钥")
    parser.add_argument("--out", help="私钥（生成时）或许可证（签发时）的输出路径")
    parser.add_argument("--private-key", help="签发用私钥路径（必须显式给出）")
    parser.add_argument("--holder", help="授权持有人（作品署名/邮箱）")
    parser.add_argument("--license-id", help="授权 id，例如 yxb_01J...")
    parser.add_argument("--features", help="逗号分隔的能力 id，或 all")
    parser.add_argument("--issued-at", help="ISO 时间；默认当前 UTC")
    parser.add_argument("--nonce", help="随机 nonce；默认自动生成")
    parser.add_argument("--verify", help="只读复核一份 license 文件")
    parser.add_argument("--public-key", help="复核用公钥（raw 32 字节 hex）")
    args = parser.parse_args(argv)

    try:
        if args.generate_keypair:
            if not args.out:
                parser.error("--generate-keypair requires --out")
            public_hex = generate_keypair(Path(args.out))
            print(f"私钥已写入 {Path(args.out).expanduser()}（0600，勿入库、勿随包分发）。")
            print("把下面这一行粘进 backend/licensing.py 的 _PUBLIC_KEY_HEX：")
            print(public_hex)
            return 0

        if args.verify:
            if not args.public_key:
                parser.error("--verify requires --public-key")
            document = json.loads(Path(args.verify).expanduser().read_text(encoding="utf-8"))
            verify_document(document, args.public_key)
            print(f"签名校验通过：{Path(args.verify).expanduser()}")
            return 0

        if not args.private_key:
            parser.error("--private-key is required for signing (no default, no env var)")
        missing = [
            flag
            for flag, value in (
                ("--holder", args.holder),
                ("--license-id", args.license_id),
                ("--features", args.features),
                ("--out", args.out),
            )
            if not value
        ]
        if missing:
            parser.error("signing requires " + ", ".join(missing))
        features = [item.strip() for item in str(args.features).split(",") if item.strip()]
        document = sign_payload(
            private_key_path=Path(args.private_key),
            holder=str(args.holder),
            license_id=str(args.license_id),
            features=features,
            issued_at=args.issued_at,
            nonce=args.nonce,
        )
        _write_license(Path(args.out), document)
        print(f"已签发 {Path(args.out).expanduser()}（持有人：{document['payload']['holder']}）。")
        return 0
    except LicenseIssueError as exc:
        print(f"签发失败：{exc}", file=sys.stderr)
        return 3
    except OSError as exc:
        print(f"签发失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
