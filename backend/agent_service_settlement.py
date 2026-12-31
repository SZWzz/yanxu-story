"""Settle one run and classify terminal failures without leaking private provider data."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any, Sequence

from . import agent_plot_flow as plot_flow
from .agent_core.types import AssistantMessage, StopReason
from .agent_limits import redact_secrets
from .agent_plot_prose import extract_plot_prose, is_stream_error_reply
from .agent_runtime.harness_runtime import HarnessRuntimeMismatch
from .agent_runtime.history import core_history_json
from .agent_service_projection import _annotate_context_history_policy
from .agent_service_run_state import (
    CoreRunFailed,
    _StreamPhaseState,
)
from .agent_store import AgentConflict, AgentStore
from .agent_tool_provenance import policy_fingerprint, policy_for_context
from .agent_tools import AgentLoopCircuitOpen, AgentPlanBudgetExceeded, AgentPlanPhaseViolation, AgentToolContext
from .ai import ProviderError, ProviderTimeout, ProviderUnavailable

logger = logging.getLogger("storyide.agent")


class AgentSettlementServiceMixin:
    async def _settle_run_result(
        self,
        *,
        result: Any,
        store: AgentStore,
        registry: Any,
        context: AgentToolContext,
        run_id: str,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        lease_token: str,
        project_id: str,
        state: _StreamPhaseState,
        turn: Mapping[str, Any],
        frozen_artifact_spec: dict[str, Any] | None,
        compression_restore_history: Sequence[Mapping[str, Any]] = (),
        deadline_at: float | None = None,
    ) -> None:
        """Persistence/terminal phase lifted out of `_run_turn` (step 5, 2026-10-02)."""
        if state.thinking_delta_flush_error is not None:
            raise state.thinking_delta_flush_error
        await self._flush_thinking_delta_buffer(
            state=state,
            attempt_id=attempt_id,
            lease_token=lease_token,
            project_id=project_id,
            run_id=run_id,
            session_id=session_id,
            store=store,
            turn_id=turn_id,
        )
        # core 的历史是中立 JSON；裁短按 user 边界，和旧引擎那份 adapter 互不干涉。
        # A confirmed compression checkpoint changes only the next model input. Keep its
        # verified raw source prefix in the durable transcript when this run finalizes.
        durable_messages = list(result.messages)
        if compression_restore_history:
            def role_of(message: Any) -> str:
                if isinstance(message, Mapping):
                    return str(message.get("role") or "")
                return str(getattr(message, "role", "") or "")

            durable_messages = [
                *compression_restore_history,
                *(
                    message
                    for message in durable_messages
                    if role_of(message) != "system"
                ),
            ]
        result_history_json = core_history_json(durable_messages)
        # The policy key is internal transcript metadata. The Provider adapter
        # serializes only the core role/content fields, while later turns use
        # this key to keep ordinary same-branch author continuity and to redact
        # assistant prose that crossed a viewer, chapter, or position change.
        current_policy_fingerprint = policy_fingerprint(policy_for_context(context))
        _annotate_context_history_policy(result_history_json, current_policy_fingerprint)
        pending = self._pending_with_previews(result.pending, registry=registry, context=context)
        if pending is not None:
            persisted = store.persist_deferred_interaction(
                turn_id=turn_id,
                attempt_id=attempt_id,
                pending=pending,
                result_history=result_history_json,
                required_events=[
                    {"type": item.type, "payload": item.payload}
                    for item in state.deferred_events
                ],
                usage=state.usage or None,
                worker_id=self.worker_id,
                lease_token=lease_token,
                # core 的暂停没有框架的 checkpoint 可续，恢复靠 P08#2 那份 checkpoint：
                # 同一事务里不写它，作者批准之后就只剩「谈不上的恢复」。
                checkpoint=self._core_checkpoint(
                    registry=registry,
                    context=context,
                    run_id=run_id,
                    # 期限跨进程沿用：暂停/重启/批准之后仍然按**原来那个**时刻停。
                    deadline_at=deadline_at,
                    # The resumable core checkpoint remains the model transcript;
                    # adding the restored raw prefix here would send it back to the
                    # model after an approval pause and defeat compression.
                    messages=result.messages,
                    pending=pending,
                    exposure_manifest=getattr(result, "exposure_manifest", None),
                ),
            )
            for persisted_event in persisted.get("events") or []:
                self._publish(project_id, session_id, persisted_event)
            # 父任务这一刻才真正放开执行槽；如果它等的是只读子任务，提醒驱动去领。
            if str(pending.get("kind") or "") == "child_wait":
                # 取消/完成可能发生在**父任务挂起之前**（例如作者在孩子刚登记时就取消）：
                # 那时没有可结算的 pending 行，取消只能先改孩子状态。挂起后立刻把已经终态
                # 的孩子补结算一次，否则批里那一条永远 pending，兄弟孩子跑完也唤不醒父任务。
                await self._settle_terminal_children_in_pending(
                    project_id, store, turn_id
                )
                self.schedule_child_driver(project_id)
            return
        # The harness emits the completed stream text before the
        # service finalizes the durable turn. Some result variants
        # expose it only through the stream event, so keep one source
        # of truth for the turn, event, and session summary.
        final_text = str(
            result.output
            or state.completion_payload.get("text")
            or "".join(state.assistant_text)
            or ""
        )
        if state.plot_phase == "plan":
            if (state.plot_result or {}).get("plot_event") != "plot_review_required":
                raise CoreRunFailed("plot_incomplete", "尚未生成可供确认的剧情图，已停止起草。请检查蓝图和生成进度。")
            from .agent_links import plot_link

            link = plot_link(state.plot_result["chapter_id"], graph_id=state.plot_result["graph_id"])
            final_text = f"剧情图第 {state.plot_result['revision']} 版已生成。可以调整节点、局部重推，确认后再起草正文。"
            if link:
                final_text += f" [查看剧情图]({link})"
            if result_history_json and result_history_json[-1].get("role") == "assistant":
                result_history_json[-1]["content"] = [{"type": "text", "text": final_text}]
        elif state.plot_phase in plot_flow.DRAFT_PHASES and frozen_artifact_spec:
            prose, full_chapter = extract_plot_prose(final_text)
            if full_chapter:
                frozen_artifact_spec["source_manifest"]["plot_full_chapter"] = True
            if prose != final_text:
                if not prose.strip():
                    state.assistant_text.clear()
                    raise CoreRunFailed(
                        "provider_invalid_output",
                        "模型只返回了交付说明。请回到剧情图，重新确认路线后再起草。",
                    )
                frozen_artifact_spec["source_manifest"]["plot_prose_extracted"] = True
                final_text = prose
                if result_history_json and result_history_json[-1].get("role") == "assistant":
                    last = result_history_json[-1]
                    blocks = [block for block in last["content"] if block.get("type") != "text"]
                    result_history_json[-1] = {**last, "content": [*blocks, {"type": "text", "text": prose}]}
        if not final_text.strip():
            # A tool-heavy run can otherwise fall through to a
            # successful terminal state without any author-facing
            # answer. Keep that outcome explicit and retryable
            # instead of rendering a blank completed turn.
            raise ValueError("assistant output is empty")
        if is_stream_error_reply(final_text):
            # The delta buffer holds the same error. Do not turn it into a
            # read-only recovery draft when the failed turn is settled.
            state.assistant_text.clear()
            raise CoreRunFailed(
                "provider_invalid_output",
                "模型服务只返回了错误提示，未生成正文。请回到剧情图，重新确认路线后再起草。"
                if state.plot_phase in plot_flow.DRAFT_PHASES else
                "模型服务只返回了错误提示，未生成可用的内容。请稍后重新生成。",
            )
        final_event_payload: dict[str, Any] = {"has_answer": bool(final_text)}
        assistant_event_payload: dict[str, Any] = {"text": final_text}
        verifier_id = str(context.context_snapshot.get("_custom_agent_verifier_id") or "").strip()
        if verifier_id:
            from .agent_environment import run_agent_verifiers

            forbidden_terms: list[str] = []
            try:
                book_bp = store.story_store.blueprint_service().current("book")
                book_content = book_bp.get("content") if isinstance(book_bp, Mapping) else {}
                style_profile = book_content.get("style_profile") if isinstance(book_content, Mapping) else {}
                iso_profile = book_content.get("reference_isolation") if isinstance(book_content, Mapping) else {}
                if isinstance(style_profile, Mapping):
                    raw_banned = style_profile.get("custom_banned_phrases")
                    if isinstance(raw_banned, (list, tuple)):
                        forbidden_terms.extend(str(t).strip() for t in raw_banned if str(t).strip())
                if isinstance(iso_profile, Mapping):
                    raw_nouns = iso_profile.get("forbidden_proper_nouns")
                    if isinstance(raw_nouns, (list, tuple)):
                        forbidden_terms.extend(str(t).strip() for t in raw_nouns if str(t).strip())
            except Exception:
                pass
            v_results = run_agent_verifiers(
                final_text,
                verifier_id,
                forbidden_terms=list(dict.fromkeys(forbidden_terms)),
            )
            all_passed = all(bool(vr.get("passed")) for vr in v_results)
            final_event_payload["verifier_results"] = v_results
            final_event_payload["verifiers_passed"] = all_passed
            assistant_event_payload["verifier_results"] = v_results
            assistant_event_payload["verifiers_passed"] = all_passed
            if not all_passed:
                warning_messages = [
                    f"{vr.get('label') or vr.get('id')}：{vr.get('detail') or '未通过'}"
                    for vr in v_results
                    if not vr.get("passed")
                ]
                final_event_payload["verifier_warnings"] = warning_messages
                assistant_event_payload["verifier_warnings"] = warning_messages
        if frozen_artifact_spec:
            plot_flow.verify_prose(self, context, frozen_artifact_spec, final_text)
        finalized = store.finalize_success(
            attempt_id=attempt_id,
            assistant_text=final_text,
            result_history=result_history_json,
            usage=state.usage,
            worker_id=self.worker_id,
            lease_token=lease_token,
            run_id=run_id,
            event_payload=final_event_payload,
            assistant_event_payload=assistant_event_payload,
            # The answer the author reads is the same bytes T16 may apply, so it
            # is staged in this transaction rather than derived later.
            artifact=frozen_artifact_spec,
        )
        for staged in (finalized.get("assistant_event"), finalized.get("artifact_event")):
            if staged:
                self._publish(project_id, session_id, staged)
        # finalize_success writes the session summary in the same Agent DB
        # transaction, before observers receive this terminal event.
        self._publish(project_id, session_id, finalized["event"])

    async def _settle_canceled_run(
        self,
        *,
        state: _StreamPhaseState,
        store: AgentStore,
        run_id: str,
        attempt_id: str,
        lease_token: str,
        project_id: str,
        session_id: str,
        turn_id: str,
        frozen_artifact_spec: dict[str, Any] | None,
        recovery_source_snapshot: dict[str, Any],
    ) -> None:
        from .agent_service import MAX_ASSISTANT_OUTPUT_CHARS, _incomplete_artifact_spec

        """Canceled terminal phase lifted out of `_run_turn` (step 5, 2026-10-02)."""
        await self._flush_thinking_delta_buffer(state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)
        await self._flush_assistant_delta_buffer(state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)
        partial_text = "".join(state.assistant_text)
        result_history = (
            core_history_json(list(state.result_history))
            if state.result_history
            else None
        )
        try:
            finalized = store.finalize_terminal(
                attempt_id=attempt_id,
                status="canceled",
                error_code="canceled",
                error_message="已取消",
                assistant_text="",
                worker_id=self.worker_id,
                lease_token=lease_token,
                usage=state.usage or None,
                run_id=run_id,
                event_type="run_canceled",
                payload={"message": "已取消"},
                result_history=result_history,
                checkpoint=state.continuation_checkpoint,
                incomplete_artifact=(
                    _incomplete_artifact_spec(
                        frozen_artifact_spec,
                        content=partial_text[:MAX_ASSISTANT_OUTPUT_CHARS],
                        failure_code="canceled",
                        source_snapshot=recovery_source_snapshot,
                    )
                    if partial_text.strip() and frozen_artifact_spec is not None
                    else None
                ),
            )
            self._publish(project_id, session_id, finalized["event"])
            if finalized.get("artifact_event"):
                self._publish(project_id, session_id, finalized["artifact_event"])
        except AgentConflict:
            pass

    async def _settle_failed_run(
        self,
        exc: Exception,
        *,
        state: _StreamPhaseState,
        store: AgentStore,
        run_id: str,
        attempt_id: str,
        lease_token: str,
        project_id: str,
        session_id: str,
        turn_id: str,
        provider: str,
        model: str,
        frozen_artifact_spec: dict[str, Any] | None,
        recovery_source_snapshot: dict[str, Any],
    ) -> None:
        from .agent_service import MAX_ASSISTANT_OUTPUT_CHARS, _incomplete_artifact_spec

        """Failure terminal phase lifted out of `_run_turn` (step 5, 2026-10-02)."""
        if isinstance(exc, AgentConflict) and not store.is_attempt_lease_valid(
            attempt_id, worker_id=self.worker_id, lease_token=lease_token
        ):
            logger.warning(
                "StoryIDE agent run lost lease before settle attempt_id=%s turn_id=%s worker_id=%s",
                attempt_id,
                turn_id,
                self.worker_id,
            )
            return
        await self._flush_thinking_delta_buffer(state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)
        await self._flush_assistant_delta_buffer(state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)
        code, message = self._safe_failure_with_context(
            exc,
            provider=provider,
            model=model,
        )
        if code == "agent_failed":
            try:
                failed_tool_events = [
                    event
                    for event in store.list_events(session_id, limit=500)
                    if event.get("turn_id") == turn_id
                    and event.get("event_type") == "tool_finished"
                    and event.get("status") == "failed"
                ]
            except Exception:
                failed_tool_events = []
            if failed_tool_events:
                code, message = self._safe_failure_with_tool_event(exc, failed_tool_events[-1])
        partial_text = "".join(state.assistant_text)
        # Deterministic stream adapters and some provider result variants expose
        # terminal text on the final AssistantMessage without emitting deltas.
        # Preserve only a LENGTH-stopped final answer in that case; older
        # assistant turns from the checkpoint are not a partial current answer.
        if not partial_text.strip() and code == "output_incomplete":
            for terminal_message in reversed(state.result_history):
                if not isinstance(terminal_message, AssistantMessage) or terminal_message.stop_reason != StopReason.LENGTH:
                    continue
                partial_text = "".join(
                    str(getattr(block, "text", ""))
                    for block in terminal_message.content
                    if getattr(block, "type", None) == "text"
                )
                break
        has_partial_text = bool(partial_text.strip())
        result_history = (
            core_history_json(list(state.result_history))
            if state.result_history
            else None
        )
        degraded_codes = {
            "usage_limit_exceeded",
            "agent_loop_circuit_open",
            "agent_plan_budget_exhausted",
            "agent_plan_phase_violation",
        }
        if code in degraded_codes and has_partial_text:
            message = f"{message} 已将已显示正文保存为只读恢复候选，可查看或复制。"
        terminal_status = "outcome_unknown" if code == "outcome_unknown" else "failed"
        # A failed plot draft returns to review. Only a fresh confirmation
        # authorizes another generation from that route.
        needs_confirmation = code == "provider_invalid_output" and state.plot_phase in plot_flow.DRAFT_PHASES
        logger.exception(
            "StoryIDE agent run failed code=%s exception_type=%s",
            code,
            type(exc).__name__,
        )
        try:
            finalized = store.finalize_terminal(
                attempt_id=attempt_id,
                status=terminal_status,
                error_code=code,
                error_message=message,
                worker_id=self.worker_id,
                lease_token=lease_token,
                usage=state.usage or None,
                run_id=run_id,
                assistant_text="",
                event_type=("run_outcome_unknown" if terminal_status == "outcome_unknown" else "run_failed"),
                payload={
                    "code": code,
                    "message": message,
                    "retryable": (
                        False
                        if terminal_status == "outcome_unknown" or needs_confirmation
                        else code not in {"invalid_model_output", "agent_state_conflict"}
                    ),
                    "partial_text": partial_text[:MAX_ASSISTANT_OUTPUT_CHARS] if has_partial_text else None,
                    "degraded": code in degraded_codes,
                },
                result_history=result_history,
                checkpoint=state.continuation_checkpoint,
                # Persist only author-visible text. Every unsuccessful partial run
                # stays separate from the completed-answer column and is read-only.
                incomplete_artifact=(
                    _incomplete_artifact_spec(
                        frozen_artifact_spec,
                        content=partial_text[:MAX_ASSISTANT_OUTPUT_CHARS],
                        failure_code=code,
                        source_snapshot=recovery_source_snapshot,
                    )
                    if has_partial_text and frozen_artifact_spec is not None
                    else None
                ),
            )
            self._publish(project_id, session_id, finalized["event"])
            if finalized.get("artifact_event"):
                self._publish(project_id, session_id, finalized["artifact_event"])
        except AgentConflict:
            pass

    @staticmethod
    def _safe_failure(exc: Exception) -> tuple[str, str]:
        """分类完之后**再红一遍**：这条路上的文本会进 durable 事件、时间线、浏览器。

        适配器那一侧已经红过一次（`provider._safe`），这里不是信不过它，而是这句话还有别的来源：
        `AgentEngineBlocked.detail`、工具事件带回来的正文、以及以后任何把 provider 正文塞进
        message 的写法。宿主是把它写进持久日志的那一层，所以自己必须有一道。
        """
        code, message = AgentSettlementServiceMixin._classify_failure(exc)
        return code, redact_secrets(message)

    @staticmethod
    def _classify_failure(exc: Exception) -> tuple[str, str]:
        if isinstance(exc, CoreRunFailed):
            # 引擎已经报出它是哪一种失败：代码原样落库，别再往下落到
            # 「没有正文 ⇒ invalid_model_output」那条兜底 —— 那会把可重试的
            # provider 故障说成「模型说胡话」。
            return exc.code, exc.message or "模型服务失败，请稍后重试。"
        if isinstance(exc, AgentLoopCircuitOpen):
            return exc.code, exc.message
        if isinstance(exc, (AgentPlanBudgetExceeded, AgentPlanPhaseViolation)):
            return exc.code, exc.message
        # 到了 wire 那一格，代码由适配器给（`provider.classify_http_failure`）；但「请求还没
        # 发出去就被配置挡住」这一格只有服务层看得见：`ai.resolve_agent_endpoint` 抛的是宿主
        # 自己的 `ProviderUnavailable`/`ProviderTimeout`/`ProviderError`，不是任何引擎的类型。
        if isinstance(exc, ProviderTimeout):
            return "provider_timeout", "模型服务超时，请稍后重试。"
        if isinstance(exc, ProviderUnavailable):
            return "provider_unavailable", str(exc) or "模型服务不可用。"
        if isinstance(exc, ProviderError):
            return exc.code, str(exc) or "模型服务失败。"
        if "approval_stale" in str(exc).lower() or "reapproval" in str(exc).lower() or "approved preview is stale" in str(exc).lower():
            return "approval_stale", "审批预览已过期，目标内容发生变化，请重新审批。"
        if isinstance(exc, ValueError) and "output" in str(exc).lower():
            return "invalid_model_output", "模型返回格式无效，未生成可确认的回答。"
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return "provider_unavailable", "模型服务连接失败，请检查模型配置。"
        if isinstance(exc, AgentConflict):
            # Durable-state/checkpoint conflicts are local control-flow failures,
            # not upstream HTTP 409 responses from the model provider.
            return (
                "agent_state_conflict",
                "任务恢复或执行时发现记录冲突：" + redact_secrets(str(exc))[:600],
            )
        if isinstance(exc, HarnessRuntimeMismatch):
            # 2026-11-24 harness 连接层审计 P1：这是**部署错误**，不是「模型说胡话」。
            # 诊断消息写了装了什么、要求什么、缺哪项、怎么修 —— 原样落库，
            # 否则作者在时间线上只看到「Agent 运行失败」，无从定位。
            return "harness_runtime_mismatch", str(exc)
        return "agent_failed", "Agent 运行失败，未生成可确认的回答。"

    @staticmethod
    def _safe_failure_with_context(
        exc: Exception,
        *,
        provider: str = "",
        model: str = "",
    ) -> tuple[str, str]:
        """Add bounded provider diagnostics without echoing provider payloads.

        Provider SDK exceptions may contain the request body, response body, or
        authorization headers.  The public Agent error needs enough identity
        for the author to diagnose a bad model/key, but it must never render
        those raw values in the timeline or browser.
        """

        code, message = AgentSettlementServiceMixin._safe_failure(exc)
        if isinstance(exc, AgentConflict):
            return code, message
        safe_parts: list[str] = []

        def safe_identifier(value: Any) -> str:
            text = str(value or "").strip()
            if not text or len(text) > 160 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*", text):
                return ""
            return text

        provider_value = safe_identifier(provider)
        model_value = safe_identifier(model or getattr(exc, "model_name", ""))
        if provider_value:
            safe_parts.append(f"provider={provider_value}")
        if model_value:
            safe_parts.append(f"model={model_value}")

        status_code = getattr(exc, "status_code", None)
        if isinstance(status_code, int) and 100 <= status_code <= 599:
            safe_parts.append(f"HTTP {status_code}")

        request_id = safe_identifier(getattr(exc, "request_id", ""))
        headers = getattr(exc, "headers", None)
        if not request_id and isinstance(headers, Mapping):
            for header_name in (
                "x-request-id",
                "request-id",
                "openai-request-id",
                "cf-ray",
                "trace-id",
            ):
                request_id = safe_identifier(
                    next(
                        (
                            value
                            for key, value in headers.items()
                            if str(key).strip().lower() == header_name
                        ),
                        "",
                    )
                )
                if request_id:
                    break
        if request_id:
            safe_parts.append(f"request_id={request_id}")

        if not safe_parts:
            return code, message
        # 红只在 `_safe_failure` 那一处做，这里不再叠第二层：叠了之后「撤掉宿主那道红」的变异
        # 会被这一层盖住（实测存活过一次）。诊断各位都过 `safe_identifier`（字符集 + 160 上限），
        # 真要漏也只漏provider 给的 request id 这种非凭据串。
        return code, f"{message}（诊断：{'；'.join(safe_parts)}）"

    @staticmethod
    def _safe_failure_with_tool_event(
        exc: Exception,
        event: Mapping[str, Any] | None,
    ) -> tuple[str, str]:
        """Preserve the last bounded tool diagnosis when the model loop ends generically.

        PydanticAI can finish a run with ``UnexpectedModelBehavior`` after a
        terminal tool failure has already been emitted. The generic exception
        then hides the actionable domain error. Only the server-projected
        ``tool_finished`` event is considered here; provider response bodies,
        request headers, and raw model payloads are never copied into the
        public failure.
        """

        code, message = AgentSettlementServiceMixin._safe_failure(exc)
        if code not in {"agent_failed", "invalid_model_output"} or not isinstance(event, Mapping):
            return code, message
        if str(event.get("event_type") or "") != "tool_finished" or str(event.get("status") or "") != "failed":
            return code, message
        payload = event.get("payload")
        if not isinstance(payload, Mapping):
            return code, message
        tool_name = str(payload.get("tool_name") or "").strip()
        if not tool_name or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", tool_name):
            return code, message
        error = payload.get("error")
        if isinstance(error, Mapping):
            error = error.get("message") or error.get("code")
        safe_error = re.sub(r"\s+", " ", str(error or "").strip())
        # 这里原来自带一条只认 `api_key|authorization|token|secret` 的正则 —— 同一个目的两份实现，
        # 而那份漏了 `sk-…` 这类前缀形状。换成共用那一条（覆盖更宽，也不再有两处要各改一遍）。
        safe_error = redact_secrets(safe_error)[:320]
        if not safe_error:
            return code, message
        return "agent_tool_failed", f"Agent 工具 {tool_name} 执行失败：{safe_error}"
