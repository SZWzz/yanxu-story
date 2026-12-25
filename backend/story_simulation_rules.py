"""Pure narrative simulation rules, cast normalization, presets, and beat mapping.

Built strictly on ``yanxu_harness.groups`` and ``backend.story_blueprint_rules`` with
no I/O and no direct canon mutation.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from yanxu_harness.groups import (
    ActorProfile,
    FanoutGatherTopology,
    HandoffTopology,
    RoundRobinTopology,
    RouterTopology,
    TopologyKind,
)

from .story_blueprint_rules import SCENE_BEATS_MAX, SCENE_BEAT_KINDS

# ``group_chat`` is the Hermes Desktop-style manual room: every turn is driven by
# an author message, never by the blocked turn-by-turn simulation controls. Keep
# legacy room_mode values readable so existing rooms keep their history.
ROOM_MODES = ("simulation", "collaboration", "group_chat")
ROLE_KINDS = ("director", "character", "analyst", "critic")
TOPOLOGY_KINDS = ("router", "round_robin", "fanout_gather", "handoff")
MAX_CAST_MEMBERS = 12
MAX_SIMULATION_ROUNDS = 16
DEFAULT_ACTOR_MAX_REQUESTS = 8
DEFAULT_ACTOR_MAX_CONSECUTIVE_TURNS = 3
_ACTOR_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")


class SimulationValidationError(ValueError):
    """Invalid simulation room, cast, topology, or convergence input."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SimulationCastMember:
    actor_id: str
    role_kind: str
    name: str
    entity_id: str = ""
    persona_prompt: str = ""
    model: str = ""
    provider_route: str = ""
    allowed_tools: tuple[str, ...] = ()
    max_requests: int = DEFAULT_ACTOR_MAX_REQUESTS
    max_output_tokens: int | None = None
    max_consecutive_turns: int = DEFAULT_ACTOR_MAX_CONSECUTIVE_TURNS

    def as_dict(self) -> dict[str, Any]:
        return {
            "actor_id": self.actor_id,
            "role_kind": self.role_kind,
            "name": self.name,
            "entity_id": self.entity_id,
            "persona_prompt": self.persona_prompt,
            "model": self.model,
            "provider_route": self.provider_route,
            "allowed_tools": list(self.allowed_tools),
            "max_requests": self.max_requests,
            "max_output_tokens": self.max_output_tokens,
            "max_consecutive_turns": self.max_consecutive_turns,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SimulationCastMember":
        return cls(
            actor_id=str(data.get("actor_id") or "").strip(),
            role_kind=str(data.get("role_kind") or "character").strip(),
            name=str(data.get("name") or "").strip(),
            entity_id=str(data.get("entity_id") or "").strip(),
            persona_prompt=str(data.get("persona_prompt") or "").strip(),
            model=str(data.get("model") or "").strip(),
            provider_route=str(data.get("provider_route") or "").strip(),
            allowed_tools=tuple(str(t).strip() for t in (data.get("allowed_tools") or ()) if str(t).strip()),
            max_requests=int(data.get("max_requests") or DEFAULT_ACTOR_MAX_REQUESTS),
            max_output_tokens=(
                int(data["max_output_tokens"])
                if data.get("max_output_tokens") not in (None, "")
                else None
            ),
            max_consecutive_turns=int(data.get("max_consecutive_turns") or DEFAULT_ACTOR_MAX_CONSECUTIVE_TURNS),
        )


#: Phase 4 built-in multi-agent team presets (character simulation + general specialist panels).
SIMULATION_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "preset_id": "duel",
        "title": "双雄对峙推演",
        "description": "两名在场角色在各自认知盲区下逐回合博弈，由导演控场收敛并提炼冲突微节拍。",
        "topology_kind": "router",
        "max_rounds": 4,
        "recommended_roles": [
            {"actor_id": "director", "role_kind": "director", "name": "导演裁判", "persona_prompt": "控制冲突节奏，触发信息差，禁止角色凭空造设定。"},
            {"actor_id": "lead", "role_kind": "character", "name": "主角视角", "persona_prompt": "基于自身已知线索与动机行事，不泄露未知真相。"},
            {"actor_id": "rival", "role_kind": "character", "name": "对手视角", "persona_prompt": "维护自身利益并试探对方底牌。"},
        ],
    },
    {
        "preset_id": "banquet",
        "title": "群像鸿门宴",
        "description": "多角色并行暗骰第一反应（FanoutGather），再由导演揭晓局势与暗流转折。",
        "topology_kind": "fanout_gather",
        "max_rounds": 3,
        "recommended_roles": [
            {"actor_id": "director", "role_kind": "director", "name": "席面导演", "persona_prompt": "汇总各方暗中动作，制造突发变故。"},
            {"actor_id": "lead", "role_kind": "character", "name": "主角", "persona_prompt": "表面不动声色，暗中观察破绽。"},
            {"actor_id": "ally", "role_kind": "character", "name": "盟友", "persona_prompt": "在自保与配合之间权衡。"},
            {"actor_id": "antagonist", "role_kind": "character", "name": "设局者", "persona_prompt": "借言辞试探并步步紧逼。"},
        ],
    },
    {
        "preset_id": "mystery_review",
        "title": "悬疑推理审校组",
        "description": "角色推演与逻辑审校员混排，实时核查时间线、信息披露顺序与战力/资源自洽。",
        "topology_kind": "round_robin",
        "max_rounds": 4,
        "recommended_roles": [
            {"actor_id": "director", "role_kind": "director", "name": "推理主持", "persona_prompt": "引导线索释放顺序，避免提前剧透。"},
            {"actor_id": "detective", "role_kind": "character", "name": "调查者", "persona_prompt": "只根据已暴露线索推理，允许合理误判。"},
            {"actor_id": "logic_analyst", "role_kind": "analyst", "name": "逻辑审校员", "persona_prompt": "旁观检查时间线、认知边界与证据链缺口，只报告事实风险。"},
        ],
    },
    {
        "preset_id": "editorial_panel",
        "title": "通用专业评审团",
        "description": "非角色扮演的多 Agent 协作组：逻辑分析 + 节奏商业编辑 + 导演汇总，适合卡文诊断与方案比选。",
        "topology_kind": "fanout_gather",
        "max_rounds": 2,
        "recommended_roles": [
            {"actor_id": "director", "role_kind": "director", "name": "主编汇总", "persona_prompt": "整合各专业评审意见，产出可执行的修订清单。"},
            {"actor_id": "continuity_analyst", "role_kind": "analyst", "name": "连续性审校", "persona_prompt": "核对设定一致性、伏笔到期与资源账本风险。"},
            {"actor_id": "pacing_critic", "role_kind": "critic", "name": "节奏与钩子编辑", "persona_prompt": "评估开篇抓力、冲突密度与章末钩子强度。"},
        ],
    },
)


