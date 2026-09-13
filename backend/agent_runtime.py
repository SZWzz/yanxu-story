"""PydanticAI execution boundary for the StoryIDE Agent Runtime.

This module owns one detached attempt.  PydanticAI messages and events never
cross the API boundary directly: only the durable StoryIDE event DTOs and the
product assistant message are emitted from here.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
import hashlib
import json
import os
from threading import Event
import time
from typing import Any, Callable, Mapping

from pydantic_ai import Agent, CancellationToken
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    RetryPromptPart,
)
from pydantic_ai.run import AgentRunResultEvent
from pydantic_ai.models import Model
from pydantic_ai.tools import DeferredToolRequests
from pydantic_ai.usage import RunUsage, UsageLimits

from .agent_canon import AgentCanonService, register_canon_proposal_tool
from .agent_events import sanitize_payload
from .agent_models import AgentModelRunMetadata, build_agent_model, normalize_agent_exception
from .agent_policy import AgentPolicy, AgentPolicyError, normalized_arguments_hash
from .agent_tools import AgentToolRegistry, TOOL_SPECS, register_pydantic_tools
from .agent_runtime_store import AgentRuntimeStore, ClaimedAttempt, RuntimeStoreError
from .ai import get_model_settings, provider_for


ModelFactory = Callable[..., Any]
ToolRegistrar = Callable[[Any], None]


def _json_value(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list, tuple, str, int, float, bool)):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return default
        return value
    return default


def _args_value(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return dict(decoded) if isinstance(decoded, Mapping) else {}
    return {}


def _bounded_summary(value: Any, *, limit: int = 1_000) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            text = str(value)
    return text[:limit]


def _usage_dict(usage: Any) -> dict[str, int]:
    result: dict[str, int] = {}
    for field in ("requests", "tool_calls", "input_tokens", "output_tokens", "total_tokens"):
        value = getattr(usage, field, None)
        if isinstance(value, int):
            result[field] = max(0, value)
    return result


def _run_usage(run: Mapping[str, Any]) -> RunUsage:
    return RunUsage(
        requests=max(0, int(run.get("model_request_count") or 0)),
        tool_calls=max(0, int(run.get("tool_call_count") or 0)),
    )


def _error_for_policy(error: AgentPolicyError) -> dict[str, object]:
    status = "canceled" if error.code == "run_canceled" else "failed"
    return {
        "status": status,
        "code": error.code,
        "message": str(error)[:1_000],
        "retryable": False,
    }


class _PolicyModel(Model):
    """Apply logical-run request and active-time policy at the model boundary."""

    def __init__(self, inner: Model, policy: AgentPolicy) -> None:
        super().__init__(settings=inner.settings, profile=inner.profile)
        self._inner = inner
        self._policy = policy
        self._provider = inner.provider

    @property
    def system(self) -> str:
        return self._inner.system

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    async def __aenter__(self) -> "_PolicyModel":
        await self._inner.__aenter__()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool | None:
        return await self._inner.__aexit__(exc_type, exc_val, exc_tb)

    async def request(self, messages: Any, model_settings: Any, model_request_parameters: Any) -> Any:
        self._policy.before_model_request()
        return await self._inner.request(messages, model_settings, model_request_parameters)

    @asynccontextmanager
    async def request_stream(
        self,
        messages: Any,
        model_settings: Any,
        model_request_parameters: Any,
        run_context: Any = None,
    ):
        self._policy.before_model_request()
        async with self._inner.request_stream(
            messages,
            model_settings,
            model_request_parameters,
            run_context=run_context,
        ) as response:
            yield response

    async def count_tokens(self, messages: Any, model_settings: Any, model_request_parameters: Any) -> Any:
        return await self._inner.count_tokens(messages, model_settings, model_request_parameters)


@dataclass(frozen=True)
class RuntimeExecutionResult:
    status: str
    run_id: str
    attempt_id: str
    message_id: str | None = None
    approval_batch_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "run_id": self.run_id,
            "attempt_id": self.attempt_id,
            "message_id": self.message_id,
            "approval_batch_id": self.approval_batch_id,
        }


class AgentRuntime:
    """Run one persisted logical-run attempt through PydanticAI."""

    def __init__(
        self,
        *,
        runtime_store: AgentRuntimeStore,
        service: Any,
        model_factory: ModelFactory = build_agent_model,
        tool_registrar: ToolRegistrar | None = None,
        worker_id: str = "agent-runtime-local",
    ) -> None:
        self.runtime_store = runtime_store
        self.service = service
        self.model_factory = model_factory
        self.tool_registrar = tool_registrar
        self.worker_id = str(worker_id or "agent-runtime-local")[:160]
        self._cancellations: dict[str, tuple[CancellationToken, Event]] = {}
        self._cancellation_lock = asyncio.Lock()

    def cancel(self, run_id: str) -> bool:
        pair = self._cancellations.get(str(run_id))
        if pair is None:
            return False
        token, policy_event = pair
        policy_event.set()
        token.cancel()
        return True

    async def _maintain_lease(
        self,
        *,
        project_id: str,
        attempt_id: str,
        lease_token: str,
        cancellation_token: CancellationToken,
        policy_event: Event,
        stop_event: asyncio.Event,
    ) -> None:
        """Heartbeat a claimed attempt while provider I/O is in progress."""

        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                alive = self.runtime_store.heartbeat(
                    project_id=project_id,
                    attempt_id=attempt_id,
                    lease_token=lease_token,
                    lease_seconds=120,
                )
                if not alive:
                    policy_event.set()
                    cancellation_token.cancel()
                    return

    def _global_store(self) -> Any:
        agent_store = getattr(self.service, "store", None)
        return getattr(agent_store, "store", None)

    def _model_configuration(self, run: Mapping[str, Any]) -> dict[str, Any]:
        global_store = self._global_store()
        settings: dict[str, Any] = {}
        if global_store is not None:
            with suppress(Exception):
                settings = dict(get_model_settings(global_store))
        provider = str(run.get("provider") or settings.get("provider") or "offline").strip().lower()
        model = str(run.get("model") or settings.get("model") or "").strip()
        request_profile: dict[str, Any] = {
            "base_url": settings.get("base_url") or "",
            "timeout_seconds": settings.get("timeout_seconds") or 60,
            "reasoning_effort": run.get("effective_reasoning_effort") or "none",
            "profile": {},
        }
        api_key = str(os.getenv("STORYIDE_API_KEY", ""))
        if global_store is not None:
            with suppress(Exception):
                configured = provider_for(global_store, model_override=model or None)
                if provider == str(getattr(configured, "name", "") or provider).lower():
                    api_key = str(getattr(configured, "api_key", "") or api_key)
                    request_profile["base_url"] = str(
                        getattr(configured, "base_url", "") or request_profile["base_url"]
                    )
                    request_profile["timeout_seconds"] = getattr(
                        configured, "timeout_seconds", request_profile["timeout_seconds"]
                    )
                    model = model or str(getattr(configured, "model", "") or "")
        return {
            "provider": provider,
            "model": model,
            "api_key": api_key,
            "request_profile": request_profile,
        }

    @staticmethod
    def _model_settings(configuration: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
        """Translate the persisted StoryIDE effort to PydanticAI settings."""

        effort = str(run.get("effective_reasoning_effort") or "none").strip().lower()
        provider = str(configuration.get("provider") or "").strip().lower()
        model = str(configuration.get("model") or "").strip().lower().rsplit("/", 1)[-1]
        if effort == "none":
            # DeepSeek/Kimi OpenCode Go models use an extra body switch to
            # disable thinking; other OpenAI-compatible models can use the
            # unified PydanticAI boolean setting.
            if provider == "opencode-go" and (model.startswith("deepseek") or model.startswith("kimi-k2")):
                return {"extra_body": {"thinking": {"type": "disabled"}}}
            # The unified ``thinking`` setting is intentionally removed by
            # PydanticAI when the resolved model profile does not advertise
            # thinking support.  The OpenAI-compatible providers used by the
            # runtime all expose the stable ``reasoning_effort`` request field,
            # so use the adapter-specific setting to preserve an explicit
            # author choice even for an otherwise unknown model name.
            return {"openai_reasoning_effort": "none"}
        if effort == "max":
            # PydanticAI's unified ThinkingLevel intentionally stops at
            # xhigh, while the OpenAI SDK and OpenCode Go relay accept max.
            return {"openai_reasoning_effort": "max"}
        # ``openai_reasoning_effort`` is also the wire-compatible setting for
        # DeepSeek and the custom OpenAI-compatible provider adapters.  Unlike
        # the portable ``thinking`` field, it is not discarded when a custom
        # provider has no static model-profile entry.
        return {"openai_reasoning_effort": effort}

    def _build_agent(
        self,
        *,
        model: Any,
        registry: AgentToolRegistry,
    ) -> Agent[Any, Any]:
        agent = Agent(
            model,
            output_type=[str, DeferredToolRequests],
            deps_type=AgentToolRegistry,
            retries=0,
            system_prompt=(
                "You are the StoryIDE author-controlled Agent Runtime. "
                "Use only the visible StoryIDE tools, stay within the supplied project scope, "
                "and never claim that a write or model operation succeeded unless the runtime "
                "reports it. Generated directions, outlines and drafts are reviewable candidates."
            ),
        )
        register_pydantic_tools(agent)
        if getattr(self.service, "project_store", None) is not None:
            register_canon_proposal_tool(
                agent,
                service=self.service,
                runtime_store=self.runtime_store,
            )
        if self.tool_registrar is not None:
            self.tool_registrar(agent)
        return agent

    def _append(
        self,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        event_type: str,
        status: str,
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.runtime_store.append_event(
            project_id=project_id,
            run_id=run_id,
            attempt_id=attempt_id,
            event_type=event_type,
            status=status,
            payload=payload,
        )

    def _tool_requested_payload(self, part: Any) -> dict[str, Any]:
        tool_name = str(getattr(part, "tool_name", "") or "")[:160]
        args = _args_value(getattr(part, "args", {}))
        try:
            args_hash = normalized_arguments_hash(args)
        except Exception:
            args_hash = hashlib.sha256(_bounded_summary(args).encode("utf-8")).hexdigest()
        spec = TOOL_SPECS.get(tool_name)
        return {
            "tool_name": tool_name,
            "tool_call_id": str(getattr(part, "tool_call_id", "") or "")[:200],
            "args_summary": _bounded_summary(args),
            "args_hash": args_hash,
            "requires_confirmation": bool(
                spec.requires_confirmation
                if spec
                else tool_name.startswith("apply_") or tool_name.startswith("promote_")
            ),
        }

    def _tool_finished_payload(self, part: Any) -> tuple[str, dict[str, Any]]:
        tool_name = str(getattr(part, "tool_name", "") or "")[:160]
        tool_call_id = str(getattr(part, "tool_call_id", "") or "")[:200]
        content = getattr(part, "content", None)
        failed = isinstance(part, RetryPromptPart)
        payload: dict[str, Any] = {
            "tool_name": tool_name,
            "tool_call_id": tool_call_id,
            "result_summary": _bounded_summary(content),
        }
        if isinstance(content, (list, tuple, dict)):
            payload["result_count"] = len(content)
        return ("failed" if failed else "succeeded"), payload

    def _approval_preview(self, tool_name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Build a bounded server-side preview for an approval request."""

        args = {key: value for key, value in dict(arguments).items() if value is not None}
        preview: dict[str, Any] = {
            "preview_type": "tool_arguments",
            "tool_name": tool_name,
            "args_summary": _bounded_summary(args),
            "args_hash": normalized_arguments_hash(args),
            "affected": [],
            "risks": [],
        }
        project_store = getattr(self.service, "project_store", None)
        if project_store is None:
            return sanitize_payload("approval_required", {"preview": preview}).get("preview", preview)

        canon = AgentCanonService(
            store=project_store,
            runtime_store=self.runtime_store,
            notes_root=getattr(self.service, "notes_root", None) or project_store.vault_root,
        )
        if tool_name == "apply_canon_proposal":
            proposal_id = str(args.get("proposal_id") or "")
            proposal = project_store.get_proposal(proposal_id) if proposal_id else None
            if proposal is not None:
                preview.update(
                    {
                        "preview_type": "canon_proposal",
                        "proposal_id": proposal.get("id"),
                        "kind": proposal.get("kind"),
                        "source_revision": proposal.get("source_revision"),
                        "before": proposal.get("before") or {},
                        "after": proposal.get("after") or {},
                        "affected": proposal.get("affected") or {},
                        "risks": proposal.get("risks") or [],
                        "commit_message": proposal.get("commit_message") or "",
                    }
                )
        elif tool_name in {"apply_setting_candidate", "apply_draft", "promote_draft_to_chapter"}:
            candidate_id = str(args.get("candidate_id") or "")
            if candidate_id:
                with suppress(Exception):
                    candidate_preview = canon.candidate_preview(tool_name, candidate_id)
                    candidate = candidate_preview.get("candidate") or {}
                    preview.update(
                        {
                            "preview_type": "candidate",
                            "candidate_id": candidate_id,
                            "action": tool_name,
                            "candidate": candidate,
                            "affected": [{"resource_type": "candidate", "id": candidate_id, "action": tool_name}],
                            "risks": [{"code": "author_review", "message": "应用前仍需检查当前 revision 与候选状态"}],
                            "source_revision": candidate.get("revision_id") or candidate.get("source_revision"),
                        }
                    )
        return sanitize_payload("approval_required", {"preview": preview}).get("preview", preview)

    def _context(self, run: Mapping[str, Any]) -> dict[str, Any]:
        context = _json_value(run.get("context_snapshot_json"), {})
        if not isinstance(context, Mapping):
            context = {}
        result = dict(context)
        result["project_id"] = str(run.get("project_id") or result.get("project_id") or "")
        return result

    async def run_attempt(self, *, project_id: str, attempt_id: str) -> dict[str, Any]:
        claimed = self.runtime_store.claim_attempt(
            project_id=project_id,
            attempt_id=attempt_id,
            worker_id=self.worker_id,
        )
        if claimed is None:
            attempt = self.runtime_store.get_attempt(attempt_id, project_id=project_id)
            return {
                "status": str((attempt or {}).get("status") or "not_claimed"),
                "attempt_id": attempt_id,
            }
        return await self._run_claimed_attempt(project_id=project_id, claimed=claimed)

    async def _run_claimed_attempt(self, *, project_id: str, claimed: ClaimedAttempt) -> dict[str, Any]:
        attempt = claimed.attempt
        attempt_id = str(attempt["id"])
        run_id = str(attempt["run_id"])
        run = self.runtime_store.get_run(run_id, project_id=project_id) or {}
        attempt_no = int(attempt.get("attempt_no") or 1)
        policy_event = Event()
        cancellation_token = CancellationToken()
        self._cancellations[run_id] = (cancellation_token, policy_event)
        policy = AgentPolicy(
            project_id=project_id,
            session_id=str(run.get("session_id") or ""),
            run_id=run_id,
            attempt_id=attempt_id,
            active_elapsed_ms=int(run.get("active_elapsed_ms") or 0),
            cancellation=policy_event,
        )
        # The policy is a logical-run budget, not an attempt budget.  PydanticAI
        # receives the same cumulative usage below, and the application policy
        # starts from the same durable counters for tool and time gates.
        policy._request_count = max(0, int(run.get("model_request_count") or 0))
        policy._tool_call_count = max(0, int(run.get("tool_call_count") or 0))
        lease_stop = asyncio.Event()
        lease_heartbeat = asyncio.create_task(
            self._maintain_lease(
                project_id=project_id,
                attempt_id=attempt_id,
                lease_token=claimed.lease_token,
                cancellation_token=cancellation_token,
                policy_event=policy_event,
                stop_event=lease_stop,
            )
        )
        started_at = time.monotonic()
        try:
            if str(run.get("status") or "") in {"cancel_requested", "canceled"}:
                raise AgentPolicyError("run canceled", "run_canceled")
            self._append(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="run_started",
                status="running",
                payload={"attempt_no": attempt_no, "worker_id": self.worker_id},
            )
            context = self._context(run)
            self._append(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="context_ready",
                status="ready",
                payload={
                    "fingerprint": context.get("fingerprint", ""),
                    "source_count": len(context.get("sources") or []),
                    "retrieval": context.get("retrieval", {}),
                },
            )
            if int(run.get("model_request_count") or 0) >= policy.max_requests:
                raise AgentPolicyError("model request limit exceeded", "agent_limit_exceeded")

            configuration = self._model_configuration(run)
            metadata = AgentModelRunMetadata(
                project_id=project_id,
                session_id=str(run.get("session_id") or ""),
                logical_run_id=run_id,
                attempt_id=attempt_id,
                provider_session_id=f"storyide:{project_id}:{run.get('session_id')}:{attempt_id}",
            )
            model = self.model_factory(
                provider=configuration["provider"],
                model=configuration["model"],
                api_key=configuration["api_key"],
                request_profile=configuration["request_profile"],
                trusted_run_metadata=metadata,
            )
            if isinstance(model, Model):
                model = _PolicyModel(model, policy)
            self._append(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="model_started",
                status="running",
                payload={
                    "provider": configuration["provider"],
                    "model": configuration["model"],
                    "attempt_no": attempt_no,
                },
            )
            registry = AgentToolRegistry(
                service=self.service,
                context=context,
                policy=policy,
                notes_root=getattr(self.service, "notes_root", None),
                runtime_store=self.runtime_store,
            )
            agent = self._build_agent(model=model, registry=registry)
            history = self.runtime_store.decode_history(attempt.get("base_history_json"))
            deferred_results = self.runtime_store.decode_deferred_results(attempt.get("deferred_results_json"))
            user_prompt = None if attempt.get("trigger") == "approval_resume" else str(run.get("user_prompt") or "")
            usage_limits = UsageLimits(
                request_limit=policy.max_requests,
                tool_calls_limit=policy.max_tool_calls,
            )
            async with agent.run_stream_events(
                user_prompt or None,
                message_history=history or None,
                deferred_tool_results=deferred_results,
                conversation_id=str(run.get("conversation_id") or f"agent-session:{run.get('session_id')}"),
                run_id=str(attempt.get("pydantic_run_id") or attempt_id),
                deps=registry,
                model_settings=self._model_settings(configuration, run),
                usage_limits=usage_limits,
                usage=_run_usage(run),
                cancellation_token=cancellation_token,
            ) as stream:
                final_result = None
                deferred_request: DeferredToolRequests | None = None
                async for event in stream:
                    if isinstance(event, FunctionToolCallEvent):
                        payload = self._tool_requested_payload(event.part)
                        self._append(
                            project_id=project_id,
                            run_id=run_id,
                            attempt_id=attempt_id,
                            event_type="tool_requested",
                            status="requested",
                            payload=payload,
                        )
                    elif isinstance(event, FunctionToolResultEvent):
                        status, payload = self._tool_finished_payload(event.part)
                        self._append(
                            project_id=project_id,
                            run_id=run_id,
                            attempt_id=attempt_id,
                            event_type="tool_started",
                            status="running",
                            payload={
                                "tool_name": payload["tool_name"],
                                "tool_call_id": payload["tool_call_id"],
                            },
                        )
                        self._append(
                            project_id=project_id,
                            run_id=run_id,
                            attempt_id=attempt_id,
                            event_type="tool_finished",
                            status=status,
                            payload=payload,
                        )
                    elif event.__class__.__name__ == "DeferredToolRequestsEvent":
                        deferred_request = event.requests
                    elif isinstance(event, AgentRunResultEvent):
                        final_result = event.result

            if final_result is None:
                raise RuntimeStoreError("PydanticAI did not produce a complete result", "invalid_model_output", 502)
            deferred_output = final_result.output if isinstance(final_result.output, DeferredToolRequests) else None
            if deferred_output is not None and deferred_request is not None:
                if self.runtime_store.encode_deferred_requests(deferred_request) != self.runtime_store.encode_deferred_requests(deferred_output):
                    raise RuntimeStoreError(
                        "deferred tool requests did not match the terminal result",
                        "invalid_model_output",
                        502,
                    )
            # A supervisor may have recovered an expired lease while the
            # provider coroutine was still unwinding. Never let that late
            # worker publish a success, assistant message, or approval batch.
            if not self.runtime_store.attempt_lease_valid(
                project_id=project_id,
                attempt_id=attempt_id,
                lease_token=claimed.lease_token,
            ):
                self.runtime_store.recover_expired_attempts(project_id=project_id)
                current = self.runtime_store.get_attempt(attempt_id, project_id=project_id) or {}
                return RuntimeExecutionResult(
                    status=str(current.get("status") or "outcome_unknown"),
                    run_id=run_id,
                    attempt_id=attempt_id,
                ).to_dict()
            message_history = final_result.all_messages()
            usage = _usage_dict(getattr(final_result, "usage", None))
            usage["requests"] = max(
                int(run.get("model_request_count") or 0),
                int(usage.get("requests") or 0),
                policy.request_count,
            )
            usage["tool_calls"] = max(
                int(run.get("tool_call_count") or 0),
                int(usage.get("tool_calls") or 0),
                policy.tool_call_count,
            )
            active_elapsed_ms = int(run.get("active_elapsed_ms") or 0) + int((time.monotonic() - started_at) * 1000)
            if deferred_output is not None:
                previews = {
                    str(call.tool_call_id): self._approval_preview(
                        str(call.tool_name), _args_value(call.args)
                    )
                    for call in deferred_output.approvals
                }
                finalized = self.runtime_store.complete_deferred_attempt(
                    project_id=project_id,
                    run_id=run_id,
                    attempt_id=attempt_id,
                    lease_token=claimed.lease_token,
                    message_history=message_history,
                    deferred_requests=deferred_output,
                    deferred_results=deferred_results,
                    usage=usage,
                    active_elapsed_ms=active_elapsed_ms,
                    previews=previews,
                    proposal_ids={
                        tool_call_id: str(preview.get("proposal_id"))
                        for tool_call_id, preview in previews.items()
                        if preview.get("proposal_id")
                    },
                )
                return RuntimeExecutionResult(
                    status="waiting_approval",
                    run_id=run_id,
                    attempt_id=attempt_id,
                    approval_batch_id=finalized["approvals"][0]["batch_id"] if finalized["approvals"] else None,
                ).to_dict()

            self.runtime_store.complete_attempt(
                project_id=project_id,
                attempt_id=attempt_id,
                status="succeeded",
                message_history=message_history,
                deferred_results=deferred_results,
                usage=usage,
            )
            self.runtime_store.set_run_status(
                project_id=project_id,
                run_id=run_id,
                status="succeeded",
                active_elapsed_ms=active_elapsed_ms,
                model_request_count=usage.get("requests", int(run.get("model_request_count") or 0)),
                tool_call_count=usage.get("tool_calls", int(run.get("tool_call_count") or 0)),
            )
            output = str(final_result.output or "")
            message_id = None
            product_store = getattr(self.service, "store", None)
            if product_store is not None:
                message = product_store.add_message(
                    project_id=project_id,
                    session_id=str(run.get("session_id") or ""),
                    role="assistant",
                    content={
                        "type": "text",
                        "text": output,
                        "runtime": "pydanticai",
                        "run_id": run_id,
                    },
                    context_snapshot=context,
                )
                message_id = str(message.get("id") or "") or None
            self._append(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="final_message",
                status="succeeded",
                payload={
                    "message_id": message_id or "",
                    "content_summary": _bounded_summary(output),
                    "content_length": len(output),
                },
            )
            return RuntimeExecutionResult(
                status="succeeded",
                run_id=run_id,
                attempt_id=attempt_id,
                message_id=message_id,
            ).to_dict()
        except AgentPolicyError as exc:
            error = _error_for_policy(exc)
            return await self._finish_error(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                error=error,
                active_elapsed_ms=int(run.get("active_elapsed_ms") or 0) + int((time.monotonic() - started_at) * 1000),
                lease_token=claimed.lease_token,
            )
        except asyncio.CancelledError:
            error = {"status": "canceled", "code": "run_canceled", "message": "run canceled", "retryable": False}
            return await self._finish_error(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                error=error,
                active_elapsed_ms=int(run.get("active_elapsed_ms") or 0) + int((time.monotonic() - started_at) * 1000),
                lease_token=claimed.lease_token,
            )
        except Exception as exc:  # noqa: BLE001 - the durable boundary must classify every provider failure
            error = normalize_agent_exception(exc)
            return await self._finish_error(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                error=error,
                active_elapsed_ms=int(run.get("active_elapsed_ms") or 0) + int((time.monotonic() - started_at) * 1000),
                lease_token=claimed.lease_token,
            )
        finally:
            lease_stop.set()
            lease_heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await lease_heartbeat
            self._cancellations.pop(run_id, None)

    async def _finish_error(
        self,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        error: Mapping[str, Any],
        active_elapsed_ms: int,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        current = self.runtime_store.get_attempt(attempt_id, project_id=project_id) or {}
        if str(current.get("status") or "") == "outcome_unknown":
            return RuntimeExecutionResult(
                status="outcome_unknown",
                run_id=run_id,
                attempt_id=attempt_id,
            ).to_dict()
        if lease_token is not None and not self.runtime_store.attempt_lease_valid(
            project_id=project_id,
            attempt_id=attempt_id,
            lease_token=lease_token,
        ):
            self.runtime_store.recover_expired_attempts(project_id=project_id)
            current = self.runtime_store.get_attempt(attempt_id, project_id=project_id) or {}
            if str(current.get("status") or "") != "running":
                return RuntimeExecutionResult(
                    status=str(current.get("status") or "outcome_unknown"),
                    run_id=run_id,
                    attempt_id=attempt_id,
                ).to_dict()
        status = str(error.get("status") or "failed")
        attempt_status = "canceled" if status == "canceled" else "failed"
        with suppress(Exception):
            self.runtime_store.complete_attempt(
                project_id=project_id,
                attempt_id=attempt_id,
                status=attempt_status,
                error=error,
            )
        run_status = "canceled" if status == "canceled" else "failed"
        with suppress(Exception):
            self.runtime_store.set_run_status(
                project_id=project_id,
                run_id=run_id,
                status=run_status,
                error=error,
                active_elapsed_ms=active_elapsed_ms,
            )
        event_type = "run_canceled" if run_status == "canceled" else "run_failed"
        payload = {"reason": error.get("message", "run canceled")} if event_type == "run_canceled" else {
            "code": error.get("code", "provider_failed"),
            "message": error.get("message", "Agent Runtime failed"),
            "retryable": bool(error.get("retryable", False)),
        }
        with suppress(Exception):
            self._append(
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type=event_type,
                status=run_status,
                payload=payload,
            )
        return RuntimeExecutionResult(
            status=run_status,
            run_id=run_id,
            attempt_id=attempt_id,
        ).to_dict()


__all__ = ["AgentRuntime", "RuntimeExecutionResult"]
