"""Multi-agent simulation runner wired directly onto yanxu_harness 0.8.0a1.

* ``GroupDriver`` + ``CoordinationTopology`` own dynamic turn progression & circuit breaker.
* ``GroupController`` owns pause/resume/moderator injection/rewind.
* ``SqliteBlackboardStore`` + ``ActorViewProjector`` enforce strict per-actor visibility.
* ``budget_owner = actor_budget_owner(project_id, group_id, actor_id)`` tracks actor quota.
* Failures, timeouts, and cancellations are explicit states — never fabricated as success.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import replace
import hashlib
import json
import threading
import time
import uuid
from typing import Any, Awaitable, Callable, Mapping, Sequence

from yanxu_harness.context.compartments import (
    VisibilityScope,
    put_and_post_peer_message,
)
from yanxu_harness.events import EventVisibility
from yanxu_harness.groups import (
    GroupController,
    GroupDriver,
    RouterTopology,
    RoutingDecision,
    TurnCircuitBreaker,
    TurnOutcome,
    TurnStatus,
)
from yanxu_harness.tasks import (
    ActorSpec,
    GroupStatus,
    GroupRecord,
    InputContent,
    InputKind,
    MessageVisibility,
    TaskAdmission,
    TaskStatus,
)
from yanxu_harness.tasks.budgets import actor_budget_owner

from .agent_author_constraints import author_write_constraints
from .agent_child_scope import build_scope_fact
from .agent_simulations import SimulationStore
from .group_chat_context import (
    build_group_chat_roster,
    effective_group_chat_tools,
    has_read_permission,
)
from .group_chat_proposals import allowed_group_effects, stage_group_chat_proposals
from .story_cognition_hints import compute_onstage_cognition_gaps
from .story_resource_repository import previous_chapter_id_for, project_entity_resources
from .story_simulation_rules import (
    SimulationCastMember,
    SimulationValidationError,
    build_actor_profiles,
    build_topology,
    check_resource_delta_proposals,
    director_actor_id,
    non_director_actor_ids,
    normalize_cast_members,
    normalize_max_rounds,
    normalize_topology_kind,
)

ActorInvoker = Callable[
    [SimulationCastMember, list[dict[str, Any]], Mapping[str, Any]],
    Awaitable[Mapping[str, Any]],
]

from .simulation_group_chat import (
    GROUP_CHAT_MAX_CALLS,
    GROUP_CHAT_MAX_ROUNDS,
    GROUP_CHAT_MAX_TURNS_PER_ACTOR,
    GROUP_CHAT_MODES,
    GroupChatBusy,
    GroupChatConflict,
    _Cancelled,
    _build_chat_failure_payload,
    _chat_mode_required,
    _chat_run_state_from_events,
    _order_group_chat_targets,
    _resolve_handoff_targets,
    _simulation_mode_required,
    parse_actor_mentions,
)

# Shared across SimulationRunner instances pointing at the same DB file so
# concurrent HTTP requests (e.g. POST /stop or POST /cancel while /messages or
# /run is executing) observe the live active run immediately.
_SHARED_ACTIVE_RUNS: dict[tuple[str, str, str], dict[str, Any]] = {}
_SHARED_CHAT_RESULTS: dict[tuple[str, str, str, str], dict[str, Any]] = {}
_SHARED_FAILED_RUNS: dict[tuple[str, str, str], dict[str, Any]] = {}
_SHARED_LIVE_PROGRESS: dict[tuple[str, str, str], dict[str, Any]] = {}
_ACTIVE_RUN_LOCK = threading.RLock()
_MAX_CHAT_RESULTS_CACHE = 200


def _runner_key(store: SimulationStore, project_id: str, group_id: str) -> tuple[str, str, str]:
    return (str(store.path.resolve()), project_id, group_id)


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _actor_task_id(group_id: str, actor_id: str) -> str:
    return f"{group_id}:actor:{actor_id}"


_FANOUT_CONCURRENCY_LIMIT = 4


class ActorRequestFailed(RuntimeError):
    """A failed reply can still have consumed multiple provider requests."""

    def __init__(self, message: str, requests_used: int):
        super().__init__(message)
        self.requests_used = max(1, requests_used)


def _effective_actor_max_requests(
    member: SimulationCastMember,
    saved_meta: Mapping[str, Any] | None,
) -> int:
    """Return the strictest positive max_requests cap across room cast and saved agent."""
    room_limit = int(member.max_requests or 8)
    raw_saved = saved_meta.get("max_requests") if isinstance(saved_meta, Mapping) else None
    try:
        saved_limit = int(raw_saved) if raw_saved not in (None, "") else 0
    except (TypeError, ValueError):
        saved_limit = 0
    if saved_limit > 0 and room_limit > 0:
        return min(room_limit, saved_limit)
    return max(1, saved_limit or room_limit)


def _count_actor_requests_from_events(
    events: Sequence[Mapping[str, Any]],
    *,
    actor_id: str,
) -> int:
    """Count durable model requests already consumed by ``actor_id`` in this room."""
    total = 0
    for entry in events:
        if not isinstance(entry, Mapping):
            continue
        key = str(entry.get("key") or "")
        val = entry.get("value")
        if not isinstance(val, Mapping):
            continue
        if str(val.get("actor_id") or "") != actor_id:
            continue
        etype = str(val.get("event_type") or "")
        if etype == "actor_budget_exhausted":
            continue
        is_counted = (
            etype in {"actor_message", "member_skipped", "run_failed", "actor_failed"}
            or key.startswith("turn:")
        )
        if not is_counted:
            continue
        raw_used = val.get("requests_used")
        try:
            used = int(raw_used) if raw_used not in (None, "") else 1
        except (TypeError, ValueError):
            used = 1
        total += max(1, used)
    return total


class SimulationRunner:
    """Thin narrative adapter around yanxu_harness 0.8.0a1 GroupDriver & GroupController."""

    def __init__(
        self,
        store: SimulationStore,
        *,
        actor_invoker: ActorInvoker,
        context_manifest_loader: Callable[[str, str], Mapping[str, Any] | None] | None = None,
        story_store_loader: Callable[[str], Any | None] | None = None,
        agent_meta_loader: Callable[[str, str], Mapping[str, Any] | None] | None = None,
    ) -> None:
        self.store = store
        self.actor_invoker = actor_invoker
        self.context_manifest_loader = context_manifest_loader
        self.story_store_loader = story_store_loader
        self.agent_meta_loader = agent_meta_loader
        self.controller = GroupController(store.groups, store.control)
        self._chat_active = _SHARED_ACTIVE_RUNS
        self._chat_results = _SHARED_CHAT_RESULTS
        self._failed_runs = _SHARED_FAILED_RUNS
        self._live_progress = _SHARED_LIVE_PROGRESS

    def get_live_progress(self, project_id: str, group_id: str) -> dict[str, Any] | None:
        key = _runner_key(self.store, project_id, group_id)
        entry = self._live_progress.get(key)
        return dict(entry) if entry is not None else None

    def _build_actor_scope_fact(
        self,
        member: SimulationCastMember,
        *,
        chapter_id: str = "",
        story_position_id: str = "",
    ) -> dict[str, Any]:
        """Compute server-derived POV/author scope facts for each actor via build_scope_fact."""
        is_director = member.role_kind == "director"
        snapshot: dict[str, Any] = {
            "scope": "author" if is_director else "pov",
            "chapter_id": chapter_id,
            "story_position_id": story_position_id,
            "reader_position_id": story_position_id,
            "viewer_entity_id": "" if is_director else member.entity_id,
            "scene_id": "",
        }
        return build_scope_fact(snapshot, chapter_id=chapter_id)

    def _resolve_narrative_context(
        self,
        project_id: str,
        binding: Mapping[str, Any],
        cast: Sequence[SimulationCastMember],
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Load optional branch manifest, live resource ledgers, and onstage cognition gaps."""
        chapter_id = str(binding.get("chapter_id") or "").strip()
        base_manifest: dict[str, Any] | None = None
        if self.context_manifest_loader and chapter_id:
            loaded = self.context_manifest_loader(project_id, chapter_id)
            if isinstance(loaded, Mapping):
                base_manifest = dict(loaded)

        cognition_gaps: dict[str, Any] | None = None
        if self.story_store_loader is None:
            return base_manifest, cognition_gaps
        try:
            story_store = self.story_store_loader(project_id)
        except Exception:
            return base_manifest, cognition_gaps
        if story_store is None:
            return base_manifest, cognition_gaps

        onstage_ids = [m.entity_id for m in cast if m.entity_id]
        if chapter_id or onstage_ids:
            try:
                cognition_gaps = compute_onstage_cognition_gaps(
                    story_store,
                    chapter_id=chapter_id or None,
                    onstage_entity_ids=onstage_ids,
                )
            except Exception:
                cognition_gaps = None

        if onstage_ids:
            prev_ch_id: str | None = None
            if chapter_id:
                try:
                    prev_ch_id = previous_chapter_id_for(story_store, chapter_id)
                except Exception:
                    prev_ch_id = None
            depleted = list((base_manifest or {}).get("depleted_resources") or ())
            limited = list((base_manifest or {}).get("limited_resources") or ())
            seen_depleted = {(str(r.get("entity_id") or ""), str(r.get("name") or "")) for r in depleted}
            seen_limited = {(str(r.get("entity_id") or ""), str(r.get("name") or "")) for r in limited}
            for entity_id in dict.fromkeys(onstage_ids):
                try:
                    ledger = project_entity_resources(
                        story_store,
                        entity_id=entity_id,
                        up_to_chapter_id=prev_ch_id,
                    )
                except Exception:
                    continue
                for res in ledger.get("items") or ():
                    badge = str(res.get("status_badge") or "")
                    key = (entity_id, str(res.get("name") or ""))
                    row = {
                        "entity_id": entity_id,
                        "name": str(res.get("name") or ""),
                        "value_after": str(res.get("value_after") or ""),
                        "status_badge": badge,
                    }
                    if badge == "depleted" and key not in seen_depleted:
                        depleted.append(row)
                        seen_depleted.add(key)
                    elif badge in {"limited", "active"} and key not in seen_limited:
                        limited.append(row)
                        seen_limited.add(key)
            if base_manifest is None:
                base_manifest = {}
            base_manifest["depleted_resources"] = depleted
            base_manifest["limited_resources"] = limited

        return base_manifest, cognition_gaps

    async def create_room(
        self,
        *,
        project_id: str,
        title: str,
        topology_kind: str = "router",
        max_rounds: int = 4,
        cast: Sequence[SimulationCastMember | Mapping[str, Any]],
        room_mode: str = "simulation",
        chapter_id: str = "",
        source_sandbox_id: str = "",
        scene_goal: str = "",
        director_rules: str = "",
        preset_id: str = "",
        initial_secrets: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        normalized_cast = (
            tuple(cast)
            if cast and isinstance(cast[0], SimulationCastMember)
            else normalize_cast_members(cast)  # type: ignore[arg-type]
        )
        from .story_simulation_rules import ROOM_MODES

        clean_mode = str(room_mode or "simulation").strip().lower()
        if clean_mode not in ROOM_MODES:
            raise SimulationValidationError("invalid_room_mode", f"不支持的群聊模式 {room_mode!r}")
        if initial_secrets is not None and (
            not isinstance(initial_secrets, Mapping)
            or len(initial_secrets) > 32
            or any(not isinstance(value, str) or len(value) > 8000 for value in initial_secrets.values())
        ):
            raise SimulationValidationError("invalid_initial_secrets", "初始秘密必须是各成员的有界文本映射")
        topo_kind = normalize_topology_kind(topology_kind)
        rounds = normalize_max_rounds(max_rounds)
        group_id = self.store.new_group_id()

        director_id = director_actor_id(normalized_cast)
        await self.store.control.create_group(
            GroupRecord(
                group_id=group_id,
                namespace=project_id,
                topology_kind=topo_kind,
                coordinator_actor_id=director_id,
            )
        )

        profiles = build_actor_profiles(normalized_cast)
        for member in normalized_cast:
            task_id = _actor_task_id(group_id, member.actor_id)
            await self.store.groups.put_profile(project_id, group_id, profiles[member.actor_id])
            await self.store.control.admit_task(
                TaskAdmission(
                    namespace=project_id,
                    session_id=group_id,
                    task_id=task_id,
                    run_id=f"run_{uuid.uuid4().hex[:10]}",
                    profile=member.actor_id,
                    initial_input=InputContent(
                        kind=InputKind.INITIAL,
                        text=f"加入推演室《{title}》：{scene_goal or '按角色认知与动机行动'}",
                    ),
                )
            )
            await self.store.control.register_actor(
                ActorSpec(
                    group_id=group_id,
                    actor_id=member.actor_id,
                    role=member.role_kind,
                    profile=member.actor_id,
                    task_id=task_id,
                    namespace=project_id,
                )
            )
            # Record canonical ACTOR budget owner identity for observability & quotas.
            owner = actor_budget_owner(project_id, group_id, member.actor_id)
            if initial_secrets and member.actor_id in initial_secrets:
                secret_text = str(initial_secrets[member.actor_id]).strip()
                if secret_text:
                    await self.store.blackboard.put(
                        f"secret:{member.actor_id}",
                        {"actor_id": member.actor_id, "cognition_note": secret_text, "budget_owner": owner.owner_id},
                        namespace=project_id,
                        group_id=group_id,
                        author_actor_id=member.actor_id,
                        visibility=VisibilityScope.PRIVATE,
                    )

        topology = build_topology(topo_kind, normalized_cast, max_rounds=rounds)
        driver = GroupDriver(self.store.groups, self.store.control, topology)
        breaker = TurnCircuitBreaker(
            max_total_turns=max(rounds * len(normalized_cast) + 4, 8),
            max_consecutive_same_actor=3,
            max_ping_pong_cycles=4,
        )
        await driver.initialize(project_id, group_id, breaker=breaker)

        if scene_goal or director_rules:
            await self.store.blackboard.put(
                "stage:brief",
                {"scene_goal": scene_goal, "director_rules": director_rules, "title": title},
                namespace=project_id,
                group_id=group_id,
                author_actor_id=director_actor_id(normalized_cast),
                visibility=VisibilityScope.PUBLIC,
            )

        return self.store.create_binding(
            project_id=project_id,
            group_id=group_id,
            title=title,
            room_mode=room_mode,
            chapter_id=chapter_id,
            source_sandbox_id=source_sandbox_id,
            topology_kind=topo_kind,
            max_rounds=rounds,
            scene_goal=scene_goal,
            director_rules=director_rules,
            preset_id=preset_id,
            cast=normalized_cast,
            status="active",
        )

    async def step(
        self,
        *,
        project_id: str,
        group_id: str,
        cancel_event: asyncio.Event | None = None,
        _already_claimed: bool = False,
    ) -> dict[str, Any]:
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _simulation_mode_required(binding)

        key = _runner_key(self.store, project_id, group_id)
        if not _already_claimed:
            with _ACTIVE_RUN_LOCK:
                if key in self._chat_active:
                    raise GroupChatBusy("当前房间有进行中的运行任务，请等待完成或先停止。")
                if not self.store.claim_run(project_id, group_id):
                    raise GroupChatBusy("当前房间正在另一个进程中运行，请等待完成或先停止。")
                self._chat_active[key] = {
                    "phase": "stepping",
                    "cancel_event": cancel_event or asyncio.Event(),
                }
        try:
            return await self._step_locked(
                project_id=project_id,
                group_id=group_id,
                binding=binding,
                cancel_event=cancel_event,
            )
        finally:
            if not _already_claimed:
                self._release_run(key, project_id, group_id)

    async def _step_locked(
        self,
        *,
        project_id: str,
        group_id: str,
        binding: Mapping[str, Any],
        cancel_event: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        cast = tuple(SimulationCastMember.from_dict(item) for item in binding["cast"])
        cast_by_id = {m.actor_id: m for m in cast}
        director_id = director_actor_id(cast)
        participants = non_director_actor_ids(cast)
        topology = build_topology(binding["topology_kind"], cast, max_rounds=int(binding["max_rounds"]))
        driver = GroupDriver(self.store.groups, self.store.control, topology)
        snapshot = await self.store.groups.read_snapshot(project_id, group_id)
        if snapshot is None:
            raise KeyError("simulation snapshot not found")

        if snapshot.status is not GroupStatus.ACTIVE:
            mapped = (
                "completed"
                if snapshot.status.value in {"completed", "converged", "closed"}
                else snapshot.status.value
            )
            self.store.update_binding(project_id, group_id, status=mapped, last_error="")
            return {
                "status": mapped,
                "group_id": group_id,
                "group_status": mapped,
                "actor_ids": [],
                "public_text": "",
                "turn_seq": snapshot.turn_seq,
                "breaker_tripped": False,
                "resource_warnings": [],
                "causation_event_id": "",
                "scope_facts": {},
                "cognition_gap_count": 0,
            }

        paused: set[str] = set()
        for actor in await self.store.control.read_actors(project_id, group_id):
            if not actor.task_id:
                continue
            task = await self.store.control.read_task(actor.task_id)
            if task is not None and task.status is TaskStatus.PAUSED:
                paused.add(actor.actor_id)
        topo_state = dict(snapshot.topology_state or {})
        round_index = int(topo_state.get("round_index", snapshot.turn_seq))

        # Determine next actor(s) from current snapshot & topology, excluding paused actors.
        if binding["topology_kind"] == "fanout_gather":
            phase = str(topo_state.get("phase") or "idle")
            if phase == "idle":
                entry = await driver.step(project_id, group_id, from_actor_id=director_id, outcomes=())
                snapshot = entry.snapshot
                topo_state = dict(snapshot.topology_state or {})
                phase = str(topo_state.get("phase") or "fanout")
                round_index = int(topo_state.get("round_index") or 0)
            if phase == "gather":
                pending_actors = () if director_id in paused else (director_id,)
            else:
                pending_raw = list(topo_state.get("pending") or participants)
                arrived = set(topo_state.get("arrived") or ())
                pending_actors = tuple(
                    aid for aid in pending_raw if aid in cast_by_id and aid not in arrived and aid not in paused
                )
        elif binding["topology_kind"] == "round_robin":
            order = tuple(m.actor_id for m in cast if m.actor_id not in paused)
            pending_actors = (order[snapshot.turn_seq % len(order)],) if order else ()
        elif binding["topology_kind"] == "handoff":
            if not topo_state.get("started", False):
                entry = await driver.step(project_id, group_id, from_actor_id=director_id, outcomes=())
                snapshot = entry.snapshot
                topo_state = dict(snapshot.topology_state or {})
                round_index = int(topo_state.get("round_index", snapshot.turn_seq))
            active = str(topo_state.get("active_actor") or (participants[0] if participants else director_id))
            if active in paused or active not in cast_by_id:
                candidates = [aid for aid in participants if aid not in paused]
                pending_actors = (candidates[0],) if candidates else ()
            else:
                pending_actors = (active,)
        else:
            # RouterTopology writes the routed target into topology_state["last_actor"]
            # (and records it in breaker.recent_actors). Consume that target directly.
            routed_target = str(topo_state.get("last_actor") or "")
            if snapshot.turn_seq == 0 and not routed_target:
                if director_id not in paused:
                    pending_actors = (director_id,)
                else:
                    active_participants = [aid for aid in participants if aid not in paused]
                    pending_actors = (active_participants[0],) if active_participants else ()
            elif routed_target and routed_target in cast_by_id and routed_target not in paused:
                pending_actors = (routed_target,)
            else:
                recent = [
                    aid
                    for aid in (snapshot.breaker.recent_actors or ())
                    if aid in cast_by_id and aid not in paused
                ]
                if recent and not routed_target:
                    pending_actors = (recent[-1],)
                else:
                    active_participants = [aid for aid in participants if aid not in paused]
                    if active_participants:
                        pending_actors = (active_participants[0],)
                    elif director_id not in paused:
                        pending_actors = (director_id,)
                    else:
                        pending_actors = ()

        if not pending_actors:
            self.store.update_binding(project_id, group_id, status="paused", last_error="all_actors_paused")
            return {
                "status": "paused",
                "group_id": group_id,
                "group_status": "paused",
                "actor_ids": [],
                "public_text": "",
                "turn_seq": snapshot.turn_seq,
                "breaker_tripped": False,
                "resource_warnings": [],
                "causation_event_id": "",
                "scope_facts": {},
                "cognition_gap_count": 0,
            }

        manifest, cognition_gaps = self._resolve_narrative_context(project_id, binding, cast)

        outcomes: list[TurnOutcome] = []
        primary_public_text = ""
        primary_status = "completed"
        primary_error = ""
        routing_decision: RoutingDecision | None = None
        causation_event_id = f"ev_{uuid.uuid4().hex[:10]}"
        all_warnings: list[str] = []
        scope_facts_by_actor: dict[str, dict[str, Any]] = {}
        failed_actors: list[dict[str, str]] = []
        budget_exhausted_flag = False
        existing_events = await self.read_stage_events(project_id=project_id, group_id=group_id)
        meta_by_id: dict[str, Mapping[str, Any] | None] = {
            m.actor_id: (
                self.agent_meta_loader(project_id, m.actor_id)
                if self.agent_meta_loader
                else None
            )
            for m in cast
        }

        async def _build_actor_messages(actor_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
            member = cast_by_id[actor_id]
            is_coord = member.role_kind == "director"
            scope_fact = self._build_actor_scope_fact(member, chapter_id=str(binding.get("chapter_id") or ""))
            visible_bb = await self.store.blackboard.list_entries(
                namespace=project_id,
                group_id=group_id,
                reader_actor_id=actor_id,
                is_coordinator=is_coord,
            )
            peer_messages = await self.store.control.read_peer_messages(
                project_id,
                group_id,
                reader_actor_id=actor_id,
                is_coordinator=is_coord,
            )
            raw_messages: list[dict[str, Any]] = [
                {
                    "role": "system",
                    "content": (
                        f"你是推演室成员「{member.name}」（角色类型：{member.role_kind}）。"
                        f"人物/职责指引：{member.persona_prompt or '保持设定一致'}。"
                        f"只允许基于当前可见信息行动，不得引用未披露给他人的秘密。"
                    ),
                }
            ]
            metadata_by_index: dict[int, dict[str, Any]] = {
                0: {"visibility": EventVisibility.PUBLIC.value, "author_actor_id": actor_id}
            }
            for entry in visible_bb:
                idx = len(raw_messages)
                raw_messages.append(
                    {"role": "user", "content": f"[{entry.key}] {json.dumps(entry.value, ensure_ascii=False)}"}
                )
                metadata_by_index[idx] = {
                    "visibility": entry.visibility.value if hasattr(entry.visibility, "value") else str(entry.visibility),
                    "author_actor_id": entry.author_actor_id,
                    "allowed_actors": list(entry.allowed_actors),
                }
            for msg in peer_messages:
                idx = len(raw_messages)
                raw_messages.append(
                    {"role": "user", "content": f"[{msg.from_actor_id}] {json.dumps(msg.payload, ensure_ascii=False)}"}
                )
                metadata_by_index[idx] = {
                    "visibility": msg.visibility.value if hasattr(msg.visibility, "value") else str(msg.visibility),
                    "author_actor_id": msg.from_actor_id,
                }

            if is_coord and cognition_gaps and cognition_gaps.get("prompt_block"):
                idx = len(raw_messages)
                raw_messages.append({"role": "system", "content": str(cognition_gaps["prompt_block"])})
                metadata_by_index[idx] = {
                    # The blackboard projector only accepts public/private/
                    # coordinator_only. Host-only context is for the director,
                    # so do not pass an EventVisibility-only host_only value.
                    "visibility": VisibilityScope.PUBLIC.value,
                    "author_actor_id": actor_id,
                }
            elif member.entity_id and cognition_gaps and cognition_gaps.get("items"):
                actor_hints = [
                    item
                    for item in cognition_gaps["items"]
                    if isinstance(item, Mapping)
                    and (
                        str(item.get("knower_entity_id") or "") == member.entity_id
                        or str(item.get("holder_entity_id") or "") == member.entity_id
                    )
                ]
                if actor_hints:
                    idx = len(raw_messages)
                    raw_messages.append(
                        {
                            "role": "system",
                            "content": f"[POV 已知线索] {json.dumps(actor_hints, ensure_ascii=False)}",
                        }
                    )
                    metadata_by_index[idx] = {
                        "visibility": EventVisibility.PRIVATE.value,
                        "author_actor_id": actor_id,
                    }

            projected = self.store.projector.project_messages(
                raw_messages,
                namespace=project_id,
                group_id=group_id,
                reader_actor_id=actor_id,
                is_coordinator=is_coord,
                metadata_by_index=metadata_by_index,
                allow_drop_instructions=False,
            )
            return list(projected.messages), scope_fact

        async def _record_budget_exhausted(actor_id: str, used: int, limit: int) -> None:
            member = cast_by_id[actor_id]
            owner = actor_budget_owner(project_id, group_id, actor_id)
            await self._record_chat_event(
                project_id=project_id,
                group_id=group_id,
                key=f"budget:{snapshot.turn_seq}:{actor_id}:{uuid.uuid4().hex[:6]}",
                actor_id=actor_id,
                payload={
                    "event_type": "actor_budget_exhausted",
                    "actor_id": actor_id,
                    "name": member.name,
                    "role_kind": member.role_kind,
                    "round_index": round_index,
                    "used_requests": used,
                    "max_requests": limit,
                    "budget_owner": owner.owner_id,
                    "public_text": "",
                    "visibility": EventVisibility.PUBLIC.value,
                    "created_at": time.time(),
                },
            )

        is_parallel_fanout = (
            binding["topology_kind"] == "fanout_gather"
            and str(topo_state.get("phase") or "") != "gather"
            and len(pending_actors) > 1
        )

        # Invoke pending actors: parallel bounded gather for fanout phase, serial otherwise.
        actor_results: list[tuple[str, list[dict[str, Any]], dict[str, Any] | None, Exception | None, bool]] = []
        if is_parallel_fanout:
            prepared_inputs: dict[str, tuple[list[dict[str, Any]], dict[str, Any], int, int]] = {}
            for actor_id in pending_actors:
                msgs, sfact = await _build_actor_messages(actor_id)
                scope_facts_by_actor[actor_id] = sfact
                used = _count_actor_requests_from_events(existing_events, actor_id=actor_id)
                limit = _effective_actor_max_requests(cast_by_id[actor_id], meta_by_id.get(actor_id))
                prepared_inputs[actor_id] = (msgs, sfact, used, limit)

            semaphore = asyncio.Semaphore(_FANOUT_CONCURRENCY_LIMIT)

            async def _run_one_fanout(aid: str) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None, Exception | None, bool]:
                msgs, sfact, used, limit = prepared_inputs[aid]
                if used >= limit:
                    await _record_budget_exhausted(aid, used, limit)
                    return (aid, msgs, None, RuntimeError(f"actor_budget_exhausted: {aid} ({used}/{limit})"), True)
                if cancel_event is not None and cancel_event.is_set():
                    raise _Cancelled()
                member = cast_by_id[aid]
                is_coord = member.role_kind == "director"
                async with semaphore:
                    if cancel_event is not None and cancel_event.is_set():
                        raise _Cancelled()
                    invocation = self.actor_invoker(
                        member,
                        msgs,
                        {
                            "project_id": project_id,
                            "group_id": group_id,
                            "room_mode": binding.get("room_mode", "simulation"),
                            "title": binding.get("title", ""),
                            "scene_goal": binding.get("scene_goal", ""),
                            "director_rules": binding.get("director_rules", ""),
                            "chapter_id": binding["chapter_id"],
                            "entity_id": member.entity_id,
                            "round_index": round_index,
                            "manifest": manifest,
                            "scope_fact": sfact,
                            "cognition_gaps": cognition_gaps if is_coord else None,
                        },
                    )
                    try:
                        rep = (
                            await self._await_with_cancel(invocation, cancel_event)
                            if cancel_event is not None
                            else await invocation
                        )
                        return (aid, msgs, rep, None, False)
                    except _Cancelled:
                        raise
                    except Exception as exc:
                        return (aid, msgs, None, exc, False)

            gathered = await asyncio.gather(
                *(_run_one_fanout(aid) for aid in pending_actors),
                return_exceptions=True,
            )
            if any(isinstance(item, _Cancelled) for item in gathered) or (cancel_event is not None and cancel_event.is_set()):
                self.store.update_binding(project_id, group_id, status="cancelled", last_error="")
                await self._record_chat_event(
                    project_id=project_id,
                    group_id=group_id,
                    key=f"cancel:simulation:{group_id}:{uuid.uuid4().hex[:10]}",
                    actor_id="author",
                    payload={
                        "event_type": "run_cancelled",
                        "actor_id": "author",
                        "public_text": "",
                        "visibility": EventVisibility.PUBLIC.value,
                        "created_at": time.time(),
                    },
                )
                return {
                    "status": "cancelled",
                    "group_id": group_id,
                    "group_status": "cancelled",
                    "actor_id": pending_actors[0],
                    "public_text": "",
                    "turn_seq": snapshot.turn_seq,
                    "resource_warnings": [],
                }
            for aid, item in zip(pending_actors, gathered):
                if isinstance(item, Exception):
                    msgs, _sf, _u, _l = prepared_inputs[aid]
                    actor_results.append((aid, msgs, None, item, False))
                else:
                    actor_results.append(item)
        else:
            for actor_id in pending_actors:
                member = cast_by_id[actor_id]
                is_coord = member.role_kind == "director"
                messages_for_actor, scope_fact = await _build_actor_messages(actor_id)
                scope_facts_by_actor[actor_id] = scope_fact
                used = _count_actor_requests_from_events(existing_events, actor_id=actor_id)
                limit = _effective_actor_max_requests(member, meta_by_id.get(actor_id))
                if used >= limit:
                    budget_exhausted_flag = True
                    await _record_budget_exhausted(actor_id, used, limit)
                    err_msg = f"actor_budget_exhausted: {actor_id} ({used}/{limit})"
                    self.store.update_binding(project_id, group_id, status="failed", last_error=err_msg)
                    return {
                        "status": "failed",
                        "error": err_msg,
                        "budget_exhausted": True,
                        "group_id": group_id,
                        "actor_id": actor_id,
                        "public_text": "",
                        "turn_seq": snapshot.turn_seq,
                        "resource_warnings": [],
                    }
                if cancel_event is not None and cancel_event.is_set():
                    await self._record_chat_event(
                        project_id=project_id,
                        group_id=group_id,
                        key=f"cancel:simulation:{group_id}:{uuid.uuid4().hex[:10]}",
                        actor_id="author",
                        payload={
                            "event_type": "run_cancelled",
                            "actor_id": "author",
                            "public_text": "",
                            "visibility": EventVisibility.PUBLIC.value,
                            "created_at": time.time(),
                        },
                    )
                    return {
                        "status": "cancelled",
                        "group_id": group_id,
                        "group_status": "cancelled",
                        "actor_id": actor_id,
                        "public_text": "",
                        "turn_seq": snapshot.turn_seq,
                        "resource_warnings": [],
                    }
                try:
                    invocation = self.actor_invoker(
                        member,
                        messages_for_actor,
                        {
                            "project_id": project_id,
                            "group_id": group_id,
                            "room_mode": binding.get("room_mode", "simulation"),
                            "title": binding.get("title", ""),
                            "scene_goal": binding.get("scene_goal", ""),
                            "director_rules": binding.get("director_rules", ""),
                            "chapter_id": binding["chapter_id"],
                            "entity_id": member.entity_id,
                            "round_index": round_index,
                            "manifest": manifest,
                            "scope_fact": scope_fact,
                            "cognition_gaps": cognition_gaps if is_coord else None,
                        },
                    )
                    reply = (
                        await self._await_with_cancel(invocation, cancel_event)
                        if cancel_event is not None
                        else await invocation
                    )
                    actor_results.append((actor_id, messages_for_actor, reply, None, False))
                except _Cancelled:
                    self.store.update_binding(project_id, group_id, status="cancelled", last_error="")
                    await self._record_chat_event(
                        project_id=project_id,
                        group_id=group_id,
                        key=f"cancel:simulation:{group_id}:{uuid.uuid4().hex[:10]}",
                        actor_id="author",
                        payload={
                            "event_type": "run_cancelled",
                            "actor_id": "author",
                            "public_text": "",
                            "visibility": EventVisibility.PUBLIC.value,
                            "created_at": time.time(),
                        },
                    )
                    return {
                        "status": "cancelled",
                        "group_id": group_id,
                        "group_status": "cancelled",
                        "actor_id": actor_id,
                        "public_text": "",
                        "turn_seq": snapshot.turn_seq,
                        "resource_warnings": [],
                    }
                except Exception as exc:
                    primary_status = "failed"
                    primary_error = str(exc) or type(exc).__name__
                    self.store.update_binding(project_id, group_id, status="failed", last_error=primary_error)
                    outcomes.append(
                        TurnOutcome(
                            actor_id=actor_id,
                            status=TurnStatus.FAILED,
                            round_index=snapshot.turn_seq,
                            summary=primary_error,
                        )
                    )
                    return {
                        "status": "failed",
                        "error": primary_error,
                        "group_id": group_id,
                        "actor_id": actor_id,
                        "public_text": "",
                        "turn_seq": snapshot.turn_seq,
                        "resource_warnings": [],
                    }

        succeeded_count = 0
        for actor_id, messages_for_actor, reply, err, is_budget_hit in actor_results:
            member = cast_by_id[actor_id]
            if err is not None or reply is None:
                err_text = str(err) or type(err).__name__ if err is not None else "empty_reply"
                failed_actors.append({"actor_id": actor_id, "error": err_text})
                if is_budget_hit:
                    budget_exhausted_flag = True
                all_warnings.append(f"成员 {member.name}（{actor_id}）失败：{err_text}")
                await self._record_chat_event(
                    project_id=project_id,
                    group_id=group_id,
                    key=f"alert:fail:{snapshot.turn_seq}:{actor_id}",
                    actor_id=actor_id,
                    payload={
                        "event_type": "actor_failed",
                        "actor_id": actor_id,
                        "name": member.name,
                        "role_kind": member.role_kind,
                        "round_index": round_index,
                        "error": err_text,
                        "public_text": "",
                        "visibility": EventVisibility.PUBLIC.value,
                        "created_at": time.time(),
                    },
                )
                outcomes.append(
                    TurnOutcome(
                        actor_id=actor_id,
                        status=TurnStatus.FAILED,
                        round_index=round_index,
                        summary=err_text,
                    )
                )
                continue

            succeeded_count += 1
            public_text = str(reply.get("public_text") or "").strip()
            private_monologue = str(reply.get("private_monologue") or "").strip()
            proposals = list(reply.get("resource_deltas") or ())
            handoff_to = str(reply.get("handoff_to") or "").strip()
            handoff_reason = str(reply.get("handoff_reason") or "").strip()
            converge = bool(reply.get("converge", False))
            requests_used = max(1, int(reply.get("model_requests_used") or 1))
            warnings = check_resource_delta_proposals(
                actor_id=actor_id,
                entity_id=member.entity_id,
                text=public_text,
                proposals=proposals,
                manifest=manifest,
            )
            all_warnings.extend(warnings)

            primary_public_text = public_text
            if private_monologue:
                await self.store.blackboard.put(
                    f"monologue:{snapshot.turn_seq}:{actor_id}",
                    {"actor_id": actor_id, "monologue": private_monologue, "round_index": snapshot.turn_seq},
                    namespace=project_id,
                    group_id=group_id,
                    author_actor_id=actor_id,
                    visibility=VisibilityScope.PRIVATE,
                    allowed_actors=(director_id,),
                )
            if warnings:
                await self.store.blackboard.put(
                    f"alert:{snapshot.turn_seq}:{actor_id}",
                    {"actor_id": actor_id, "warnings": warnings, "round_index": snapshot.turn_seq},
                    namespace=project_id,
                    group_id=group_id,
                    author_actor_id=director_id,
                    visibility=VisibilityScope.COORDINATOR_ONLY,
                )

            if cancel_event is not None and cancel_event.is_set():
                return {
                    "status": "cancelled",
                    "group_id": group_id,
                    "group_status": "cancelled",
                    "actor_id": actor_id,
                    "public_text": "",
                    "turn_seq": snapshot.turn_seq,
                    "resource_warnings": [],
                }
            others = [m.actor_id for m in cast if m.actor_id != actor_id]
            entry_payload = {
                "actor_id": actor_id,
                "name": member.name,
                "role_kind": member.role_kind,
                "round_index": round_index,
                "public_text": public_text,
                "resource_warnings": warnings,
                "requests_used": requests_used,
                "budget_owner": actor_budget_owner(project_id, group_id, actor_id).owner_id,
                "causation_event_id": causation_event_id,
                "visibility": EventVisibility.PUBLIC.value,
                "created_at": time.time(),
            }
            await put_and_post_peer_message(
                self.store.blackboard,
                self.store.control,
                namespace=project_id,
                group_id=group_id,
                key=f"turn:{snapshot.turn_seq}:{actor_id}",
                value=entry_payload,
                from_actor_id=actor_id,
                to_actor_ids=others or [actor_id],
                payload={"text": public_text, "round_index": round_index},
                blackboard_visibility=VisibilityScope.PUBLIC,
                message_visibility=MessageVisibility.PUBLIC,
                causation_event_id=causation_event_id,
                idempotency_key=f"{group_id}:{snapshot.turn_seq}:{actor_id}",
            )

            next_actors = tuple(
                str(x)
                for x in (reply.get("next_actors") or ())
                if str(x) in cast_by_id and str(x) not in paused
            )
            if binding["topology_kind"] == "router" and (next_actors or converge):
                if converge:
                    routing_decision = RoutingDecision(
                        next_actors=(),
                        converge=True,
                        reason=str(reply.get("reason") or "router_converged"),
                    )
                else:
                    routing_decision = RoutingDecision(
                        next_actors=next_actors,
                        converge=False,
                        reason=str(reply.get("reason") or ""),
                    )
            elif (
                binding["topology_kind"] == "fanout_gather"
                and str(topo_state.get("phase") or "") == "gather"
                and converge
            ):
                routing_decision = RoutingDecision(
                    next_actors=(),
                    converge=True,
                    reason=str(reply.get("reason") or "gather_converged"),
                )

            outcomes.append(
                TurnOutcome(
                    actor_id=actor_id,
                    status=TurnStatus.COMPLETED,
                    round_index=round_index,
                    output_digest=_digest(entry_payload),
                    context_digest=_digest(messages_for_actor),
                    handoff_to=handoff_to if handoff_to in cast_by_id else "",
                    handoff_reason=handoff_reason,
                    summary=public_text[:200],
                )
            )

        if failed_actors and succeeded_count == 0:
            summary_err = "; ".join(f"{f['actor_id']}: {f['error']}" for f in failed_actors)
            self.store.update_binding(project_id, group_id, status="failed", last_error=summary_err)
            return {
                "status": "failed",
                "error": summary_err,
                "budget_exhausted": budget_exhausted_flag,
                "failed_actors": failed_actors,
                "group_id": group_id,
                "actor_ids": list(pending_actors),
                "public_text": "",
                "turn_seq": snapshot.turn_seq,
                "resource_warnings": all_warnings,
            }
        if failed_actors:
            primary_status = "partial"
            primary_error = "; ".join(f"{f['actor_id']}: {f['error']}" for f in failed_actors)

        if binding["topology_kind"] == "router" and routing_decision is None:
            max_rounds = int(binding.get("max_rounds") or 1)
            if round_index + 1 >= max_rounds:
                routing_decision = RoutingDecision(
                    next_actors=(),
                    converge=True,
                    reason="max_rounds_reached",
                )
            else:
                active_pool = [aid for aid in participants if aid not in paused]
                if not active_pool:
                    active_pool = [m.actor_id for m in cast if m.actor_id not in paused]
                if not active_pool:
                    routing_decision = RoutingDecision(
                        next_actors=(),
                        converge=True,
                        reason="all_actors_paused",
                    )
                else:
                    last_done = pending_actors[-1]
                    if last_done in active_pool:
                        next_aid = active_pool[(active_pool.index(last_done) + 1) % len(active_pool)]
                    else:
                        next_aid = active_pool[0]
                    routing_decision = RoutingDecision(
                        next_actors=(next_aid,),
                        converge=False,
                        reason="default_round_robin",
                    )

        step_result = await driver.step(
            project_id,
            group_id,
            from_actor_id=pending_actors[0],
            outcomes=outcomes,
            routing=routing_decision,
            causation_event_id=causation_event_id,
        )
        new_status = (
            "completed"
            if step_result.snapshot.status.value in {"completed", "converged", "closed"}
            else step_result.snapshot.status.value
        )
        if step_result.breaker_tripped:
            new_status = "paused"
        self.store.update_binding(project_id, group_id, status=new_status, last_error="")
        return {
            "status": primary_status,
            "error": primary_error,
            "failed_actors": failed_actors,
            "budget_exhausted": budget_exhausted_flag,
            "group_id": group_id,
            "group_status": new_status,
            "actor_ids": list(pending_actors),
            "public_text": primary_public_text,
            "turn_seq": step_result.snapshot.turn_seq,
            "breaker_tripped": step_result.breaker_tripped,
            "resource_warnings": all_warnings,
            "causation_event_id": causation_event_id,
            "scope_facts": scope_facts_by_actor,
            "cognition_gap_count": int((cognition_gaps or {}).get("gap_count") or 0),
        }

    async def run(
        self,
        *,
        project_id: str,
        group_id: str,
        max_steps: int | None = None,
    ) -> dict[str, Any]:
        """Advance a simulation room repeatedly until completion, pause, breaker trip, failure, or cancel."""
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _simulation_mode_required(binding)
        key = _runner_key(self.store, project_id, group_id)
        limit = (
            max(1, min(int(max_steps), 48))
            if max_steps is not None
            else max(1, min(int(binding.get("max_rounds") or 4) * 3, 48))
        )
        cancel_event = asyncio.Event()
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        with _ACTIVE_RUN_LOCK:
            if key in self._chat_active or not self.store.claim_run(project_id, group_id):
                raise GroupChatBusy("当前房间有进行中的运行任务，请等待完成或先停止。")
            self._chat_active[key] = {
                "run_id": run_id,
                "kind": "simulation_run",
                "cancel_event": cancel_event,
                "task": asyncio.current_task(),
            }
        steps: list[dict[str, Any]] = []
        final_status = "incomplete"
        final_error = ""
        timed_out = False
        try:
            for _ in range(limit):
                if cancel_event.is_set():
                    final_status = "cancelled"
                    self.store.update_binding(project_id, group_id, status="cancelled", last_error="")
                    await self._record_chat_event(
                        project_id=project_id,
                        group_id=group_id,
                        key=f"run:{run_id}:cancelled",
                        actor_id="author",
                        payload={
                            "event_type": "run_cancelled",
                            "run_id": run_id,
                            "actor_id": "author",
                            "name": "作者停止",
                            "public_text": "",
                            "visibility": EventVisibility.PUBLIC.value,
                            "created_at": time.time(),
                        },
                    )
                    break
                result = await self.step(
                    project_id=project_id,
                    group_id=group_id,
                    cancel_event=cancel_event,
                    _already_claimed=True,
                )
                steps.append(result)
                if result.get("status") == "failed":
                    final_status = "failed"
                    final_error = str(result.get("error") or "")
                    break
                if result.get("status") == "cancelled" or cancel_event.is_set():
                    final_status = "cancelled"
                    self.store.update_binding(project_id, group_id, status="cancelled", last_error="")
                    break
                if result.get("breaker_tripped") or result.get("group_status") in {"completed", "converged", "closed", "paused"}:
                    final_status = str(result.get("group_status") or "completed")
                    break
            else:
                if steps:
                    final_error = "simulation_step_limit"
                    final_status = "incomplete"
                    self.store.update_binding(project_id, group_id, status="paused", last_error=final_error)
        except asyncio.CancelledError:
            final_status = "cancelled"
            self.store.update_binding(project_id, group_id, status="cancelled", last_error="")
            await self._record_chat_event(
                project_id=project_id, group_id=group_id,
                key=f"run:{run_id}:cancelled", actor_id="author",
                payload={
                    "event_type": "run_cancelled", "run_id": run_id, "actor_id": "author",
                    "name": "作者停止", "public_text": "",
                    "visibility": EventVisibility.PUBLIC.value, "created_at": time.time(),
                },
            )
        except Exception as exc:
            final_status = "failed"
            final_error = str(exc) or type(exc).__name__
            self.store.update_binding(project_id, group_id, status="failed", last_error=final_error[:500])
            await self._record_chat_event(
                project_id=project_id, group_id=group_id,
                key=f"run:{run_id}:failed", actor_id="author",
                payload={
                    "event_type": "run_failed", "run_id": run_id, "actor_id": "author",
                    "name": "作者", "error": final_error, "public_text": "",
                    "visibility": EventVisibility.PUBLIC.value, "created_at": time.time(),
                },
            )
        finally:
            self._release_run(key, project_id, group_id)

        last = steps[-1] if steps else {}
        return {
            "status": final_status,
            "error": final_error,
            "group_id": group_id,
            "run_id": run_id,
            "steps_executed": len(steps),
            "turn_seq": int(last.get("turn_seq") or 0),
            "breaker_tripped": bool(last.get("breaker_tripped", False)),
            "resource_warnings": [w for s in steps for w in (s.get("resource_warnings") or ())],
        }

    async def cancel(self, *, project_id: str, group_id: str) -> dict[str, Any]:
        """Cancel any active simulation run or group-chat run for this room."""
        return await self.stop_chat(project_id=project_id, group_id=group_id)

    async def _record_chat_event(
        self,
        *,
        project_id: str,
        group_id: str,
        key: str,
        actor_id: str,
        payload: dict[str, Any],
        visibility: VisibilityScope = VisibilityScope.PUBLIC,
    ) -> None:
        await self.store.blackboard.put(
            key,
            payload,
            namespace=project_id,
            group_id=group_id,
            author_actor_id=actor_id,
            visibility=visibility,
        )

    async def _await_with_cancel(
        self,
        coro: Awaitable[Mapping[str, Any]],
        cancel_event: asyncio.Event,
    ) -> Mapping[str, Any]:
        if cancel_event.is_set():
            raise _Cancelled()
        invoke_task = asyncio.ensure_future(coro)
        cancel_task = asyncio.ensure_future(cancel_event.wait())
        try:
            done, pending = await asyncio.wait(
                {invoke_task, cancel_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if cancel_task in done and cancel_event.is_set():
                invoke_task.cancel()
                try:
                    await asyncio.wait_for(asyncio.shield(invoke_task), timeout=0.05)
                except (asyncio.TimeoutError, TimeoutError, asyncio.CancelledError):
                    pass
                except BaseException:
                    pass
                raise _Cancelled()
            if cancel_event.is_set():
                raise _Cancelled()
            return await invoke_task
        except asyncio.CancelledError:
            invoke_task.cancel()
            raise _Cancelled()
        finally:
            if not cancel_task.done():
                cancel_task.cancel()
                with suppress(asyncio.CancelledError):
                    await cancel_task

    async def _execute_group_chat_loop(
        self,
        *,
        project_id: str,
        group_id: str,
        binding: Mapping[str, Any],
        cast: tuple[SimulationCastMember, ...],
        run_id: str,
        start_round_index: int,
        initial_targets: list[str],
        max_total_rounds: int,
        prior_calls: int = 0,
        cancel_event: asyncio.Event,
        already_done: set[tuple[int, str]] | None = None,
    ) -> dict[str, Any]:
        cast_by_id = {m.actor_id: m for m in cast}
        meta_by_id: dict[str, Mapping[str, Any] | None] = {}
        for m in cast:
            meta_by_id[m.actor_id] = (
                self.agent_meta_loader(project_id, m.actor_id)
                if self.agent_meta_loader
                else None
            )
        room_participants = self._default_group_chat_participants(cast, meta_by_id)
        manifest, cognition_gaps = self._resolve_narrative_context(project_id, binding, cast)

        calls_made = prior_calls
        rounds_run = 0
        already_done = set(already_done or ())
        all_silent_overall = True
        targets = _order_group_chat_targets(
            [aid for aid in initial_targets if aid in cast_by_id] or room_participants,
            cast_by_id,
            meta_by_id,
        )
        pending_handoffs: dict[str, dict[str, str]] = {}
        handoff_edges_used: set[tuple[str, str]] = set()
        calls_per_actor: dict[str, int] = {}
        budget_exhausted_actors: list[str] = []
        prior_stage_events = await self.read_stage_events(project_id=project_id, group_id=group_id)
        # Use the durable initiating message on retries too. Handoffs, actor replies
        # and compacted transcripts are never the source of the author's limits.
        author_messages = [
            event["value"].get("public_text") for event in prior_stage_events
            if event["value"].get("run_id") == run_id
            and event["value"].get("event_type") == "author_message"
            and event["value"].get("author_kind") == "author"
        ]
        limits = (
            author_write_constraints(author_messages[0])
            if len(author_messages) == 1 and author_messages[0] else ("no_write",)
        )
        durable_requests_per_actor: dict[str, int] = {
            m.actor_id: _count_actor_requests_from_events(prior_stage_events, actor_id=m.actor_id)
            for m in cast
        }
        round_index = start_round_index
        causation_event_id = f"ev_{run_id}"
        key = _runner_key(self.store, project_id, group_id)

        try:
            while rounds_run < max_total_rounds and calls_made < GROUP_CHAT_MAX_CALLS:
                if cancel_event.is_set():
                    raise _Cancelled()
                if not targets:
                    break

                round_spoke = False
                round_next_mentions: list[str] = []
                next_handoffs: dict[str, dict[str, str]] = {}
                candidates = [
                    aid for aid in targets if (round_index, aid) not in already_done
                ]
                if already_done.intersection({(round_index, aid) for aid in targets}):
                    # A restarted run replays already-completed rows without
                    # re-calling members (or charging them to the call cap).
                    already_responded = True
                    round_spoke = True
                    all_silent_overall = False
                else:
                    already_responded = False
                if already_done and not candidates and already_responded:
                    break
                rounds_run += 1

                for idx, actor_id in enumerate(candidates):
                    if cancel_event.is_set():
                        raise _Cancelled()
                    if calls_made >= GROUP_CHAT_MAX_CALLS:
                        break
                    member = cast_by_id[actor_id]
                    saved_meta = meta_by_id.get(actor_id)
                    actor_req_limit = _effective_actor_max_requests(member, saved_meta)
                    actor_req_used = durable_requests_per_actor.get(actor_id, 0)
                    if actor_req_used >= actor_req_limit:
                        if actor_id not in budget_exhausted_actors:
                            budget_exhausted_actors.append(actor_id)
                        already_done.add((round_index, actor_id))
                        await self._record_chat_event(
                            project_id=project_id,
                            group_id=group_id,
                            key=f"chat:{run_id}:budget:{round_index}:{actor_id}",
                            actor_id=actor_id,
                            payload={
                                "event_type": "actor_budget_exhausted",
                                "run_id": run_id,
                                "round_index": round_index,
                                "actor_id": actor_id,
                                "name": member.name,
                                "role_kind": member.role_kind,
                                "used_requests": actor_req_used,
                                "max_requests": actor_req_limit,
                                "budget_owner": actor_budget_owner(project_id, group_id, actor_id).owner_id,
                                "public_text": "",
                                "visibility": EventVisibility.PUBLIC.value,
                                "created_at": time.time(),
                            },
                        )
                        continue
                    is_coord = member.role_kind == "director"
                    is_default = bool((saved_meta or {}).get("is_default")) or actor_id == "default"
                    effective_tools = effective_group_chat_tools(
                        member.allowed_tools, saved_meta, is_default=is_default
                    )
                    effective_tools = allowed_group_effects(effective_tools, limits)
                    roster = build_group_chat_roster(
                        cast,
                        reader_actor_id=actor_id,
                        agent_lookup=meta_by_id.get,
                    )
                    incoming_handoff = pending_handoffs.get(actor_id)
                    scope_fact = self._build_actor_scope_fact(
                        member, chapter_id=str(binding.get("chapter_id") or "")
                    )
                    visible_bb = await self.store.blackboard.list_entries(
                        namespace=project_id,
                        group_id=group_id,
                        reader_actor_id=actor_id,
                        is_coordinator=is_coord,
                    )
                    raw_messages: list[dict[str, Any]] = [
                        {
                            "role": "system",
                            "content": (
                                f"你是群聊「{binding.get('title', '')}」中的成员「{member.name}」（角色：{member.role_kind}）。"
                                f"职责指引：{member.persona_prompt or '紧扣当前话题给出具体依据'}。"
                                "若当前轮没有新增信息或无需发言，请返回 skip=true。"
                            ),
                        }
                    ]
                    metadata_by_index: dict[int, dict[str, Any]] = {
                        0: {"visibility": EventVisibility.PUBLIC.value, "author_actor_id": actor_id}
                    }
                    spoken_keys = {
                        (
                            str(e.value.get("run_id") or ""),
                            e.value.get("round_index"),
                            str(e.value.get("actor_id") or ""),
                        )
                        for e in visible_bb
                        if isinstance(e.value, Mapping) and e.value.get("event_type") == "actor_message"
                    }
                    for entry in visible_bb:
                        if not isinstance(entry.value, Mapping):
                            continue
                        etype = str(entry.value.get("event_type") or "")
                        if etype in {"member_skipped", "run_failed", "run_cancelled"}:
                            continue
                        # Avoid echoing blackboard_note right beside its own actor_message.
                        if etype == "blackboard_note":
                            note_key = (
                                str(entry.value.get("run_id") or ""),
                                entry.value.get("round_index"),
                                str(entry.value.get("actor_id") or ""),
                            )
                            if note_key in spoken_keys:
                                continue
                        content = str(entry.value.get("public_text") or "").strip()
                        if not content:
                            continue
                        msg_idx = len(raw_messages)
                        role = "user" if entry.value.get("author_kind") == "author" else "assistant"
                        speaker = str(entry.value.get("name") or entry.value.get("actor_id") or "成员")
                        raw_messages.append({"role": role, "content": f"[{speaker}] {content}"})
                        metadata_by_index[msg_idx] = {
                            "visibility": entry.visibility.value if hasattr(entry.visibility, "value") else str(entry.visibility),
                            "author_actor_id": entry.author_actor_id,
                            "allowed_actors": list(entry.allowed_actors),
                        }

                    projected = self.store.projector.project_messages(
                        raw_messages,
                        namespace=project_id,
                        group_id=group_id,
                        reader_actor_id=actor_id,
                        is_coordinator=is_coord,
                        metadata_by_index=metadata_by_index,
                        allow_drop_instructions=False,
                    )
                    messages_for_actor = list(projected.messages)
                    calls_made += 1
                    actor_started_at = time.time()
                    self._live_progress[key] = {
                        "run_id": run_id,
                        "actor_id": actor_id,
                        "name": member.name,
                        "role_kind": member.role_kind,
                        "round_index": round_index,
                        "stage": "thinking",
                        "started_at": actor_started_at,
                        "updated_at": actor_started_at,
                        "partial_text": "",
                    }

                    def _on_progress(
                        stage: str,
                        partial_text: str = "",
                        *,
                        _aid: str = actor_id,
                        _name: str = member.name,
                        _role: str = member.role_kind,
                        _round: int = round_index,
                        _started: float = actor_started_at,
                        _run_id: str = run_id,
                    ) -> None:
                        if cancel_event.is_set():
                            return
                        active_entry = self._chat_active.get(key)
                        if not active_entry or active_entry.get("run_id") != _run_id:
                            return
                        self._live_progress[key] = {
                            "run_id": _run_id,
                            "actor_id": _aid,
                            "name": _name,
                            "role_kind": _role,
                            "round_index": _round,
                            "stage": stage,
                            "started_at": _started,
                            "updated_at": time.time(),
                            "partial_text": str(partial_text or "")[-2000:],
                        }

                    try:
                        reply = await self._await_with_cancel(
                            self.actor_invoker(
                                member,
                                messages_for_actor,
                                {
                                    "project_id": project_id,
                                    "group_id": group_id,
                                    "room_mode": str(binding.get("room_mode") or "group_chat"),
                                    "title": binding.get("title", ""),
                                    "scene_goal": binding.get("scene_goal", ""),
                                    "director_rules": binding.get("director_rules", ""),
                                    "chapter_id": str(binding.get("chapter_id") or ""),
                                    "entity_id": member.entity_id,
                                    "round_index": round_index,
                                    "run_id": run_id,
                                    "manifest": manifest,
                                    "scope_fact": scope_fact,
                                    "cognition_gaps": cognition_gaps if is_coord else None,
                                    "roster": roster,
                                    "incoming_handoff": incoming_handoff,
                                    "author_constraints": limits,
                                    "remaining_requests": actor_req_limit - actor_req_used,
                                    "is_cancelled": cancel_event.is_set,
                                    "on_progress": _on_progress,
                                },
                            ),
                            cancel_event,
                        )
                    except _Cancelled:
                        raise
                    except Exception as exc:
                        error_text = str(exc) or type(exc).__name__
                        pending_ids = list(candidates[idx:])
                        failed_state = {
                            "run_id": run_id,
                            "round_index": round_index,
                            "pending_actor_ids": pending_ids,
                            "calls_made": calls_made,
                            "rounds_completed": round_index,
                            "already_done": already_done,
                        }
                        self._failed_runs[key] = failed_state
                        await self._record_chat_event(
                            project_id=project_id,
                            group_id=group_id,
                            # A retry may fail at the same round/member again;
                            # failed attempts are separate durable facts (and
                            # never promise that a repeat overwrote the first).
                            key=f"chat:{run_id}:failed:{round_index}:{actor_id}:{calls_made}",
                            actor_id=actor_id,
                            payload={
                                "event_type": "run_failed",
                                "run_id": run_id,
                                "round_index": round_index,
                                "actor_id": actor_id,
                                "requests_used": exc.requests_used if isinstance(exc, ActorRequestFailed) else 1,
                                "name": member.name,
                                "role_kind": member.role_kind,
                                "error": error_text,
                                "pending_actor_ids": pending_ids,
                                "public_text": "",
                                "visibility": EventVisibility.PUBLIC.value,
                                "created_at": time.time(),
                            },
                        )
                        self.store.update_binding(project_id, group_id, status="failed", last_error=error_text)
                        return {
                            "status": "failed",
                            "error": error_text,
                            "group_id": group_id,
                            "run_id": run_id,
                            "round_index": round_index,
                            "rounds": rounds_run,
                            "calls": calls_made,
                            "pending_actor_ids": pending_ids,
                            "public_text": "",
                            "quiet": False,
                        }

                    if cancel_event.is_set():
                        raise _Cancelled()

                    public_text = str(reply.get("public_text") or "").strip()
                    skip = bool(reply.get("skip", False)) or not public_text
                    requests_used = max(1, int(reply.get("model_requests_used") or 1))
                    durable_requests_per_actor[actor_id] = durable_requests_per_actor.get(actor_id, 0) + requests_used
                    already_done.add((round_index, actor_id))
                    if skip:
                        await self._record_chat_event(
                            project_id=project_id,
                            group_id=group_id,
                            key=f"chat:{run_id}:skip:{round_index}:{actor_id}",
                            actor_id=actor_id,
                            payload={
                                "event_type": "member_skipped",
                                "run_id": run_id,
                                "round_index": round_index,
                                "actor_id": actor_id,
                                "name": member.name,
                                "role_kind": member.role_kind,
                                "requests_used": requests_used,
                                "budget_owner": actor_budget_owner(project_id, group_id, actor_id).owner_id,
                                "public_text": "",
                                "causation_event_id": causation_event_id,
                                "visibility": EventVisibility.PUBLIC.value,
                                "created_at": time.time(),
                            },
                        )
                        continue

                    round_spoke = True
                    all_silent_overall = False
                    calls_per_actor[actor_id] = calls_per_actor.get(actor_id, 0) + 1
                    warnings = check_resource_delta_proposals(
                        actor_id=actor_id,
                        entity_id=member.entity_id,
                        text=public_text,
                        proposals=list(reply.get("resource_deltas") or ()),
                        manifest=manifest,
                    )
                    if warnings:
                        await self._record_chat_event(
                            project_id=project_id,
                            group_id=group_id,
                            key=f"alert:chat:{run_id}:{round_index}:{actor_id}",
                            actor_id=director_actor_id(cast),
                            payload={
                                "event_type": "resource_warning",
                                "run_id": run_id,
                                "round_index": round_index,
                                "actor_id": actor_id,
                                "warnings": warnings,
                                "visibility": VisibilityScope.COORDINATOR_ONLY.value,
                                "created_at": time.time(),
                            },
                            visibility=VisibilityScope.COORDINATOR_ONLY,
                        )
                    raw_handoff_ids, handoff_task = _resolve_handoff_targets(
                        reply, public_text, cast, sender_id=actor_id
                    )
                    # Anti-ping-pong: suppress reverse edge B -> A if A -> B already fired in this run,
                    # and cap each actor per send so a single author message cannot loop endlessly.
                    handoff_ids: list[str] = []
                    for target_id in raw_handoff_ids:
                        if (target_id, actor_id) in handoff_edges_used:
                            continue
                        if calls_per_actor.get(target_id, 0) >= GROUP_CHAT_MAX_TURNS_PER_ACTOR:
                            continue
                        handoff_ids.append(target_id)
                        handoff_edges_used.add((actor_id, target_id))
                    blackboard_note = str(reply.get("blackboard_note") or "").strip()[:1200]
                    raw_proposals = reply.get("proposals")
                    if cancel_event.is_set():
                        raise _Cancelled()
                    if raw_proposals or blackboard_note:
                        # Membership and grants can change while waiting for a reply.
                        # Never add tools which were absent at dispatch.
                        current = self.agent_meta_loader(project_id, actor_id) if self.agent_meta_loader else None
                        live_tools = effective_group_chat_tools(member.allowed_tools, current, is_default=is_default)
                        if (
                            (saved_meta is not None and current is None)
                            or (current or {}).get("enabled") is False
                            or (saved_meta or {}).get("enabled") is False
                            or durable_requests_per_actor[actor_id] > min(
                                actor_req_limit, _effective_actor_max_requests(member, current)
                            )
                        ):
                            live_tools = []
                        effective_tools = [tool for tool in effective_tools if tool in live_tools]
                    staged_proposals: list[dict[str, Any]] = []
                    if isinstance(raw_proposals, (list, tuple)) and raw_proposals and self.story_store_loader is not None:
                        try:
                            story_store_for_proposals = self.story_store_loader(project_id)
                        except Exception:
                            story_store_for_proposals = None
                        if story_store_for_proposals is not None:
                            staged_proposals = stage_group_chat_proposals(
                                project_id=project_id,
                                group_id=group_id,
                                run_id=run_id,
                                round_index=round_index,
                                actor_id=actor_id,
                                actor_name=member.name,
                                effective_tools=effective_tools,
                                story_store=story_store_for_proposals,
                                raw_proposals=raw_proposals,
                                chapter_id=str(binding.get("chapter_id") or ""),
                            )
                    if blackboard_note and "blackboard_post" in effective_tools:
                        await self._record_chat_event(
                            project_id=project_id,
                            group_id=group_id,
                            key=f"note:{run_id}:{round_index}:{actor_id}",
                            actor_id=actor_id,
                            payload={
                                "event_type": "blackboard_note",
                                "run_id": run_id,
                                "round_index": round_index,
                                "actor_id": actor_id,
                                "name": member.name,
                                "role_kind": member.role_kind,
                                "public_text": f"[共享证据] {blackboard_note}",
                                "visibility": EventVisibility.PUBLIC.value,
                                "created_at": time.time(),
                            },
                            visibility=VisibilityScope.PUBLIC,
                        )
                    await self._record_chat_event(
                        project_id=project_id,
                        group_id=group_id,
                        key=f"turn:chat:{run_id}:{round_index}:{actor_id}",
                        actor_id=actor_id,
                        payload={
                            "event_type": "actor_message",
                            "run_id": run_id,
                            "round_index": round_index,
                            "actor_id": actor_id,
                            "name": member.name,
                            "role_kind": member.role_kind,
                            "public_text": public_text,
                            "resource_warnings": warnings,
                            "handoff_to": handoff_ids,
                            "handoff_task": handoff_task,
                            "handoff_from": (incoming_handoff or {}).get("from_name", ""),
                            "staged_proposals": staged_proposals,
                            "requests_used": requests_used,
                            "budget_owner": actor_budget_owner(project_id, group_id, actor_id).owner_id,
                            "causation_event_id": causation_event_id,
                            "visibility": EventVisibility.PUBLIC.value,
                            "created_at": time.time(),
                        },
                    )
                    upcoming_in_round = set(candidates[idx + 1 :])
                    for target_id in handoff_ids:
                        handoff_payload = {
                            "from_actor_id": actor_id,
                            "from_name": member.name,
                            "task": handoff_task or f"回应 @{member.name} 的交接",
                        }
                        # Same-round inline delivery: if the target is already queued later
                        # in this round, hand the task over immediately instead of making
                        # them speak a second time in the next round.
                        if target_id in upcoming_in_round:
                            pending_handoffs[target_id] = handoff_payload
                            continue
                        if target_id not in round_next_mentions:
                            round_next_mentions.append(target_id)
                        next_handoffs[target_id] = handoff_payload

                if not round_spoke or not round_next_mentions:
                    break
                round_index += 1
                pending_handoffs = next_handoffs
                targets = _order_group_chat_targets(round_next_mentions, cast_by_id, meta_by_id)

            self._failed_runs.pop(key, None)
            self.store.update_binding(project_id, group_id, status="active", last_error="")
            return {
                "status": "completed",
                "group_id": group_id,
                "run_id": run_id,
                "rounds": rounds_run,
                "calls": calls_made,
                "quiet": all_silent_overall,
                "budget_exhausted_actors": budget_exhausted_actors,
            }
        except _Cancelled:
            self.store.update_binding(project_id, group_id, status="cancelled", last_error="")
            await self._record_chat_event(
                project_id=project_id,
                group_id=group_id,
                key=f"chat:{run_id}:cancelled",
                actor_id="author",
                payload={
                    "event_type": "run_cancelled",
                    "run_id": run_id,
                    "actor_id": "author",
                    "name": "作者停止",
                    "public_text": "",
                    "visibility": EventVisibility.PUBLIC.value,
                    "created_at": time.time(),
                },
            )
            return {
                "status": "cancelled",
                "group_id": group_id,
                "run_id": run_id,
                "rounds": rounds_run,
                "calls": calls_made,
                "quiet": False,
            }
        finally:
            self._live_progress.pop(key, None)

    def _default_group_chat_participants(
        self,
        cast: Sequence[SimulationCastMember],
        meta_by_id: Mapping[str, Mapping[str, Any] | None],
    ) -> list[str]:
        """Decision 2A: all non-mention_only members take round 1, ordered readers-first."""
        eligible: list[str] = []
        for member in cast:
            saved = meta_by_id.get(member.actor_id)
            policy = (saved or {}).get("group_policy")
            mode = policy.get("participation_mode") if isinstance(policy, Mapping) else None
            if mode == "mention_only":
                continue
            eligible.append(member.actor_id)
        candidates = eligible or [m.actor_id for m in cast]
        cast_by_id = {m.actor_id: m for m in cast}
        return _order_group_chat_targets(candidates, cast_by_id, meta_by_id)

    async def send_message(
        self,
        *,
        project_id: str,
        group_id: str,
        text: str,
        mention_actor_ids: Sequence[str] | None = None,
        client_message_id: str | None = None,
    ) -> dict[str, Any]:
        """Author-driven group chat turn (idempotent on client_message_id, capped at 3 rounds / 10 calls)."""
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _chat_mode_required(binding)

        body = str(text or "").strip()
        if not body:
            raise SimulationValidationError("empty_message", "消息内容不能为空")

        key = _runner_key(self.store, project_id, group_id)
        # Reserve the room before any await. A check on a process-local dict
        # before read_stage_events lets concurrent identical client_message_id
        # requests both start a provider run.
        # A known in-flight room must be rejected before claiming the room again.
        if key in self._chat_active:
            raise GroupChatBusy("当前群聊正在生成回复，请等待完成或先点击停止。")
        with _ACTIVE_RUN_LOCK:
            if key in self._chat_active:
                raise GroupChatBusy("当前群聊正在生成回复，请等待完成或先点击停止。")
            if not self.store.claim_run(project_id, group_id):
                raise GroupChatBusy("当前群聊正在另一个进程中运行，请等待完成或先点击停止。")
            cancel_event = asyncio.Event()
            self._chat_active[key] = {
                "phase": "reserving",
                "cancel_event": cancel_event,
                "task": asyncio.current_task(),
            }
        try:
            cast = tuple(SimulationCastMember.from_dict(item) for item in binding["cast"])
            cast_ids = {m.actor_id for m in cast}
            meta_by_id = {
                m.actor_id: (self.agent_meta_loader(project_id, m.actor_id) if self.agent_meta_loader else None)
                for m in cast
            }
            room_participants = self._default_group_chat_participants(cast, meta_by_id)
            clean_client_id = str(client_message_id or "").strip()
            events = await self.read_stage_events(project_id=project_id, group_id=group_id)
            if cancel_event.is_set():
                return {"status": "cancelled", "group_id": group_id, "run_id": "", "message_id": "", "rounds": 0, "calls": 0, "quiet": False, "pending_actor_ids": [], "error": ""}
            if clean_client_id:
                author_rows = [
                    event["value"] for event in events
                    if event["value"].get("event_type") == "author_message"
                    and event["value"].get("client_message_id") == clean_client_id
                ]
                if author_rows:
                    previous = author_rows[0]
                    if str(previous.get("public_text") or "") != body:
                        raise GroupChatConflict("client_message_id 已被不同内容使用")
                    run_id = str(previous.get("run_id") or "")
                    state = _chat_run_state_from_events(events, cast=cast, run_id=run_id)
                    if state:
                        return self._chat_reply_from_state(state, group_id=group_id)

            resolved_mentions: list[str] = []
            for aid in list(mention_actor_ids or ()) + parse_actor_mentions(body, cast):
                clean_aid = str(aid or "").strip()
                if clean_aid in cast_ids and clean_aid not in resolved_mentions:
                    resolved_mentions.append(clean_aid)

            run_id = f"chat_{uuid.uuid4().hex[:10]}"
            message_id = f"msg_{uuid.uuid4().hex[:10]}"
            # Reuse the placeholder cancel_event so any stop_chat arriving during
            # read_stage_events is never overwritten.
            self._chat_active[key] = {
                "run_id": run_id,
                "kind": "group_chat",
                "cancel_event": cancel_event,
                "task": asyncio.current_task(),
            }
            await self._record_chat_event(
                project_id=project_id,
                group_id=group_id,
                key=f"chat:{run_id}:author:{message_id}",
                actor_id="author",
                payload={
                    "event_type": "author_message",
                    "author_kind": "author",
                    "actor_id": "author",
                    "name": "作者",
                    "role_kind": "author",
                    "message_id": message_id,
                    "client_message_id": clean_client_id,
                    "run_id": run_id,
                    "public_text": body,
                    "mention_actor_ids": resolved_mentions,
                    "visibility": EventVisibility.PUBLIC.value,
                    "created_at": time.time(),
                },
            )
            # Keep a replayable run receipt beside the author message. If the
            # process stops mid-run, the next retry still knows exactly which
            # replies were durably completed and which ones were owed.
            await self._record_chat_event(
                project_id=project_id,
                group_id=group_id,
                key=f"chat:{run_id}:run",
                actor_id="author",
                payload={
                    "event_type": "run_started", "run_id": run_id, "actor_id": "author",
                    "public_text": "", "visibility": EventVisibility.PUBLIC.value,
                    "created_at": time.time(), "target_actor_ids": list(resolved_mentions or room_participants),
                },
            )
            result = await self._execute_group_chat_loop(
                project_id=project_id,
                group_id=group_id,
                binding=binding,
                cast=cast,
                run_id=run_id,
                start_round_index=0,
                initial_targets=resolved_mentions or room_participants,
                max_total_rounds=GROUP_CHAT_MAX_ROUNDS,
                cancel_event=cancel_event,
            )
            result["message_id"] = message_id
            if clean_client_id:
                cache_key = (str(self.store.path.resolve()), project_id, group_id, clean_client_id)
                self._chat_results[cache_key] = {**result, "_author_text": body}
                while len(self._chat_results) > _MAX_CHAT_RESULTS_CACHE:
                    oldest = next(iter(self._chat_results))
                    self._chat_results.pop(oldest, None)
            return result
        finally:
            self._release_run(key, project_id, group_id)

    async def retry_message(self, *, project_id: str, group_id: str) -> dict[str, Any]:
        """Resume the last failed group-chat run from its pending members without repeating completed ones."""
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _chat_mode_required(binding)
        key = _runner_key(self.store, project_id, group_id)
        if key in self._chat_active:
            raise GroupChatBusy("当前群聊正在运行中，请稍候。")
        with _ACTIVE_RUN_LOCK:
            if key in self._chat_active:
                raise GroupChatBusy("当前群聊正在运行中，请稍候。")
            if not self.store.claim_run(project_id, group_id):
                raise GroupChatBusy("当前群聊正在另一个进程中运行，请稍候。")
            cancel_event = asyncio.Event()
            self._chat_active[key] = {
                "phase": "reserving",
                "cancel_event": cancel_event,
                "task": asyncio.current_task(),
            }
        try:
            cast = tuple(SimulationCastMember.from_dict(item) for item in binding["cast"])
            events = await self.read_stage_events(project_id=project_id, group_id=group_id)
            if cancel_event.is_set():
                return {"status": "cancelled", "group_id": group_id, "run_id": "", "message_id": "", "rounds": 0, "calls": 0, "quiet": False, "pending_actor_ids": [], "error": ""}
            failed_state = self._failed_runs.get(key)
            if failed_state is None and binding.get("status") == "failed":
                # The in-process failed-state dict is an accelerator, not truth.
                # After a backend restart the durable transcript contains the
                # failed run and its completed rows, so a bounded retry can resume.
                state = _chat_run_state_from_events(events, cast=cast)
                if state and state.get("status") == "failed":
                    failed_state = {
                        "run_id": state["run_id"], "round_index": state["round_index"],
                        "pending_actor_ids": state["pending_actor_ids"],
                        "calls_made": state["calls_made"],
                        "already_done": state["completed_keys"],
                    }
            if binding.get("status") != "failed" or not failed_state:
                raise SimulationValidationError("nothing_to_retry", "当前没有可重试的失败群聊回合。")

            run_id = str(failed_state["run_id"])
            start_round = int(failed_state["round_index"])
            pending_ids = list(failed_state["pending_actor_ids"])
            # Remaining rounds including start_round, bounded by GROUP_CHAT_MAX_ROUNDS.
            remaining_rounds = max(1, GROUP_CHAT_MAX_ROUNDS - start_round)
            with _ACTIVE_RUN_LOCK:
                self._chat_active[key] = {
                    "run_id": run_id,
                    "kind": "group_chat_retry",
                    "cancel_event": cancel_event,
                    "task": asyncio.current_task(),
                }
            return await self._execute_group_chat_loop(
                project_id=project_id,
                group_id=group_id,
                binding=binding,
                cast=cast,
                run_id=run_id,
                start_round_index=start_round,
                initial_targets=pending_ids,
                max_total_rounds=remaining_rounds,
                prior_calls=int(failed_state.get("calls_made") or 0),
                cancel_event=cancel_event,
                already_done=set(failed_state.get("already_done") or ()),
            )
        finally:
            self._release_run(key, project_id, group_id)

    def _release_run(self, key: tuple[str, str, str], project_id: str, group_id: str) -> None:
        with _ACTIVE_RUN_LOCK:
            self._chat_active.pop(key, None)
        self.store.release_run(project_id, group_id)

    def _chat_reply_from_state(self, state: Mapping[str, Any], *, group_id: str = "") -> dict[str, Any]:
        """Shape a replayable send receipt from the durable run transcript."""
        return {
            "status": str(state.get("status") or "completed"),
            "group_id": group_id or str(state.get("group_id") or ""),
            "run_id": str(state.get("run_id") or ""),
            "message_id": str(state.get("author_message_id") or ""),
            "rounds": int(state.get("rounds_completed") or 0),
            "calls": int(state.get("calls_made") or 0),
            "quiet": bool(state.get("quiet", False)),
            "pending_actor_ids": list(state.get("pending_actor_ids") or ()),
            "error": str(state.get("error") or ""),
            "duplicate": True,
        }

    async def stop_chat(self, *, project_id: str, group_id: str) -> dict[str, Any]:
        """Request immediate cancellation of the active group-chat or simulation run."""
        key = _runner_key(self.store, project_id, group_id)
        active = self._chat_active.get(key)
        if active is None:
            return {"cancelled": 0, "group_id": group_id}
        cancel_event: asyncio.Event | None = active.get("cancel_event")
        if cancel_event is not None:
            cancel_event.set()
        return {"cancelled": 1, "group_id": group_id, "run_id": active.get("run_id", "")}

    async def update_room(
        self,
        *,
        project_id: str,
        group_id: str,
        title: str | None = None,
        scene_goal: str | None = None,
        director_rules: str | None = None,
    ) -> dict[str, Any]:
        """Update room metadata (title / goal / rules) without touching historical events."""
        updated = self.store.update_binding(
            project_id,
            group_id,
            title=title,
            scene_goal=scene_goal,
            director_rules=director_rules,
        )
        if updated is None:
            raise KeyError("simulation not found")
        return updated

    async def pause_actor(self, *, project_id: str, group_id: str, actor_id: str, reason: str = "") -> dict[str, Any]:
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _simulation_mode_required(binding)
        _task, instr, changed = await self.controller.pause_actor(
            project_id,
            group_id,
            actor_id,
            reason=reason or "author paused actor",
            actor="author",
            idempotency_key=f"pause:{group_id}:{actor_id}:{uuid.uuid4().hex[:8]}",
        )
        return {"actor_id": actor_id, "changed": changed, "instruction_id": instr.intervention_id}

    async def resume_actor(self, *, project_id: str, group_id: str, actor_id: str, reason: str = "") -> dict[str, Any]:
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _simulation_mode_required(binding)
        _task, instr, changed = await self.controller.resume_actor(
            project_id,
            group_id,
            actor_id,
            reason=reason or "author resumed actor",
            actor="author",
            idempotency_key=f"resume:{group_id}:{actor_id}:{uuid.uuid4().hex[:8]}",
        )
        return {"actor_id": actor_id, "changed": changed, "instruction_id": instr.intervention_id}

    async def inject_moderator_message(
        self,
        *,
        project_id: str,
        group_id: str,
        text: str,
        to_actor_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _simulation_mode_required(binding)
        cast = tuple(SimulationCastMember.from_dict(item) for item in binding["cast"])
        director_id = director_actor_id(cast)
        targets = tuple(to_actor_ids) if to_actor_ids else tuple(m.actor_id for m in cast)
        post_result, instr = await self.controller.inject_moderator_message(
            project_id,
            group_id,
            from_actor_id=director_id,
            to_actor_ids=targets,
            payload={"text": text, "kind": "author_interjection"},
            reason="作者导演干预",
            actor="author",
            idempotency_key=f"inject:{group_id}:{uuid.uuid4().hex[:10]}",
            visibility=MessageVisibility.PUBLIC,
        )
        await self.store.blackboard.put(
            f"interjection:{instr.intervention_id}",
            {
                "actor_id": "author",
                "name": "作者干预",
                "role_kind": "director",
                "public_text": text,
                "visibility": EventVisibility.PUBLIC.value,
                "created_at": time.time(),
            },
            namespace=project_id,
            group_id=group_id,
            author_actor_id=director_id,
            visibility=VisibilityScope.PUBLIC,
        )
        return {"message_id": post_result.message.message_id, "instruction_id": instr.intervention_id}

    async def rewind_to_turn(self, *, project_id: str, group_id: str, target_turn_seq: int) -> dict[str, Any]:
        binding = self.store.get_binding(project_id, group_id)
        if binding is None:
            raise KeyError("simulation not found")
        _simulation_mode_required(binding)
        result = await self.controller.rewind_to_turn(
            project_id,
            group_id,
            int(target_turn_seq),
            restored_topology_state={},
            reason="作者回退推演回合",
            actor="author",
            idempotency_key=f"rewind:{group_id}:{target_turn_seq}:{uuid.uuid4().hex[:8]}",
        )
        return {"turn_seq": result.snapshot.turn_seq, "branch_epoch": result.snapshot.branch_epoch}

    async def read_stage_events(
        self,
        *,
        project_id: str,
        group_id: str,
        include_private: bool = False,
        reader_actor_id: str = "",
    ) -> list[dict[str, Any]]:
        # This path feeds the public transcript. The query cannot claim to be
        # a member or ask the runtime to elevate itself to coordinator.
        entries = await self.store.blackboard.list_entries(
            namespace=project_id,
            group_id=group_id,
            reader_actor_id="author",
            is_coordinator=False,
        )
        events: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry.value, Mapping):
                continue
            visibility = entry.visibility.value if hasattr(entry.visibility, "value") else str(entry.visibility)
            if visibility != EventVisibility.PUBLIC.value:
                continue
            events.append(
                {
                    "key": entry.key,
                    "revision": entry.revision,
                    "actor_id": entry.author_actor_id,
                    "visibility": visibility,
                    "created_at": entry.created_at,
                    "value": dict(entry.value),
                }
            )
        events.sort(key=lambda item: (item["created_at"], item["key"]))
        return events
