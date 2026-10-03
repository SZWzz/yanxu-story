"""Pure Markdown field mapping for an optional world-rule owner."""

from __future__ import annotations

from typing import Any


OWNER_WORLD_FIELD = "所属世界"


def is_owner_world_field(label: Any) -> bool:
    return str(label or "").strip().casefold() in {OWNER_WORLD_FIELD.casefold(), "owner_world"}


def parse_owner_world_field(value: Any) -> str | None:
    name = str(value or "").strip()
    return name or None


def format_owner_world_field(world_name: Any) -> str | None:
    name = " ".join(str(world_name or "").replace("\r", " ").replace("\n", " ").split())
    if not name:
        return None
    return f"  - {OWNER_WORLD_FIELD}：{name}"
