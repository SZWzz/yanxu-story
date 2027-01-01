"""Client-side bridge to the signed official plugin market.

The engine holds the author's identity tokens, so the browser never talks to the
market directly: this module fetches a signed catalog, verifies it against a pinned
catalog key, downloads a package, verifies the package, and hands it to the existing
install/manager pipeline.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .plugin_packages import (
    PluginPackageError,
    canonical_json,
    verify_package,
)
from .plugin_host import get_plugin_manager
from .plugin_sandbox.confinement import SandboxUnavailable, require_runtime
from .plugin_trust import PluginTrustError
from .remote.identity_service import IdentityError, access_token, identity_base_url

APP_VERSION = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()


class MarketplaceError(RuntimeError):
    def __init__(self, code: str, message: str, status: int = 400, detail: Any = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.detail = detail


def _config(runtime: Any) -> dict[str, Any]:
    value = runtime.config.get("marketplace")
    return value if isinstance(value, dict) else {}


def base_url(runtime: Any) -> str:
    configured = str(
        _config(runtime).get("url") or os.environ.get("STORYIDE_MARKET_URL", "")
    ).strip().rstrip("/")
    if configured:
        if configured.endswith("/v1/marketplace"):
            return configured
        return configured + "/v1/marketplace"
    identity = identity_base_url(runtime)
    if not identity:
        raise MarketplaceError("not_configured", "插件市场未配置；本地版可手动安装 .yxplugin 插件包。", 400)
    return identity + "/v1/marketplace"


def _request(runtime: Any, path: str) -> bytes:
    # Resolve the market origin first: with no configured market the honest answer is
    # `not_configured` (manual .yxplugin install), not "signed out" from an account
    # service that this local workspace never configured.
    base = base_url(runtime)
    try:
        token = access_token(runtime)
    except IdentityError as exc:
        raise MarketplaceError(exc.code, str(exc), 401) from exc
    if path.startswith("/v1/"):
        # The catalog's download_path is already absolute below the market origin.
        url = base.split("/v1/marketplace", 1)[0] + path
    else:
        url = base + path
    request = urllib.request.Request(
        url,
        headers={
            "authorization": f"Bearer {token}",
            "accept": "application/json",
            "user-agent": "yanxu-story-engine",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise MarketplaceError("unauthorized", "登录状态已失效，请重新登录。", 401) from exc
        if exc.code == 404:
            raise MarketplaceError("not_found", "插件市场没有找到这个版本。", 404) from exc
        raise MarketplaceError("market_unavailable", f"插件市场返回 HTTP {exc.code}。", 502) from exc
    except urllib.error.URLError as exc:
        raise MarketplaceError("market_unavailable", "插件市场暂时不可达。", 502) from exc


def _catalog_key(runtime: Any) -> str:
    value = str(_config(runtime).get("catalog_public_key") or "").strip()
    if not value:
        value = os.environ.get("STORYIDE_MARKET_CATALOG_KEY", "").strip()
    if not value:
        raise MarketplaceError(
            "catalog_key_missing",
            "未配置插件市场目录公钥，拒绝安装未经验证的目录。",
            500,
        )
    return value


def verify_catalog(envelope: dict[str, Any], public_key_b64: str) -> dict[str, Any]:
    if not isinstance(envelope, dict) or envelope.get("format") != 1:
        raise MarketplaceError("invalid_catalog", "插件市场目录格式无法识别。", 502)
    payload = envelope.get("payload")
    signature = envelope.get("signature")
    if not isinstance(payload, dict) or not isinstance(signature, dict):
        raise MarketplaceError("invalid_catalog", "插件市场目录缺少签名。", 502)
    if signature.get("algorithm") != "ed25519":
        raise MarketplaceError("invalid_catalog", "插件市场目录签名算法不受支持。", 502)
    signature_value = signature.get("signature")
    if not isinstance(signature_value, str):
        raise MarketplaceError("invalid_catalog", "插件市场目录签名不完整。", 502)
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64, validate=True)).verify(
            base64.b64decode(signature_value, validate=True), canonical_json(payload)
        )
    except (InvalidSignature, ValueError) as exc:
        raise MarketplaceError("invalid_catalog", "插件市场目录验签失败。", 502) from exc
    return payload


def _cache_path(runtime: Any) -> Path:
    configured = str(_config(runtime).get("cache_path") or "").strip()
    if configured:
        return Path(configured).expanduser()
    plugins_dir = Path(str((runtime.config.get("storage") or {}).get("plugins_dir") or "plugins"))
    return (plugins_dir / "data" / "market-cache.json").expanduser()


def _read_cached_catalog(runtime: Any) -> dict[str, Any] | None:
    path = _cache_path(runtime)
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    envelope = cached.get("envelope") if isinstance(cached, dict) else None
    if not isinstance(envelope, dict):
        return None
    try:
        payload = verify_catalog(envelope, _catalog_key(runtime))
    except MarketplaceError:
        return None
    plugins = payload.get("plugins")
    if not isinstance(plugins, list):
        return None
    return {
        "revision": str(envelope.get("revision") or ""),
        "generated_at": str(payload.get("generated_at") or ""),
        "plugins": [row for row in plugins if isinstance(row, dict)],
        "cached": True,
        "cached_at": str(cached.get("fetched_at") or ""),
    }


def _write_cached_catalog(runtime: Any, envelope: dict[str, Any]) -> None:
    path = _cache_path(runtime)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps({
                "fetched_at": datetime.now(UTC).isoformat(),
                "envelope": envelope,
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    except OSError:
        # A missing cache must never break a live market fetch.
        pass


def fetch_catalog(runtime: Any) -> dict[str, Any]:
    try:
        raw = _request(runtime, "/catalog")
    except MarketplaceError as exc:
        if exc.code != "market_unavailable":
            raise
        cached = _read_cached_catalog(runtime)
        if cached is not None:
            return cached
        raise
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketplaceError("invalid_catalog", "插件市场目录不是合法 JSON。", 502) from exc
    payload = verify_catalog(envelope, _catalog_key(runtime))
    plugins = payload.get("plugins")
    if not isinstance(plugins, list):
        raise MarketplaceError("invalid_catalog", "插件市场目录缺少插件列表。", 502)
    _write_cached_catalog(runtime, envelope)
    return {
        "revision": str(envelope.get("revision") or ""),
        "generated_at": str(payload.get("generated_at") or ""),
        "plugins": [row for row in plugins if isinstance(row, dict)],
        "cached": False,
    }


def _select_version(plugin: dict[str, Any], version: str | None) -> dict[str, Any]:
    versions = [
        row for row in plugin.get("versions") or []
        if isinstance(row, dict) and not row.get("revoked")
        and isinstance(row.get("version"), str) and row["version"].strip()
    ]
    if version:
        for row in versions:
            if row.get("version") == version:
                return row
        raise MarketplaceError("version_not_found", "插件市场没有这个版本。", 404)
    if not versions:
        raise MarketplaceError("version_not_found", "插件没有可用版本。", 404)
    return versions[0]


def install(
    runtime: Any, plugin_id: str, version: str | None = None, *,
    trust: bool = False, fingerprint: str = "", archive_sha256: str = "",
) -> dict[str, Any]:
    catalog = fetch_catalog(runtime)
    plugin = next((row for row in catalog["plugins"] if row.get("id") == plugin_id), None)
    if plugin is None:
        raise MarketplaceError("plugin_not_found", "插件市场没有这个插件。", 404)
    selected = _select_version(plugin, version)
    try:
        blob = _request(runtime, str(selected["download_path"]))
    except KeyError as exc:
        raise MarketplaceError("invalid_catalog", "插件版本缺少下载地址。", 502) from exc
    expected = str(selected.get("sha256") or "")
    if expected and hashlib.sha256(blob).hexdigest() != expected:
        raise MarketplaceError("checksum_mismatch", "下载的插件包摘要不匹配。", 502)
    try:
        verified = verify_package(blob)
    except PluginPackageError as exc:
        raise MarketplaceError(exc.code, str(exc), 400) from exc
    if verified.manifest.id != plugin_id or verified.manifest.version != selected["version"]:
        raise MarketplaceError("package_mismatch", "下载的包与所选插件或版本不一致。", 409)
    if (trust or archive_sha256) and fingerprint != verified.fingerprint:
        raise MarketplaceError("fingerprint_mismatch", "发布者指纹与确认时不一致，请重新核对。", 409)
    try:
        require_runtime(declarative=verified.manifest.is_declarative)
    except SandboxUnavailable as exc:
        raise MarketplaceError(exc.code, str(exc), 409) from exc

    permissions = selected.get("permissions", plugin.get("permissions"))
    if (
        (archive_sha256 and archive_sha256 != verified.archive_sha256)
        or selected.get("runtime", plugin.get("runtime")) not in (None, verified.manifest.runtime)
        or selected.get("publisher_fingerprint", plugin.get("publisher_fingerprint"))
        not in (None, "", verified.fingerprint)
        or (permissions is not None and (
            not isinstance(permissions, list) or not all(isinstance(item, str) for item in permissions)
            or sorted(permissions) != sorted(verified.manifest.permissions)
        ))
    ):
        raise MarketplaceError("package_mismatch", "签名包与目录或确认内容不一致，请刷新后重新核对。", 409)

    manager = get_plugin_manager()
    previous = manager.get(plugin_id)
    if previous and previous.fingerprint != verified.fingerprint:
        raise MarketplaceError("publisher_changed", "发布者指纹与已安装版本不一致，已保留原版本。", 409)
    trust_store = manager.trust_store
    try:
        trusted = trust_store.is_trusted(verified.fingerprint, verified.public_key_b64)
    except PluginTrustError as exc:
        raise MarketplaceError(exc.code, str(exc), 409) from exc
    if not archive_sha256 or (not trusted and not trust):
        raise MarketplaceError(
            "review_required" if trusted else "untrusted_publisher",
            "请确认插件包及权限。" if trusted else "发布者尚未被信任。",
            409,
            {
                "name": verified.manifest.name,
                "fingerprint": verified.fingerprint,
                "publisher": verified.manifest.publisher,
                "public_key": verified.public_key_b64,
                "permissions": list(verified.manifest.permissions),
                "runtime": verified.manifest.runtime,
                "archive_sha256": verified.archive_sha256,
            },
        )
    try:
        if not trusted:
            trust_store.trust(
                fingerprint=verified.fingerprint,
                publisher=verified.manifest.publisher,
                public_key=verified.public_key_b64,
            )
        manager.install_verified(verified, update=True)
    except PluginTrustError as exc:
        raise MarketplaceError(exc.code, str(exc), 409) from exc
    except Exception as exc:
        raise MarketplaceError("install_failed", f"插件安装失败：{exc}", 400) from exc
    return {"id": plugin_id, "version": verified.manifest.version, "fingerprint": verified.fingerprint}
