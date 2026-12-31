"""0.6.0 P09 第 1 片：旧 PydanticAI 历史 → 中立 history envelope。

计划 §5.3 的五条在这里落成一件具体的事：**读旧库，产出一份能喂给新引擎的 envelope，
并且说清每一处去了哪**。三条口径不是风格：

* 只看 `message_history_json` 会丢审批。暂停那一批工具调用在旧库里存在
  `turns.pending_json` + interaction 行里，会话历史那时还是空的（P01 夹具的
  `before_sweep` 就是这个形状）。
* 「unsafe」与「不可续跑」是两件事。未知 part、`outcome_unknown` 的写、pending 却没有批次
  —— 这些**抛错**，因为调用方一旦当成功迁走就是丢审批/丢执行；而已过期的审批是可读的终态，
  返回 `blocked` + 原因，让上层显式告诉作者，而不是让批处理崩在半路。
* 去掉 wire 专有信息必须**逐项记录**（`dropped` / `rewritten`），事后能对账；
  重试提示绝不冒充成功的工具结果。

本模块**不读时钟、不写库**：过期与否看的是库里存的 `status`，判据不在这儿。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..agent_core.types import message_from_json, message_to_json
from ..agent_store_util import operation_call_key, operation_effect
from .envelope import ENGINE_ID

__all__ = [
    "HISTORY_SCHEMA_VERSION",
    "MigrationSummary",
    "LEGACY_INSTRUCTIONS",
    "LEGACY_SOURCE_ENGINE",
    "MigrationBlocked",
    "MigrationResult",
    "bounded_core_history",
    "core_history_json",
    "core_history_objects",
    "looks_like_legacy_wire_history",
    "has_legacy_state",
    "migrate_history",
    "migrate_sessions",
]

HISTORY_SCHEMA_VERSION = 1
LEGACY_SOURCE_ENGINE = "pydantic-ai"
LEGACY_INSTRUCTIONS = "instructions"

# 旧 wire 专有字段：新引擎用不上，也不该进浏览器。去掉可以，静默去掉不行。
DROPPED_WIRE_FIELDS = (
    "provider_name",
    "provider_url",
    "provider_details",
    "provider_response_id",
    "model_name",
    "finish_reason",
    "state",
    "conversation_id",
    "run_id",
)
_REASONING_KINDS = frozenset({"thinking", "thinking-part"})
_SAFE_STATUSES = frozenset({"planned", "running", "applied", "failed", "stale", "reconciled", "outcome_unknown"})


class MigrationBlocked(ValueError):
    """不安全的迁移：抛出来，让调用方不可能把它当成「已迁移」。"""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _json(value: Any, default: Any = None) -> Any:
    if isinstance(value, (Mapping, list, type(None))):
        return value
    if not isinstance(value, str) or not value.strip():
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


@dataclass(frozen=True)
class MigrationResult:
    status: str
    schema_version: int
    source_engine: str
    engine_id: str
    session_id: str
    messages: tuple[Mapping[str, Any], ...] = ()
    dropped: tuple[Mapping[str, Any], ...] = ()
    rewritten: tuple[Mapping[str, Any], ...] = ()
    pending: Mapping[str, Any] | None = None
    migrated_mutations: tuple[Mapping[str, Any], ...] = ()
    decisions: tuple[Mapping[str, Any], ...] = ()
    reason: str = ""
    legacy_preserved: bool = True
    fingerprint: Mapping[str, Any] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        """稳定的 plain 记录：两遍迁移等价就比这个（键序固定，不含时间戳）。"""
        return json.loads(json.dumps(self.__dict__, ensure_ascii=False, sort_keys=True, default=str))


def _usage_from(legacy: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(legacy, Mapping):
        return None
    def number(key: str) -> Any:
        value = legacy.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return {
        "input": number("input_tokens"),
        "output": number("output_tokens"),
        "cache_read": number("cache_read_tokens"),
        "cache_write": number("cache_write_tokens"),
        "reasoning": None,
        "total_tokens": number("total_tokens"),
        "cost": legacy.get("cost"),
    }


def _blocks_from_parts(parts: Sequence[Mapping[str, Any]], dropped: list[dict], rewritten: list[dict]) -> list[dict]:
    blocks: list[dict] = []
    for part in parts:
        kind = str(part.get("part_kind") or "")
        if kind == "text":
            blocks.append({"type": "text", "text": str(part.get("content") or "")})
        elif kind == "tool-call":
            blocks.append(
                {
                    "type": "toolCall",
                    "id": str(part.get("tool_call_id") or ""),
                    "name": str(part.get("tool_name") or ""),
                    "arguments": _arguments(part.get("args")),
                }
            )
        elif kind in _REASONING_KINDS:
            dropped.append(
                {"field": kind, "reason": "原始推理属于旧引擎的 wire 形状，不跨引擎回灌、也不进公开投影（计划 §5.2）"}
            )
        else:
            raise MigrationBlocked("unknown_part_kind", f"{kind or '(空)'}")
    return blocks


def migrate_history(
    *,
    session: Mapping[str, Any],
    turns: Sequence[Mapping[str, Any]] = (),
    attempts: Sequence[Mapping[str, Any]] = (),
    interactions: Sequence[Mapping[str, Any]] = (),
    operations: Sequence[Mapping[str, Any]] = (),
) -> MigrationResult:
    """把一份旧会话的行集（库快照）转成中立 envelope。只读，不改任何输入。"""
    assert_operations_safe(operations)
    history = _json(session.get("message_history_json"), [])
    if not isinstance(history, list):
        raise MigrationBlocked("unparsable_history", "message_history_json 不是数组")

    messages: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    rewritten: list[dict[str, Any]] = []
    instructions_seen: list[str] = []

    for entry in history:
        if not isinstance(entry, Mapping):
            raise MigrationBlocked("unparsable_history", "历史条目不是对象")
        kind = str(entry.get("kind") or "")
        parts = [part for part in (entry.get("parts") or []) if isinstance(part, Mapping)]
        instructions = entry.get(LEGACY_INSTRUCTIONS)
        if isinstance(instructions, str) and instructions:
            if not instructions_seen:
                instructions_seen.append(instructions)
                messages.append({"role": "system", "content": instructions, "sections": None})
            elif instructions != instructions_seen[0]:
                # core 的 transcript 只有开头那一条 system；后来不同的 instructions 是
                # 旧引擎按回合改写系统提示的痕迹，去掉必须记下来，不能悄悄合并。
                rewritten.append(
                    {"part_kind": LEGACY_INSTRUCTIONS, "rewritten_to": "首条 system 消息（后续不同的 instructions 记为丢弃）"}
                )
                dropped.append({"field": LEGACY_INSTRUCTIONS, "reason": "后续不同的系统提示：core 的 system 只有一条"})

        request_parts = [p for p in parts if str(p.get("part_kind")) in {"user-prompt", "tool-return", "retry-prompt"}]
        response_parts = [p for p in parts if str(p.get("part_kind")) not in {"user-prompt", "tool-return", "retry-prompt"}]

        for field_name in DROPPED_WIRE_FIELDS:
            if entry.get(field_name) not in (None, "", {}, []):
                dropped.append({"field": field_name, "reason": "旧引擎 wire 专有，新引擎不消费"})

        for part in request_parts:
            part_kind = str(part.get("part_kind"))
            if part_kind == "user-prompt":
                messages.append(
                    {"role": "user", "content": [{"type": "text", "text": str(part.get("content") or "")}]}
                )
                continue
            tool_call_id = str(part.get("tool_call_id") or "")
            content = part.get("content")
            if part_kind == "retry-prompt":
                # §5.3 点名的一条：重试提示不是成功的工具结果。归类成错误结果并记下来。
                rewritten.append({"part_kind": part_kind, "rewritten_to": "toolResult(is_error)"})
            is_error = part_kind == "retry-prompt" or str(part.get("outcome") or "success") != "success"
            messages.append(
                {
                    "role": "toolResult",
                    "tool_call_id": tool_call_id,
                    "tool_name": str(part.get("tool_name") or ""),
                    "content": [{"type": "text", "text": _content_text(content)}],
                    "is_error": is_error,
                    "details": content if isinstance(content, Mapping) else None,
                }
            )

        if response_parts:
            blocks = _blocks_from_parts(response_parts, dropped, rewritten)
            if blocks:
                usage = _usage_from(entry.get("usage"))
                messages.append({"role": "assistant", "content": blocks, "usage": usage, "stop_reason": "toolUse" if any(b["type"] == "toolCall" for b in blocks) else "stop"})

    pending = _pending_batch(turns, interactions, operations)
    decisions = tuple(
        {
            "tool_call_id": str(row.get("tool_call_id") or ""),
            "interaction_id": str(row.get("id") or ""),
            "kind": str(row.get("kind") or ""),
            "status": str(row.get("status") or ""),
            "version": int(row.get("version") or 1),
            "args_hash": str(row.get("args_hash") or ""),
            "decision": _json(row.get("decision_json"), None),
        }
        for row in interactions
        if str(row.get("status") or "") in {"resolved", "stale", "canceled"}
    )
    mutations = tuple(
        {
            "tool_call_id": str(row.get("tool_call_id") or ""),
            "tool_name": str(row.get("tool_name") or ""),
            "status": str(row.get("status") or ""),
            "args_hash": str(row.get("args_hash") or ""),
            "result": _json(row.get("result_json"), None),
        }
        for row in operations
        if operation_effect(row) == "applied"
    )

    blocked_reason = _unresumable_reason(turns, interactions)
    return MigrationResult(
        status="blocked" if blocked_reason else "migrated",
        schema_version=HISTORY_SCHEMA_VERSION,
        source_engine=LEGACY_SOURCE_ENGINE,
        engine_id=ENGINE_ID,
        session_id=str(session.get("id") or ""),
        messages=() if blocked_reason else tuple(messages),
        dropped=_dedupe(dropped),
        rewritten=_dedupe(rewritten),
        pending=pending,
        migrated_mutations=mutations,
        decisions=decisions,
        reason=blocked_reason,
        fingerprint={
            "message_count": len(messages),
            "tool_call_count": sum(1 for m in messages for b in m.get("content") or [] if isinstance(b, Mapping) and b.get("type") == "toolCall"),
            "operation_count": len(operations),
        },
    )


def _arguments(value: Any) -> dict[str, Any]:
    """旧库里的工具参数有两种形状：对象，或 provider 直接给的 JSON 字符串。

    后者不是脏数据 —— `scenario-provider-wire-approval` 就是真厂商走一遍的形状。
    解不开就当空参数交给上层守卫去判 missing_pending_batch，不猜成 `dict("...")`。
    """
    parsed = _json(value, {})
    return dict(parsed) if isinstance(parsed, Mapping) else {}


# A normal Agent turn can add two transcript messages per tool call. 120 rows
# therefore let a single tool-heavy turn evict the entire preceding session.
# The serialized character budget remains the primary size guard; this higher
# ceiling only protects against pathological runs made of tiny messages.
MAX_CORE_HISTORY_MESSAGES = 1_000


def core_history_json(messages: Sequence[Any]) -> list[dict[str, Any]]:
    """core transcript → 可落库的中立 JSON（与 envelope 同一形状）。"""
    return [
        item if isinstance(item, Mapping) else message_to_json(item)
        for item in messages
    ]


NEUTRAL_ROLES = ("system", "user", "assistant", "toolResult")


def looks_like_legacy_wire_history(raw: Any) -> bool:
    """旧引擎的 wire 形状：每一格都是 `{"kind": "request"|"response", ...}` 且没有 `role`。

    这是本构建**唯一**认得的「不是中立历史」的形状 —— 已知上一代写法，权威在 envelope 里。
    其它读不懂的形状一律要阻塞，否则「换一份能读的来源」和「把作者说过的话忘掉」就没区别了。
    """
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or not raw:
        return False
    for item in raw:
        if not isinstance(item, Mapping):
            return False
        if "role" in item or str(item.get("kind") or "") not in {"request", "response"}:
            return False
    return True


def core_history_objects(raw: Sequence[Any]) -> list[Any]:
    """中立 JSON → core 消息。认不出的形状直接拒，不按旧形状猜。

    「认不出」要说得出名字：旧引擎那份 wire JSON（`kind`/`parts`，没有 `role`）在这里必须
    变成 `unknown_history_shape`，而不是掉进 `message_from_json` 的「未知 role」—— 后者
    听起来像库坏了，前者才是「这格历史不是这个引擎的」。
    """
    objects: list[Any] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise MigrationBlocked("unknown_history_shape", f"中立历史里出现非对象的一格：{type(item).__name__}")
        if str(item.get("role") or "") not in NEUTRAL_ROLES:
            raise MigrationBlocked(
                "unknown_history_shape",
                f"中立历史里出现不认识的一格：role={item.get('role')!r}、键={sorted(item)[:5]!r}",
            )
        objects.append(message_from_json(dict(item)))
    return objects


def bounded_core_history(raw: Sequence[Any], *, max_chars: int) -> list[dict[str, Any]]:
    """按预算裁中立历史：**只能从 user 边界切**。

    规则与宿主的历史裁短同源：只能在**一轮开始**的边界切。core 的一轮以 `role=="user"` 开头，
    中间是 assistant（可带 toolCall）与 toolResult。从中间切会留下没有对应调用的 toolResult，
    provider 当成坏请求拒收 —— 一次「裁短」不该把整回合变成不可发送。
    """
    items = [dict(item) for item in core_history_json(list(raw))]
    limit = max(1, int(max_chars))

    def over_budget() -> bool:
        if len(items) > MAX_CORE_HISTORY_MESSAGES:
            return True
        return len(json.dumps(items, ensure_ascii=False, separators=(",", ":"))) > limit

    while items and over_budget():
        starts = [index for index, item in enumerate(items) if item.get("role") == "user"]
        if not starts:
            # 没有 user 边界就整份丢掉：留一段无法归轮的尾巴比留一份空历史更危险。
            items.clear()
            continue
        if starts[0] > 0:
            del items[: starts[0]]
            continue
        if len(starts) > 1:
            del items[: starts[1]]
        else:
            items.clear()
    return items


@dataclass(frozen=True)
class MigrationSummary:
    total: int = 0
    migrated: int = 0
    blocked: int = 0
    skipped: int = 0
    changed: int = 0
    sessions: tuple[Mapping[str, Any], ...] = ()

    def __str__(self) -> str:  # 运维只看一行：每个数都得对得上，不许「大概都迁了」
        return (
            f"迁移 {self.total} 个会话：migrated={self.migrated} blocked={self.blocked} "
            f"skipped={self.skipped} changed={self.changed}"
        )


def _envelope_payload(result: MigrationResult) -> dict[str, Any]:
    return {
        "schema_version": result.schema_version,
        # Optional metadata capability marker. Readers intentionally accept
        # envelopes created before this key existed; their missing per-message
        # provenance is treated as unclassified by the history boundary.
        "provenance_version": 1,
        "source_engine": result.source_engine,
        "engine_id": result.engine_id,
        "session_id": result.session_id,
        "status": result.status,
        "reason": result.reason,
        "messages": [dict(message) for message in result.messages],
        "dropped": [dict(item) for item in result.dropped],
        "rewritten": [dict(item) for item in result.rewritten],
        "pending": None if result.pending is None else dict(result.pending),
        "migrated_mutations": [dict(item) for item in result.migrated_mutations],
        "decisions": [dict(item) for item in result.decisions],
    }


def has_legacy_state(inputs: Mapping[str, Any]) -> bool:
    """没跑过旧引擎的新会话不该有一行 envelope：那是伪造一次迁移记录。

    公开是因为判引擎的 `selection.decide_engine` 必须问同一把尺子：两边各写一份，
    就会出现「迁移器跳过它、判据当它是新会话」—— 各自动作都合理，合起来丢历史。
    """
    session = inputs.get("session") or {}
    if str(session.get("message_history_json") or "").strip() not in ("", "[]"):
        return True
    return bool(inputs.get("interactions") or inputs.get("operations"))


def migrate_sessions(store: Any, *, session_ids: Sequence[str] | None = None, only: str | None = None) -> MigrationSummary:
    """把一个项目的旧会话增量迁成 envelope。一格不安全不是一场事故：记 blocked + 原因，继续走。

    批量入口**接住** codec 抛出的 `MigrationBlocked`（那是对单个会话的判定），
    其余异常照旧上抛 —— 「批处理别把坏数据当好数据」和「别把编程错误咽下去」是两件事。
    """
    records: list[dict[str, Any]] = []
    summary = {"total": 0, "migrated": 0, "blocked": 0, "skipped": 0, "changed": 0}
    targets = [only] if only else list(session_ids if session_ids is not None else store.session_ids())
    for session_id in targets:
        summary["total"] += 1
        inputs = store.migration_inputs(session_id)
        if not has_legacy_state(inputs):
            summary["skipped"] += 1
            records.append({"session_id": session_id, "status": "skipped", "reason": "no_legacy_state"})
            continue
        try:
            result = migrate_history(**inputs)
        except MigrationBlocked as blocked:
            result = MigrationResult(
                status="blocked",
                schema_version=HISTORY_SCHEMA_VERSION,
                source_engine=LEGACY_SOURCE_ENGINE,
                engine_id=ENGINE_ID,
                session_id=session_id,
                reason=f"{blocked.code}: {blocked.detail}",
            )
        payload = _envelope_payload(result)
        saved = store.save_history_envelope(
            session_id=session_id,
            schema_version=result.schema_version,
            source_engine=result.source_engine,
            engine_id=result.engine_id,
            status=result.status,
            reason=result.reason,
            payload=payload,
            fingerprint=dict(result.fingerprint),
        )
        summary[result.status] = summary.get(result.status, 0) + 1
        if saved.get("changed"):
            summary["changed"] += 1
        records.append({"session_id": session_id, "status": result.status, "reason": result.reason})
    return MigrationSummary(
        total=summary["total"],
        migrated=summary["migrated"],
        blocked=summary["blocked"],
        skipped=summary["skipped"],
        changed=summary["changed"],
        sessions=tuple(records),
    )


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    return json.dumps(content, ensure_ascii=False, separators=(",", ":"), default=str)


def _dedupe(items: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, Any], ...]:
    seen: dict[str, Mapping[str, Any]] = {}
    for item in items:
        seen.setdefault(json.dumps(item, ensure_ascii=False, sort_keys=True), item)
    return tuple(seen.values())


def _pending_batch(
    turns: Sequence[Mapping[str, Any]],
    interactions: Sequence[Mapping[str, Any]],
    operations: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any] | None:
    """暂停那一批的完整事实：调用、参数与版本、预览、决定、已落结果、未执行队列。

    旧库里有两份：`turns.pending_json`（面向 UI 的投影）与 interaction 行（权威）。以
    interaction 为准补齐投影缺的字段；两者都有却对不上，就是「证明不了安全」——抛错。

    欠执行的不止「还在等作者」那一批：**批准了、可台账里没有落地写**的那几笔同样欠着。
    旧引擎批准之后是原地执行的，所以它留下的中间态正是「interaction 已 resolved +
    `pending_json` 已清空 + operation 还没有」（P01 快照 `scenario-approval-pending.json`
    的 `after_decision` 就是这一格）。只按 `status == "pending"` 取行，作者点过的批准就会在
    迁移记录里凭空消失，新引擎也就没人负责把它执行掉 —— 而它反过来会变成一个「看起来跑完了」
    的成功回合（专项进度 §21 那条伪成功用例量的就是这件事）。
    """
    waiting = [turn for turn in turns if str(turn.get("status") or "") == "waiting_user"]
    pendings = [str(turn.get("pending_json") or "") for turn in waiting]
    unresolved = [row for row in interactions if str(row.get("status") or "") == "pending"]
    landed = {operation_call_key(row) for row in operations if operation_effect(row) == "applied"}
    approved_unlanded = [
        row for row in interactions
        if str(row.get("status") or "") == "resolved"
        and str(row.get("kind") or "") == "approval"
        and isinstance(_json(row.get("decision_json"), None), Mapping)
        and _json(row.get("decision_json"), None).get("approved") is True
        and operation_call_key(row) not in landed
    ]
    owed = unresolved + [row for row in approved_unlanded if row not in unresolved]
    if not owed and not any(pendings):
        return None
    if unresolved and not any(pendings):
        raise MigrationBlocked(
            "missing_pending_batch",
            f"有 {len(unresolved)} 条待处理交互，但 turns.pending_json 里没有批次：无法重建未执行队列",
        )
    projection = _json(pendings[0] if any(pendings) else "", {}) or {}
    items = {str(item.get("tool_call_id") or ""): item for item in projection.get("items") or [] if isinstance(item, Mapping)}
    batch: list[dict[str, Any]] = []
    for row in owed:
        call_id = str(row.get("tool_call_id") or "")
        projected = items.get(call_id, {})
        args = _arguments(row.get("args_json"))
        if not args and not projected:
            raise MigrationBlocked("missing_pending_batch", f"{call_id} 的参数在两处都取不到")
        # 名字要和外层那个 `landed`（已落地调用的 id 集合）分开：以前这里把同名变量在循环里
        # 改绑成 dict 列表，今天不出事（集合在循环前就用完了），但谁把判据往下一行挪就是
        # 「拿 list 判 in」的静默错判 —— 这一格正是 §23 新加的「批了没落地算欠执行」的判据。
        landed_ops = [
            {
                "tool_call_id": str(op.get("tool_call_id") or ""),
                "status": str(op.get("status") or ""),
                "args_hash": str(op.get("args_hash") or ""),
                "result": _json(op.get("result_json"), None),
            }
            for op in operations
            if operation_call_key(op) == operation_call_key(row)
        ]
        batch.append(
            {
                "interaction_id": str(row.get("id") or ""),
                "tool_call_id": call_id,
                "tool_name": str(row.get("tool_name") or projected.get("tool_name") or ""),
                "kind": str(row.get("kind") or projected.get("kind") or ""),
                "args": args or _arguments(projected.get("args")),
                "args_hash": str(row.get("args_hash") or ""),
                "preview": _json(row.get("preview_json"), {}) or dict(projected.get("preview") or {}),
                "metadata": dict(projected.get("metadata") or {}),
                "version": int(row.get("version") or projected.get("version") or 1),
                "status": str(row.get("status") or ""),
                "attempt_id": str(row.get("attempt_id") or ""),
                "turn_id": str(row.get("turn_id") or ""),
                "landed": landed_ops,
            }
        )
    unexecuted = [item["tool_call_id"] for item in batch if not any(operation_effect(land) == "applied" for land in item["landed"])]
    return {
        "batch_id": str((owed[0].get("batch_id") if owed else "") or projection.get("batch_id") or ""),
        "kind": str(projection.get("kind") or (owed[0].get("kind") if owed else "") or ""),
        "items": tuple(batch),
        "unexecuted_tool_call_ids": tuple(unexecuted),
    }


def _unresumable_reason(
    turns: Sequence[Mapping[str, Any]],
    interactions: Sequence[Mapping[str, Any]],
) -> str:
    """会话还能不能交给新引擎续跑。可读性不受影响：阻塞是「不迁」，不是「删」。"""
    for row in interactions:
        if str(row.get("status") or "") == "expired":
            return "expired_interaction"
    for op_turn in turns:
        if str(op_turn.get("status") or "") == "expired":
            return "expired_turn"
    return ""


def assert_operations_safe(operations: Sequence[Mapping[str, Any]]) -> None:
    """`outcome_unknown` / `running` 的写 = 副作用可能已发生而没记账：抛，不猜。

    单独成文是因为它属于「unsafe」而不是「不可续跑」：调用方必须显式处理，
    不能顺着 `MigrationResult` 的 status 溜过去。
    """
    for row in operations:
        status = str(row.get("status") or "")
        if status not in _SAFE_STATUSES:
            raise MigrationBlocked("unknown_operation", f"{row.get('tool_call_id')} 的状态 {status or '(空)'} 无法识别")
        if operation_effect(row) in {"outcome_unknown", "running"}:
            raise MigrationBlocked(
                "unknown_operation",
                f"{row.get('tool_call_id')} 处于 {status}：写可能已发生而结果未记账，先由作者核对工作区",
            )
