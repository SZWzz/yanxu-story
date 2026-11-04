"""项目级 MCP grant：一个项目准用哪个外部服务的哪几个工具。

存的是**授权**，不是调用结果：`agent_v2_mcp_bindings` 一行 = 一个项目对一个服务的授予，
含启用状态、工具级显式效果、policy revision 与 CAS 用的 `revision`。
operation intent/receipt 仍只住在既有宿主账本（`agent_v2_operations` 等），这里不新增第二本。

三条纪律：

* **显式效果**：效果只能由宿主声明；远端的 `readOnlyHint`/`destructiveHint`、描述、
  instructions 一律不参与（出现在绑定里的 `hints` 会被拒绝）。
* **CAS**：``expected_revision=0`` 表示新建；其余必须是该行当前 revision，否则拒绝且不改行。
* **撤权不删史**：服务删除时把 `enabled` 置 0、revision 前进，绑定与时间戳保留，
  这样旧审批/回执仍能解释自己当时依据什么。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

BINDINGS_TABLE = "agent_v2_mcp_bindings"
ALLOWED_EFFECTS = frozenset({"read", "propose", "write"})
ALLOWED_EXECUTION_MODES = frozenset({"parallel", "sequential"})
_BINDING_FIELDS = frozenset({"remote_name", "effects", "execution_mode", "policy_revision", "verification"})
_VERIFICATION_FIELDS = frozenset({"remote_name", "arguments", "applied_when"})
_APPLIED_WHEN_FIELDS = frozenset({"field", "at_least", "equals"})
_MAX_BINDINGS = 256


class McpGrantError(RuntimeError):
    """A project grant is invalid or its revision is stale."""


@dataclass(frozen=True)
class ProjectMcpGrant:
    server_id: str
    enabled: bool
    revision: int
    policy_revision: str
    bindings: tuple[dict[str, Any], ...]
    updated_at: str

    def public_summary(self) -> dict[str, Any]:
        return {
            "server_id": self.server_id,
            "enabled": self.enabled,
            "revision": self.revision,
            "policy_revision": self.policy_revision,
            "bindings": [dict(item) for item in self.bindings],
            "updated_at": self.updated_at,
        }


def list_project_grants(store: Any, project_id: str) -> tuple[ProjectMcpGrant, ...]:
    project_id = _project_id(store, project_id)
    with store._agent_connect() as connection:
        rows = connection.execute(
            f"SELECT * FROM {BINDINGS_TABLE} WHERE project_id = ? ORDER BY server_id",
            (project_id,),
        ).fetchall()
    return tuple(_grant_from_row(row) for row in rows)


def get_project_grant(store: Any, project_id: str, server_id: str) -> ProjectMcpGrant | None:
    project_id = _project_id(store, project_id)
    server_id = _server_id(server_id)
    with store._agent_connect() as connection:
        row = connection.execute(
            f"SELECT * FROM {BINDINGS_TABLE} WHERE project_id = ? AND server_id = ?",
            (project_id, server_id),
        ).fetchone()
    return None if row is None else _grant_from_row(row)


def put_project_grant(
    store: Any,
    project_id: str,
    server_id: str,
    *,
    expected_revision: int,
    enabled: bool,
    bindings: Iterable[Mapping[str, Any]],
    policy_revision: str = "1",
) -> ProjectMcpGrant:
    """Create (``expected_revision=0``) or CAS-update one project's grant."""

    project_id = _project_id(store, project_id)
    server_id = _server_id(server_id)
    if not isinstance(expected_revision, int) or isinstance(expected_revision, bool) or expected_revision < 0:
        raise McpGrantError("expected_revision must be a non-negative integer")
    if not isinstance(enabled, bool):
        raise McpGrantError("enabled must be a boolean")
    policy = _policy_revision(policy_revision)
    normalized = _normalize_bindings(bindings)
    payload = json.dumps(normalized, ensure_ascii=False, sort_keys=True)
    now = _now()

    with store._agent_connect() as connection:
        if expected_revision == 0:
            cursor = connection.execute(
                f"""
                INSERT INTO {BINDINGS_TABLE}
                    (project_id, server_id, enabled, revision, policy_revision,
                     bindings_json, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(project_id, server_id) DO NOTHING
                """,
                (project_id, server_id, int(enabled), policy, payload, now, now),
            )
        else:
            cursor = connection.execute(
                f"""
                UPDATE {BINDINGS_TABLE}
                   SET enabled = ?, revision = revision + 1, policy_revision = ?,
                       bindings_json = ?, updated_at = ?
                 WHERE project_id = ? AND server_id = ? AND revision = ?
                """,
                (int(enabled), policy, payload, now, project_id, server_id, expected_revision),
            )
        if cursor.rowcount != 1:
            raise McpGrantError(
                f"{server_id}: revision_conflict: expected {expected_revision}, "
                "the stored grant moved (or does not exist)"
            )
        row = connection.execute(
            f"SELECT * FROM {BINDINGS_TABLE} WHERE project_id = ? AND server_id = ?",
            (project_id, server_id),
        ).fetchone()
    return _grant_from_row(row)