def list_simulation_presets() -> list[dict[str, Any]]:
    return [dict(item) for item in SIMULATION_PRESETS]


def normalize_topology_kind(raw: Any) -> str:
    value = str(raw or "router").strip().lower()
    if value not in TOPOLOGY_KINDS:
        raise SimulationValidationError(
            "invalid_topology_kind",
            f"不支持的协作拓扑 {raw!r}；可选：{', '.join(TOPOLOGY_KINDS)}",
        )
    return value


def topology_enum(kind: str) -> TopologyKind:
    return TopologyKind(normalize_topology_kind(kind))


def normalize_max_rounds(raw: Any) -> int:
    try:
        value = int(4 if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise SimulationValidationError("invalid_max_rounds", "max_rounds 必须是正整数") from exc
    if not 1 <= value <= MAX_SIMULATION_ROUNDS:
        raise SimulationValidationError(
            "invalid_max_rounds",
            f"max_rounds 必须在 1–{MAX_SIMULATION_ROUNDS} 之间",
        )
    return value


def normalize_cast_members(raw_cast: Sequence[Mapping[str, Any]]) -> tuple[SimulationCastMember, ...]:
    if not raw_cast:
        raise SimulationValidationError("empty_cast", "推演阵容至少需要 1 名成员")
    if len(raw_cast) > MAX_CAST_MEMBERS:
        raise SimulationValidationError("cast_too_large", f"推演阵容最多支持 {MAX_CAST_MEMBERS} 名成员")

    seen_ids: set[str] = set()
    members: list[SimulationCastMember] = []
    for idx, item in enumerate(raw_cast, start=1):
        if not isinstance(item, Mapping):
            raise SimulationValidationError("invalid_cast_member", f"第 {idx} 位成员格式无效")
        actor_id = str(item.get("actor_id") or "").strip()
        if not actor_id or not _ACTOR_ID_RE.fullmatch(actor_id):
            raise SimulationValidationError(
                "invalid_actor_id",
                f"成员 actor_id {actor_id!r} 非法；只允许字母、数字与 _ . -",
            )
        if actor_id in seen_ids:
            raise SimulationValidationError("duplicate_actor_id", f"成员 actor_id 重复：{actor_id}")
        seen_ids.add(actor_id)

        role_kind = str(item.get("role_kind") or "character").strip().lower()
        if role_kind not in ROLE_KINDS:
            raise SimulationValidationError(
                "invalid_role_kind",
                f"成员 {actor_id} 的 role_kind {role_kind!r} 不合法；可选：{', '.join(ROLE_KINDS)}",
            )

        entity_id = str(item.get("entity_id") or "").strip()
        if role_kind == "character" and not entity_id:
            raise SimulationValidationError(
                "character_entity_required",
                f"角色成员 {actor_id} 必须绑定 entity_id 以强制执行 POV 认知隔离",
            )

        name = str(item.get("name") or actor_id).strip()[:80]
        persona_prompt = str(item.get("persona_prompt") or "").strip()[:4000]
        model = str(item.get("model") or "").strip()[:120]
        provider_route = str(item.get("provider_route") or "").strip()[:80]
        raw_tools = item.get("allowed_tools") or ()
        if not isinstance(raw_tools, (list, tuple)) or any(not isinstance(t, str) for t in raw_tools):
            raise SimulationValidationError("invalid_allowed_tools", f"成员 {actor_id} 的 allowed_tools 必须是字符串列表")
        allowed_tools = tuple(sorted(t.strip() for t in raw_tools if t.strip()))

        try:
            max_requests = int(item.get("max_requests") or DEFAULT_ACTOR_MAX_REQUESTS)
        except (TypeError, ValueError) as exc:
            raise SimulationValidationError("invalid_max_requests", f"成员 {actor_id} 的 max_requests 无效") from exc
        if max_requests < 1 or max_requests > 64:
            raise SimulationValidationError("invalid_max_requests", f"成员 {actor_id} 的 max_requests 须在 1–64 之间")

        raw_out = item.get("max_output_tokens")
        try:
            max_output_tokens = int(raw_out) if raw_out not in (None, "") else None
        except (TypeError, ValueError) as exc:
            raise SimulationValidationError("invalid_max_output_tokens", "max_output_tokens 须为正整数") from exc
        if max_output_tokens is not None and not 64 <= max_output_tokens <= 32768:
            raise SimulationValidationError("invalid_max_output_tokens", "max_output_tokens 须在 64–32768 之间")

        try:
            max_consecutive = max(1, min(10, int(item.get("max_consecutive_turns") or DEFAULT_ACTOR_MAX_CONSECUTIVE_TURNS)))
        except (TypeError, ValueError) as exc:
            raise SimulationValidationError("invalid_max_consecutive_turns", f"成员 {actor_id} 的 max_consecutive_turns 无效") from exc
        members.append(
            SimulationCastMember(
                actor_id=actor_id,
                role_kind=role_kind,
                name=name,
                entity_id=entity_id,
                persona_prompt=persona_prompt,
                model=model,
                provider_route=provider_route,
                allowed_tools=allowed_tools,
                max_requests=max_requests,
                max_output_tokens=max_output_tokens,
                max_consecutive_turns=max_consecutive,
            )
        )
    return tuple(members)


def director_actor_id(cast: Sequence[SimulationCastMember]) -> str:
    for member in cast:
        if member.role_kind == "director":
            return member.actor_id
    return cast[0].actor_id


def non_director_actor_ids(cast: Sequence[SimulationCastMember]) -> tuple[str, ...]:
    director = director_actor_id(cast)
    others = tuple(m.actor_id for m in cast if m.actor_id != director)
    return others or (director,)


def build_actor_profiles(
    cast: Sequence[SimulationCastMember],
    *,
    default_model: str = "",
    default_provider_route: str = "",
) -> dict[str, ActorProfile]:
    profiles: dict[str, ActorProfile] = {}
    for member in cast:
        profiles[member.actor_id] = ActorProfile(
            profile_id=member.actor_id,
            provider_route=member.provider_route or default_provider_route,
            model=member.model or default_model,
            allowed_tools=frozenset(member.allowed_tools),
            approval_mode="read_only",
            max_output_tokens_per_turn=member.max_output_tokens,
            max_requests_per_actor=member.max_requests,
            max_consecutive_turns=member.max_consecutive_turns,
        )
    return profiles


def build_topology(
    topology_kind: str,
    cast: Sequence[SimulationCastMember],
    *,
    max_rounds: int = 4,
):
    kind = normalize_topology_kind(topology_kind)
    director = director_actor_id(cast)
    participants = non_director_actor_ids(cast)
    if kind == "round_robin":
        return RoundRobinTopology(order=tuple(m.actor_id for m in cast), max_rounds=max_rounds)
    if kind == "fanout_gather":
        return FanoutGatherTopology(participants=participants, gather_actor_id=director, max_rounds=max_rounds)
    if kind == "handoff":
        return HandoffTopology(entry_actor_id=participants[0], max_handoffs=max(2, max_rounds * 2))
    return RouterTopology(max_consecutive_same_actor=DEFAULT_ACTOR_MAX_CONSECUTIVE_TURNS)


def check_resource_delta_proposals(
    *,
    actor_id: str,
    entity_id: str,
    text: str,
    proposals: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Any] | None,
) -> list[str]:
    """Flag character actions or proposed resource deltas violating depleted/limited ledger entries."""
    if not manifest:
        return []
    warnings: list[str] = []
    avoid_markers = ("不用", "避开", "放弃使用", "不消耗", "无法使用", "已经耗尽")
    force_markers = ("强行", "硬拼", "吞下", "催动", "动用", "激战", "硬闯")
    body = str(text or "")

    depleted = [
        row for row in (manifest.get("depleted_resources") or ())
        if not entity_id or not row.get("entity_id") or str(row.get("entity_id")) == entity_id
    ]
    limited = [
        row for row in (manifest.get("limited_resources") or ())
        if not entity_id or not row.get("entity_id") or str(row.get("entity_id")) == entity_id
    ]
    proposed_names = {str(p.get("name") or "").strip() for p in proposals if isinstance(p, Mapping)}

    for row in depleted:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        mentioned_and_used = name in body and not any(marker in body for marker in avoid_markers)
        if name in proposed_names or mentioned_and_used:
            warnings.append(
                f"角色 {actor_id} 试图动用已耗尽资源「{name}」（当前：{row.get('value_after') or '0'}）"
            )

    for row in limited:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        if name in proposed_names or (
            name in body and any(marker in body for marker in force_markers)
        ):
            warnings.append(
                f"角色 {actor_id} 存在受限资源/状态「{name}」（当前：{row.get('value_after') or '受限'}），高强度动用需说明代价"
            )

    return warnings


def normalize_convergence_beats(raw_beats: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Map director convergence output to blueprint-compatible scene beats within budget."""
    normalized: list[dict[str, str]] = []
    valid_kinds = set(SCENE_BEAT_KINDS)
    for item in list(raw_beats)[:SCENE_BEATS_MAX]:
        if not isinstance(item, Mapping):
            continue
        title = str(item.get("title") or "").strip()[:120]
        if not title:
            continue
        raw_kind = str(item.get("beat_kind") or "conflict").strip().lower()
        beat_kind = raw_kind if raw_kind in valid_kinds else "conflict"
        beat_id = str(item.get("beat_id") or "").strip() or f"beat_{uuid.uuid4().hex[:10]}"
        normalized.append(
            {
                "beat_id": beat_id,
                "beat_kind": beat_kind,
                "title": title,
                "active_entity_id": str(item.get("active_entity_id") or "").strip(),
                "subtext": str(item.get("subtext") or "").strip()[:400],
            }
        )
    return normalized
