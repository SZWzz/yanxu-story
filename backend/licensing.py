"""买断授权的本地校验：Ed25519 签名、无到期、不联网、不指纹。

依据 [P0–P1 计划 §4](../../docs/superpowers/plans/2026-12-02-p0-p1-remediation-plan.md)：
免费档能写完一本书；买断档解锁"规模化"能力（计划、子代理、长任务、记忆、本地 RAG、
MCP、跨项目知识）。授权只是**能力闸门**，不是数据锁：未授权时已有结果、历史会话、索引
照常可读可导出。

三条硬规矩：

1. **文件住在用户配置目录**，与 `backend/remote/token_store.py` 同一套平台根；
   绝不写入 vault、项目备份、Story Commit 或任何导出。
2. **不联网、不指纹、不回连**：校验纯本地；换机/重装就是把文件拷过去。
3. **`invalid` 不是"过期"**：买断没有到期时间；校验失败就如实说"授权文件无法验证"，
   降级免费档，不崩、不撒谎。

签名口径（签发 CLI 与这里必须逐字一致）：

```text
canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
sig       = base64url(ed25519(canonical.encode("utf-8")))  # 无 padding
```

公钥编译进程序（`_PUBLIC_KEY_HEX`）；私钥只在签发机。仓库里默认留空 ——
没有配置公钥时任何 license 都判 `invalid/no_public_key`，这是刻意的：
不把一个"开发用密钥"伪装成可发布密钥。
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import sys
from pathlib import Path
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

#: 买断能力表：字符串 id 与前端共用同一份；新增能力必须同时出现在这里与闸门登记里。
LICENSE_FEATURES: tuple[str, ...] = (
    "agent.plans",
    "agent.child_runs",
    "agent.long_tasks",
    "agent.memory",
    "retrieval.local_rag",
    "tools.mcp",
    "knowledge.cross_project",
)

#: 签发机生成的 Ed25519 公钥（raw 32 字节的 hex）。**默认空** = 本构建不接受任何 license。
#: 发布前由作者运行 `scripts/issue_license.py --generate-keypair` 并把公钥粘到这里。
_PUBLIC_KEY_HEX = ""

LICENSE_FILE_ENV = "STORYIDE_LICENSE_FILE"
_PRODUCT = "yanxu-story"
_PLAN = "buyout"
_PAYLOAD_KEYS = {
    "v",
    "license_id",
    "product",
    "plan",
    "issued_at",
    "holder",
    "features",
    "nonce",
}


def license_path() -> Path:
    """授权文件位置：用户配置目录，绝不在 vault 里。"""

    explicit = os.getenv(LICENSE_FILE_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser()
    xdg_config_home = os.getenv("XDG_CONFIG_HOME", "").strip()
    if xdg_config_home:
        return Path(xdg_config_home).expanduser() / "storyide" / "license.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "StoryIDE" / "license.json"
    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        root = Path(appdata).expanduser() if appdata else Path.home() / "AppData" / "Roaming"
        return root / "StoryIDE" / "license.json"
    return Path.home() / ".config" / "storyide" / "license.json"


def canonical_payload(payload: Mapping[str, Any]) -> bytes:
    """签发与校验共用的规范化字节；任何一方改了排序/分隔符都会立刻验不过。"""

    return json.dumps(
        dict(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _public_key() -> Ed25519PublicKey | None:
    raw = "".join(str(_PUBLIC_KEY_HEX).split())
    if not raw:
        return None
    try:
        return Ed25519PublicKey.from_public_bytes(bytes.fromhex(raw))
    except (ValueError, TypeError):
        return None


def _status(state: str, *, verified: bool, reason: str = "", **public: Any) -> dict[str, Any]:
    return {
        "state": state,
        "plan": str(public.get("plan") or ""),
        "license_id": str(public.get("license_id") or ""),
        "holder": str(public.get("holder") or ""),
        "features": list(public.get("features") or []),
        "verified": bool(verified),
        "reason": reason,
    }


def _invalid(reason: str) -> dict[str, Any]:
    return _status("invalid", verified=False, reason=reason)


def _signature(document: Mapping[str, Any]) -> str:
    sig = document.get("sig")
    return sig if isinstance(sig, str) else ""


def _payload(document: Mapping[str, Any]) -> dict[str, Any] | None:
    payload = document.get("payload")
    return dict(payload) if isinstance(payload, Mapping) else None


def _schema_problem(payload: Mapping[str, Any]) -> str:
    if set(payload) - _PAYLOAD_KEYS:
        return "bad_schema"
    if not _PAYLOAD_KEYS <= set(payload):
        return "bad_schema"
    if payload.get("v") != 1:
        return "bad_schema"
    if not all(str(payload.get(key) or "").strip() for key in ("license_id", "holder", "nonce")):
        return "bad_schema"
    if str(payload.get("product") or "") != _PRODUCT:
        return "product"
    if str(payload.get("plan") or "") != _PLAN:
        return "plan"
    features = payload.get("features")
    if not isinstance(features, list) or not features or not all(isinstance(item, str) for item in features):
        return "features"
    if "all" in features:
        return "features" if len(features) != 1 else ""
    if not set(features) <= set(LICENSE_FEATURES):
        return "features"
    return ""


def _decode_signature(value: str) -> bytes | None:
    if not value:
        return None
    try:
        padded = value + "=" * (-len(value) % 4)
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError):
        return None


def license_status() -> dict[str, Any]:
    """读一次授权文件并给出三态；失败只降级，不抛。"""

    path = license_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        # 没有文件 = 免费档；读不动（权限/损坏的父目录）也算没装，但要说清原因。
        return _status("none", verified=False) if not path.exists() else _invalid("unreadable")

    try:
        document = json.loads(raw)
    except (TypeError, ValueError):
        return _invalid("bad_json")
    if not isinstance(document, Mapping):
        return _invalid("bad_schema")

    payload = _payload(document)
    signature = _decode_signature(_signature(document))
    if payload is None or signature is None or set(document) - {"payload", "sig"}:
        return _invalid("bad_schema")

    problem = _schema_problem(payload)
    if problem:
        return _invalid(problem)

    public_key = _public_key()
    if public_key is None:
        return _invalid("no_public_key")
    try:
        public_key.verify(signature, canonical_payload(payload))
    except InvalidSignature:
        return _invalid("signature")

    features = (
        list(LICENSE_FEATURES)
        if payload.get("features") == ["all"]
        else [str(item) for item in payload.get("features") or []]
    )
    return _status(
        "active",
        verified=True,
        plan=str(payload["plan"]),
        license_id=str(payload["license_id"]),
        holder=str(payload["holder"]),
        features=features,
    )


def license_summary() -> dict[str, str]:
    """`/api/config` 用的两格：状态与档位（不把 holder 之类带进首屏契约）。"""

    status = license_status()
    return {
        "licenseState": str(status["state"]),
        "licensePlan": str(status["plan"]),
    }