def revoke_project_grants_for_server(store: Any, server_id: str) -> int:
    """Disable (not delete) every grant of one server in this project."""

    project_id = _project_id(store, store.project_id)
    server_id = _server_id(server_id)
    now = _now()
    with store._agent_connect() as connection:
        cursor = connection.execute(
            f"""
            UPDATE {BINDINGS_TABLE}
               SET enabled = 0, revision = revision + 1, updated_at = ?
             WHERE project_id = ? AND server_id = ? AND enabled = 1
            """,
            (now, project_id, server_id),
        )
    return int(cursor.rowcount or 0)


# -- validation --------------------------------------------------------------


def _normalize_bindings(bindings: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if bindings is None:
        raise McpGrantError("bindings must be a list (an empty list enables no tools)")
    if isinstance(bindings, (str, bytes, Mapping)):
        raise McpGrantError("bindings must be a list of binding objects")
    items = list(bindings)
    if len(items) > _MAX_BINDINGS:
        raise McpGrantError(f"at most {_MAX_BINDINGS} tool bindings per server")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise McpGrantError(f"bindings[{index}] must be an object")
        unknown = sorted(set(item) - _BINDING_FIELDS)
        if unknown:
            raise McpGrantError(
                f"bindings[{index}] has field(s) the host does not accept: {unknown}; "
                "effects come from the host, never from remote hints"
            )
        remote_name = item.get("remote_name")
        if not isinstance(remote_name, str) or not remote_name.strip():
            raise McpGrantError(f"bindings[{index}].remote_name must be a non-empty string")
        remote_name = remote_name.strip()
        if len(remote_name) > 200:
            raise McpGrantError(f"bindings[{index}].remote_name is too long")
        if remote_name in seen:
            raise McpGrantError(f"bindings[{index}] repeats remote tool {remote_name!r}")
        seen.add(remote_name)
        effects = item.get("effects")
        if not isinstance(effects, (list, tuple, set, frozenset)) or isinstance(effects, (str, bytes)):
            raise McpGrantError(f"bindings[{index}].effects must be a list")
        effect_names = sorted({str(effect) for effect in effects})
        if not effect_names:
            raise McpGrantError(
                f"bindings[{index}].effects is empty; a binding must classify an effect explicitly"
            )
        unknown_effects = [name for name in effect_names if name not in ALLOWED_EFFECTS]
        if unknown_effects:
            raise McpGrantError(
                f"bindings[{index}] has unknown effect(s) {unknown_effects}; "
                f"allowed: {sorted(ALLOWED_EFFECTS)}"
            )
        mode = str(item.get("execution_mode") or "parallel")
        if mode not in ALLOWED_EXECUTION_MODES:
            raise McpGrantError(
                f"bindings[{index}].execution_mode {mode!r} is not one of "
                f"{sorted(ALLOWED_EXECUTION_MODES)}"
            )
        verification = _normalize_verification(
            item.get("verification"),
            remote_name=remote_name,
            mutating=bool({"write", "propose"} & set(effect_names)),
            index=index,
        )
        normalized.append(
            {
                "remote_name": remote_name,
                "effects": effect_names,
                "execution_mode": mode,
                "policy_revision": _policy_revision(item.get("policy_revision") or "1"),
                **({"verification": verification} if verification else {}),
            }
        )
    return normalized


def _normalize_verification(
    raw: Any, *, remote_name: str, mutating: bool, index: int
) -> dict[str, Any] | None:
    """The host's evidence recipe for one external *write* (YMC05/AC28).

    Without it an `outcome_unknown` external operation stays unknown forever in the product:
    there is nothing the server may read to prove what happened. The recipe names an
    approved **read-only** tool on the same server, how to derive its arguments from the
    original call, and what observation counts as "applied".
    """

    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise McpGrantError(f"bindings[{index}].verification must be an object")
    if not mutating:
        raise McpGrantError(
            f"bindings[{index}].verification is only meaningful for a write/propose binding"
        )
    unknown = sorted(set(raw) - _VERIFICATION_FIELDS)
    if unknown:
        raise McpGrantError(f"bindings[{index}].verification has unknown field(s): {unknown}")
    read_tool = raw.get("remote_name")
    if not isinstance(read_tool, str) or not read_tool.strip():
        raise McpGrantError(f"bindings[{index}].verification.remote_name must be a non-empty string")
    if read_tool.strip() == remote_name:
        raise McpGrantError(
            f"bindings[{index}].verification must read evidence with a different tool than "
            f"{remote_name!r} (re-running the write is not verification)"
        )
    arguments = raw.get("arguments") or {}
    if not isinstance(arguments, Mapping):
        raise McpGrantError(f"bindings[{index}].verification.arguments must be an object")
    clean_arguments: dict[str, Any] = {}
    for key, value in arguments.items():
        if not isinstance(key, str) or not key.strip():
            raise McpGrantError(f"bindings[{index}].verification.arguments has an unusable key")
        if isinstance(value, str) and value.startswith("$"):
            source = value[1:]
            if not source:
                raise McpGrantError(
                    f"bindings[{index}].verification.arguments[{key!r}] names no source argument"
                )
            clean_arguments[key] = {"from_argument": source}
        elif isinstance(value, Mapping) and set(value) in ({"from_argument"}, {"literal"}):
            # Already-normalized form: re-saving an existing grant (the settings UI reads the
            # stored spec back) must be idempotent instead of rejecting its own output.
            if "from_argument" in value:
                source = value["from_argument"]
                if not isinstance(source, str) or not source:
                    raise McpGrantError(
                        f"bindings[{index}].verification.arguments[{key!r}] names no source argument"
                    )
                clean_arguments[key] = {"from_argument": source}
            else:
                clean_arguments[key] = {"literal": value["literal"]}
        elif isinstance(value, (str, int, float, bool)) or value is None:
            clean_arguments[key] = {"literal": value}
        else:
            raise McpGrantError(
                f"bindings[{index}].verification.arguments[{key!r}] must be a literal or '$arg'"
            )
    applied_when = raw.get("applied_when")
    if not isinstance(applied_when, Mapping):
        raise McpGrantError(f"bindings[{index}].verification.applied_when must be an object")
    unknown_when = sorted(set(applied_when) - _APPLIED_WHEN_FIELDS)
    if unknown_when:
        raise McpGrantError(
            f"bindings[{index}].verification.applied_when has unknown field(s): {unknown_when}"
        )
    if ("at_least" in applied_when) == ("equals" in applied_when):
        raise McpGrantError(
            f"bindings[{index}].verification.applied_when needs exactly one of at_least/equals"
        )
    if "at_least" in applied_when:
        threshold = applied_when["at_least"]
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise McpGrantError(
                f"bindings[{index}].verification.applied_when.at_least must be a number"
            )
        rule: dict[str, Any] = {"at_least": threshold}
    else:
        rule = {"equals": applied_when["equals"]}
    field = applied_when.get("field")
    if field is not None and (not isinstance(field, str) or not field.strip()):
        raise McpGrantError(
            f"bindings[{index}].verification.applied_when.field must be a non-empty string"
        )
    if field:
        rule["field"] = field.strip()
    return {
        "remote_name": read_tool.strip(),
        "arguments": clean_arguments,
        "applied_when": rule,
    }


def _policy_revision(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise McpGrantError("policy_revision must be a non-empty string")
    return value.strip()[:64]


def _project_id(store: Any, project_id: str) -> str:
    value = str(project_id or "").strip()
    if not value:
        raise McpGrantError("a project grant needs a project id")
    store_project = str(getattr(store, "project_id", "") or "")
    if store_project and store_project != value:
        # The store's agent database is project-scoped; writing another project's id
        # into it would be exactly the cross-project leak the plan forbids.
        raise McpGrantError(
            f"project mismatch: store is {store_project!r}, grant names {value!r}"
        )
    return value


def _server_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise McpGrantError("a project grant needs a server id")
    return text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _grant_from_row(row: Any) -> ProjectMcpGrant:
    raw = row["bindings_json"] if hasattr(row, "keys") else row[5]
    try:
        bindings = json.loads(raw or "[]")
    except (TypeError, ValueError) as exc:
        raise McpGrantError("the stored grant bindings are unreadable") from exc
    if not isinstance(bindings, list):
        raise McpGrantError("the stored grant bindings are not a list")
    return ProjectMcpGrant(
        server_id=str(row["server_id"] if hasattr(row, "keys") else row[1]),
        enabled=bool(row["enabled"] if hasattr(row, "keys") else row[2]),
        revision=int(row["revision"] if hasattr(row, "keys") else row[3]),
        policy_revision=str(row["policy_revision"] if hasattr(row, "keys") else row[4]),
        bindings=tuple(dict(item) for item in bindings),
        updated_at=str(row["updated_at"] if hasattr(row, "keys") else row[7]),
    )
