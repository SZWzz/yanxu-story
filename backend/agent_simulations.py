"""Host-side simulation persistence composing yanxu_harness 0.8.0a1 stores.

One independent SQLite file per vault: ``<vault>/.storyide/simulations.sqlite3``
(same isolation/backup/rollback pattern as ``backend/agent_goals.py``).

* ``SqliteControlStore`` owns durable tasks, peer mailbox messages, and ACTOR budgets.
* ``SqliteGroupStore.attach`` composes group snapshots, turn records, handoffs, and interventions.
* ``SqliteBlackboardStore`` owns versioned shared/private/coordinator-only stage entries.
* ``story_simulation_bindings`` stores only host narrative metadata (project_id, chapter_id,
  scene_goal, director_rules, cast JSON, adopted_draft_id).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Mapping, Sequence

from yanxu_harness.context.compartments import (
    ActorViewProjector,
    CompartmentScope,
    PrivateScratchpad,
    SqliteBlackboardStore,
)
from yanxu_harness.groups import SqliteGroupStore
from yanxu_harness.tasks import SqliteControlStore

from .bootstrap.runtime import current_runtime
from .process_liveness import process_is_running
from .story_simulation_rules import (
    DEFAULT_ACTOR_MAX_REQUESTS,
    ROOM_MODES as RULE_ROOM_MODES,
    ROLE_KINDS,
    SimulationCastMember,
    SimulationValidationError,
    list_simulation_presets,
    normalize_max_rounds,
    normalize_topology_kind,
)

ROOM_MODES = RULE_ROOM_MODES
AVATAR_COLORS = ("accent", "neutral", "orange", "green", "red")
RESPONSE_STYLES = ("default", "concise", "detailed", "critical", "creative")
APPROVAL_MODES = ("inherit", "ask", "auto", "full")

_BINDING_SCHEMA = """
CREATE TABLE IF NOT EXISTS story_simulation_bindings (
    project_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    title TEXT NOT NULL,
    room_mode TEXT NOT NULL DEFAULT 'simulation',
    chapter_id TEXT NOT NULL DEFAULT '',
    source_sandbox_id TEXT NOT NULL DEFAULT '',
    topology_kind TEXT NOT NULL,
    max_rounds INTEGER NOT NULL,
    scene_goal TEXT NOT NULL DEFAULT '',
    director_rules TEXT NOT NULL DEFAULT '',
    preset_id TEXT NOT NULL DEFAULT '',
    cast_json TEXT NOT NULL,
    adopted_draft_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    last_error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (project_id, group_id)
);
CREATE TABLE IF NOT EXISTS story_simulation_run_reservations (
    project_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    run_token TEXT NOT NULL,
    acquired_at REAL NOT NULL,
    owner_boot_id TEXT NOT NULL DEFAULT '',
    expires_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, group_id)
);
CREATE INDEX IF NOT EXISTS idx_sim_bindings_project_updated
    ON story_simulation_bindings (project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS story_simulation_meta (
    project_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (project_id, key)
);

CREATE TABLE IF NOT EXISTS story_custom_agents (
    project_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    name TEXT NOT NULL,
    role_kind TEXT NOT NULL DEFAULT 'analyst',
    avatar_color TEXT NOT NULL DEFAULT 'accent',
    response_style TEXT NOT NULL DEFAULT 'default',
    entity_id TEXT NOT NULL DEFAULT '',
    persona_prompt TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    provider_route TEXT NOT NULL DEFAULT '',
    approval_mode TEXT NOT NULL DEFAULT 'inherit',
    specialties_json TEXT NOT NULL DEFAULT '[]',
    auto_participate INTEGER NOT NULL DEFAULT 1,
    allowed_tools_json TEXT NOT NULL DEFAULT '[]',
    enabled_skills_json TEXT NOT NULL DEFAULT '[]',
    enabled_plugins_json TEXT NOT NULL DEFAULT '[]',
    max_requests INTEGER NOT NULL DEFAULT 8,
    max_output_tokens INTEGER,
    max_consecutive_turns INTEGER NOT NULL DEFAULT 3,
    run_deadline_seconds INTEGER,
    verifier_id TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    model_profile_json TEXT NOT NULL DEFAULT '{}',
    context_policy_json TEXT NOT NULL DEFAULT '{}',
    group_policy_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (project_id, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_custom_agents_project_updated
    ON story_custom_agents (project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS story_simulation_presets (
    project_id TEXT NOT NULL,
    preset_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    topology_kind TEXT NOT NULL DEFAULT 'router',
    max_rounds INTEGER NOT NULL DEFAULT 4,
    recommended_roles_json TEXT NOT NULL DEFAULT '[]',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (project_id, preset_id)
);
CREATE INDEX IF NOT EXISTS idx_sim_presets_project_updated
    ON story_simulation_presets (project_id, updated_at DESC);
"""


def simulation_store_path(runtime: Any) -> Path:
    notes_dir = Path(str((runtime.config.get("storage") or {}).get("notes_dir") or "data"))
    return notes_dir / ".storyide" / "simulations.sqlite3"


def simulation_blackboard_path(runtime: Any) -> Path:
    notes_dir = Path(str((runtime.config.get("storage") or {}).get("notes_dir") or "data"))
    return notes_dir / ".storyide" / "simulation_blackboard.sqlite3"


def _custom_agents(
    connection: sqlite3.Connection, project_id: str, agent_id: str | None = None
) -> list[dict[str, Any]]:
    if agent_id is None:
        rows = connection.execute(
            "SELECT * FROM story_custom_agents WHERE project_id = ? ORDER BY updated_at DESC",
            (project_id,),
        )
    else:
        rows = connection.execute(
            "SELECT * FROM story_custom_agents WHERE project_id = ? AND agent_id = ?",
            (project_id, agent_id),
        )
    return [_row_to_agent(row) for row in rows]


def list_story_custom_agents(story_store: Any, *, agent_id: str | None = None) -> list[dict[str, Any]]:
    """Read only the task's vault, including in workers without an app runtime."""
    path = story_store.state_dir / "simulations.sqlite3"
    if not path.is_file():
        return []
    # Listing the team during an ordinary turn must not initialize orchestration
    # tables or create a simulation database in the application's default vault.
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        return _custom_agents(connection, story_store.project_id, agent_id)


def get_story_custom_agent(story_store: Any, agent_id: str) -> dict[str, Any] | None:
    agents = list_story_custom_agents(story_store, agent_id=agent_id)
    return agents[0] if agents else None


class SimulationStore:
    """Composes harness control/group/blackboard stores plus thin host narrative bindings."""

    def __init__(self, path: str | Path, *, blackboard_path: str | Path | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._run_tokens: dict[tuple[str, str], str] = {}
        self.control = SqliteControlStore(self.path, enable_peer_messaging=True)
        self.groups = SqliteGroupStore.attach(self.control)
        # Attach blackboard to the exact same SQLiteControlStore so put_and_post_peer_message
        # commits the blackboard entry and peer wake in ONE atomic transaction.
        if blackboard_path is not None and Path(blackboard_path) != self.path:
            self.blackboard = SqliteBlackboardStore(blackboard_path)
            self._owns_blackboard = True
        else:
            self.blackboard = SqliteBlackboardStore.attach(self.control)
            self._owns_blackboard = False
        self.projector = ActorViewProjector()

        self._meta_conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30.0)
        self._meta_conn.row_factory = sqlite3.Row
        self._meta_conn.execute("PRAGMA busy_timeout = 5000")
        self._meta_conn.execute("PRAGMA foreign_keys = ON")
        with self._lock:
            self._meta_conn.executescript(_BINDING_SCHEMA)
            self._migrate_columns_locked()
            self._meta_conn.commit()

    def _migrate_columns_locked(self) -> None:
        """Idempotently add new columns for existing SQLite files created before this revision."""
        migrations = (
            ("story_simulation_bindings", "room_mode", "TEXT NOT NULL DEFAULT 'simulation'"),
            ("story_custom_agents", "specialties_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("story_custom_agents", "auto_participate", "INTEGER NOT NULL DEFAULT 1"),
            ("story_custom_agents", "avatar_color", "TEXT NOT NULL DEFAULT 'accent'"),
            ("story_custom_agents", "response_style", "TEXT NOT NULL DEFAULT 'default'"),
            ("story_custom_agents", "approval_mode", "TEXT NOT NULL DEFAULT 'inherit'"),
            ("story_custom_agents", "allowed_tools_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("story_custom_agents", "enabled_skills_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("story_custom_agents", "enabled_plugins_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("story_custom_agents", "max_output_tokens", "INTEGER"),
            ("story_custom_agents", "max_consecutive_turns", "INTEGER NOT NULL DEFAULT 3"),
            ("story_custom_agents", "run_deadline_seconds", "INTEGER"),
            ("story_custom_agents", "verifier_id", "TEXT NOT NULL DEFAULT ''"),
            ("story_custom_agents", "enabled", "INTEGER NOT NULL DEFAULT 1"),
            ("story_custom_agents", "model_profile_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("story_custom_agents", "context_policy_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("story_custom_agents", "group_policy_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("story_simulation_run_reservations", "owner_boot_id", "TEXT NOT NULL DEFAULT ''"),
            ("story_simulation_run_reservations", "expires_at", "REAL NOT NULL DEFAULT 0"),
        )
        for table, column, definition in migrations:
            cols = {r[1] for r in self._meta_conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if column not in cols:
                self._meta_conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def close(self) -> None:
        with self._lock:
            self._meta_conn.close()
        if self._owns_blackboard:
            self.blackboard.close()
        self.control.close()

    def scratchpad_for(self, project_id: str, group_id: str, actor_id: str) -> PrivateScratchpad:
        scope = CompartmentScope(
            namespace=project_id,
            group_id=group_id,
            actor_id=actor_id,
            scope_kind="private",
        )
        return PrivateScratchpad(scope)

    def new_group_id(self) -> str:
        return f"sim_{uuid.uuid4().hex[:12]}"

    def create_binding(
        self,
        *,
        project_id: str,
        group_id: str,
        title: str,
        topology_kind: str,
        max_rounds: int,
        cast: Sequence[SimulationCastMember],
        room_mode: str = "simulation",
        chapter_id: str = "",
        source_sandbox_id: str = "",
        scene_goal: str = "",
        director_rules: str = "",
        preset_id: str = "",
        status: str = "active",
    ) -> dict[str, Any]:
        now = time.time()
        clean_mode = str(room_mode or "simulation").strip().lower()
        if clean_mode not in ROOM_MODES:
            raise SimulationValidationError(
                "invalid_room_mode",
                f"不支持的群聊模式 {room_mode!r}；可选：{', '.join(ROOM_MODES)}",
            )
        topo = normalize_topology_kind(topology_kind)
        rounds = normalize_max_rounds(max_rounds)
        cast_json = json.dumps([member.as_dict() for member in cast], ensure_ascii=False)
        with self._lock:
            self._meta_conn.execute(
                """
                INSERT INTO story_simulation_bindings (
                    project_id, group_id, title, room_mode, chapter_id, source_sandbox_id,
                    topology_kind, max_rounds, scene_goal, director_rules, preset_id,
                    cast_json, adopted_draft_id, status, last_error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, '', ?, ?)
                """,
                (
                    project_id,
                    group_id,
                    str(title or "未命名推演").strip()[:160],
                    clean_mode,
                    str(chapter_id or "").strip(),
                    str(source_sandbox_id or "").strip(),
                    topo,
                    rounds,
                    str(scene_goal or "").strip()[:2000],
                    str(director_rules or "").strip()[:2000],
                    str(preset_id or "").strip()[:80],
                    cast_json,
                    status,
                    now,
                    now,
                ),
            )
            self._meta_conn.commit()
        row = self.get_binding(project_id, group_id)
        assert row is not None
        return row

    def update_binding(
        self,
        project_id: str,
        group_id: str,
        *,
        status: str | None = None,
        last_error: str | None = None,
        adopted_draft_id: str | None = None,
        title: str | None = None,
        scene_goal: str | None = None,
        director_rules: str | None = None,
    ) -> dict[str, Any] | None:
        sets: list[str] = ["updated_at = ?"]
        params: list[Any] = [time.time()]
        if status is not None:
            sets.append("status = ?")
            params.append(status)
        if last_error is not None:
            sets.append("last_error = ?")
            params.append(str(last_error)[:500])
        if adopted_draft_id is not None:
            sets.append("adopted_draft_id = ?")
            params.append(str(adopted_draft_id))
        if title is not None:
            clean_title = str(title).strip()[:160]
            if not clean_title:
                raise SimulationValidationError("empty_title", "房间标题不能为空")
            sets.append("title = ?")
            params.append(clean_title)
        if scene_goal is not None:
            sets.append("scene_goal = ?")
            params.append(str(scene_goal).strip()[:2000])
        if director_rules is not None:
            sets.append("director_rules = ?")
            params.append(str(director_rules).strip()[:2000])
        params.extend([project_id, group_id])
        with self._lock:
            cursor = self._meta_conn.execute(
                f"UPDATE story_simulation_bindings SET {', '.join(sets)} WHERE project_id = ? AND group_id = ?",
                params,
            )
            self._meta_conn.commit()
        if cursor.rowcount == 0:
            return None
        return self.get_binding(project_id, group_id)

    def get_binding(self, project_id: str, group_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._meta_conn.execute(
                "SELECT * FROM story_simulation_bindings WHERE project_id = ? AND group_id = ?",
                (project_id, group_id),
            ).fetchone()
        return _row_to_binding(row) if row is not None else None

    def list_bindings(self, project_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._meta_conn.execute(
                """
                SELECT * FROM story_simulation_bindings
                WHERE project_id = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (project_id, max(1, min(500, int(limit)))),
            ).fetchall()
        return [_row_to_binding(row) for row in rows]

    def delete_binding(self, project_id: str, group_id: str) -> bool:
        """Delete a room binding and every harness row scoped to it, atomically."""
        with self._lock:
            connection = self._meta_conn
            try:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    "DELETE FROM story_simulation_bindings WHERE project_id = ? AND group_id = ?",
                    (project_id, group_id),
                )
                deleted = cursor.rowcount > 0
                if deleted:
                    connection.execute(
                        "DELETE FROM story_simulation_run_reservations WHERE project_id = ? AND group_id = ?",
                        (project_id, group_id),
                    )
                    tasks = {
                        str(row[0]) for row in connection.execute(
                            "SELECT task_id FROM tasks WHERE namespace = ? AND session_id = ?",
                            (project_id, group_id),
                        ).fetchall()
                    }
                    run_ids = {
                        str(row[0]) for row in connection.execute(
                            "SELECT run_id FROM tasks WHERE namespace = ? AND session_id = ? AND run_id <> ''",
                            (project_id, group_id),
                        ).fetchall()
                    }
                    for table in (
                        "group_turns", "group_handoffs", "group_interventions",
                        "group_snapshots", "group_profiles", "group_actors",
                        "peer_messages", "peer_message_deliveries", "peer_message_counters",
                    ):
                        cols = {str(r[1]) for r in connection.execute(f'PRAGMA table_info("{table}")')}
                        if {"namespace", "group_id"} <= cols:
                            connection.execute(
                                f'DELETE FROM "{table}" WHERE namespace = ? AND group_id = ?',
                                (project_id, group_id),
                            )
                    for table in ("groups", "tasks", "inputs", "children", "blackboard_entries"):
                        cols = {str(r[1]) for r in connection.execute(f'PRAGMA table_info("{table}")')}
                        if {"namespace", "group_id"} <= cols:
                            connection.execute(
                                f'DELETE FROM "{table}" WHERE namespace = ? AND group_id = ?',
                                (project_id, group_id),
                            )
                        elif "namespace" in cols:
                            connection.execute(
                                f'DELETE FROM "{table}" WHERE namespace = ? AND session_id = ?',
                                (project_id, group_id),
                            )
                    marks = ",".join("?" for _ in tasks) or "NULL"
                    for table in ("claim_counters", "inbox_counters", "task_claims", "budgets"):
                        cols = {str(r[1]) for r in connection.execute(f'PRAGMA table_info("{table}")')}
                        if "task_id" in cols and tasks:
                            connection.execute(
                                f'DELETE FROM "{table}" WHERE task_id IN ({marks})', tuple(sorted(tasks))
                            )
                        if table == "inbox_counters" and "task_id" in cols and not tasks:
                            continue
                    if "outbox" in {
                        str(row[0]) for row in connection.execute(
                            "SELECT name FROM sqlite_master WHERE type='table'"
                        ).fetchall()
                    }:
                        cols = {str(r[1]) for r in connection.execute('PRAGMA table_info("outbox")')}
                        if "target_task_id" in cols and tasks:
                            connection.execute(
                                f'DELETE FROM "outbox" WHERE target_task_id IN ({marks})', tuple(sorted(tasks))
                            )
                    runs = ",".join("?" for _ in run_ids) or "NULL"
                    tables_all = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "runs" in tables_all and run_ids:
                        connection.execute(f'DELETE FROM "runs" WHERE run_id IN ({runs})', tuple(sorted(run_ids)))
                    if "events" in tables_all and group_id:
                        event_cols = {str(r[1]) for r in connection.execute('PRAGMA table_info("events")')}
                        clauses: list[str] = []
                        params: list[str] = []
                        if "group_id" in event_cols:
                            clauses.append("group_id = ?")
                            params.append(group_id)
                        if "run_id" in event_cols and run_ids:
                            clauses.append(f"run_id IN ({runs})")
                            params.extend(sorted(run_ids))
                        if clauses:
                            connection.execute(
                                'DELETE FROM "events" WHERE ' + " OR ".join(clauses),
                                tuple(params),
                            )
                    if "leases" in tables_all:
                        # Scope lease cleanup strictly to this room's exact IDs or
                        # delimiter-bounded prefixes, escaping SQL LIKE wildcards.
                        lease_ids = {group_id, *run_ids, *tasks}
                        for lid in sorted(x for x in lease_ids if x):
                            esc = lid.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                            connection.execute(
                                'DELETE FROM "leases" '
                                "WHERE resource = ? "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\' "
                                "OR resource LIKE ? ESCAPE '\\'",
                                (
                                    lid,
                                    f"{esc}:%",
                                    f"{esc}/%",
                                    f"group:{esc}",
                                    f"group:{esc}:%",
                                    f"run:{esc}",
                                    f"run:{esc}:%",
                                    f"task:{esc}",
                                    f"task:{esc}:%",
                                    f"actor:{esc}:%",
                                ),
                            )
                    if "story_simulation_run_reservations" in tables_all:
                        connection.execute(
                            "DELETE FROM story_simulation_run_reservations WHERE project_id = ? AND group_id = ?",
                            (project_id, group_id),
                        )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return deleted

    def claim_run(self, project_id: str, group_id: str, *, ttl_seconds: float = 300.0) -> bool:
        """Cross-process room reservation with TTL and dead-owner recovery."""
        now = time.time()
        key = (project_id, group_id)
        with self._lock:
            if key in self._run_tokens:
                return False
            # Reclaim expired or legacy (expires_at <= 0) reservations.
            self._meta_conn.execute(
                "DELETE FROM story_simulation_run_reservations "
                "WHERE project_id = ? AND group_id = ? AND (expires_at <= 0 OR expires_at < ?)",
                (project_id, group_id, now),
            )
            # Also reclaim reservations whose owner PID on this host is demonstrably dead.
            existing = self._meta_conn.execute(
                "SELECT owner_boot_id FROM story_simulation_run_reservations "
                "WHERE project_id = ? AND group_id = ?",
                (project_id, group_id),
            ).fetchone()
            if existing is not None:
                owner = str(existing[0] or "")
                if owner.isascii() and owner.isdigit() and len(owner) <= 10 and not process_is_running(int(owner)):
                    self._meta_conn.execute(
                        "DELETE FROM story_simulation_run_reservations "
                        "WHERE project_id = ? AND group_id = ? AND owner_boot_id = ?",
                        (project_id, group_id, owner),
                    )
            token = uuid.uuid4().hex
            try:
                self._meta_conn.execute(
                    "INSERT INTO story_simulation_run_reservations "
                    "(project_id, group_id, run_token, acquired_at, owner_boot_id, expires_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (project_id, group_id, token, now, str(os.getpid()), now + max(10.0, ttl_seconds)),
                )
                self._meta_conn.commit()
                self._run_tokens[key] = token
                return True
            except sqlite3.IntegrityError:
                self._meta_conn.rollback()
                return False

    def release_run(self, project_id: str, group_id: str) -> None:
        with self._lock:
            token = self._run_tokens.pop((project_id, group_id), None)
            if token is None:
                return
            try:
                self._meta_conn.execute(
                    "DELETE FROM story_simulation_run_reservations "
                    "WHERE project_id = ? AND group_id = ? AND run_token = ?",
                    (project_id, group_id, token),
                )
                self._meta_conn.commit()
            except sqlite3.OperationalError:
                self._meta_conn.rollback()

    # ── Custom Agents CRUD ──────────────────────────────────────────────

    def _validate_agent_role(self, raw_role: Any) -> str:
        role = str(raw_role or "analyst").strip().lower()
        if role not in ROLE_KINDS:
            raise SimulationValidationError(
                "invalid_role_kind",
                f"不支持的智能体角色类型 {raw_role!r}；可选：{', '.join(ROLE_KINDS)}",
            )
        return role

    def list_agents(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return _custom_agents(self._meta_conn, project_id)

    def get_agent(self, project_id: str, agent_id: str) -> dict[str, Any] | None:
        with self._lock:
            agents = _custom_agents(self._meta_conn, project_id, agent_id)
        return agents[0] if agents else None

    def _validate_choice(self, raw: Any, allowed: Sequence[str], code: str, label: str, default: str) -> str:
        val = str(raw or default).strip().lower()
        if val not in allowed:
            raise SimulationValidationError(code, f"不支持的{label} {raw!r}；可选：{', '.join(allowed)}")
        return val

    def _normalize_str_list(self, raw: Any, *, max_items: int = 64) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, (list, tuple)):
            return []
        out: list[str] = []
        for item in raw:
            text = str(item or "").strip()[:120]
            if text and text not in out:
                out.append(text)
            if len(out) >= max_items:
                break
        return out

    def create_agent(
        self,
        *,
        project_id: str,
        name: str,
        role_kind: str = "analyst",
        avatar_color: str = "accent",
        response_style: str = "default",
        entity_id: str = "",
        persona_prompt: str = "",
        model: str = "",
        provider_route: str = "",
        specialties: Sequence[str] | None = None,
        auto_participate: bool = True,
        approval_mode: str = "inherit",
        allowed_tools: Sequence[str] | None = None,
        enabled_skills: Sequence[str] | None = None,
        enabled_plugins: Sequence[str] | None = None,
        max_requests: int = DEFAULT_ACTOR_MAX_REQUESTS,
        max_output_tokens: int | None = None,
        max_consecutive_turns: int = 3,
        run_deadline_seconds: int | None = None,
        verifier_id: str = "",
        enabled: bool = True,
        model_profile: Mapping[str, Any] | None = None,
        context_policy: Mapping[str, Any] | None = None,
        group_policy: Mapping[str, Any] | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        from .agent_environment import (
            normalize_context_policy,
            normalize_group_policy,
            normalize_model_profile,
        )

        clean_name = str(name or "").strip()[:80]
        if not clean_name:
            raise SimulationValidationError("invalid_agent_name", "智能体名称不能为空")
        role = self._validate_agent_role(role_kind)
        color = self._validate_choice(avatar_color, AVATAR_COLORS, "invalid_avatar_color", "头像颜色", "accent")
        style = self._validate_choice(response_style, RESPONSE_STYLES, "invalid_response_style", "对话风格", "default")
        approval = self._validate_choice(approval_mode, APPROVAL_MODES, "invalid_approval_mode", "审批模式", "inherit")
        req_limit = int(max_requests or DEFAULT_ACTOR_MAX_REQUESTS)
        if req_limit < 1 or req_limit > 128:
            raise SimulationValidationError("invalid_max_requests", "max_requests 须在 1–128 之间")
        consec = int(max_consecutive_turns or 3)
        if consec < 1 or consec > 16:
            raise SimulationValidationError("invalid_max_consecutive_turns", "max_consecutive_turns 须在 1–16 之间")
        out_tokens: int | None = None
        if max_output_tokens is not None:
            out_tokens = int(max_output_tokens)
            if out_tokens < 64 or out_tokens > 32768:
                raise SimulationValidationError("invalid_max_output_tokens", "max_output_tokens 须在 64–32768 之间")
        deadline: int | None = None
        if run_deadline_seconds is not None:
            deadline = int(run_deadline_seconds)
            if deadline < 5 or deadline > 600:
                raise SimulationValidationError("invalid_run_deadline_seconds", "run_deadline_seconds 须在 5–600 之间")
        tools_list = self._normalize_str_list(allowed_tools)
        skills_list = self._normalize_str_list(enabled_skills)
        plugins_list = self._normalize_str_list(enabled_plugins)
        norm_model_profile = normalize_model_profile(model_profile)
        norm_context_policy = normalize_context_policy(context_policy)
        norm_group_policy = normalize_group_policy(group_policy)
        aid = str(agent_id or f"agent_{uuid.uuid4().hex[:10]}").strip()
        from .agent_environment import sanitize_agent_id

        try:
            sanitize_agent_id(aid)
        except ValueError as exc:
            raise SimulationValidationError("invalid_agent_id", f"智能体 ID 非法：{aid}") from exc
        now = time.time()
        with self._lock:
            self._meta_conn.execute(
                """
                INSERT INTO story_custom_agents (
                    project_id, agent_id, name, role_kind, avatar_color, response_style,
                    entity_id, persona_prompt, model, provider_route, approval_mode, specialties_json, auto_participate,
                    allowed_tools_json, enabled_skills_json, enabled_plugins_json, max_requests,
                    max_output_tokens, max_consecutive_turns, run_deadline_seconds, verifier_id,
                    enabled, model_profile_json, context_policy_json, group_policy_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    aid,
                    clean_name,
                    role,
                    color,
                    style,
                    str(entity_id or "").strip()[:80],
                    str(persona_prompt or "").strip()[:8000],
                    str(model or "").strip()[:120],
                    str(provider_route or "").strip()[:80],
                    approval,
                    json.dumps(self._normalize_str_list(specialties, max_items=16), ensure_ascii=False),
                    int(auto_participate),
                    json.dumps(tools_list, ensure_ascii=False),
                    json.dumps(skills_list, ensure_ascii=False),
                    json.dumps(plugins_list, ensure_ascii=False),
                    req_limit,
                    out_tokens,
                    consec,
                    deadline,
                    str(verifier_id or "").strip()[:240],
                    1 if enabled else 0,
                    json.dumps(norm_model_profile, ensure_ascii=False),
                    json.dumps(norm_context_policy, ensure_ascii=False),
                    json.dumps(norm_group_policy, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            self._meta_conn.commit()
        row = self.get_agent(project_id, aid)
        assert row is not None
        return row

    def update_agent(
        self,
        project_id: str,
        agent_id: str,
        *,
        name: str | None = None,
        role_kind: str | None = None,
        avatar_color: str | None = None,
        response_style: str | None = None,
        entity_id: str | None = None,
        persona_prompt: str | None = None,
        model: str | None = None,
        provider_route: str | None = None,
        specialties: Sequence[str] | None = None,
        auto_participate: bool | None = None,
        approval_mode: str | None = None,
        allowed_tools: Sequence[str] | None = None,
        enabled_skills: Sequence[str] | None = None,
        enabled_plugins: Sequence[str] | None = None,
        max_requests: int | None = None,
        max_output_tokens: int | None = None,
        clear_max_output_tokens: bool = False,
        max_consecutive_turns: int | None = None,
        run_deadline_seconds: int | None = None,
        clear_run_deadline_seconds: bool = False,
        verifier_id: str | None = None,
        enabled: bool | None = None,
        model_profile: Mapping[str, Any] | None = None,
        context_policy: Mapping[str, Any] | None = None,
        group_policy: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        from .agent_environment import (
            normalize_context_policy,
            normalize_group_policy,
            normalize_model_profile,
        )

        sets: list[str] = ["updated_at = ?"]
        params: list[Any] = [time.time()]
        if name is not None:
            clean_name = str(name).strip()[:80]
            if not clean_name:
                raise SimulationValidationError("invalid_agent_name", "智能体名称不能为空")
            sets.append("name = ?")
            params.append(clean_name)
        if role_kind is not None:
            sets.append("role_kind = ?")
            params.append(self._validate_agent_role(role_kind))
        if avatar_color is not None:
            sets.append("avatar_color = ?")
            params.append(self._validate_choice(avatar_color, AVATAR_COLORS, "invalid_avatar_color", "头像颜色", "accent"))
        if response_style is not None:
            sets.append("response_style = ?")
            params.append(self._validate_choice(response_style, RESPONSE_STYLES, "invalid_response_style", "对话风格", "default"))
        if entity_id is not None:
            sets.append("entity_id = ?")
            params.append(str(entity_id).strip()[:80])
        if persona_prompt is not None:
            sets.append("persona_prompt = ?")
            params.append(str(persona_prompt).strip()[:8000])
        if model is not None:
            sets.append("model = ?")
            params.append(str(model).strip()[:120])
        if provider_route is not None:
            sets.append("provider_route = ?")
            params.append(str(provider_route).strip()[:80])
        if specialties is not None:
            sets.append("specialties_json = ?")
            params.append(json.dumps(self._normalize_str_list(specialties, max_items=16), ensure_ascii=False))
        if auto_participate is not None:
            sets.append("auto_participate = ?")
            params.append(int(auto_participate))
        if approval_mode is not None:
            sets.append("approval_mode = ?")
            params.append(self._validate_choice(approval_mode, APPROVAL_MODES, "invalid_approval_mode", "审批模式", "inherit"))
        if allowed_tools is not None:
            sets.append("allowed_tools_json = ?")
            params.append(json.dumps(self._normalize_str_list(allowed_tools), ensure_ascii=False))
        if enabled_skills is not None:
            sets.append("enabled_skills_json = ?")
            params.append(json.dumps(self._normalize_str_list(enabled_skills), ensure_ascii=False))
        if enabled_plugins is not None:
            sets.append("enabled_plugins_json = ?")
            params.append(json.dumps(self._normalize_str_list(enabled_plugins), ensure_ascii=False))
        if max_requests is not None:
            req_limit = int(max_requests)
            if req_limit < 1 or req_limit > 128:
                raise SimulationValidationError("invalid_max_requests", "max_requests 须在 1–128 之间")
            sets.append("max_requests = ?")
            params.append(req_limit)
        if clear_max_output_tokens:
            sets.append("max_output_tokens = NULL")
        elif max_output_tokens is not None:
            out_tokens = int(max_output_tokens)
            if out_tokens < 64 or out_tokens > 32768:
                raise SimulationValidationError("invalid_max_output_tokens", "max_output_tokens 须在 64–32768 之间")
            sets.append("max_output_tokens = ?")
            params.append(out_tokens)
        if max_consecutive_turns is not None:
            consec = int(max_consecutive_turns)
            if consec < 1 or consec > 16:
                raise SimulationValidationError("invalid_max_consecutive_turns", "max_consecutive_turns 须在 1–16 之间")
            sets.append("max_consecutive_turns = ?")
            params.append(consec)
        if clear_run_deadline_seconds:
            sets.append("run_deadline_seconds = NULL")
        elif run_deadline_seconds is not None:
            deadline = int(run_deadline_seconds)
            if deadline < 5 or deadline > 600:
                raise SimulationValidationError("invalid_run_deadline_seconds", "run_deadline_seconds 须在 5–600 之间")
            sets.append("run_deadline_seconds = ?")
            params.append(deadline)
        if verifier_id is not None:
            sets.append("verifier_id = ?")
            params.append(str(verifier_id).strip()[:240])
        if enabled is not None:
            sets.append("enabled = ?")
            params.append(1 if enabled else 0)
        if model_profile is not None:
            sets.append("model_profile_json = ?")
            params.append(json.dumps(normalize_model_profile(model_profile), ensure_ascii=False))
        if context_policy is not None:
            sets.append("context_policy_json = ?")
            params.append(json.dumps(normalize_context_policy(context_policy), ensure_ascii=False))
        if group_policy is not None:
            sets.append("group_policy_json = ?")
            params.append(json.dumps(normalize_group_policy(group_policy), ensure_ascii=False))
        params.extend([project_id, agent_id])
        with self._lock:
            cursor = self._meta_conn.execute(
                f"UPDATE story_custom_agents SET {', '.join(sets)} WHERE project_id = ? AND agent_id = ?",
                params,
            )
            self._meta_conn.commit()
        if cursor.rowcount == 0:
            return None
        return self.get_agent(project_id, agent_id)

    def delete_agent(self, project_id: str, agent_id: str) -> bool:
        with self._lock:
            cursor = self._meta_conn.execute(
                "DELETE FROM story_custom_agents WHERE project_id = ? AND agent_id = ?",
                (project_id, agent_id),
            )
            self._meta_conn.commit()
            return cursor.rowcount > 0

    def delete_project(self, project_id: str) -> dict[str, int]:
        """Delete every simulation-owned row for one project, in one transaction."""

        removed: dict[str, int] = {}
        with self._lock:
            connection = self._meta_conn
            try:
                connection.execute("BEGIN IMMEDIATE")
                tables = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                group_rows = connection.execute(
                    "SELECT group_id FROM story_simulation_bindings WHERE project_id = ?",
                    (project_id,),
                ).fetchall()
                group_ids = {str(row[0]) for row in group_rows}
                if "groups" in tables:
                    group_ids.update(
                        str(row[0])
                        for row in connection.execute(
                            "SELECT group_id FROM groups WHERE namespace = ?", (project_id,)
                        ).fetchall()
                    )
                task_ids = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT task_id FROM tasks WHERE namespace = ?", (project_id,)
                    ).fetchall()
                } if "tasks" in tables else set()
                run_ids = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT run_id FROM tasks WHERE namespace = ? AND run_id <> ''",
                        (project_id,),
                    ).fetchall()
                } if "tasks" in tables else set()

                def drop(table: str, predicate: str, values: tuple[Any, ...]) -> None:
                    quoted = '"' + table.replace('"', '""') + '"'
                    cursor = connection.execute(f"DELETE FROM {quoted} WHERE {predicate}", values)
                    if cursor.rowcount:
                        removed[table] = removed.get(table, 0) + int(cursor.rowcount)

                def marks(values: set[str]) -> str:
                    return ",".join("?" for _ in values) or "NULL"

                if "blackboard_entries" in tables:
                    drop("blackboard_entries", "namespace = ?", (project_id,))
                for table in (
                    "story_simulation_bindings", "story_custom_agents",
                    "story_simulation_presets", "story_simulation_meta", "notifications",
                    "story_simulation_run_reservations",
                ):
                    if table in tables:
                        drop(table, "project_id = ?", (project_id,))
                for table in (
                    "group_turns", "group_handoffs", "group_interventions",
                    "group_snapshots", "group_profiles", "group_actors",
                    "peer_messages", "peer_message_deliveries", "peer_message_counters",
                ):
                    if table in tables:
                        drop(table, "namespace = ?", (project_id,))
                for table in (
                    "groups", "tasks", "inputs", "outbox", "children", "peer_messages",
                ):
                    if table in tables:
                        columns = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}
                        if "namespace" in columns:
                            drop(table, "namespace = ?", (project_id,))
                        elif table == "peer_messages" and group_ids:
                            # Peer namespace is not stored separately; scoped by group key.
                            drop(table, f"group_id IN ({marks(group_ids)})", tuple(sorted(group_ids)))
                if "runs" in tables and run_ids:
                    drop("runs", f"run_id IN ({marks(run_ids)})", tuple(sorted(run_ids)))
                if "claim_counters" in tables and task_ids:
                    drop("claim_counters", f"task_id IN ({marks(task_ids)})", tuple(sorted(task_ids)))
                if "inbox_counters" in tables and task_ids:
                    drop("inbox_counters", f"task_id IN ({marks(task_ids)})", tuple(sorted(task_ids)))
                if "task_claims" in tables and task_ids:
                    drop("task_claims", f"task_id IN ({marks(task_ids)})", tuple(sorted(task_ids)))
                if "budgets" in tables and task_ids:
                    drop("budgets", f"task_id IN ({marks(task_ids)})", tuple(sorted(task_ids)))
                    drop("budgets", f"root_task_id IN ({marks(task_ids)})", tuple(sorted(task_ids)))
                if "events" in tables and group_ids:
                    drop("events", f"group_id IN ({marks(group_ids)})", tuple(sorted(group_ids)))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return removed

    # ── Simulation Presets CRUD (seeded once per project, fully editable/deletable) ──

    def _seed_presets_locked(self, project_id: str) -> None:
        now = time.time()
        for idx, item in enumerate(list_simulation_presets()):
            ts = now - idx * 0.001
            self._meta_conn.execute(
                """
                INSERT OR IGNORE INTO story_simulation_presets (
                    project_id, preset_id, title, description,
                    topology_kind, max_rounds, recommended_roles_json,
                    is_builtin, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    project_id,
                    item["preset_id"],
                    item["title"],
                    item["description"],
                    item["topology_kind"],
                    int(item["max_rounds"]),
                    json.dumps(item["recommended_roles"], ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
        self._meta_conn.execute(
            """
            INSERT INTO story_simulation_meta (project_id, key, value)
            VALUES (?, 'presets_seeded', '1')
            ON CONFLICT(project_id, key) DO UPDATE SET value = '1'
            """,
            (project_id,),
        )

    def _ensure_presets_seeded(self, project_id: str) -> None:
        with self._lock:
            row = self._meta_conn.execute(
                "SELECT value FROM story_simulation_meta WHERE project_id = ? AND key = 'presets_seeded'",
                (project_id,),
            ).fetchone()
            if row is not None:
                return
            self._seed_presets_locked(project_id)
            self._meta_conn.commit()

    def list_presets(self, project_id: str) -> list[dict[str, Any]]:
        self._ensure_presets_seeded(project_id)
        with self._lock:
            rows = self._meta_conn.execute(
                """
                SELECT * FROM story_simulation_presets
                WHERE project_id = ?
                ORDER BY is_builtin DESC, updated_at DESC
                """,
                (project_id,),
            ).fetchall()
        return [_row_to_preset(row) for row in rows]

    def get_preset(self, project_id: str, preset_id: str) -> dict[str, Any] | None:
        self._ensure_presets_seeded(project_id)
        with self._lock:
            row = self._meta_conn.execute(
                "SELECT * FROM story_simulation_presets WHERE project_id = ? AND preset_id = ?",
                (project_id, preset_id),
            ).fetchone()
        return _row_to_preset(row) if row is not None else None

    def create_preset(
        self,
        *,
        project_id: str,
        title: str,
        description: str = "",
        topology_kind: str = "router",
        max_rounds: int = 4,
        recommended_roles: Sequence[Mapping[str, Any]],
        preset_id: str | None = None,
    ) -> dict[str, Any]:
        self._ensure_presets_seeded(project_id)
        clean_title = str(title or "").strip()[:120]
        if not clean_title:
            raise SimulationValidationError("invalid_preset_title", "预设名称不能为空")
        topo = normalize_topology_kind(topology_kind)
        rounds = normalize_max_rounds(max_rounds)
        roles = [dict(role) for role in recommended_roles if isinstance(role, Mapping)]
        if not roles:
            raise SimulationValidationError("empty_preset_roles", "预设至少需要 1 名成员")
        pid = str(preset_id or f"preset_{uuid.uuid4().hex[:10]}").strip()
        now = time.time()
        with self._lock:
            self._meta_conn.execute(
                """
                INSERT INTO story_simulation_presets (
                    project_id, preset_id, title, description,
                    topology_kind, max_rounds, recommended_roles_json,
                    is_builtin, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    project_id,
                    pid,
                    clean_title,
                    str(description or "").strip()[:500],
                    topo,
                    rounds,
                    json.dumps(roles, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            self._meta_conn.commit()
        row = self.get_preset(project_id, pid)
        assert row is not None
        return row

    def delete_preset(self, project_id: str, preset_id: str) -> bool:
        self._ensure_presets_seeded(project_id)
        with self._lock:
            cursor = self._meta_conn.execute(
                "DELETE FROM story_simulation_presets WHERE project_id = ? AND preset_id = ?",
                (project_id, preset_id),
            )
            self._meta_conn.commit()
            return cursor.rowcount > 0

    def reset_presets(self, project_id: str) -> list[dict[str, Any]]:
        """Restore starter preset templates without deleting user-created presets."""
        with self._lock:
            self._seed_presets_locked(project_id)
            self._meta_conn.commit()
        return self.list_presets(project_id)


def _row_to_agent(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    raw_tools = json.loads((row["allowed_tools_json"] if "allowed_tools_json" in keys else "[]") or "[]")
    raw_skills = json.loads((row["enabled_skills_json"] if "enabled_skills_json" in keys else "[]") or "[]")
    raw_plugins = json.loads((row["enabled_plugins_json"] if "enabled_plugins_json" in keys else "[]") or "[]")
    raw_out = row["max_output_tokens"] if "max_output_tokens" in keys else None
    raw_deadline = row["run_deadline_seconds"] if "run_deadline_seconds" in keys else None
    raw_mp = json.loads((row["model_profile_json"] if "model_profile_json" in keys else "{}") or "{}")
    raw_cp = json.loads((row["context_policy_json"] if "context_policy_json" in keys else "{}") or "{}")
    raw_gp = json.loads((row["group_policy_json"] if "group_policy_json" in keys else "{}") or "{}")
    return {
        "project_id": row["project_id"],
        "agent_id": row["agent_id"],
        "name": row["name"],
        "role_kind": row["role_kind"],
        "avatar_color": row["avatar_color"] if "avatar_color" in keys else "accent",
        "response_style": row["response_style"] if "response_style" in keys else "default",
        "entity_id": row["entity_id"],
        "persona_prompt": row["persona_prompt"],
        "model": row["model"],
        "provider_route": row["provider_route"],
        "approval_mode": row["approval_mode"] if "approval_mode" in keys else "inherit",
        "specialties": json.loads(row["specialties_json"]) if "specialties_json" in keys else [],
        "auto_participate": bool(row["auto_participate"]) if "auto_participate" in keys else True,
        "allowed_tools": raw_tools if isinstance(raw_tools, list) else [],
        "enabled_skills": raw_skills if isinstance(raw_skills, list) else [],
        "enabled_plugins": raw_plugins if isinstance(raw_plugins, list) else [],
        "max_requests": int(row["max_requests"]),
        "max_output_tokens": int(raw_out) if raw_out is not None else None,
        "max_consecutive_turns": int(row["max_consecutive_turns"]) if "max_consecutive_turns" in keys else 3,
        "run_deadline_seconds": int(raw_deadline) if raw_deadline is not None else None,
        "verifier_id": row["verifier_id"] if "verifier_id" in keys else "",
        "enabled": bool(row["enabled"]) if "enabled" in keys else True,
        "model_profile": raw_mp if isinstance(raw_mp, dict) else {},
        "context_policy": raw_cp if isinstance(raw_cp, dict) else {},
        "group_policy": raw_gp if isinstance(raw_gp, dict) else {},
        "created_at": float(row["created_at"]),
        "updated_at": float(row["updated_at"]),
    }


def _row_to_preset(row: sqlite3.Row) -> dict[str, Any]:
    raw_roles = json.loads(row["recommended_roles_json"] or "[]")
    return {
        "project_id": row["project_id"],
        "preset_id": row["preset_id"],
        "title": row["title"],
        "description": row["description"],
        "topology_kind": row["topology_kind"],
        "max_rounds": int(row["max_rounds"]),
        "recommended_roles": raw_roles,
        "is_builtin": bool(row["is_builtin"]),
        "created_at": float(row["created_at"]),
        "updated_at": float(row["updated_at"]),
    }


def _row_to_binding(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    raw_cast = json.loads(row["cast_json"] or "[]")
    return {
        "project_id": row["project_id"],
        "group_id": row["group_id"],
        "title": row["title"],
        "room_mode": row["room_mode"] if "room_mode" in keys else "simulation",
        "chapter_id": row["chapter_id"],
        "source_sandbox_id": row["source_sandbox_id"],
        "topology_kind": row["topology_kind"],
        "max_rounds": int(row["max_rounds"]),
        "scene_goal": row["scene_goal"],
        "director_rules": row["director_rules"],
        "preset_id": row["preset_id"],
        "cast": raw_cast,
        "adopted_draft_id": row["adopted_draft_id"],
        "status": row["status"],
        "last_error": row["last_error"],
        "created_at": float(row["created_at"]),
        "updated_at": float(row["updated_at"]),
    }


_RUNTIME_STORE_LOCK = threading.Lock()


def simulation_store_for_runtime(runtime: Any | None = None) -> SimulationStore:
    runtime = runtime or current_runtime()
    path = simulation_store_path(runtime).expanduser().resolve()
    with _RUNTIME_STORE_LOCK:
        store = getattr(runtime, "simulation_store", None)
        if store is None or store.path.resolve() != path:
            store = SimulationStore(path)
            runtime.simulation_store = store
        return store
