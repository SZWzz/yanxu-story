"""扩展字段的规则：值类型、上限、数字规范化与定义配置（AM11）。

三条容易写错的地方在这里定死：

* **空与零不是一回事**。文本规范成空就**移除值**（绑定还在），`number` 的 `"0"` 是一个值。
* **数字用 Decimal，不用 float**。拒绝指数写法、NaN、Infinity；存的是规范化后的十进制字符串。
* **config 是严格有界的定义配置**：只收 `unit` 与 `allowed_target_type_keys`；实体值一律不进 config
  —— 它就是“把值塞进 metadata 当数据库”的那条路的入口。
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Sequence

from .story_material_type_rules import MaterialError

MATERIAL_VALUE_TYPES: tuple[str, ...] = ("text", "long_text", "number", "choice", "reference", "boolean")

MATERIAL_FIELD_LABEL_MAX_CHARS = 80
MATERIAL_FIELD_MAX_PER_PROJECT = 2000
#: 一条资料最多绑定多少个字段定义（计划 §1：32 个/实体）。
MATERIAL_FIELD_BINDING_MAX_PER_ENTITY = 32
MATERIAL_TEXT_MAX_CHARS = 500
MATERIAL_LONG_TEXT_MAX_CHARS = 4000
MATERIAL_NUMBER_MAX_INPUT_CHARS = 32
MATERIAL_NUMBER_MAX_DIGITS = 18
MATERIAL_NUMBER_MAX_DECIMALS = 6
MATERIAL_FIELD_UNIT_MAX_CHARS = 20
MATERIAL_REFERENCE_TARGET_MAX = 50
#: 整份写入的 UTF-8 JSON 上限：先校验总量，再写任何一行。
MATERIAL_WRITE_MAX_BYTES = 256 * 1024

_EXPONENT = re.compile(r"[eE]")
_NON_DECIMAL = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")

FIELD_PATCH_KEYS: tuple[str, ...] = ("label", "config", "active", "sort_order", "value_type")
CONFIG_KEYS: tuple[str, ...] = ("unit", "allowed_target_type_keys", "max_length")


def utf8_size(payload: Any) -> int:
    """整份 payload 的 UTF-8 字节数（校验总量用，不逐字段截断）。"""

    try:
        return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as exc:  # 不可序列化 = 客户端给了不能存的东西
        raise MaterialError("invalid", "material payload is not JSON serialisable", status=400) from exc


def ensure_within_write_budget(payload: Any) -> None:
    size = utf8_size(payload)
    if size > MATERIAL_WRITE_MAX_BYTES:
        raise MaterialError(
            "payload_too_large",
            f"material payload must be at most {MATERIAL_WRITE_MAX_BYTES} bytes (got {size})",
            status=413,
        )


def clean_field_label(label: Any) -> str:
    clean = str(label or "").strip()
    if not clean:
        raise MaterialError("invalid", "field label must not be empty", status=400)
    if len(clean) > MATERIAL_FIELD_LABEL_MAX_CHARS:
        raise MaterialError(
            "invalid",
            f"field label must be at most {MATERIAL_FIELD_LABEL_MAX_CHARS} characters",
            status=400,
        )
    return clean


def clean_value_type(value_type: Any) -> str:
    clean = str(value_type or "").strip().lower()
    if clean not in MATERIAL_VALUE_TYPES:
        raise MaterialError("invalid", f"unsupported field value type: {value_type}", status=400)
    return clean


def clean_field_config(config: Mapping[str, Any] | None, *, value_type: str) -> dict[str, Any]:
    """只收 `unit` 与 `allowed_target_type_keys`；别的 key 一律拒绝。"""

    if config is None:
        return {}
    if not isinstance(config, Mapping):
        raise MaterialError("invalid", "field config must be an object", status=400)
    unknown = sorted(set(config) - set(CONFIG_KEYS))
    if unknown:
        raise MaterialError("invalid", f"unsupported field config key: {unknown[0]}", status=400)
    cleaned: dict[str, Any] = {}
    if "unit" in config:
        unit = config["unit"]
        if unit is None:
            cleaned["unit"] = None
        else:
            text = str(unit).strip()
            if len(text) > MATERIAL_FIELD_UNIT_MAX_CHARS:
                raise MaterialError(
                    "invalid",
                    f"field unit must be at most {MATERIAL_FIELD_UNIT_MAX_CHARS} characters",
                    status=400,
                )
            cleaned["unit"] = text or None
    if "max_length" in config:
        if value_type != "text":
            raise MaterialError("invalid", "max_length only applies to text fields", status=400)
        raw_limit = config["max_length"]
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 4000:
            raise MaterialError("invalid", "max_length must be an integer between 1 and 4000", status=400)
        cleaned["max_length"] = raw_limit
    if "allowed_target_type_keys" in config:
        if value_type != "reference":
            raise MaterialError(
                "invalid", "allowed_target_type_keys only applies to reference fields", status=400
            )
        raw = config["allowed_target_type_keys"]
        if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
            raise MaterialError(
                "invalid", "allowed_target_type_keys must be a list of type keys", status=400
            )
        keys: list[str] = []
        for item in raw:
            key = str(item or "").strip()
            if not key:
                raise MaterialError("invalid", "allowed_target_type_keys must not contain empties", status=400)
            if key in keys:
                raise MaterialError("invalid", f"duplicate allowed target type: {key}", status=400)
            keys.append(key)
        if len(keys) > MATERIAL_REFERENCE_TARGET_MAX:
            raise MaterialError(
                "invalid",
                f"a reference field can allow at most {MATERIAL_REFERENCE_TARGET_MAX} types",
                status=400,
            )
        cleaned["allowed_target_type_keys"] = keys
    elif value_type == "reference":
        cleaned.setdefault("allowed_target_type_keys", [])
    return cleaned


def normalize_number(raw: Any) -> str:
    """把作者输入规范化成十进制字符串；越界/非有限/指数写法一律拒绝。"""

    if isinstance(raw, bool):
        raise MaterialError("invalid", "a number field does not accept booleans", status=400)
    text = str(raw).strip()
    if not text:
        raise MaterialError("invalid", "number value must not be blank", status=400)
    if len(text) > MATERIAL_NUMBER_MAX_INPUT_CHARS:
        raise MaterialError(
            "invalid",
            f"number input must be at most {MATERIAL_NUMBER_MAX_INPUT_CHARS} characters",
            status=400,
        )
    if _EXPONENT.search(text):
        raise MaterialError("invalid", "number input must not use exponent notation", status=400)
    if not _NON_DECIMAL.match(text):
        raise MaterialError("invalid", f"not a decimal number: {raw}", status=400)
    try:
        value = Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - 正则已经挡住大多数形状
        raise MaterialError("invalid", f"not a decimal number: {raw}", status=400) from exc
    if not value.is_finite():
        raise MaterialError("invalid", "number input must be finite", status=400)
    digits = value.as_tuple().digits
    decimals = max(0, -value.as_tuple().exponent)
    if decimals > MATERIAL_NUMBER_MAX_DECIMALS:
        raise MaterialError(
            "invalid",
            f"number input must have at most {MATERIAL_NUMBER_MAX_DECIMALS} decimal places",
            status=400,
        )
    if len(digits) > MATERIAL_NUMBER_MAX_DIGITS:
        raise MaterialError(
            "invalid",
            f"number input must have at most {MATERIAL_NUMBER_MAX_DIGITS} digits",
            status=400,
        )
    # `normalize()` 会把 1.50 收成 1.5、把 0 收成 0；`format(..., "f")` 保证不出现指数写法。
    return format(value.normalize(), "f")


def normalize_value(value_type: str, raw: Any) -> str | bool | None:
    """返回值：`None` 表示“清除这个值”（绑定保留），其余表示存下来的已校验值。"""

    if value_type in {"text", "long_text"}:
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise MaterialError("invalid", f"{value_type} value must be a string", status=400)
        text = raw.strip()
        if not text:
            # 文本规范成空 = 移除值（绑定还在）。
            return None
        limit = MATERIAL_TEXT_MAX_CHARS if value_type == "text" else MATERIAL_LONG_TEXT_MAX_CHARS
        if len(text) > limit:
            raise MaterialError(
                "invalid", f"{value_type} value must be at most {limit} characters", status=400
            )
        return text
    if value_type == "number":
        if raw is None:
            return None
        return normalize_number(raw)
    if value_type == "boolean":
        if raw is None:
            return None
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.strip().lower() in {"true", "false"}:
            return raw.strip().lower() == "true"
        raise MaterialError("invalid", "boolean value must be a boolean", status=400)
    raise MaterialError(
        "invalid", f"{value_type} values are handled by the option/reference rules", status=400
    )


def clean_reference_target_id(raw: Any) -> str:
    """关联值的输入：一个目标实体 ID（不是名字、不是列表）。"""

    target = str(raw or "").strip()
    if not target:
        raise MaterialError("invalid", "reference value must be an entity id", status=400)
    if len(target) > 64 or any(character.isspace() for character in target):
        raise MaterialError("invalid", f"not an entity id: {raw}", status=400)
    return target


def clean_bound_field_ids(field_ids: Iterable[Any]) -> list[str]:
    if isinstance(field_ids, (str, bytes)) or not isinstance(field_ids, Sequence):
        raise MaterialError("invalid", "field_ids must be a list", status=400)
    cleaned: list[str] = []
    for item in field_ids:
        field_id = str(item or "").strip()
        if not field_id:
            raise MaterialError("invalid", "field_ids must not contain empties", status=400)
        if field_id in cleaned:
            continue
        cleaned.append(field_id)
    if len(cleaned) > MATERIAL_FIELD_BINDING_MAX_PER_ENTITY:
        raise MaterialError(
            "invalid",
            f"an entry can bind at most {MATERIAL_FIELD_BINDING_MAX_PER_ENTITY} fields",
            status=400,
        )
    return cleaned
