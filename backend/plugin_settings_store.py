"""Keep a missing plugin preference file distinct from an unreadable one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .path_safety import has_link_below
from .plugin_tool_errors import PluginToolError
from .provider_credentials import _atomic_write


def read_preferences(root: Path, path: Path, *, switches: bool = False) -> dict[str, Any]:
    if switches:
        code, label = "plugin_state_unavailable", "插件开关"
    else:
        code, label = "plugin_settings_unavailable", "插件设置"
    try:
        if has_link_below(root, path):
            raise ValueError("linked path")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or (switches and not all(isinstance(v, bool) for v in value.values())):
            raise ValueError("invalid settings")
        return value
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise PluginToolError(
            code, f"无法读取{label}，已保留原文件。请检查文件格式和读写权限后重试。"
        ) from exc


def write_preferences(root: Path, path: Path, values: dict[str, Any]) -> None:
    try:
        if has_link_below(root, path):
            raise ValueError("linked path")
        data = json.dumps(values, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        _atomic_write(path, data)
    except (OSError, ValueError, RecursionError) as exc:
        raise PluginToolError(
            "plugin_settings_write_failed", "无法保存插件配置，请检查文件夹权限和可用空间。"
        ) from exc
