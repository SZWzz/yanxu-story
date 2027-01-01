"""Plugin host: signed packages, subprocess runtime, permissions and hot reload.

2026-12-14 replaced the old "import any ``plugins/*.py`` inside the app process" model.
A plugin is now a verified ``.yxplugin`` package extracted under
``<plugins_dir>/packages/<id>/`` and executed by :class:`PluginProcess` in its own
(sandboxed where the platform allows) process. This module owns discovery, state,
permission filtering and hook dispatch; it never imports plugin code.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .path_safety import has_link_below, portable_member
from .plugin_environment import PluginEnvironmentError, site_packages_for
from .plugin_installation import prepare_install, switch_install
from .plugin_packages import PluginManifest, VerifiedPackage, parse_manifest, verify_installed_copy
from .plugin_sandbox.runtime import PluginProcess, PluginProcessError
from .plugin_settings_store import read_preferences, write_preferences
from .plugin_tool_errors import PluginToolError
from .plugin_trust import PluginTrustStore

logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class HookSpec:
    """Calling convention for one hook: the one argument a plugin may replace."""

    subject: str | None = None
    subject_type: type | None = None


HOOK_SPECS: dict[str, HookSpec] = {
    "on_app_startup": HookSpec(),
    "on_app_shutdown": HookSpec(),
    "on_note_create": HookSpec(subject="initial_content", subject_type=str),
    "on_note_save": HookSpec(subject="content", subject_type=str),
    "on_note_load": HookSpec(subject="content", subject_type=str),
    "on_note_delete": HookSpec(),
    "on_search": HookSpec(subject="results", subject_type=list),
    # WP-13: read-only advisory findings from the current chapter snapshot.
    "on_chapter_audit": HookSpec(),
}

# Hooks that carry note text or search results: a plugin needs notes:read to see them.
CONTENT_HOOKS = frozenset({"on_note_create", "on_note_save", "on_note_load", "on_search"})
# Hooks whose return value writes content back: notes:write is required to accept it.
WRITE_HOOKS = frozenset({"on_note_create", "on_note_save"})
MAX_CONSECUTIVE_FAILURES = 3
CHAPTER_AUDIT_TIMEOUT_SECONDS = 5.0
_HARD_FAILURE_CODES = frozenset({"sandbox_unavailable", "windows_appcontainer_unavailable"})


class PluginRouteError(RuntimeError):
    def __init__(self, code: str, status: int, message: str):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass
class InstalledPlugin:
    manifest: PluginManifest
    package_dir: Path
    data_dir: Path
    site_packages: tuple[Path, ...]
    fingerprint: str
    enabled: bool = True
    process: PluginProcess | None = None
    error: str | None = None
    consecutive_failures: int = 0
    circuit_open: bool = False
    integrity_broken: bool = False

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.running


def _site_packages_for(data_dir: Path) -> tuple[Path, ...]:
    return site_packages_for(data_dir)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _missing_host_api() -> Any:
    raise PluginToolError("host_api_unavailable", "插件宿主 API 不可用")


class PluginManager:
    """Discovery, state and dispatch for signed plugin packages."""

    def __init__(
        self,
        plugins_dir: str | Path,
        notes_dir: str | Path | None = None,
        config: dict | None = None,
        *,
        trust_store: PluginTrustStore | None = None,
        process_factory: Any = PluginProcess,
        story_api: Any = None,
    ):
        self.plugins_dir = Path(plugins_dir).expanduser().resolve()
        self.notes_dir = Path(notes_dir) if notes_dir else None
        self.app_config = config or {}
        self.packages_dir = self.plugins_dir / "packages"
        self.data_dir = self.plugins_dir / "data"
        self.config_file = self.plugins_dir / "plugin_config.json"
        self.trust_store = trust_store or PluginTrustStore()
        self._process_factory = process_factory
        self.story_api = story_api
        self._default_project_id = str(
            (self.app_config.get("story") or {}).get("project_id") or "default"
        )
        self._plugins: dict[str, InstalledPlugin] = {}
        self._lock = threading.RLock()
        self._warned_legacy: set[str] = set()
        self.packages_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.scan()

    # ── discovery & state ────────────────────────────────────────────────

    def scan(self) -> None:
        """Load installed package metadata. Never imports plugin code."""
        with self._lock:
            self._plugins = {}
            state_error = None
            try:
                state = self._load_state()
            except PluginToolError as exc:
                state, state_error = {}, str(exc)
                logger.warning("%s", state_error)
            for entry in sorted(self.packages_dir.iterdir()) if self.packages_dir.exists() else []:
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
                plugin = self._load_installed(entry)
                if plugin is None:
                    continue
                # A tampered/broken package stays disabled until reinstalled; saved
                # state must not re-enable code the host just refused.
                if state_error and not plugin.error:
                    plugin.error = state_error
                plugin.enabled = not plugin.error and state.get(plugin.manifest.id, True)
                self._plugins[plugin.manifest.id] = plugin
            self._warn_legacy_files()

    def _load_installed(self, package_dir: Path) -> InstalledPlugin | None:
        metadata_path = package_dir / ".installed.json"
        manifest_path = package_dir / "manifest.json"
        try:
            if has_link_below(self.plugins_dir, manifest_path) or manifest_path.stat().st_nlink != 1:
                raise PermissionError("插件清单不能是链接")
            manifest = parse_manifest(manifest_path.read_bytes())
        except Exception as exc:
            logger.error("Plugin package %s is unreadable: %s", package_dir.name, exc)
            return None
        if manifest.id != package_dir.name:
            logger.error(
                "Plugin package %s declares id %s; ignored", package_dir.name, manifest.id
            )
            return None
        try:
            if has_link_below(package_dir, metadata_path) or metadata_path.stat().st_nlink != 1:
                raise PermissionError("插件安装记录不能是链接")
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return self._broken(manifest, package_dir, "无法读取插件安装记录，请重新安装。")
        files = metadata.get("files") if isinstance(metadata, dict) else None
        if not isinstance(files, dict) or "manifest.json" not in files:
            return self._broken(manifest, package_dir, "插件安装记录不完整，请重新安装。")
        for relative, digest in files.items():
            if not portable_member(relative):
                return self._broken(manifest, package_dir, "插件安装记录中的文件路径无效，请重新安装。")
            target = package_dir / relative
            try:
                if (has_link_below(package_dir, target) or not target.is_file()
                        or target.stat().st_nlink != 1 or _digest(target) != digest):
                    return self._broken(
                        manifest, package_dir, f"文件在安装后被改动：{relative}"
                    )
            except OSError as exc:
                return self._broken(manifest, package_dir, f"读不到 {relative}：{exc}")
        sites = ()
        if not manifest.is_declarative and any(path.startswith("wheels/") for path in files):
            try:
                sites = _site_packages_for(self.data_dir / manifest.id)
            except (OSError, PluginEnvironmentError) as exc:
                return self._broken(manifest, package_dir, f"无法读取插件依赖：{exc}")
        return InstalledPlugin(
            manifest=manifest,
            package_dir=package_dir,
            data_dir=self.data_dir / manifest.id,
            site_packages=sites,
            fingerprint=str(metadata.get("fingerprint") or ""),
        )

    def _broken(self, manifest: PluginManifest, package_dir: Path, error: str) -> InstalledPlugin:
        logger.error("Plugin %s refused: %s", manifest.id, error)
        return InstalledPlugin(
            manifest=manifest,
            package_dir=package_dir,
            data_dir=self.data_dir / manifest.id,
            site_packages=(),
            fingerprint="",
            enabled=False,
            error=error,
            circuit_open=True,
            integrity_broken=True,
        )

    def _warn_legacy_files(self) -> None:
        legacy = sorted(
            path.name for path in self.plugins_dir.glob("*.py") if not path.name.startswith("_")
        )
        new = [name for name in legacy if name not in self._warned_legacy]
        if new:
            self._warned_legacy.update(new)
            logger.warning(
                "Ignoring legacy plugins/*.py (%s). Plugins must now be signed .yxplugin packages.",
                ", ".join(new),
            )

    def _load_state(self) -> dict[str, bool]:
        return read_preferences(self.plugins_dir, self.config_file, switches=True)

    def _save_switch(self, plugin_id: str, enabled: bool | None) -> None:
        state = self._load_state()
        if enabled is None:
            state.pop(plugin_id, None)
        else:
            state[plugin_id] = enabled
        write_preferences(self.plugins_dir, self.config_file, state)

    # ── lifecycle ─────────────────────────────────────────────────────────

    def _verify_worker_copy(self, plugin: InstalledPlugin, directory: Path) -> None:
        trusted = self.trust_store.get(plugin.fingerprint)
        verify_installed_copy(
            directory, plugin.manifest, plugin.fingerprint, trusted.public_key if trusted else None,
        )

    def _ensure_process(
        self,
        plugin: InstalledPlugin,
        *,
        notes_dir: str | Path | None = None,
        project_id: str | None = None,
    ) -> PluginProcess:
        if plugin.manifest.is_declarative:
            raise PluginProcessError(
                "declarative_no_process",
                "声明式插件不启动 Python 子进程；不应走到进程运行时",
            )
        wanted_notes = None
        if notes_dir is not None and "notes:read" in plugin.manifest.permissions:
            wanted_notes = Path(notes_dir).expanduser().resolve()
        wanted_project = project_id or self._default_project_id
        with self._lock:
            try:
                wanted_config = self.get_settings_for(plugin)
            except PluginToolError as exc:
                fault = PluginProcessError(exc.code, str(exc))
                self._record_runtime_failure(plugin, fault)
                raise fault from exc
            if plugin.process is not None:
                notes_compatible = (
                    wanted_notes is None
                    or plugin.process.notes_read_dir == wanted_notes
                )
                if (
                    plugin.process.running and notes_compatible
                    and plugin.process.project_id == wanted_project
                    and getattr(plugin.process, "config", {}) == wanted_config
                ):
                    return plugin.process
                # A different project's search needs a different read-only mount; a
                # changed setting only reaches worker ``ctx.config`` at initialize.
                plugin.process.stop()
                plugin.process = None
            process = self._process_factory(
                plugin_id=plugin.manifest.id,
                package_dir=plugin.package_dir,
                storage_dir=plugin.data_dir / "storage",
                publisher_fingerprint=plugin.fingerprint,
                plugins_root=self.plugins_dir,
                verify_worker_copy=lambda directory: self._verify_worker_copy(plugin, directory),
                entry=plugin.manifest.entry,
                permissions=plugin.manifest.permissions,
                site_packages=plugin.site_packages,
                notes_read_dir=wanted_notes,
                project_id=wanted_project,
                config=wanted_config,
                host_handler=lambda name, arguments, _plugin=plugin, _project=wanted_project: (
                    self.story_api.call(
                        plugin_id=_plugin.manifest.id,
                        permissions=_plugin.manifest.permissions,
                        project_id=_project,
                        name=name,
                        arguments=arguments,
                    ) if self.story_api is not None else _missing_host_api()
                ),
            )
            try:
                process.start()
            except PluginProcessError as exc:
                self._record_runtime_failure(plugin, exc)
                raise
            plugin.process = process
            logger.info(
                "Plugin '%s': started (sandboxed%s)",
                plugin.manifest.id,
                ", notes read-only" if wanted_notes else "",
            )
            return process

    def _record_runtime_failure(self, plugin: InstalledPlugin, exc: PluginProcessError) -> None:
        with self._lock:
            if plugin.process is not None:
                try:
                    plugin.process.stop()
                except Exception:  # noqa: BLE001
                    pass
                plugin.process = None
            plugin.error = str(exc)
            plugin.consecutive_failures += 1
            if exc.code in _HARD_FAILURE_CODES or plugin.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                plugin.circuit_open = True

    def _clear_runtime_failure(self, plugin: InstalledPlugin) -> None:
        plugin.error = None
        plugin.consecutive_failures = 0
        plugin.circuit_open = False

    def start_all(self) -> None:
        for plugin in list(self._plugins.values()):
            if not plugin.enabled or plugin.circuit_open:
                continue
            if plugin.manifest.is_declarative:
                # 声明式插件不拉起 Python 子进程、不建 venv、不依赖 OS 进程沙箱。
                continue
            try:
                self._ensure_process(plugin)
            except PluginProcessError as exc:
                logger.warning("Plugin %s did not start: %s", plugin.manifest.id, exc)

    def stop_all(self) -> None:
        with self._lock:
            for plugin in self._plugins.values():
                if plugin.process is not None:
                    plugin.process.stop()
                    plugin.process = None

    def reload(self) -> None:
        """Re-scan packages after install/uninstall/upgrade; processes are stopped first."""
        self.stop_all()
        self.scan()

    def install_verified(self, verified: VerifiedPackage, *, update: bool = False) -> dict[str, Any]:
        plugin_id = verified.manifest.id
        previous = self.get(plugin_id)
        if previous and not update:
            raise PluginToolError("already_installed", "这个插件已经安装。")
        if previous and previous.fingerprint != verified.fingerprint:
            raise PluginToolError("publisher_changed", "发布者指纹与已安装版本不一致。")
        # Do not block other plugins or their state reads while pip is running.
        with prepare_install(self.plugins_dir, verified) as stage, self._lock:
            if self.get(plugin_id) is not previous or (not previous and (self.packages_dir / plugin_id).exists()):
                raise PluginToolError("install_conflict", "插件目录已变化，请刷新插件列表。")
            try:
                with switch_install(self.plugins_dir, plugin_id, stage):
                    result = self.activate_install(plugin_id)
                    if update and (not result["enabled"] or result.get("error")):
                        raise PluginToolError("install_failed", result.get("error") or "未能启用插件")
                    return result
            except Exception:
                self.restore_install(plugin_id, previous)
                raise

    def activate_install(self, plugin_id: str) -> dict[str, Any]:
        """Replace just the selected package. Other workers keep their project and session."""
        with self._lock:
            installed = self._load_installed(self.packages_dir / plugin_id)
            if installed is None or installed.integrity_broken:
                raise PluginToolError("invalid_install", "无法确认安装包的完整性，请重新安装。")
            previous = self._plugins.get(plugin_id)
            if previous and previous.process is not None:
                previous.process.stop()
                previous.process = None
            installed.enabled = False
            self._plugins[plugin_id] = installed
            return self.enable_plugin(plugin_id)

    def restore_install(self, plugin_id: str, previous: InstalledPlugin | None) -> None:
        """Reinstate the previous switch and package after rolling back a failed upgrade."""
        with self._lock:
            current = self._plugins.get(plugin_id)
            if current is previous:
                return
            if current and current.process:
                current.process.stop()
            if previous is None:
                self._plugins.pop(plugin_id, None)
                self._save_switch(plugin_id, None)
                return
            self._plugins[plugin_id] = previous
            self._save_switch(plugin_id, previous.enabled)
            if previous.enabled and not previous.circuit_open and not previous.manifest.is_declarative:
                try:
                    self._ensure_process(previous)
                except PluginProcessError as exc:
                    logger.warning("Plugin %s restored but did not start: %s", plugin_id, exc)

    def enable_plugin(self, plugin_id: str) -> dict[str, Any]:
        with self._lock:
            plugin = self._require(plugin_id)
            if plugin.integrity_broken:
                return self.describe(plugin)
            self._save_switch(plugin_id, True)
            plugin.enabled = True
            self._clear_runtime_failure(plugin)
            if not plugin.manifest.is_declarative:
                try:
                    self._ensure_process(plugin)
                except PluginProcessError as exc:
                    logger.warning("Plugin %s enabled but did not start: %s", plugin_id, exc)
            return self.describe(plugin)

    def disable_plugin(self, plugin_id: str) -> dict[str, Any]:
        with self._lock:
            plugin = self._require(plugin_id)
            plugin.enabled = False
            if plugin.process is not None:
                plugin.process.stop()
                plugin.process = None
            try:
                self._save_switch(plugin_id, False)
            except PluginToolError as exc:
                plugin.error = "插件已在本次运行中停用，未能保存开关。请在重启前检查插件目录。"
                raise PluginToolError(exc.code, plugin.error) from exc
            return self.describe(plugin)

    def uninstall(self, plugin_id: str) -> None:
        with self._lock:
            plugin = self._require(plugin_id)
            # Persist the disabled state before touching either directory. If the
            # files are in use a restart must not bring the old plugin back.
            self.disable_plugin(plugin_id)
            try:
                targets = (plugin.data_dir, plugin.package_dir)
                if any(has_link_below(self.plugins_dir, path) for path in targets):
                    raise OSError("linked plugin directory")
                for path in targets:
                    if path.exists():
                        shutil.rmtree(path)
            except OSError as exc:
                plugin.error = "插件已停用，部分文件无法删除。请检查文件占用和目录权限后重试卸载。"
                raise PluginToolError("uninstall_incomplete", plugin.error) from exc
            self._plugins.pop(plugin_id, None)
            try:
                self._save_switch(plugin_id, None)
            except PluginToolError:
                # The remaining disabled entry is harmless. The package is gone.
                logger.warning("Disabled plugin entry retained after removing %s", plugin_id)

    # ── dispatch ──────────────────────────────────────────────────────────

    def dispatch(self, hook_name: str, **kwargs: Any) -> Any:
        spec = HOOK_SPECS.get(hook_name)
        if spec is None:
            logger.error("Unknown hook '%s' - not dispatched", hook_name)
            return None
        subject = spec.subject
        value = kwargs.get(subject) if subject else None
        # Not a plugin argument: a read-only notes mount for plugins that scan the vault
        # (the @tasks search hook). Removed before the hook call.
        notes_dir = kwargs.pop("notes_dir", None)
        project_id = kwargs.pop("project_id", None)

        if hook_name == "on_chapter_audit":
            return self._dispatch_chapter_audit(
                kwargs.get("snapshot"), project_id=project_id
            )

        for plugin in sorted(self._plugins.values(), key=lambda row: row.manifest.id):
            if not plugin.enabled or plugin.circuit_open:
                continue
            if plugin.manifest.is_declarative:
                # 声明式插件不提供代码钩子。
                continue
            permissions = set(plugin.manifest.permissions)
            if hook_name in CONTENT_HOOKS and "notes:read" not in permissions:
                continue
            try:
                process = self._ensure_process(
                    plugin,
                    notes_dir=notes_dir if hook_name == "on_search" else None,
                    project_id=project_id,
                )
                result = process.hook(hook_name, **kwargs)
            except PluginProcessError as exc:
                self._record_runtime_failure(plugin, exc)
                logger.warning("Plugin %s failed in %s: %s", plugin.manifest.id, hook_name, exc)
                continue
            self._clear_runtime_failure(plugin)
            if not isinstance(result, dict) or not result.get("handled"):
                continue
            if not subject:
                continue
            returned = result.get("result")
            if returned is None:
                continue
            if spec.subject_type and not isinstance(returned, spec.subject_type):
                logger.error(
                    "Plugin %s returned %s from %s, expected %s - ignoring",
                    plugin.manifest.id, type(returned).__name__, hook_name,
                    spec.subject_type.__name__,
                )
                continue
            if hook_name in WRITE_HOOKS and "notes:write" not in permissions:
                continue
            value = returned
        return value

    def _dispatch_chapter_audit(
        self, snapshot: Any, *, project_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Run advisory ``on_chapter_audit`` hooks with a hard 5 second timeout.

        A plugin that times out, crashes or returns malformed data never raises
        into the caller: the author's save flow always sees an empty/advisory
        finding list and the plugin circuit breaker records the failure.
        """
        from .plugin_chapter_audit import normalize_plugin_findings

        findings: list[dict[str, Any]] = []
        if not isinstance(snapshot, dict) or not snapshot:
            return findings
        for plugin in sorted(self._plugins.values(), key=lambda row: row.manifest.id):
            if not plugin.enabled or plugin.circuit_open:
                continue
            if plugin.manifest.is_declarative:
                continue
            if "story:read" not in plugin.manifest.permissions:
                continue
            try:
                process = self._ensure_process(plugin, project_id=project_id)
                hook = getattr(process, "hook", None)
                if hook is None:
                    continue
                had_hook_timeout = hasattr(process, "hook_timeout")
                saved_hook_timeout = (
                    getattr(process, "hook_timeout", None) if had_hook_timeout else None
                )
                if had_hook_timeout:
                    process.hook_timeout = min(
                        float(
                            saved_hook_timeout
                            if saved_hook_timeout is not None
                            else CHAPTER_AUDIT_TIMEOUT_SECONDS
                        ),
                        CHAPTER_AUDIT_TIMEOUT_SECONDS,
                    )
                try:
                    try:
                        result = hook("on_chapter_audit", snapshot=snapshot)
                    except TypeError as exc:
                        if "snapshot" not in str(exc) and "keyword argument" not in str(exc):
                            raise
                        # Minimal test doubles may accept the hook call without kwargs.
                        result = hook("on_chapter_audit", {"snapshot": snapshot})
                finally:
                    if had_hook_timeout:
                        process.hook_timeout = saved_hook_timeout
            except PluginProcessError as exc:
                self._record_runtime_failure(plugin, exc)
                if exc.code == "timeout":
                    plugin.circuit_open = True
                logger.warning(
                    "Plugin %s failed in on_chapter_audit: %s", plugin.manifest.id, exc
                )
                continue
            except Exception as exc:  # noqa: BLE001 - audit must never block author saves
                self._record_runtime_failure(
                    plugin, PluginProcessError("audit_failed", str(exc))
                )
                logger.warning(
                    "Plugin %s raised in on_chapter_audit: %s", plugin.manifest.id, exc
                )
                continue
            self._clear_runtime_failure(plugin)
            if isinstance(result, dict):
                payload = result.get("result") if result.get("handled") is not False else None
                if isinstance(payload, dict):
                    payload = payload.get("findings", payload)
                findings.extend(normalize_plugin_findings(plugin.manifest.id, payload))
            else:
                findings.extend(normalize_plugin_findings(plugin.manifest.id, result))
        return findings

    # ── HTTP proxy ────────────────────────────────────────────────────────

    def route(
        self,
        plugin_id: str,
        *,
        method: str,
        path: str,
        query: str,
        headers: dict[str, str],
        body: bytes,
        notes_dir: str | Path | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            raise PluginRouteError("plugin_not_found", 404, f"插件 {plugin_id} 不存在")
        if not plugin.enabled:
            raise PluginRouteError("plugin_disabled", 404, f"插件 {plugin_id} 已停用")
        if plugin.circuit_open:
            raise PluginRouteError("plugin_error", 502, plugin.error or f"插件 {plugin_id} 运行出错，已暂停使用。")
        if plugin.manifest.is_declarative:
            raise PluginRouteError("declarative_no_routes", 404, "声明式插件不提供自己的 HTTP 路由")
        try:
            process = self._ensure_process(plugin, notes_dir=notes_dir, project_id=project_id)
            response = process.route(
                method=method, path=path, query=query, headers=headers, body=body
            )
            self._clear_runtime_failure(plugin)
            return response
        except PluginProcessError as exc:
            self._record_runtime_failure(plugin, exc)
            raise PluginRouteError(exc.code, 502, str(exc)) from exc

    # ── Settings ──────────────────────────────────────────────────────────

    def get_settings(self, plugin_id: str) -> dict[str, Any]:
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            raise PluginToolError("plugin_not_found", f"插件 {plugin_id} 不存在")
        return self.get_settings_for(plugin)

    def get_settings_for(self, plugin: InstalledPlugin) -> dict[str, Any]:
        """Effective settings for an installed plugin (defaults + stored values)."""
        schema = plugin.manifest.settings_schema or {}
        values: dict[str, Any] = {
            name: spec["default"]
            for name, spec in (schema.get("properties") or {}).items()
            if isinstance(spec, dict) and "default" in spec
        }
        path = plugin.data_dir / "settings.json"
        values.update(read_preferences(self.plugins_dir, path))
        return values

    def save_settings(self, plugin_id: str, values: dict[str, Any]) -> dict[str, Any]:
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            raise PluginToolError("plugin_not_found", f"插件 {plugin_id} 不存在")
        schema = plugin.manifest.settings_schema
        if schema is None:
            raise PluginToolError("settings_unavailable", f"插件 {plugin_id} 没有声明设置")
        from jsonschema import Draft202012Validator
        from jsonschema.exceptions import ValidationError

        try:
            Draft202012Validator(schema).validate(values)
        except ValidationError as exc:
            raise PluginToolError("invalid_settings", f"设置不合法：{exc.message}") from exc
        with self._lock:
            if self._plugins.get(plugin_id) is not plugin:
                raise PluginToolError("plugin_changed", "插件已更改，请重新读取设置。")
            target = plugin.data_dir / "settings.json"
            # Check again immediately before replacing an existing document.
            read_preferences(self.plugins_dir, target)
            write_preferences(self.plugins_dir, target, values)
            # The next worker must initialize with the saved configuration.
            if plugin.process is not None:
                plugin.process.stop()
                plugin.process = None
            return self.get_settings_for(plugin)

    # ── Agent tools ───────────────────────────────────────────────────────

    def call_tool(
        self,
        plugin_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        project_id: str | None = None,
        notes_dir: str | Path | None = None,
        agent_binding: tuple[str, PluginManifest] | None = None,
    ) -> Any:
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            raise PluginToolError("plugin_not_found", f"插件 {plugin_id} 不存在")
        if not plugin.enabled:
            raise PluginToolError("plugin_disabled", f"插件 {plugin_id} 已停用")
        if agent_binding is not None and (
            os.environ.get("STORYIDE_PLUGIN_TOOLS", "").strip() == "0"
            or "agent:tools" not in plugin.manifest.permissions
            or agent_binding != (plugin.fingerprint, plugin.manifest)
        ):
            raise PluginToolError("plugin_binding_changed", "插件或工具授权已变更，请重新加载工具。")
        if plugin.circuit_open:
            raise PluginToolError("plugin_error", plugin.error or f"插件 {plugin_id} 运行出错，已暂停使用。")
        if plugin.manifest.is_declarative:
            raise PluginToolError("declarative_no_tools", "声明式插件不提供可执行工具")
        spec = next((tool for tool in plugin.manifest.tools if tool.name == tool_name), None)
        if spec is None:
            raise PluginToolError("unknown_tool", f"插件 {plugin_id} 没有工具 {tool_name}")
        try:
            process = self._ensure_process(plugin, project_id=project_id, notes_dir=notes_dir)
            result = process.call_tool(tool_name, arguments, timeout=spec.timeout_seconds)
            self._clear_runtime_failure(plugin)
        except PluginProcessError as exc:
            self._record_runtime_failure(plugin, exc)
            raise PluginToolError(exc.code, str(exc)) from exc
        serialized = json.dumps(result, ensure_ascii=False)
        if len(serialized) > 20_000:
            raise PluginToolError(
                "result_too_large", f"插件工具 {tool_name} 的结果超过 20,000 字符"
            )
        return result

    def agent_tool_definitions(self) -> list[Any]:
        """Wrap enabled plugin tools as the server-owned ToolDefinition contract.

        The signatures/approval/audit remain the existing gateway; this method only
        supplies the catalog entry and an RPC handler. Phase 1 exposes read-only tools.
        """
        if os.environ.get("STORYIDE_PLUGIN_TOOLS", "").strip() == "0":
            return []
        from jsonschema import Draft202012Validator

        from .agent_tool_contracts import RawArgumentContract, ToolDefinition
        from .agent_tool_outcomes import ToolRejected

        definitions: list[Any] = []
        for plugin in sorted(self._plugins.values(), key=lambda row: row.manifest.id):
            if not plugin.enabled or plugin.circuit_open:
                continue
            if "agent:tools" not in plugin.manifest.permissions:
                continue
            for spec in plugin.manifest.tools:
                name = f"plugin_{plugin.manifest.id}_{spec.name}"
                schema = spec.input_schema
                version = hashlib.sha256(
                    json.dumps(
                        {"plugin": plugin.manifest.id, "version": plugin.manifest.version, "schema": schema},
                        ensure_ascii=False,
                        sort_keys=True,
                    ).encode("utf-8")
                ).hexdigest()[:16]

                def validate(arguments: Any, declared: dict = schema) -> dict:
                    payload = dict(arguments or {})
                    errors = sorted(
                        Draft202012Validator(declared).iter_errors(payload),
                        key=lambda item: list(item.path),
                    )
                    if errors:
                        raise ValueError(errors[0].message)
                    return payload

                async def handler(context: Any, arguments: Any, *, _plugin_id: str = plugin.manifest.id,
                                  _tool_name: str = spec.name,
                                  _binding: tuple[str, PluginManifest] = (plugin.fingerprint, plugin.manifest)) -> Any:
                    import asyncio

                    try:
                        return await asyncio.to_thread(
                            self.call_tool,
                            _plugin_id,
                            _tool_name,
                            dict(arguments or {}),
                            project_id=getattr(context, "project_id", None),
                            notes_dir=getattr(context, "notes_root", None),
                            agent_binding=_binding,
                        )
                    except PluginToolError as exc:
                        raise ToolRejected(f"plugin_tool_failed: {exc}") from exc

                definitions.append(ToolDefinition(
                    name=name,
                    description=f"[{plugin.manifest.name}] {spec.description}",
                    category="plugin",
                    access="read",
                    handler=handler,
                    raw_arguments=RawArgumentContract(
                        schema=lambda declared=schema: json.loads(json.dumps(declared)),
                        validate=validate,
                        version=version,
                    ),
                    max_result_chars=20_000,
                    risk_level="low",
                    requires_approval=False,
                    side_effects=(),
                    binding_metadata={
                        "plugin_id": plugin.manifest.id,
                        "plugin_tool": spec.name,
                        "plugin_version": plugin.manifest.version,
                        "publisher": plugin.manifest.publisher,
                        "fingerprint": plugin.fingerprint,
                    },
                ))
        return definitions

    # ── views ─────────────────────────────────────────────────────────────

    def describe(self, plugin: InstalledPlugin) -> dict[str, Any]:
        has_agent_tools = "agent:tools" in plugin.manifest.permissions and bool(plugin.manifest.tools)
        has_global_surface = bool(plugin.manifest.pages or plugin.manifest.slots) or any(
            perm in plugin.manifest.permissions for perm in ("notes:read", "notes:write", "provider:read")
        )
        if has_agent_tools and has_global_surface:
            scope = "global+agent"
        elif has_agent_tools:
            scope = "agent"
        else:
            scope = "global"
        if plugin.manifest.is_declarative:
            status = "running" if plugin.enabled and not plugin.error else ("error" if plugin.error else "stopped")
        else:
            status = "running" if plugin.running else ("error" if plugin.error else "stopped")
        if plugin.integrity_broken:
            mounted_skills: list[dict[str, Any]] = []
            mounted_knowledge: list[dict[str, Any]] = []
        else:
            mounted_skills = self.mounted_skills(plugin)
            mounted_knowledge = self.mounted_knowledge(plugin)
        return {
            "id": plugin.manifest.id,
            "name": plugin.manifest.name,
            "version": plugin.manifest.version,
            "enabled": plugin.enabled,
            "runtime": plugin.manifest.runtime,
            "scope": scope,
            "has_agent_tools": has_agent_tools,
            "tool_names": [f"plugin_{plugin.manifest.id}_{tool.name}" for tool in plugin.manifest.tools],
            "status": status,
            "error": plugin.error,
            "permissions": list(plugin.manifest.permissions),
            "pages": [page.as_dict() for page in plugin.manifest.pages],
            "slots": [slot.as_dict() for slot in plugin.manifest.slots],
            "settings_schema": plugin.manifest.settings_schema,
            "mounted_skills": mounted_skills,
            "mounted_knowledge": mounted_knowledge,
            "publisher": plugin.manifest.publisher,
            "fingerprint": plugin.fingerprint,
        }

    def mounted_skills(self, plugin: InstalledPlugin) -> list[dict[str, Any]]:
        """Read-only skill mounts declared by a plugin (path is package-relative)."""
        if plugin.integrity_broken:
            return []
        result: list[dict[str, Any]] = []
        root_dir = plugin.package_dir.resolve()
        for item in plugin.manifest.mounted_skills:
            relative = str(item.get("path") or "")
            target = plugin.package_dir / relative
            if target.is_symlink():
                continue
            try:
                resolved = target.resolve(strict=True)
                resolved.relative_to(root_dir)
            except (OSError, ValueError):
                continue
            if resolved.is_symlink() or not resolved.is_file():
                continue
            result.append({
                "plugin_id": plugin.manifest.id,
                "name": str(item.get("name") or ""),
                "path": relative,
                "content": resolved.read_text(encoding="utf-8", errors="replace"),
            })
        return result

    def mounted_knowledge(self, plugin: InstalledPlugin) -> list[dict[str, Any]]:
        """Read-only knowledge mounts declared by a plugin."""
        if plugin.integrity_broken:
            return []
        result: list[dict[str, Any]] = []
        root_dir = plugin.package_dir.resolve()
        for item in plugin.manifest.mounted_knowledge:
            relative = str(item.get("path") or "")
            target = plugin.package_dir / relative
            if target.is_symlink():
                continue
            try:
                resolved = target.resolve(strict=True)
                resolved.relative_to(root_dir)
            except (OSError, ValueError):
                continue
            if resolved.is_symlink() or not resolved.is_file():
                continue
            try:
                text = resolved.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            result.append({
                "plugin_id": plugin.manifest.id,
                "name": str(item.get("name") or ""),
                "title": str(item.get("title") or item.get("name") or ""),
                "path": relative,
                "content": text,
                "estimated_tokens": _estimate_knowledge_tokens(text),
            })
        return result

    # ── WP-13 read-only skill & knowledge mounts ─────────────────────────

    def plugin_skill_roots(self) -> list[tuple[str, Path]]:
        """List enabled plugins' mounted skill directories for SkillRuntime.

        Read-only: SkillRuntime only reads ``SKILL.md`` from these directories;
        project-authored skills with the same name still shadow them.
        """
        roots: list[tuple[str, Path]] = []
        for plugin in sorted(self._plugins.values(), key=lambda row: row.manifest.id):
            if not plugin.enabled or plugin.integrity_broken:
                continue
            for item in plugin.manifest.mounted_skills:
                relative = str(item.get("path") or "")
                target = plugin.package_dir / relative
                if target.is_symlink():
                    continue
                try:
                    resolved = target.resolve(strict=True)
                    resolved.relative_to(plugin.package_dir.resolve())
                except (OSError, ValueError):
                    continue
                if resolved.is_symlink() or not resolved.is_file() or resolved.name != "SKILL.md":
                    continue
                directory = resolved.parent
                if directory.exists():
                    roots.append((plugin.manifest.id, directory))
        return roots

    def search_knowledge(
        self,
        query: str,
        *,
        max_tokens: int = 2000,
        plugin_id: str | None = None,
    ) -> dict[str, Any]:
        """Bounded read-only lexical retrieval over enabled plugins' knowledge mounts.

        ``max_tokens`` defaults to 2000 and can only shrink (never exceed). The
        budget is enforced by UTF-8 byte length as a conservative token upper
        bound: Chinese characters are at most one token per character, and UTF-8
        bytes are >= character count, so ``used_bytes <= max_tokens`` guarantees
        the excerpt cannot exceed the token budget under common tokenizers.
        """
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 2000:
            raise ValueError("max_tokens must be an integer between 1 and 2000")
        clean_query = str(query or "").strip().lower()
        items: list[dict[str, Any]] = []
        used = 0
        for plugin in sorted(self._plugins.values(), key=lambda row: row.manifest.id):
            if plugin_id is not None and plugin.manifest.id != plugin_id:
                continue
            if not plugin.enabled or plugin.integrity_broken:
                continue
            for entry in self.mounted_knowledge(plugin):
                content = str(entry.get("content") or "")
                if clean_query and clean_query not in content.casefold():
                    continue
                remaining = max_tokens - used
                if remaining <= 0:
                    break
                excerpt = _knowledge_excerpt(content, clean_query, remaining)
                if not excerpt:
                    continue
                tokens = len(excerpt.encode("utf-8"))
                used += tokens
                items.append({
                    "plugin_id": entry["plugin_id"],
                    "name": entry["name"],
                    "title": entry["title"],
                    "path": entry["path"],
                    "excerpt": excerpt,
                    "truncated": len(excerpt.encode("utf-8")) < len(content.encode("utf-8")),
                    "tokens": tokens,
                })
        return {
            "query": query,
            "max_tokens": max_tokens,
            "used_tokens": used,
            "items": items,
        }

    def list_plugins(self) -> list[dict[str, Any]]:
        return [
            self.describe(plugin)
            for plugin in sorted(self._plugins.values(), key=lambda row: row.manifest.id)
        ]

    def get(self, plugin_id: str) -> InstalledPlugin | None:
        return self._plugins.get(plugin_id)

    def _require(self, plugin_id: str) -> InstalledPlugin:
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            raise KeyError(plugin_id)
        return plugin

    def __len__(self) -> int:
        return len(self._plugins)

def _estimate_knowledge_tokens(text: str) -> int:
    return len(str(text or "").encode("utf-8"))


def _knowledge_excerpt(content: str, query: str, budget_bytes: int) -> str:
    """Return up to ``budget_bytes`` UTF-8 bytes of an excerpt around the match."""
    if budget_bytes <= 0:
        return ""
    text = str(content)
    if not text:
        return ""
    start = 0
    if query:
        index = text.casefold().find(query.casefold())
        if index > 0:
            # Keep a small lead-in before the match so the excerpt reads naturally.
            start = max(0, index - 40)
    snippet = text[start:]
    encoded = snippet.encode("utf-8")
    if len(encoded) <= budget_bytes:
        return snippet
    # Drop bytes from the end and decode ignoring a possibly split UTF-8 sequence.
    return encoded[:budget_bytes].decode("utf-8", errors="ignore")
