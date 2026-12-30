"""Lossless keyframe + delta encoding for Story Control commit snapshots (P2).

Pure functions with zero database or framework dependencies so they are trivial
to unit-test and verify round-trip fidelity before persisting anything.
"""

from __future__ import annotations

import copy
import json
import zlib
from typing import Any, Mapping, Sequence

COMMIT_KEYFRAME_INTERVAL = 20
DELTA_ENCODING = "zlib+delta+json"
KEYFRAME_ENCODING = "zlib+json"
PLAIN_ENCODING = "json"
DELTA_SIZE_RATIO_LIMIT = 0.70
MAX_DELTA_CHAIN_DEPTH = 1000
DELTA_FORMAT_VERSION = 1

_CANDIDATE_PRIMARY_KEYS = (
    "id",
    "chapter_id",
    "entity_id",
    "node_id",
    "scope_key",
    "name",
    "key",
)


def canonical_json(value: Any) -> str:
    """Serialize JSON canonically while preserving Python type distinctions.

    Uses ``json.dumps`` so ``True`` vs ``1`` vs ``1.0`` serialize distinctly
    (``true`` vs ``1`` vs ``1.0``), avoiding Python's ``True == 1`` equality trap.
    """

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _json_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    if left == right:
        if isinstance(left, (dict, list)):
            return canonical_json(left) == canonical_json(right)
        return True
    return False


def _encoded_size(value: Any) -> int:
    return len(canonical_json(value).encode("utf-8"))


def _detect_primary_key(
    parent_list: Sequence[Any], current_list: Sequence[Any]
) -> str | None:
    """Return a shared unique non-empty string PK field if both lists qualify."""

    if not parent_list and not current_list:
        return None
    if not all(isinstance(item, dict) for item in parent_list):
        return None
    if not all(isinstance(item, dict) for item in current_list):
        return None

    for candidate in _CANDIDATE_PRIMARY_KEYS:
        valid = True
        for collection in (parent_list, current_list):
            seen: set[str] = set()
            for item in collection:
                key = item.get(candidate)
                if not isinstance(key, str) or not key or key in seen:
                    valid = False
                    break
                seen.add(key)
            if not valid:
                break
        if valid:
            return candidate
    return None


def _diff_value(parent: Any, current: Any) -> Any:
    """Build a compact lossless patch op transforming ``parent`` into ``current``."""

    if isinstance(parent, dict) and isinstance(current, dict):
        ops: dict[str, Any] = {}
        deleted: list[str] = []
        for key in parent:
            if key not in current:
                deleted.append(key)
        for key, cur_val in current.items():
            if key not in parent:
                ops[key] = ["set", copy.deepcopy(cur_val)]
            elif not _json_equal(parent[key], cur_val):
                ops[key] = _diff_value(parent[key], cur_val)
        candidate = ["dict", ops, sorted(deleted)]
        fallback = ["set", copy.deepcopy(current)]
        return candidate if _encoded_size(candidate) < _encoded_size(fallback) else fallback

    if isinstance(parent, list) and isinstance(current, list):
        pk = _detect_primary_key(parent, current)
        if pk is not None:
            parent_map = {item[pk]: item for item in parent}
            order: list[str] = []
            put: dict[str, Any] = {}
            current_keys: set[str] = set()
            for item in current:
                item_key = item[pk]
                order.append(item_key)
                current_keys.add(item_key)
                if item_key not in parent_map or not _json_equal(parent_map[item_key], item):
                    put[item_key] = copy.deepcopy(item)
            deleted = [key for key in parent_map if key not in current_keys]
            candidate = ["klist", pk, order, put, deleted]
            fallback = ["set", copy.deepcopy(current)]
            return candidate if _encoded_size(candidate) < _encoded_size(fallback) else fallback

    return ["set", copy.deepcopy(current)]


