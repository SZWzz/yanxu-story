"""本地模型设置的读取、校验、持久化和脱敏展示。

设置是运行时配置，不属于小说事实源：它保存在项目目录的隐藏文件中，
不参与正典快照和导出。环境变量仍然作为没有项目设置时的兼容回退。
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse


DEFAULTS = {
    "base_url": "https://api.openai.com/v1",
    "api_key": "",
    "model": "gpt-4o-mini",
}
SETTINGS_DIR = ".storyos"
SETTINGS_FILENAME = "settings.json"
_KEYS = tuple(DEFAULTS)
_runtime_root: Path | None = None
_SETTINGS_LOCK = threading.Lock()


class SettingsError(ValueError):
    """模型设置无效或设置文件损坏。"""


def configure(root: str | Path | None) -> None:
    """指定当前本地服务使用的项目设置目录。"""
    global _runtime_root
    _runtime_root = Path(root).expanduser().resolve() if root is not None else None


def _resolve_root(root: str | Path | None = None) -> Path | None:
    if root is not None:
        return Path(root).expanduser().resolve()
    return _runtime_root


def settings_path(root: str | Path | None = None) -> Path:
    resolved = _resolve_root(root)
    if resolved is None:
        raise SettingsError("未指定项目目录")
    return resolved / SETTINGS_DIR / SETTINGS_FILENAME


def _read_file(root: str | Path | None = None) -> dict:
    path = settings_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise SettingsError(f"设置文件损坏: {path}: {exc}")
    if not isinstance(data, dict):
        raise SettingsError(f"设置文件必须是 JSON 对象: {path}")
    return data


def _environment_config() -> dict:
    return {
        "base_url": os.environ.get("STORYOS_BASE_URL", DEFAULTS["base_url"]),
        "api_key": os.environ.get("STORYOS_API_KEY", DEFAULTS["api_key"]),
        "model": os.environ.get("STORYOS_MODEL", DEFAULTS["model"]),
    }


def _validate(config: dict) -> dict:
    base_url = str(config.get("base_url", "")).strip().rstrip("/")
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SettingsError("Base URL 必须是 http(s) 地址")

    model = str(config.get("model", "")).strip()
    if not model:
        raise SettingsError("模型名称不能为空")
    if len(model) > 200:
        raise SettingsError("模型名称过长")

    api_key = config.get("api_key", "")
    if api_key is None:
        api_key = ""
    api_key = str(api_key).strip()
    return {"base_url": base_url, "api_key": api_key, "model": model}


def load(root: str | Path | None = None) -> dict:
    """读取有效配置，优先级为项目文件 > 环境变量 > 默认值。"""
    config = _environment_config()
    if _resolve_root(root) is not None:
        stored = _read_file(root)
        for key in _KEYS:
            if key in stored:
                config[key] = stored[key]
    return _validate(config)


def resolve(root: str | Path | None = None, values: dict | None = None) -> dict:
    """将未保存的表单值合并到当前配置，用于连接测试。"""
    config = load(root)
    values = values or {}
    for key in ("base_url", "model"):
        if key in values and values[key] is not None:
            value = str(values[key]).strip()
            if value:
                config[key] = value
    if values.get("clear_api_key"):
        config["api_key"] = ""
    elif values.get("api_key"):
        config["api_key"] = str(values["api_key"]).strip()
    return _validate(config)


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save(root: str | Path, *, base_url: str | None = None,
         model: str | None = None, api_key: str | None = None,
         clear_api_key: bool = False) -> dict:
    """保存设置；未填写 Key 时保留已有 Key，显式 clear 才删除。"""
    root = Path(root).expanduser().resolve()
    with _SETTINGS_LOCK:
        stored = _read_file(root)
        current = load(root)
        next_config = dict(current)
        if base_url is not None:
            next_config["base_url"] = base_url
        if model is not None:
            next_config["model"] = model
        if clear_api_key:
            next_config["api_key"] = ""
        elif api_key:
            next_config["api_key"] = api_key
        validated = _validate(next_config)

        payload = {key: stored[key] for key in _KEYS if key in stored}
        payload["base_url"] = validated["base_url"]
        payload["model"] = validated["model"]
        if clear_api_key or api_key:
            payload["api_key"] = validated["api_key"]
        _atomic_write(settings_path(root), payload)
    return load(root)


def _mask_key(api_key: str) -> str:
    if not api_key:
        return ""
    return "••••" + api_key[-4:] if len(api_key) > 4 else "••••"


def public(root: str | Path | None = None) -> dict:
    """返回可以安全交给浏览器的设置状态，不包含 API Key 原文。"""
    config = load(root)
    return {
        "base_url": config["base_url"],
        "model": config["model"],
        "has_api_key": bool(config["api_key"]),
        "api_key_hint": _mask_key(config["api_key"]),
        "config_file": str(settings_path(root)) if _resolve_root(root) is not None else None,
    }
