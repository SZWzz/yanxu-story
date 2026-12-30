"""H50-11（真实执行的第一片）：把 Step 的 manifest 交给核心引擎跑，并把结果写成 run 快照。

边界（重要）：

* **模型由调用方注入**（`stream_fn`）：测试用脚本化模型，生产由宿主接真实 provider；
  本模块不挑选 provider、不读凭据、不知道 provider 是否可用——不可用就是异常，不伪造成功。
* run 快照只写**确实发生过**的事实：终态、停止原因、消息数、最终文本摘要、实送提示词摘要；
  没有"假成功"分支。
* 终态取自核心的**结构化结果**（`run_agent_loop_result` → `LoopResult`），不从"列表正常返回"
  或"最后一条消息"推断：Provider 回 ERROR 是 `failed`，取消是 `cancelled`，
  等待外部决定是 `suspended`，轮数/上下文预算用尽是 `usage_limited`。
* 材料渲染**不静默截断**：required 材料要么完整进入提示词，要么在派发前明确拒绝
  （`StepContextRefused`，零 Provider 调用）；optional 超预算时整条丢弃并留下原因。
* 任务终态与验收仍走 `step_run.complete_task` + `AcceptanceCoordinator`（H50-11 已有控制链）。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Sequence

from backend.agent_core.agent_loop import AgentLoopConfig, run_agent_loop_result
from backend.agent_core.messages import content_text
from backend.agent_core.outcome import RunStatus
from backend.agent_core.types import AgentContext, AssistantMessage, UserMessage
from yanxu_harness.context.step_context import StepContextRefused
from yanxu_harness.plans.types import PlanRefused

from ..context_builder import estimate_context_tokens

__all__ = [
    "DEFAULT_PROMPT_BYTES",
    "MaterialRender",
    "RenderedPrompt",
    "execute_step",
    "material_disposition",
    "prompt_from_manifest",
    "render_manifest_prompt",
    "run_step_with_manifest",
]


#: 与 `StepContextLimits.max_total_bytes` 的默认值一致：上游默认允许单材料 32 KiB，
#: 所以"渲染预算"不能比它更小，否则一条合法 required 材料会被这里裁掉。
DEFAULT_PROMPT_BYTES = 32 * 1024

#: 材料之间的分隔符。它的字节数必须计入预算（RR-H50-04：漏算分隔符会让
#: `byte_length > budget_bytes`，等于把上限说成兑现了却没有）。
PROMPT_SEPARATOR = "\n\n"
_SEPARATOR_BYTES = len(PROMPT_SEPARATOR.encode("utf-8"))

KEPT = "kept"
DROPPED = "dropped"

#: 材料被丢弃的机器码（写进 run 快照，供作者与验收复核）。
REASON_RENDER_BYTE_LIMIT = "render_byte_limit"
REASON_ARTIFACT_NOT_INLINED = "artifact_not_inlined"
REASON_MATERIAL_WITHOUT_CONTENT = "material_without_content"

#: 结构化终态 → run 快照状态。一一对应，不合并：
#: "取消"和"失败"、"预算用尽"和"完成"都不是同一件事实。
_RUN_STATUS: dict[RunStatus, str] = {
    RunStatus.COMPLETED: "completed",
    RunStatus.FAILED: "failed",
    RunStatus.CANCELLED: "cancelled",
    RunStatus.USAGE_LIMITED: "usage_limited",
    RunStatus.REJECTED: "rejected",
    RunStatus.SUSPENDED: "suspended",
}


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def _prompt_budget(manifest: Any, max_bytes: int | None) -> int:
    """提示词渲染预算：显式值优先，其次 manifest 自己的限制，最后是上游默认值。"""

    if max_bytes is not None:
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        return max_bytes
    limits = getattr(manifest, "limits", None)
    declared = getattr(limits, "max_total_bytes", None)
    if isinstance(declared, int) and not isinstance(declared, bool) and declared > 0:
        return declared
    return DEFAULT_PROMPT_BYTES


def _hard_ceiling(manifest: Any) -> int:
    """硬上限：manifest 声明的总量上限优先，否则用上游默认值。

    它与"请求预算"不是一回事：请求预算决定 optional 取舍，required 可以合法地比它大，
    但谁都不能超过硬上限（超过就派发前拒绝）。
    """

    limits = getattr(manifest, "limits", None)
    declared = getattr(limits, "max_total_bytes", None)
    if isinstance(declared, int) and not isinstance(declared, bool) and declared > 0:
        return declared
    return DEFAULT_PROMPT_BYTES


@dataclass(frozen=True)
class MaterialRender:
    """一条材料在这次渲染里的处置（`kept`/`dropped` + 原因 + 源摘要）。"""

    source_id: str
    required: bool
    disposition: str
    reason_code: str
    source_digest: str
    rendered_bytes: int

    def to_record(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "required": self.required,
            "disposition": self.disposition,
            "reason_code": self.reason_code,
            "source_digest": self.source_digest,
            "rendered_bytes": self.rendered_bytes,
        }


@dataclass(frozen=True)
class RenderedPrompt:
    """真正要送出去的提示词，以及"每条材料怎么处置"的可复核记录。

    `digest` 是对**实送文本**逐字节的摘要：独立重算即可核对，不依赖本模块的裁剪逻辑。
    """

    text: str
    materials: tuple[MaterialRender, ...]
    budget_bytes: int
    requested_budget_bytes: int = 0
    hard_ceiling_bytes: int = 0
    token_budget: int | None = None
    requested_token_budget: int | None = None

    @property
    def digest(self) -> str:
        return _digest(self.text)

    @property
    def byte_length(self) -> int:
        return _bytes(self.text)

    @property
    def separator_bytes(self) -> int:
        """拼接用的分隔符字节数（RR-H50-04 之前这块没算进预算）。"""

        return max(0, len(self.materials) - 1) * _SEPARATOR_BYTES if self.text else 0

    @property
    def budget_lifted_for_required(self) -> bool:
        """历史字段：required 曾被抬到实际成本。RRR-H50-04A 后不再抬高，恒为 False。"""

        return self.budget_bytes > self.requested_budget_bytes

    @property
    def estimated_tokens(self) -> int:
        """最终文本的 token 估算（与宿主 `ContextPolicy`/请求预算同一个估计器）。"""

        return estimate_context_tokens(self.text)

    def to_record(self) -> dict[str, Any]:
        return {
            "rendered_prompt_digest": self.digest,
            "rendered_prompt_bytes": self.byte_length,
            "rendered_prompt_budget_bytes": self.budget_bytes,
            "rendered_prompt_requested_budget_bytes": self.requested_budget_bytes,
            "rendered_prompt_hard_ceiling_bytes": self.hard_ceiling_bytes,
            "rendered_prompt_separator_bytes": self.separator_bytes,
            "rendered_prompt_budget_lifted_for_required": self.budget_lifted_for_required,
            "rendered_prompt_token_budget": self.token_budget,
            "rendered_prompt_estimated_tokens": self.estimated_tokens,
            "material_decisions": [item.to_record() for item in self.materials],
        }


def material_disposition(rendered: RenderedPrompt, source_id: str) -> tuple[str, str]:
    """`(disposition, reason_code)`；未知来源返回 `("", "")`（诊断/测试用）。"""

    for item in rendered.materials:
        if item.source_id == source_id:
            return item.disposition, item.reason_code
    return "", ""


def _declared_digest(item: Any, content: str | None) -> str:
    """源摘要：材料自带优先，否则从内容独立重算（成品可被第三方复核）。"""

    declared = getattr(item, "source_digest", None)
    if isinstance(declared, str) and declared.startswith("sha256:"):
        return declared
    return _digest(content or "")


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _manifest_drops(manifest: Any) -> dict[str, str]:
    """manifest 自己已经决定丢弃的材料 → 原因。

    manifest 的 decisions 是**已提交**的决定（上游 `StepContextManifest` 要求每条材料恰好一条）；
    渲染不能把它丢掉的材料又偷偷塞回提示词。
    """

    drops: dict[str, str] = {}
    for decision in getattr(manifest, "decisions", ()) or ():
        if _enum_value(getattr(decision, "disposition", "")) != DROPPED:
            continue
        material_id = str(getattr(decision, "material_id", "") or "")
        if material_id:
            drops[material_id] = str(getattr(decision, "reason_code", "") or "manifest_dropped")
    return drops


def render_manifest_prompt(
    manifest: Any,
    *,
    max_bytes: int | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    """把 manifest 的材料按确定顺序渲染成提示词；required 不截断，optional 超预算就丢弃。

    规则（R-H50-04 + RR-H50-04）：

    * **按最终确切文本计费**：每条材料的字节 + 拼接分隔符（`PROMPT_SEPARATOR`）一起算，
      返回前再核一次 `byte_length <= budget_bytes`，不靠逐条求和自证；
    * required 材料**整条保留**，不做任何字节裁剪；required（含分隔符）超过硬上限时在
      publish/Provider 之前抛 `StepContextRefused("required_material_render_total_exceeded")`；
    * required 只拿到引用、没有内联正文时同样在派发前拒绝（不能"看不见就算发过了"）：
      整条正文没有进入任何字节流，靠一条摘要无法替代；
    * optional 材料放得下就保留，放不下就**整条丢弃**并记 `render_byte_limit`；取舍时把
      分隔符开销算进它的成本，并给后面还没到的 required 留够位置；引用型/空内容的
      optional 材料记 `artifact_not_inlined` / `material_without_content`；
      manifest 已决定丢弃的材料不会因"有正文"被重新塞回提示词；
    * 每条材料的源摘要独立记录，run 快照里的 `rendered_prompt_digest` 是实送文本的摘要，
      复核方可以从源内容重算，不需要相信本函数的裁剪结果。

    请求预算与硬上限是两件事，都不许静默：

    * `max_bytes`（缺省取 manifest 自己的 `limits.max_total_bytes`）是**请求预算**，
      与 manifest 硬上限取更严格的那个：optional 按它取舍；required 整条放不下就在派发前
      拒绝（RRR-H50-04A：显式上限不能被实现改成更大的自报 budget）；
    * **硬上限**是 manifest 声明的 `limits.max_total_bytes`，没声明时用 `DEFAULT_PROMPT_BYTES`；
      required+分隔符超过这个更严格的限制就拒绝，绝不放行；
    * `budget_lifted_for_required` 保留为记录字段，但不再为 True：required 不越权。

    `max_tokens` 复用宿主自己的 token 估计器与 `ContextPolicy`（窗口 − 预留 − 安全余量 =
    `#ContextPolicy.trigger_threshold`）：optional 同时受字节与 token 两个上限约束，
    required 超过 token 上限同样在派发前拒绝。它是**渲染层**的上限；完整 payload
    （工具声明/协议信封/输出预留）仍由 `request_budget.inspect_request_budget` 在 provider
    边界守——两边用同一个估计器，不是两套口径。
    """

    if max_tokens is not None:
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens <= 0:
            raise ValueError("max_tokens must be a positive integer")
    requested_budget = _prompt_budget(manifest, max_bytes)
    hard_ceiling = _hard_ceiling(manifest)
    dropped_by_manifest = _manifest_drops(manifest)
    # (source_id, text|None, required, source_digest, drop_reason)
    entries: list[tuple[str, str | None, bool, str, str]] = []
    for item in getattr(manifest, "materials", ()) or ():
        source = str(getattr(item, "source_id", "") or "material")
        required = bool(getattr(item, "required", False))
        content = getattr(item, "content", None)
        declared_digest = _declared_digest(item, content if isinstance(content, str) else None)
        decided = dropped_by_manifest.get(str(getattr(item, "material_id", "") or ""))
        if decided is not None:
            entries.append((source, None, False, declared_digest, decided))
            continue
        if not isinstance(content, str) or not content:
            reason = (
                REASON_ARTIFACT_NOT_INLINED
                if getattr(item, "artifact_ref", None) is not None
                else REASON_MATERIAL_WITHOUT_CONTENT
            )
            if required:
                raise StepContextRefused(
                    "required_material_not_inlined",
                    f"required material {source!r} carries no inline content ({reason}); "
                    "refusing to dispatch a request that would omit it",
                    required_count=1,
                    limit=hard_ceiling,
                )
            entries.append((source, None, False, declared_digest, reason))
            continue
        entries.append((source, f"[{source}]\n{content}", required, declared_digest, ""))

    required_texts = [
        text for _source, text, required, _digest_, _reason in entries if required and text is not None
    ]
    # required 的确切成本：自身字节 + 它们之间的分隔符（RR-H50-04 之前这两项没一起算）。
    required_cost = sum(_bytes(text) for text in required_texts) + _SEPARATOR_BYTES * max(
        0, len(required_texts) - 1
    )
    # 显式上限与 manifest 硬上限取更严格的一个；required 不裁剪，也不许越权。
    budget = min(requested_budget, hard_ceiling)
    if required_cost > budget:
        raise StepContextRefused(
            "required_material_render_total_exceeded",
            f"required materials need {required_cost} bytes; the allowed budget is {budget}",
            required_count=len(required_texts),
            required_bytes=required_cost,
            limit=budget,
        )
    if max_tokens is not None:
        required_tokens = estimate_context_tokens(PROMPT_SEPARATOR.join(required_texts))
        if required_tokens > max_tokens:
            raise StepContextRefused(
                "required_material_render_token_budget_exceeded",
                f"required materials need ~{required_tokens} tokens; the token budget is {max_tokens}",
                required_count=len(required_texts),
                required_bytes=required_cost,
                limit=max_tokens,
            )

    kept_texts: list[str] = []
    decisions: list[MaterialRender] = []
    remaining_required = list(required_texts)
    for source, text, required, source_digest, drop_reason in entries:
        if text is None:
            decisions.append(MaterialRender(source, False, DROPPED, drop_reason, source_digest, 0))
            continue
        if required:
            remaining_required.pop(0)
            kept_texts.append(text)
            decisions.append(MaterialRender(source, True, KEPT, "", source_digest, _bytes(text)))
            continue
        # optional：按**最终组合**（已保留 + 本条 + 全部后置 required）计费，
        # 字节与 token 用同一个最终文本判断；不是只量本条前缀。
        final_candidate = PROMPT_SEPARATOR.join([*kept_texts, text, *remaining_required])
        fits = _bytes(final_candidate) <= budget
        if fits and max_tokens is not None:
            fits = estimate_context_tokens(final_candidate) <= max_tokens
        if fits:
            kept_texts.append(text)
            decisions.append(MaterialRender(source, False, KEPT, "", source_digest, _bytes(text)))
        else:
            decisions.append(
                MaterialRender(source, False, DROPPED, REASON_RENDER_BYTE_LIMIT, source_digest, 0)
            )
    text = PROMPT_SEPARATOR.join(kept_texts)
    rendered = RenderedPrompt(
        text=text,
        materials=tuple(decisions),
        budget_bytes=budget,
        requested_budget_bytes=requested_budget,
        hard_ceiling_bytes=hard_ceiling,
        token_budget=max_tokens,
        requested_token_budget=max_tokens,
    )
    if rendered.byte_length > rendered.budget_bytes:
        # 防御：计费出错就明确拒绝，绝不让"报的预算"低于实际字节（RR-H50-04 的教训）。
        raise StepContextRefused(
            "rendered_prompt_exceeds_budget",
            f"the rendered prompt is {rendered.byte_length} bytes; the budget is {rendered.budget_bytes}",
            limit=rendered.budget_bytes,
        )
    if max_tokens is not None and rendered.estimated_tokens > max_tokens:
        # 独立复核：最终文本（含分隔符/全部保留项）的估算必须落在 token 上限内。
        raise StepContextRefused(
            "rendered_prompt_exceeds_token_budget",
            f"the rendered prompt is ~{rendered.estimated_tokens} tokens; the budget is {max_tokens}",
            limit=max_tokens,
        )
    return rendered


def prompt_from_manifest(manifest: Any, *, max_bytes: int | None = None) -> str:
    """`render_manifest_prompt` 的文本视图（同一份渲染，不另写一套规则）。"""

    return render_manifest_prompt(manifest, max_bytes=max_bytes).text


def _pending_operations(loop_result: Any) -> tuple[str, ...]:
    """暂停/未知时仍未收尾的操作标识：写进 run 快照，验收据此拒绝放行。"""

    interaction = getattr(loop_result, "pending_interaction", None)
    if not interaction:
        return ()
    for key in ("operation_id", "call_id", "tool_call_id", "request_id", "interaction_id"):
        value = interaction.get(key) if hasattr(interaction, "get") else None
        if isinstance(value, str) and value:
            return (value,)
    kind = interaction.get("kind") if hasattr(interaction, "get") else None
    return (f"pending:{kind or 'external_decision'}",)


def _harness_state(outcome: Any, *, run_id: str, binding: Any, session_id: str) -> dict[str, Any]:
    """把宿主 `CoreHarness` 的中立结果（`CoreRunOutcome`）落成同一份 run 快照。

    生产 Plan Step 走宿主唯一的执行槽（`CoreHarness.run`），而不是在计划里另起一个裸 loop；
    这一格只做形状归一，不改变任何终态语义。
    """

    status = str(getattr(outcome, "status", "") or "")
    if status not in set(_RUN_STATUS.values()):
        # CoreRunOutcome 用 `canceled`（一个 l），run 快照沿用包的 `cancelled`。
        if status == "canceled":
            status = "cancelled"
        else:
            raise ValueError(f"unsupported harness status {status!r}")
    messages = tuple(getattr(outcome, "messages", ()) or ())
    assistants = [message for message in messages if isinstance(message, AssistantMessage)]
    last = assistants[-1] if assistants else None
    final_text = str(getattr(outcome, "output", "") or "")
    if not final_text and last is not None:
        final_text = content_text(last.content)
    detail = getattr(outcome, "detail", None)
    detail_map = dict(detail) if isinstance(detail, dict) else {}
    pending = getattr(outcome, "pending", None)
    state: dict[str, Any] = {
        "run_id": run_id,
        "namespace": binding.namespace,
        "session_id": session_id,
        "status": status,
        "stop_reason": "",
        "loop_stop": "",
        "error_code": str(detail_map.get("code") or ""),
        "detail": str(detail_map.get("message") or detail_map.get("detail") or ""),
        "message_count": len(messages),
        "event_count": 0,
        "final_text_digest": _digest(final_text),
        "final_text_chars": len(final_text),
        "unresolved_operations": _pending_operations(SimpleNamespace(pending_interaction=pending)),
        "usage": dict(getattr(outcome, "usage", {}) or {}),
    }
    if pending is not None:
        state["pending_interaction"] = dict(pending)
    # 正文与摘要一起落库：崩溃在"Run 已提交、产物/结算未写"之间时，
    # 恢复进程要能从已提交的事实重建可读产物，而不是只剩一个摘要。
    state["final_text"] = final_text
    return state


async def execute_step(
    store: Any,
    *,
    binding: Any,
    manifest: Any,
    session_id: str,
    stream_fn: Any = None,
    tools: Sequence[Any] = (),
    argument_validator: Any = None,
    should_stop_after_turn: Any = None,
    before_model_dispatch: Any = None,
    cancellation_token: Any = None,
    run_id: str | None = None,
    rendered: RenderedPrompt | None = None,
    step_runner: Any = None,
    expected_run_version: int | None = None,
) -> dict[str, Any]:
    """跑一次 Step；返回写进 run 的状态。异常向上抛，由调用方记失败（不吞）。

    `rendered` 让调用方把"已经渲染并落库的那份提示词"传进来，避免同一份 manifest 被
    渲染两次而产生两个摘要。

    `step_runner(prompt, cancellation_token)` 是**生产路径**：由 `AgentService` 构造的
    `CoreHarness` 执行（唯一执行槽，带 guard/meter/上下文）。不传时退回本模块的离线
    scripted 路径，只供单元测试与无宿主的离线验证使用。
    """

    resolved_run_id = run_id or str(getattr(binding, "run_id", "") or "")
    if not resolved_run_id:
        raise ValueError("a step run needs the binding's run id")

    rendered = rendered or render_manifest_prompt(manifest)

    if step_runner is not None:
        outcome = await step_runner(rendered.text, cancellation_token)
        state = _harness_state(
            outcome, run_id=resolved_run_id, binding=binding, session_id=session_id
        )
        state.update(rendered.to_record())
        state["run_version"] = await store.save_run(
            resolved_run_id, state, expected_version=expected_run_version
        )
        return state

    if stream_fn is None:
        raise ValueError("execute_step needs either a stream_fn or a step_runner")
    config = AgentLoopConfig(
        stream_fn=stream_fn,
        tools=list(tools),
        argument_validator=argument_validator,
        should_stop_after_turn=should_stop_after_turn,
        before_model_dispatch=before_model_dispatch,
    )

    class _Sink:
        def __init__(self) -> None:
            self.events: list[Any] = []

        async def __call__(self, event: Any) -> None:
            self.events.append(event)

    sink = _Sink()
    loop_result = await run_agent_loop_result(
        [UserMessage(content=rendered.text)],
        AgentContext(messages=[], tools=list(tools)),
        config,
        cancellation_token,
        sink,
    )

    messages = loop_result.messages
    assistants = [message for message in messages if isinstance(message, AssistantMessage)]
    last = assistants[-1] if assistants else None
    final_text = loop_result.final_text or (content_text(last.content) if last is not None else "")
    status = _RUN_STATUS.get(loop_result.status)
    if status is None:  # 新增状态必须先在这里显式落格，不许默认成"完成"
        raise ValueError(f"unsupported loop status {loop_result.status!r}")
    state: dict[str, Any] = {
        "run_id": resolved_run_id,
        "namespace": binding.namespace,
        "session_id": session_id,
        "status": status,
        "stop_reason": str(loop_result.stop_reason or ""),
        "loop_stop": str(getattr(loop_result.stop, "value", loop_result.stop)),
        "error_code": str(loop_result.error_code or ""),
        "detail": str(loop_result.detail or ""),
        "message_count": len(messages),
        "event_count": len(sink.events),
        "final_text_digest": _digest(final_text),
        "final_text_chars": len(final_text),
        "unresolved_operations": _pending_operations(loop_result),
        **rendered.to_record(),
    }
    if loop_result.pending_interaction is not None:
        state["pending_interaction"] = dict(loop_result.pending_interaction)
    state["final_text"] = final_text
    state["run_version"] = await store.save_run(
        resolved_run_id, state, expected_version=expected_run_version
    )
    return state


async def run_step_with_manifest(
    store: Any,
    *,
    assembler: Any,
    manifest_log: Any,
    binding: Any,
    session_id: str,
    stream_fn: Any = None,
    tools: Sequence[Any] = (),
    assemble_kwargs: dict[str, Any] | None = None,
    argument_validator: Any = None,
    should_stop_after_turn: Any = None,
    before_model_dispatch: Any = None,
    cancellation_token: Any = None,
    step_runner: Any = None,
    expected_run_version: int | None = None,
    expected_manifest_digest: str | None = None,
) -> tuple[Any, dict[str, Any]]:
    """组装 → 渲染（不截断）→ **先落库** → 再执行。

    顺序是这条链的核心：manifest 提交失败（或摘要非法）、required 材料放不下时，
    模型一次都不该被调用；成功时落库的 manifest 与真正送出去的提示词来自同一次渲染
    （`render_manifest_prompt`），而 run 快照记下那份提示词的逐字节摘要。
    """

    manifest = await assembler.assemble(**(assemble_kwargs or {}))
    # 恢复时若基线摘要已漂移，在 publish 和模型/工具派发之前立即拒绝。
    if expected_manifest_digest and str(manifest.digest) != str(expected_manifest_digest):
        raise PlanRefused(
            "step_context_drift",
            "resume would change the frozen step context; refusing to replay",
        )
    # 渲染在 publish 之前：放不下就明确拒绝，不留下"已提交但从未派发"的 manifest。
    rendered = render_manifest_prompt(manifest)
    manifest_log.publish(manifest)
    state = await execute_step(
        store,
        binding=binding,
        manifest=manifest,
        session_id=session_id,
        stream_fn=stream_fn,
        tools=tools,
        argument_validator=argument_validator,
        should_stop_after_turn=should_stop_after_turn,
        before_model_dispatch=before_model_dispatch,
        cancellation_token=cancellation_token,
        rendered=rendered,
        step_runner=step_runner,
        expected_run_version=expected_run_version,
    )
    return manifest, state