def _apply_op(base: Any, op: Any) -> Any:
    if not isinstance(op, list) or not op:
        raise ValueError("delta op must be a non-empty list")
    tag = op[0]
    if tag == "set":
        if len(op) != 2:
            raise ValueError("invalid 'set' delta op")
        return copy.deepcopy(op[1])

    if tag == "dict":
        if len(op) != 3 or not isinstance(op[1], dict) or not isinstance(op[2], list):
            raise ValueError("invalid 'dict' delta op")
        if not isinstance(base, dict):
            raise ValueError("base value is not a dict for 'dict' delta op")
        result = copy.deepcopy(base)
        for key in op[2]:
            if not isinstance(key, str):
                raise ValueError("invalid deleted key in 'dict' delta op")
            result.pop(key, None)
        for key, sub_op in op[1].items():
            if not isinstance(key, str):
                raise ValueError("invalid key in 'dict' delta op")
            if isinstance(sub_op, list) and sub_op and sub_op[0] == "set":
                result[key] = _apply_op(None, sub_op)
            else:
                if key not in result:
                    raise ValueError(f"missing base key '{key}' for nested delta op")
                result[key] = _apply_op(result[key], sub_op)
        return result

    if tag == "klist":
        if (
            len(op) != 5
            or not isinstance(op[1], str)
            or not isinstance(op[2], list)
            or not isinstance(op[3], dict)
            or not isinstance(op[4], list)
        ):
            raise ValueError("invalid 'klist' delta op")
        if not isinstance(base, list):
            raise ValueError("base value is not a list for 'klist' delta op")
        pk, order, put, _deleted = op[1], op[2], op[3], op[4]
        base_map: dict[str, Any] = {}
        for item in base:
            if not isinstance(item, dict) or not isinstance(item.get(pk), str):
                raise ValueError(f"base list item missing string primary key '{pk}'")
            base_map[item[pk]] = item
        rebuilt: list[Any] = []
        for item_key in order:
            if not isinstance(item_key, str):
                raise ValueError("invalid order key in 'klist' delta op")
            if item_key in put:
                rebuilt.append(copy.deepcopy(put[item_key]))
            elif item_key in base_map:
                rebuilt.append(copy.deepcopy(base_map[item_key]))
            else:
                raise ValueError(f"delta references missing item '{item_key}' for key '{pk}'")
        return rebuilt

    raise ValueError(f"unknown delta op tag: {tag!r}")


def compute_snapshot_delta(
    parent_snapshot: Mapping[str, Any],
    current_snapshot: Mapping[str, Any],
    *,
    base_id: str = "",
) -> dict[str, Any]:
    """Compute a lossless delta transforming ``parent_snapshot`` into ``current_snapshot``."""

    if not isinstance(parent_snapshot, Mapping) or not isinstance(current_snapshot, Mapping):
        raise ValueError("snapshots must be mappings")
    ops: dict[str, Any] = {}
    deleted: list[str] = []
    for key in parent_snapshot:
        if key not in current_snapshot:
            deleted.append(str(key))
    for key, cur_val in current_snapshot.items():
        if key not in parent_snapshot:
            ops[str(key)] = ["set", copy.deepcopy(cur_val)]
        elif not _json_equal(parent_snapshot[key], cur_val):
            ops[str(key)] = _diff_value(parent_snapshot[key], cur_val)
    return {
        "v": DELTA_FORMAT_VERSION,
        "base_id": str(base_id or ""),
        "ops": ops,
        "del": sorted(deleted),
    }


def apply_snapshot_delta(
    base_snapshot: Mapping[str, Any],
    delta: Mapping[str, Any],
) -> dict[str, Any]:
    """Reconstruct a full snapshot by applying ``delta`` on top of ``base_snapshot``."""

    if not isinstance(base_snapshot, Mapping):
        raise ValueError("base_snapshot must be a mapping")
    if not isinstance(delta, Mapping) or delta.get("v") != DELTA_FORMAT_VERSION:
        raise ValueError("unsupported or corrupt delta format version")
    ops = delta.get("ops")
    deleted = delta.get("del", [])
    if not isinstance(ops, dict) or not isinstance(deleted, list):
        raise ValueError("corrupt delta payload structure")

    result = copy.deepcopy(dict(base_snapshot))
    for key in deleted:
        if not isinstance(key, str):
            raise ValueError("invalid deleted top-level key in delta")
        result.pop(key, None)
    for key, op in ops.items():
        if not isinstance(key, str):
            raise ValueError("invalid top-level op key in delta")
        if isinstance(op, list) and op and op[0] == "set":
            result[key] = _apply_op(None, op)
        else:
            if key not in result:
                raise ValueError(f"missing base key '{key}' for delta op")
            result[key] = _apply_op(result[key], op)
    return result


def encode_full_snapshot(snapshot: Mapping[str, Any], *, level: int = 6) -> bytes:
    payload = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    return zlib.compress(payload, level)


def encode_delta_payload(delta: Mapping[str, Any], *, level: int = 6) -> bytes:
    payload = json.dumps(delta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return zlib.compress(payload, level)


def decode_raw_json_or_zlib(raw: Any, encoding: str) -> dict[str, Any]:
    """Decode a ``'json'`` or ``'zlib+json'`` commit payload (or delta envelope)."""

    data: Any = raw
    if encoding in (KEYFRAME_ENCODING, DELTA_ENCODING):
        try:
            payload_bytes = (
                bytes(data) if isinstance(data, (bytes, bytearray, memoryview)) else str(data).encode("utf-8")
            )
            data = zlib.decompress(payload_bytes)
        except (zlib.error, TypeError, ValueError) as exc:
            raise ValueError("commit snapshot zlib stream is corrupt") from exc
    elif encoding != PLAIN_ENCODING:
        raise ValueError(f"unsupported commit snapshot encoding: {encoding!r}")
    try:
        parsed = json.loads(data)
    except (json.JSONDecodeError, TypeError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("commit snapshot json is corrupt") from exc
    if not isinstance(parsed, dict):
        raise ValueError("commit snapshot root must be a JSON object")
    return parsed
