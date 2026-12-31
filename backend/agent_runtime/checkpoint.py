"""0.6.0 P08 第 2 片：版本化 checkpoint 与「先重放已确认结果」的恢复路径。

计划 §5.1 第 1/2/4 条在这里成形。三条不是风格，是恢复正确性的最低要求：

* **事实优先于快照**。checkpoint 记的是「暂停那一刻这批调用长什么样」；哪些真的落了笔，
  权威是 operation journal 里的 `applied`。恢复时取两者并集，所以第二次恢复命中重放、
  一笔都不重新执行（这是审计点名的「双向幂等」缺口）。
* **恢复不是从 assistant 尾部 continue**。未执行的调用先经 P07 那座网关跑完、与已重放的
  结果配成完整批次，才交给模型续跑（§5.1#4）。
* **engine_id / schema_version / 工具指纹对不上就不恢复**。拿旧暂停去跑新工具集是另一种
  「同一笔写做两次」，而且这次没有任何证据能看出来。

store 侧只做形状与上限校验（它不该认识引擎），语义校验在这里 —— 但**只有这一处**决定
「能不能恢复」。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..agent_core.types import (
    TextContent,
    ToolCall,
    ToolResultMessage,
    block_to_json,
    message_from_json,
    message_to_json,
)
from ..agent_store import AgentConflict
from ..agent_store_util import operation_effect
from ..agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition, _tool_args_hash
from ..agent_tool_outcomes import ToolArgsInvalid, ToolCancelled, ToolRejected
from .envelope import CHECKPOINT_SCHEMA_VERSION, ENGINE_ID, HostOutcome, PendingInteraction, RunCheckpoint
from .resume_messages import assemble_resume_messages
from .tools import SUSPEND_KEY, run_gateway_tool, tool_args_schema

__all__ = [
    "MAX_KNOWN_SCHEMA_VERSION",
    "ResumeOutcome",
    "ResumePlan",
    "as_record",
    "checkpoint_from_pause",
    "fingerprint_value",
    "from_record",
    "load_checkpoint",
    "plan_resume",
    "resume_suspended_turn",
    "tools_fingerprint",
    "tools_fingerprint_for_definitions",
]

MAX_KNOWN_SCHEMA_VERSION = CHECKPOINT_SCHEMA_VERSION


def fingerprint_value(value: Any) -> str:
    """Hash a non-secret checkpoint contract value without persisting its contents."""

    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def tools_fingerprint(
    registry: AgentToolRegistry,
    context: AgentToolContext,
    *,
    tool_names: Sequence[str] | None = None,
) -> str:
    """模型此刻能用的工具集指纹。暂停后工具集变了，旧 checkpoint 就不该被恢复。"""
    allowed = None if tool_names is None else set(tool_names)
    return tools_fingerprint_for_definitions([
        definition for definition in registry.visible_definitions(context)
        if allowed is None or definition.name in allowed
    ])


def tools_fingerprint_for_definitions(definitions: Sequence[ToolDefinition]) -> str:
    """Hash an exact checkpoint subset, including frozen bindings, without granting access."""
    digest = hashlib.sha256()
    for definition in sorted(definitions, key=lambda item: item.name):
        # 参数 schema 与说明都算进去：只比名字的话，「同名工具换了参数」会被当成没变。
        # 冻结绑定（MCP）再算进去：它变了就是另一个定义，旧暂停不能续。
        shape_payload: dict[str, Any] = {
            "description": definition.description,
            "parameters": tool_args_schema(definition),
        }
        binding = getattr(definition, "binding_metadata", None)
        if binding:
            # 只在有冻结绑定时加这一维：本地工具的历史 fingerprint 不能因为这次改动而变，
            # 否则已有 checkpoint 会被同一条本地工具集拒绝恢复。
            shape_payload["binding"] = dict(binding)
        shape = json.dumps(
            shape_payload,
            ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"),
        )
        digest.update(f"{definition.name}\x1f{shape}\x1e".encode("utf-8"))
    return digest.hexdigest()[:16]


def checkpoint_from_pause(
    *,
    run_id: str,
    tool_calls: Sequence[ToolCall],
    executed_tool_call_ids: Sequence[str],
    pending_tool_call_ids: Sequence[str] = (),
    transcript: Sequence[Any] = (),
    interactions: Sequence[Mapping[str, Any]] = (),
    context: AgentToolContext,
    registry: AgentToolRegistry | None = None,
    outcome_status: str = "suspended",
    config_fingerprint: str = "",
    instructions_fingerprint: str = "",
    exposure_manifest: Mapping[str, Any] | None = None,
    policy_fingerprint: str = "",
    deadline_at: float | None = None,
) -> RunCheckpoint:
    """把一次暂停打包成恢复够用的事实（§5.1#1：批次、已完成、未执行、工具/配置版本）。

    `deadline_at` 是这次运行的**绝对**期限：暂停/重启/批准之后必须沿用原时刻，否则「跑不完就停」
    会被悄悄改成「可以一直跑」。旧记录没有这一格 = 没有期限，不替它编一个。
    """

    executed = set(executed_tool_call_ids)
    by_id = {call.id: call for call in tool_calls}
    pending: list[PendingInteraction] = []
    for call_id in pending_tool_call_ids:
        call = by_id.get(call_id)
        if call is None:
            continue
        interaction = next((item for item in interactions if str(item.get("tool_call_id") or "") == call_id), {})
        pending.append(
            PendingInteraction(
                interaction_id=str(interaction.get("interaction_id") or f"interaction:{call_id}"),
                tool_call_id=call_id,
                tool_name=call.name,
                # 与网关同一把哈希：恢复时比对的是同一件事，不能各算各的。
                args_hash=str(interaction.get("args_hash") or _tool_args_hash(dict(call.arguments))),
                target_version=str(interaction.get("target_version") or "") or None,
            )
        )
    return RunCheckpoint(
        schema_version=CHECKPOINT_SCHEMA_VERSION,
        engine_id=ENGINE_ID,
        run_id=run_id,
        outcome=HostOutcome(status=outcome_status, run_id=run_id),
        messages=tuple(transcript),
        tool_calls=tuple(block_to_json(call) for call in tool_calls),
        executed_tool_call_ids=tuple(call.id for call in tool_calls if call.id in executed),
        pending_interactions=tuple(pending),
        unexecuted_tool_call_ids=tuple(call.id for call in tool_calls if call.id not in executed),
        config_fingerprint=config_fingerprint,
        tools_fingerprint=(
            tools_fingerprint(
                registry,
                context,
                tool_names=(exposure_manifest or {}).get("selected_tool_names")
                if isinstance(exposure_manifest, Mapping)
                else None,
            )
            if registry is not None
            else ""
        ),
        instructions_fingerprint=instructions_fingerprint,
        exposure_manifest=dict(exposure_manifest) if exposure_manifest is not None else None,
        policy_fingerprint=policy_fingerprint,
        deadline_at=deadline_at,
    )


def checkpoint_from_legacy_batch(
    *,
    run_id: str,
    batch: Mapping[str, Any],
    transcript: Sequence[Any],
    config_fingerprint: str = "",
) -> RunCheckpoint:
    """把 0.6.0 之前那次挂起重建成「恢复够用的事实」。

    批次来自迁移 envelope（`_pending_batch` 从 interaction 行 + `turns.pending_json` 复原），
    transcript 来自旧引擎自己那份 wire 历史转出来的中立消息。三道安全闸**不在这里重新实现**，
    它们本来就是恢复路径的既有零件：已落地不重跑（`plan_resume` 取 journal applied ∪
    checkpoint executed）、参数指纹必须还对得上（网关比 `args_hash`）、
    目标内容变了就 `approval_stale`（handler 的 CAS 比 `expected_hash`）。

    `tools_fingerprint` 故意留空：旧引擎的工具集序列化与本构建不同源，算不出可比的指纹。
    `plan_resume` 只在两侧都非空时才比这一项，所以留空等于这一闸不适用 —— 上面三道闸照旧拦，
    而把指纹硬编成一个当前值才是真危险（那等于宣称「工具集没变过」，而我们并不知道）。
    """
    items = [item for item in (batch.get("items") or ()) if isinstance(item, Mapping)]
    calls = tuple(
        {
            "type": "toolCall",
            "id": str(item.get("tool_call_id") or ""),
            "name": str(item.get("tool_name") or ""),
            "arguments": dict(item.get("args") or {}),
        }
        for item in items
        if str(item.get("tool_call_id") or "")
    )
    landed = {
        str(land.get("tool_call_id") or "")
        for item in items
        for land in (item.get("landed") or ())
        if operation_effect(land) == "applied"
    }
    owed = [item for item in items if str(item.get("tool_call_id") or "") not in landed]
    # transcript 给的是**中立 JSON**（codec 的输出形状就是 dict），而 checkpoint 存的是 core 消息
    # 对象；`as_record` 落库时按对象序列化，混着 dict 会在这里就炸，而不是在恢复时静默少一条。
    messages = tuple(
        message_from_json(message) if isinstance(message, Mapping) else message for message in transcript
    )
    return RunCheckpoint(
        # Preserve the v1 marker so recovery never mistakes a migrated legacy
        # batch for a routed manifest-backed checkpoint.
        schema_version=1,
        engine_id=ENGINE_ID,
        run_id=run_id,
        outcome=HostOutcome(status="suspended", run_id=run_id),
        messages=messages,
        tool_calls=calls,
        executed_tool_call_ids=tuple(sorted(landed)),
        pending_interactions=tuple(
            PendingInteraction(
                interaction_id=str(item.get("interaction_id") or f"interaction:{item.get('tool_call_id')}"),
                tool_call_id=str(item.get("tool_call_id") or ""),
                tool_name=str(item.get("tool_name") or ""),
                args_hash=str(item.get("args_hash") or ""),
                target_version=None,
            )
            for item in owed
        ),
        unexecuted_tool_call_ids=tuple(str(item.get("tool_call_id") or "") for item in owed),
        config_fingerprint=config_fingerprint,
        tools_fingerprint="",
        instructions_fingerprint="",
        policy_fingerprint="",
    )


def as_record(checkpoint: RunCheckpoint) -> dict[str, Any]:
    """RunCheckpoint → store 的落库映射。store 不认识 dataclass，依赖方向是 runtime → store。"""

    payload = {
        "schema_version": checkpoint.schema_version,
        "engine_id": checkpoint.engine_id,
        "outcome_status": checkpoint.outcome.status,
        "payload": {
            "run_id": checkpoint.run_id,
            "detail": checkpoint.outcome.detail,
            "side_effect_evidence": dict(checkpoint.outcome.side_effect_evidence),
            "messages": [message_to_json(message) for message in checkpoint.messages],
            "tool_calls": list(checkpoint.tool_calls),
            "executed_tool_call_ids": list(checkpoint.executed_tool_call_ids),
            "unexecuted_tool_call_ids": list(checkpoint.unexecuted_tool_call_ids),
            "pending_interactions": [
                {
                    "interaction_id": item.interaction_id,
                    "tool_call_id": item.tool_call_id,
                    "tool_name": item.tool_name,
                    "args_hash": item.args_hash,
                    "target_version": item.target_version,
                }
                for item in checkpoint.pending_interactions
            ],
            "config_fingerprint": checkpoint.config_fingerprint,
            "tools_fingerprint": checkpoint.tools_fingerprint,
            "instructions_fingerprint": checkpoint.instructions_fingerprint,
            "policy_fingerprint": checkpoint.policy_fingerprint,
            "deadline_at": checkpoint.deadline_at,
        },
    }
    if checkpoint.exposure_manifest is not None:
        payload["payload"]["tool_exposure_manifest"] = dict(checkpoint.exposure_manifest)
    return payload


def from_record(record: Mapping[str, Any]) -> RunCheckpoint:
    """落库映射 → RunCheckpoint，并做**语义**校验（引擎、schema 版本）。"""

    engine_id = str(record.get("engine_id") or "")
    if engine_id != ENGINE_ID:
        raise AgentConflict(f"checkpoint engine_id 是 {engine_id!r}，与本引擎 {ENGINE_ID!r} 不同；不跨引擎恢复")
    schema_version = record.get("schema_version")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version > MAX_KNOWN_SCHEMA_VERSION:
        raise AgentConflict(
            f"checkpoint schema_version {schema_version!r} 超出可理解的 {MAX_KNOWN_SCHEMA_VERSION}；"
            "看不懂就停，别按旧形状猜着恢复"
        )
    payload = record.get("payload")
    if not isinstance(payload, Mapping):
        raise AgentConflict("checkpoint payload 形状不对")
    exposure_manifest = payload.get("tool_exposure_manifest")
    if exposure_manifest is not None:
        if not isinstance(exposure_manifest, Mapping):
            raise AgentConflict("checkpoint tool exposure manifest 形状不对")
        try:
            from .tool_exposure import ToolExposureManifest

            exposure_manifest = ToolExposureManifest.from_record(exposure_manifest).to_record()
        except (TypeError, ValueError) as exc:
            raise AgentConflict(f"checkpoint tool exposure manifest 无法校验：{exc}") from exc
    run_id = str(payload.get("run_id") or record.get("run_id") or "")
    return RunCheckpoint(
        schema_version=schema_version,
        engine_id=engine_id,
        run_id=run_id,
        outcome=HostOutcome(
            status=str(record.get("outcome_status") or ""),
            run_id=run_id,
            detail=str(payload.get("detail") or ""),
            side_effect_evidence=dict(payload.get("side_effect_evidence") or {}),
        ),
        messages=tuple(message_from_json(item) for item in payload.get("messages") or []),
        tool_calls=tuple(item for item in payload.get("tool_calls") or [] if isinstance(item, Mapping)),
        executed_tool_call_ids=tuple(str(item) for item in payload.get("executed_tool_call_ids") or ()),
        pending_interactions=tuple(
            PendingInteraction(
                interaction_id=str(item.get("interaction_id") or ""),
                tool_call_id=str(item.get("tool_call_id") or ""),
                tool_name=str(item.get("tool_name") or ""),
                args_hash=str(item.get("args_hash") or ""),
                target_version=item.get("target_version"),
            )
            for item in payload.get("pending_interactions") or ()
        ),
        unexecuted_tool_call_ids=tuple(str(item) for item in payload.get("unexecuted_tool_call_ids") or ()),
        config_fingerprint=str(payload.get("config_fingerprint") or ""),
        tools_fingerprint=str(payload.get("tools_fingerprint") or ""),
        instructions_fingerprint=str(payload.get("instructions_fingerprint") or ""),
        exposure_manifest=dict(exposure_manifest) if isinstance(exposure_manifest, Mapping) else None,
        policy_fingerprint=str(payload.get("policy_fingerprint") or ""),
        deadline_at=_optional_epoch(payload.get("deadline_at")),
    )


def _optional_epoch(value: Any) -> float | None:
    """旧 checkpoint 没有这一格：缺省 = 没有期限（不能替它编一个「现在 + N 秒」）。"""

    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def load_checkpoint(store: Any, turn_id: str) -> RunCheckpoint | None:
    record = store.load_checkpoint_record(turn_id)
    return None if record is None else from_record(record)


@dataclass(frozen=True)
class ResumePlan:
    transcript: tuple[Any, ...]
    replayed_results: tuple[ToolResultMessage, ...]
    unexecuted: tuple[ToolCall, ...]
    checkpoint: RunCheckpoint
    # 暂停那一批的全部调用：判定「配平了没有」要有分母，不能只看剩下的队列。
    calls: tuple[ToolCall, ...] = ()
    blocked_reasons: tuple[str, ...] = ()

    @property
    def replayed_tool_call_ids(self) -> tuple[str, ...]:
        return tuple(message.tool_call_id for message in self.replayed_results)


@dataclass(frozen=True)
class ResumeOutcome:
    executed: tuple[ToolCall, ...]
    results: tuple[Mapping[str, Any], ...]
    replayed: tuple[ToolResultMessage, ...]
    complete: bool
    blocked_reasons: tuple[str, ...] = ()
    deferred_results: tuple[tuple[ToolCall, Mapping[str, Any]], ...] = ()


def plan_resume(
    store: Any,
    checkpoint: RunCheckpoint | Mapping[str, Any],
    *,
    turn_id: str,
    tools_fingerprint: str,
    config_fingerprint: str = "",
    instructions_fingerprint: str = "",
    policy_fingerprint: str = "",
) -> ResumePlan:
    """先重放已确认结果，其余才算未执行 —— 恢复的正确性全在这一步。

    `journal 的 applied` 与 `checkpoint 的 executed` 取并集，而且 applied 说话算数：
    checkpoint 可能比 journal 旧（暂停之后已经被恢复过一次），只信快照就会二次落笔。
    """

    typed = checkpoint if isinstance(checkpoint, RunCheckpoint) else from_record(checkpoint)
    if tools_fingerprint and typed.tools_fingerprint and tools_fingerprint != typed.tools_fingerprint:
        raise AgentConflict(
            f"工具集指纹与暂停时不一致（{typed.tools_fingerprint} → {tools_fingerprint}）；"
            "拿旧批次在新工具集上续跑等于再写一次"
        )
    legacy_contract_unavailable = (
        not typed.tools_fingerprint
        and not typed.instructions_fingerprint
        and not typed.policy_fingerprint
    )
    for label, expected, captured in (
        ("配置", config_fingerprint, typed.config_fingerprint),
        ("指令", instructions_fingerprint, typed.instructions_fingerprint),
        ("知识政策", policy_fingerprint, typed.policy_fingerprint),
    ):
        # A legacy migrated batch has no comparable tool fingerprint or any of
        # the newer resume-contract fingerprints. Preserve its existing
        # compatibility path; newly written native checkpoints always capture
        # these values and must match them exactly.
        if expected and not captured and not legacy_contract_unavailable:
            raise AgentConflict(f"checkpoint 的{label}指纹为空或已变化，不能按旧快照恢复")
        if expected and captured and captured != expected:
            raise AgentConflict(f"checkpoint 的{label}指纹为空或已变化，不能按旧快照恢复")
    assembled = assemble_resume_messages(
        checkpoint=typed,
        operations=store.list_operations(turn_id=turn_id),
        interactions=store.list_interactions(turn_id),
    )
    return ResumePlan(
        transcript=assembled.transcript,
        replayed_results=assembled.terminal_results,
        unexecuted=assembled.execute_calls,
        checkpoint=typed,
        calls=assembled.calls,
        blocked_reasons=assembled.blocked_reasons,
    )


async def resume_suspended_turn(
    *,
    journal: Any,
    registry: AgentToolRegistry,
    context: AgentToolContext,
    turn_id: str,
    expected_tools_fingerprint: str | None = None,
    expected_config_fingerprint: str = "",
    expected_instructions_fingerprint: str = "",
    expected_policy_fingerprint: str = "",
) -> ResumeOutcome:
    """恢复一个暂停批次：重放 → 只跑未执行 → 报「这批配平了没有」。

    配平之前调用方**不许**向模型发请求（§5.1#4）；这里只负责把批次配平，续跑归 P09 的 harness。
    """
    record = journal.load_checkpoint_record(turn_id)
    if record is None:
        raise AgentConflict("这一回合没有 checkpoint，谈不上恢复")
    plan = plan_resume(
        journal,
        record,
        turn_id=turn_id,
        tools_fingerprint=expected_tools_fingerprint or tools_fingerprint(registry, context),
        config_fingerprint=expected_config_fingerprint,
        instructions_fingerprint=expected_instructions_fingerprint,
        policy_fingerprint=expected_policy_fingerprint,
    )
    if plan.blocked_reasons:
        return ResumeOutcome(
            executed=(),
            results=(),
            replayed=plan.replayed_results,
            complete=False,
            blocked_reasons=plan.blocked_reasons,
        )
    executed: list[ToolCall] = []
    results: list[Mapping[str, Any]] = []
    deferred_results: list[tuple[ToolCall, Mapping[str, Any]]] = []
    for call in plan.unexecuted:
        try:
            result = await run_gateway_tool(
                registry, context, name=call.name, tool_call_id=call.id, args=dict(call.arguments)
            )
        except (ToolArgsInvalid, ToolCancelled, ToolRejected) as settled:
            # 作者拒过、参数不对、已取消 —— 这些是**这一笔的结果**，不是这一回合的崩溃。
            # 让它以错误结果回到模型（模型因此能改道），比把整回合炸成 failed 更接近旧引擎的语义。
            result = {
                "content": [TextContent(text=str(settled) or type(settled).__name__)],
                "details": {"kind": settled.kind},
                "usage": None,
                "terminate": None,
                "is_error": True,
            }
        details = result.get("details") if isinstance(result, Mapping) else None
        if isinstance(details, Mapping) and details.get(SUSPEND_KEY) is not None:
            deferred_results.append((call, result))
            continue
        results.append(result)
        executed.append(call)
    paired_ids = {message.tool_call_id for message in plan.replayed_results} | {call.id for call in executed}
    blocked_reasons = [*plan.blocked_reasons]
    blocked_reasons.extend(f"tool call {call.id} was deferred again" for call, _result in deferred_results)
    return ResumeOutcome(
        executed=tuple(executed),
        results=tuple(results),
        replayed=plan.replayed_results,
        # 空批次不算配平：没有调用要配对时的 True 会让上层误发续跑请求。
        complete=bool(plan.calls) and not deferred_results and all(call.id in paired_ids for call in plan.calls),
        blocked_reasons=tuple(blocked_reasons),
        deferred_results=tuple(deferred_results),
    )
