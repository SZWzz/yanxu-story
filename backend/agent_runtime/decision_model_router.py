"""Bounded System One decision routing for safe Agent read workflows."""

from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass, replace
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..agent_tool_routing import ROUTING_PROFILES, _present_object_domains
from ..context_builder import estimate_context_tokens
from ..provider_openai import CLIENT_IDENTITY_HEADERS
from ..semantic_routing_settings import SEMANTIC_ROUTING_PROVIDERS
from .tool_semantic_router import SemanticRouteOutcome

# AC35：通用预算/缓存/候选校验用包内实现；四模式、Jev wire 请求、严格解析、
# 置信度阈值与既有 fallback_reason 留宿主。差异与归属见
# `docs/implementation/agent-harness-decision-wiring.md`。
from yanxu_harness.decisions import (
    DecisionBudget,
    DecisionCache,
    DecisionCandidate,
    DecisionKind,
    DecisionRequest,
    DecisionStatus,
    ModelDecisionRouter,
)

MAX_RESPONSE_BYTES = 64 * 1024
MAX_REQUEST_BYTES = 64 * 1024
MAX_QUERY_CHARS = 8_193
MAX_PROFILE_QUESTIONS = 64
MAX_SELECTED_INTENTS = 8
MIN_CONFIDENCE = 0.65
MIN_MARGIN = 0.15
_PHASES = frozenset({"read", "propose", "generate", "apply"})
_PROFILE_CHOICES = {
    "requested": "作者当前消息明确要求此工作流。",
    "not_requested": "作者当前消息明确没有要求此工作流。",
    "uncertain": "当前消息信息不足、含糊或被截断，无法可靠判断。",
}
#: 工作流目录版本。进缓存 key，也是包内 `DecisionRequest.policy_version`。
DECISION_CATALOG_VERSION = "workflow-profiles-v1"
#: 跨回合缓存的有效期。到期即当未命中，避免长期用一个旧决定。
DECISION_CACHE_TTL_SECONDS = 900.0
#: 包内字符预算相对宿主 64 KiB 字节门的**显式余量**。包内量的是
#: `canonical_json(payload)` 的字符数，宿主量的是 Jev 请求体的字节数；
#: `chars <= bytes`，两种形状每个候选最多差一个固定元数据块，因此给
#: 每问 256 字符余量就足以保证包内预算**永不比**宿主字节门更早触发。
_PACKAGE_INPUT_CHAR_HEADROOM = MAX_PROFILE_QUESTIONS * 256
#: 宿主 outcome 里哪些状态算「稳定事实」，值得跨回合复用。失败、超时、取消
#: 都不在内；两者与包内 `_cacheable`（ok/absent）逐一对应，因此两份 key
#: 空间的条目同生同灭，包内条目不可能盖住一个缺失的宿主条目。
_CACHEABLE_HOST_STATUSES = frozenset({"ready", "partial", "uncertain", "none"})


@dataclass(frozen=True)
class _InvalidResponse:
    reason: str


class _HostDecisionStop(Exception):
    """宿主侧终结结果：包内只负责原样把它还回来，不得重新推导。

    严格解析错误、超时、供应商失败都有宿主自己的状态与 `fallback_reason`，
    包内不该把它们降级成同一个字符串。
    """

    def __init__(self, outcome: SemanticRouteOutcome) -> None:
        super().__init__(outcome.fallback_reason or "host decision stop")
        self.outcome = outcome


@dataclass(frozen=True)
class _Pending:
    """一次 `route()` 的宿主侧输入；`_model_call` 只读它。"""

    text: str
    input_truncated: bool
    phase: str
    profiles: tuple[Any, ...]
    trace: Mapping[str, Any]
    cancellation_token: Any


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object key")
        value[key] = item
    return value


def _encode_json(body: Mapping[str, Any]) -> bytes:
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _unit_interval_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) and 0 <= number <= 1 else None


def _bound_author_text(value: Any) -> tuple[str, bool]:
    text = str(value or "").strip()
    if len(text) <= MAX_QUERY_CHARS:
        return text, False
    marker = "\n[中间内容已省略]\n"
    available = MAX_QUERY_CHARS - len(marker)
    head_size = available // 2
    tail_size = available - head_size
    return f"{text[:head_size]}{marker}{text[-tail_size:]}", True


def _trace_outcome(
    outcome: SemanticRouteOutcome,
    base: Mapping[str, Any],
    **updates: Any,
) -> SemanticRouteOutcome:
    return replace(outcome, trace={**base, **outcome.trace, **updates})


def _cancelled(token: Any) -> bool:
    if token is None:
        return False
    value = getattr(token, "cancelled", False)
    if callable(value):
        value = value()
    if value:
        return True
    checker = getattr(token, "is_cancelled", None)
    return bool(checker()) if callable(checker) else False


async def _wait_for_cancellation(token: Any) -> None:
    waiter = getattr(token, "wait_cancelled", None)
    if callable(waiter):
        await waiter()
        return
    while not _cancelled(token):
        await asyncio.sleep(0.01)


def _prefilter_profiles_for_budget(
    profiles: tuple[Any, ...],
    *,
    domains: set[str],
    phase: str,
    max_questions: int,
) -> tuple[tuple[Any, ...], bool]:
    """Deterministically trim oversized catalogs only when domain clues exist.

    Catalogs without object-domain clues keep the strict `catalog_budget_exceeded`
    failure path so misconfigured/synthetic over-budget catalogs are not guessed.
    """

    if len(profiles) <= max_questions:
        return profiles, False
    if not domains:
        return profiles, False
    domain_keys = set(domains)
    ranked = sorted(
        profiles,
        key=lambda row: (
            0 if set(getattr(row, "object_domains", ()) or ()) & domain_keys else 1,
            0 if getattr(row, "phase", "") == phase else 1,
            int(getattr(row, "context_priority", 50)),
            str(getattr(row, "id", "")),
        ),
    )
    selected = tuple(sorted(ranked[:max_questions], key=lambda row: str(getattr(row, "id", ""))))
    return selected, True


class DecisionModelSemanticRouter:
    """Ask Jev to choose among catalogued workflow profiles across all phases.

    Covers ``read``, ``generate``, ``propose``, and ``apply`` task profiles;
    authorization always remains enforced by the execution gateway.
    """

    respects_semantic_priority = True

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        api_key: str,
        timeout_seconds: float,
        project_id: str = "",
        cache: DecisionCache | None = None,
    ) -> None:
        if provider not in SEMANTIC_ROUTING_PROVIDERS:
            raise ValueError("unsupported semantic routing provider")
        if not str(model or "").strip() or len(str(model)) > 256:
            raise ValueError("semantic routing model must contain 1 to 256 characters")
        if not str(api_key or "").strip():
            raise ValueError("semantic routing API key is required")
        if not math.isfinite(float(timeout_seconds)) or not 1 <= float(timeout_seconds) <= 30:
            raise ValueError("semantic routing timeout must be between 1 and 30 seconds")
        self.provider = provider
        self.model = str(model).strip()
        self.api_key = str(api_key).strip()
        self.timeout_seconds = float(timeout_seconds)
        self.base_url = SEMANTIC_ROUTING_PROVIDERS[provider]["base_url"].rstrip("/")
        self.project_id = str(project_id or "")
        # 跨回合缓存：router 每个作者回合新建，所以只有**注入**的 cache 才能跨回合。
        self.cache = (
            cache if cache is not None
            else DecisionCache(ttl_seconds=DECISION_CACHE_TTL_SECONDS)
        )
        # AC35：生产路径由包内 router 承担预算/候选校验/编排。宿主仍负责四模式政策、
        # Jev wire 请求、严格解析、置信度阈值与逐条 fallback_reason。
        self.decision_router = ModelDecisionRouter(
            self._model_call,
            budget=DecisionBudget(
                # 一个新作者回合只够一次；发现/审批恢复不追加请求。
                max_calls_per_run=1,
                max_seconds=self.timeout_seconds,
                max_input_chars=MAX_REQUEST_BYTES + _PACKAGE_INPUT_CHAR_HEADROOM,
                max_output_chars=MAX_RESPONSE_BYTES,
            ),
            # router 私有：生产缓存是 `self.cache`（存宿主的可审计 outcome，
            # key 带 layer=host-outcome），两者 key 空间不重合。
            cache=DecisionCache(ttl_seconds=DECISION_CACHE_TTL_SECONDS),
            decision_version=self.revision,
            policy_version=DECISION_CATALOG_VERSION,
        )
        self._pending: _Pending | None = None
        self._host_outcome: SemanticRouteOutcome | None = None
        self._stop: SemanticRouteOutcome | None = None
        self._dispatch_trace: dict[str, Any] = {}
        self._dispatch_state: tuple[bool, str] = (False, "not_called")
        self._budget_guard: Any = None

    def bind_budget_guard(self, guard: Any) -> None:
        """把这一次派发挂到根 typed 账上（AC32）；不设置时行为与旧版一致。"""

        self._budget_guard = guard

    @property
    def revision(self) -> str:
        return f"{self.provider}:{self.model}"[:240]

    async def route(
        self,
        author_text: str,
        *,
        author_phase: str,
        cancellation_token: Any = None,
    ) -> SemanticRouteOutcome:
        phase = str(author_phase or "read")
        if phase not in _PHASES:
            return SemanticRouteOutcome(
                "invalid_input", backend_revision=self.revision,
                fallback_reason="semantic_phase_invalid",
                trace={"author_phase": phase[:20], "result_source": "not_called"},
            )
        text, input_truncated = _bound_author_text(author_text)
        if not text:
            return SemanticRouteOutcome(
                "invalid_input", backend_revision=self.revision, fallback_reason="empty_author_query",
                trace={
                    "author_phase": phase,
                    "input_truncated": input_truncated,
                    "result_source": "not_called",
                },
            )
        domains = _present_object_domains(text.casefold())
        all_profiles = tuple(sorted(ROUTING_PROFILES, key=lambda row: row.id))
        profiles, candidates_truncated = _prefilter_profiles_for_budget(
            all_profiles,
            domains=domains,
            phase=phase,
            max_questions=MAX_PROFILE_QUESTIONS,
        )
        profile_ids = [profile.id for profile in profiles]
        trace = {
            "author_phase": phase,
            "object_domains": sorted(domains),
            "catalog_version": DECISION_CATALOG_VERSION,
            "candidate_count": len(profiles),
            "candidate_profile_ids": profile_ids,
            "candidates_truncated": candidates_truncated,
            "question_count": len(profiles),
            "input_truncated": input_truncated,
            "multi_intent_questions": True,
            "request_sent": False,
            "result_source": "not_called",
        }
        if len(profiles) > MAX_PROFILE_QUESTIONS:
            return _trace_outcome(SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="catalog_budget_exceeded",
            ), trace)
        if not profiles or len(profile_ids) != len(set(profile_ids)):
            return _trace_outcome(SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_catalog_invalid",
            ), trace)
        if _cancelled(cancellation_token):
            raise asyncio.CancelledError
        request = self._decision_request(text, phase, profiles, input_truncated)
        key = self._cache_key(request, phase)
        # 取消判定在缓存之前：缓存只说明模型先前说了什么，不代表这一回合还能用。
        cached = self.cache.get(key)
        if cached is not None:
            return replace(
                cached,
                trace={**cached.trace, "request_sent": False, "result_source": "cache"},
            )
        self._pending = _Pending(
            text=text,
            input_truncated=input_truncated,
            phase=phase,
            profiles=profiles,
            trace=trace,
            cancellation_token=cancellation_token,
        )
        self._host_outcome = None
        self._stop = None
        self._dispatch_trace = {}
        self._dispatch_state = (False, "not_called")
        try:
            outcomes = await self.decision_router.route_many(
                (request,), cancellation=cancellation_token,
            )
        finally:
            self._pending = None
        return self._map_package_outcome(outcomes[0], key, trace)

    # -- 包内 router 的宿主侧适配 -----------------------------------------

    @staticmethod
    def _instruction(profile: Any) -> str:
        """一问工作流的指令文本。宿主拥有它，包内只当候选描述携带。"""

        return (
            f"判断作者当前消息是否明确请求“{profile.title}”这一项独立工作流。"
            f"工作流目录版本 v1；任务描述：{profile.description}"
            f"服务端阶段：{profile.phase}；效果标签：{', '.join(profile.effect_tags)}。"
            "只依据当前消息，不把引用、历史叙述或假设中的操作当作当前指令；"
            "不得从任务分类推断权限、作者批准或执行结果。"
        )

    def _decision_request(
        self, text: str, phase: str, profiles: tuple[Any, ...], input_truncated: bool,
    ) -> DecisionRequest:
        """把目录交给包内 router 的通用形状：只有 id/版本/描述，没有正文/凭据/权限。

        `input_truncated` 必须进 `DecisionRequest.truncated`：截断后的 `task` 可能与
        另一个完整输入逐字相同，那是两个不同的输入，不能共用缓存条目。
        """

        return DecisionRequest(
            task=text,
            candidates=tuple(
                DecisionCandidate(
                    candidate_id=profile.id,
                    kind=DecisionKind.TOOL,
                    description=self._instruction(profile),
                    version=DECISION_CATALOG_VERSION,
                )
                for profile in profiles
            ),
            kind=DecisionKind.TOOL,
            max_suggestions=MAX_SELECTED_INTENTS,
            scope=f"{self.project_id}::{phase}",
            policy_version=DECISION_CATALOG_VERSION,
            truncated=bool(input_truncated),
        )

    def _cache_key(self, request: DecisionRequest, phase: str) -> str:
        """缓存作用域：项目、阶段、provider/model、目录版本、政策版本都在 key 里。

        `key_for` 已绑定 task/scope/policy_version/decision_version/candidates
        （含版本）/truncated；`scope` 带项目+阶段，`decision_version` 是 provider:model，
        这里再显式带一遍供审阅，并用 `layer` 与包内 key 空间分开。
        """

        return DecisionCache.key_for(
            request,
            decision_version=self.revision,
            extra={
                "layer": "host-outcome",
                "project": self.project_id,
                "phase": phase,
                "provider": self.provider,
                "model": self.model,
                "catalog_version": DECISION_CATALOG_VERSION,
            },
        )

    async def _model_call(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        """包内 router 的模型调用：宿主在这里发 Jev 请求并做严格解析。"""

        pending = self._pending
        if pending is None:
            raise RuntimeError("decision dispatch without a prepared author query")
        requests = payload.get("requests")
        candidates = (
            list(requests[0].get("candidates") or ())
            if isinstance(requests, (list, tuple)) and requests and isinstance(requests[0], Mapping)
            else []
        )
        expected = [profile.id for profile in pending.profiles]
        offered = [str(candidate.get("id")) for candidate in candidates if isinstance(candidate, Mapping)]
        if offered != expected:
            self._stop = _trace_outcome(SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_catalog_invalid",
            ), pending.trace, request_sent=False, result_source="not_called")
            raise _HostDecisionStop(self._stop)
        questions = {
            expected[index]: {
                "type": "choice",
                "instructions": str(candidate.get("description") or ""),
                "criteria": dict(_PROFILE_CHOICES),
            }
            for index, candidate in enumerate(candidates)
        }
        body = {
            "model": self.model,
            "state": pending.text,
            "questions": questions,
        }
        encoded_body = _encode_json(body)
        serialized_body = encoded_body.decode("utf-8")
        self._dispatch_trace = {
            "request_bytes": len(encoded_body),
            "request_characters": len(serialized_body),
            "estimated_input_tokens": estimate_context_tokens(serialized_body),
            "question_count": len(questions),
        }
        if len(encoded_body) > MAX_REQUEST_BYTES:
            self._stop = _trace_outcome(SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_request_too_large",
            ), pending.trace, request_sent=False, result_source="not_called")
            raise _HostDecisionStop(self._stop)
        outcome, request_sent, result_source = await self._dispatch_and_parse(
            body, pending.profiles,
            input_truncated=pending.input_truncated,
            cancellation_token=pending.cancellation_token,
        )
        self._host_outcome = outcome
        self._dispatch_state = (request_sent, result_source)
        if outcome.status in {"invalid_input", "invalid_output", "timeout", "failed"}:
            self._stop = outcome
            raise _HostDecisionStop(outcome)
        return {
            "suggestions": [
                {
                    "candidate_id": profile_id,
                    "kind": "tool",
                    "rank": index,
                    "score": score,
                }
                for index, (profile_id, score) in enumerate(outcome.scores)
            ]
        }

    async def _dispatch_and_parse(
        self,
        body: Mapping[str, Any],
        profiles: tuple[Any, ...],
        *,
        input_truncated: bool,
        cancellation_token: Any,
    ) -> tuple[SemanticRouteOutcome, bool, str]:
        guard = self._budget_guard
        if guard is None:
            return await self._dispatch_and_parse_unmetered(
                body, profiles,
                input_truncated=input_truncated,
                cancellation_token=cancellation_token,
            )
        reservation = await guard.reserve()
        if reservation is None:
            return (
                SemanticRouteOutcome(
                    "failed", backend_revision=self.revision,
                    fallback_reason="decision_budget_exhausted",
                ),
                False,
                "not_called",
            )
        try:
            outcome, request_sent, result_source = await self._dispatch_and_parse_unmetered(
                body, profiles,
                input_truncated=input_truncated,
                cancellation_token=cancellation_token,
            )
        except BaseException:
            # 请求可能已经离开本机：保守按未知占用，绝不退款。
            await guard.settle(reservation, unknown=True)
            raise
        if not request_sent:
            await guard.release(reservation, note="decision request never left the host")
        else:
            await guard.settle(reservation, unknown=outcome.status == "timeout")
        return outcome, request_sent, result_source

    async def _dispatch_and_parse_unmetered(
        self,
        body: Mapping[str, Any],
        profiles: tuple[Any, ...],
        *,
        input_truncated: bool,
        cancellation_token: Any,
    ) -> tuple[SemanticRouteOutcome, bool, str]:
        """宿主主动超时/取消 + 严格解析；返回 (宿主 outcome, request_sent, result_source)。

        超时与取消都**由宿主主动**做：包内返回后量耗时只能当补充，不能替代这里
        丢弃迟到结果的动作。
        """

        request_task = asyncio.create_task(asyncio.to_thread(self._request, body))
        cancel_task = (
            asyncio.create_task(_wait_for_cancellation(cancellation_token))
            if cancellation_token is not None else None
        )
        wait_tasks = [request_task, *([cancel_task] if cancel_task is not None else [])]
        try:
            done, _pending = await asyncio.wait(
                wait_tasks,
                timeout=self.timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
        except BaseException:
            for task in wait_tasks:
                task.cancel()
            await asyncio.gather(*wait_tasks, return_exceptions=True)
            raise
        if cancel_task is not None and cancel_task in done:
            request_task.cancel()
            await asyncio.gather(request_task, return_exceptions=True)
            raise asyncio.CancelledError
        if request_task not in done:
            request_task.cancel()
            if cancel_task is not None:
                cancel_task.cancel()
            await asyncio.gather(*wait_tasks, return_exceptions=True)
            return (
                SemanticRouteOutcome("timeout", backend_revision=self.revision, fallback_reason="semantic_timeout"),
                True,
                "model_error",
            )
        if cancel_task is not None:
            cancel_task.cancel()
            await asyncio.gather(cancel_task, return_exceptions=True)
        try:
            status, payload = request_task.result()
        except asyncio.CancelledError:
            raise
        except HTTPError as exc:
            status = int(exc.code)
            payload = None
        except (URLError, TimeoutError, OSError):
            return (
                SemanticRouteOutcome("failed", backend_revision=self.revision, fallback_reason="semantic_provider_unavailable"),
                True,
                "model_error",
            )
        except Exception:
            return (
                SemanticRouteOutcome("failed", backend_revision=self.revision, fallback_reason="semantic_provider_failed"),
                True,
                "model_error",
            )
        if _cancelled(cancellation_token):
            raise asyncio.CancelledError
        if status < 200 or status >= 300:
            return (
                SemanticRouteOutcome(
                    "failed", backend_revision=self.revision,
                    fallback_reason=f"semantic_provider_http_{status}",
                ),
                True,
                "model_error",
            )
        return (
            self._parse_batch(payload, profiles, input_truncated=input_truncated),
            True,
            "model",
        )

    def _map_package_outcome(
        self, package_outcome: Any, key: str, base_trace: Mapping[str, Any],
    ) -> SemanticRouteOutcome:
        """把包内编排结果映射回**宿主对外契约**（状态与 fallback_reason 逐字不变）。"""

        request_sent, result_source = self._dispatch_state
        if package_outcome.status is DecisionStatus.CANCELLED:
            raise asyncio.CancelledError
        if self._stop is not None:
            return self._finalize(
                self._stop, base_trace, key,
                request_sent=request_sent, result_source=result_source,
            )
        failure = str(package_outcome.failure or "")
        if package_outcome.status is DecisionStatus.BUDGET_EXCEEDED:
            too_large = failure.startswith("decision payload is")
            outcome = SemanticRouteOutcome(
                "invalid_output" if too_large else "failed",
                backend_revision=self.revision,
                fallback_reason=(
                    "semantic_request_too_large" if too_large else "semantic_budget_exhausted"
                ),
            )
            return self._finalize(
                outcome, base_trace, key, request_sent=False, result_source="not_called",
            )
        if package_outcome.status is DecisionStatus.DEGRADED:
            # 宿主解析出了合法选择、包内却把它整个拒了：候选/合同不一致，不是供应商失败。
            host_parsed = self._host_outcome
            if host_parsed is not None and host_parsed.status in {"ready", "partial"}:
                return self._finalize(
                    SemanticRouteOutcome(
                        "invalid_output", backend_revision=self.revision,
                        fallback_reason="semantic_catalog_invalid",
                    ),
                    base_trace, key, request_sent=True, result_source="model",
                )
            timed_out = failure.startswith("decision call took")
            outcome = SemanticRouteOutcome(
                "timeout" if timed_out else "failed",
                backend_revision=self.revision,
                fallback_reason="semantic_timeout" if timed_out else "semantic_provider_failed",
            )
            return self._finalize(
                outcome, base_trace, key, request_sent=True, result_source="model_error",
            )
        # OK / ABSENT：宿主严格解析才是权威；包内 validator 只能收紧、不能放宽。
        host = self._host_outcome
        if host is None:
            return self._finalize(
                SemanticRouteOutcome(
                    "failed", backend_revision=self.revision,
                    fallback_reason="semantic_budget_exhausted",
                ),
                base_trace, key, request_sent=False, result_source="not_called",
            )
        validated = tuple(package_outcome.ids())
        if host.status in {"ready", "partial"}:
            if not validated or set(validated) != set(host.profile_ids):
                return self._finalize(
                    SemanticRouteOutcome(
                        "invalid_output", backend_revision=self.revision,
                        fallback_reason="semantic_catalog_invalid",
                    ),
                    base_trace, key, request_sent=True, result_source="model",
                )
        elif validated:
            return self._finalize(
                SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision,
                    fallback_reason="semantic_catalog_invalid",
                ),
                base_trace, key, request_sent=True, result_source="model",
            )
        rejected = dict(getattr(package_outcome, "rejected", {}) or {})
        extra = {"rejected_suggestion_ids": rejected} if rejected else {}
        return self._finalize(
            host, base_trace, key,
            request_sent=True, result_source="model", **extra,
        )

    def _finalize(
        self,
        outcome: SemanticRouteOutcome,
        base_trace: Mapping[str, Any],
        key: str,
        *,
        request_sent: bool,
        result_source: str,
        **trace_updates: Any,
    ) -> SemanticRouteOutcome:
        merged = {**self._dispatch_trace, **trace_updates}
        result = _trace_outcome(
            outcome, base_trace,
            request_sent=request_sent, result_source=result_source, **merged,
        )
        if result.status in _CACHEABLE_HOST_STATUSES:
            self.cache.put(key, result)
        return result

    def _request(self, body: Mapping[str, Any]) -> tuple[int, Any]:
        endpoint = f"{self.base_url}/systemone"
        encoded_body = _encode_json(body)
        if len(encoded_body) > MAX_REQUEST_BYTES:
            return 413, _InvalidResponse("semantic_request_too_large")
        request = Request(
            endpoint,
            data=encoded_body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                **CLIENT_IDENTITY_HEADERS,
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                status = int(response.status)
        except HTTPError as exc:
            return int(exc.code), None
        if len(raw) > MAX_RESPONSE_BYTES:
            return status, _InvalidResponse("semantic_response_too_large")
        try:
            return status, json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_object)
        except UnicodeDecodeError:
            return status, _InvalidResponse("semantic_response_invalid_encoding")
        except json.JSONDecodeError:
            return status, _InvalidResponse("semantic_response_invalid")
        except ValueError:
            return status, _InvalidResponse("semantic_response_duplicate_key")

    def _parse_batch(
        self,
        payload: Any,
        profiles: tuple[Any, ...],
        *,
        input_truncated: bool = False,
    ) -> SemanticRouteOutcome:
        if isinstance(payload, _InvalidResponse):
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision, fallback_reason=payload.reason,
            )
        if not isinstance(payload, Mapping):
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision, fallback_reason="semantic_response_invalid",
            )
        answers = payload.get("answers")
        if not isinstance(answers, Mapping):
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision, fallback_reason="semantic_answers_invalid",
            )
        expected_ids = [profile.id for profile in profiles]
        if len(expected_ids) > MAX_PROFILE_QUESTIONS:
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision, fallback_reason="catalog_budget_exceeded",
            )
        if len(expected_ids) != len(set(expected_ids)):
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision, fallback_reason="semantic_catalog_invalid",
            )
        unknown_ids = [key for key in answers if not isinstance(key, str) or key not in expected_ids]
        if unknown_ids:
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_response_unknown_question",
                trace={"invalid_question_ids": [str(key)[:80] for key in unknown_ids[:MAX_PROFILE_QUESTIONS]]},
            )
        missing_ids = [profile_id for profile_id in expected_ids if profile_id not in answers]
        if missing_ids:
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_response_missing_answer",
                trace={"missing_question_ids": missing_ids[:MAX_PROFILE_QUESTIONS]},
            )
        if len(answers) > MAX_PROFILE_QUESTIONS:
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_response_question_budget_exceeded",
            )

        requested_ids: list[str] = []
        uncertain_ids: list[str] = []
        question_results: dict[str, dict[str, Any]] = {}
        scores: list[tuple[str, float]] = []
        for profile in profiles:
            answer = answers.get(profile.id)
            if not isinstance(answer, Mapping) or answer.get("type") != "choice":
                return SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision, fallback_reason="semantic_choice_invalid",
                    trace={"invalid_question_ids": [profile.id]},
                )
            choice = answer.get("choice")
            if not isinstance(choice, str) or choice not in _PROFILE_CHOICES:
                return SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision,
                    fallback_reason="semantic_choice_unknown",
                    trace={"invalid_question_ids": [profile.id]},
                )
            confidence = _unit_interval_number(answer.get("confidence"))
            if confidence is None:
                return SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision,
                    fallback_reason="semantic_confidence_invalid",
                    trace={"invalid_question_ids": [profile.id]},
                )
            probabilities_raw = answer.get("probabilities")
            if not isinstance(probabilities_raw, Mapping) or set(probabilities_raw) != set(_PROFILE_CHOICES):
                return SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision,
                    fallback_reason="semantic_probability_invalid",
                    trace={"invalid_question_ids": [profile.id]},
                )
            probabilities: dict[str, float] = {}
            for key, raw_value in probabilities_raw.items():
                probability = _unit_interval_number(raw_value)
                if probability is None:
                    return SemanticRouteOutcome(
                        "invalid_output", backend_revision=self.revision,
                        fallback_reason="semantic_probability_invalid",
                        trace={"invalid_question_ids": [profile.id]},
                    )
                probabilities[str(key)] = probability
            if not math.isclose(sum(probabilities.values()), 1.0, rel_tol=0, abs_tol=1e-3):
                return SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision,
                    fallback_reason="semantic_probability_invalid",
                    trace={"invalid_question_ids": [profile.id]},
                )
            selected_probability = probabilities[choice]
            if selected_probability < max(probabilities.values()):
                return SemanticRouteOutcome(
                    "invalid_output", backend_revision=self.revision,
                    fallback_reason="semantic_probability_invalid",
                    trace={"invalid_question_ids": [profile.id]},
                )
            next_probability = max(value for key, value in probabilities.items() if key != choice)
            margin = selected_probability - next_probability
            confident = (
                confidence >= MIN_CONFIDENCE
                and selected_probability >= MIN_CONFIDENCE
                and margin >= MIN_MARGIN
            )
            if choice == "uncertain" or not confident or (input_truncated and choice == "not_requested"):
                resolution = "uncertain"
                uncertain_ids.append(profile.id)
            elif choice == "requested":
                resolution = "accepted"
                requested_ids.append(profile.id)
                scores.append((profile.id, confidence))
            else:
                resolution = "not_requested"
            question_results[profile.id] = {
                "phase": profile.phase,
                "effect_tags": list(profile.effect_tags),
                "choice": choice,
                "confidence": confidence,
                "selected_probability": selected_probability,
                "observed_margin": margin,
                "resolution": resolution,
            }

        trace = {
            "input_truncated": input_truncated,
            "requested_profile_ids": requested_ids,
            "uncertain_profile_ids": uncertain_ids,
            "question_results": question_results,
            "requested_count": len(requested_ids),
            "uncertain_count": len(uncertain_ids),
            "confidence_threshold": MIN_CONFIDENCE,
            "margin_threshold": MIN_MARGIN,
        }
        if len(requested_ids) > MAX_SELECTED_INTENTS:
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=self.revision,
                fallback_reason="semantic_selection_limit_exceeded", trace=trace,
            )
        if requested_ids and uncertain_ids:
            return SemanticRouteOutcome(
                "partial", tuple(requested_ids), tuple(scores), self.revision,
                fallback_reason=("semantic_input_truncated" if input_truncated else "semantic_partial_selection"),
                trace=trace,
            )
        if uncertain_ids:
            return SemanticRouteOutcome(
                "uncertain", backend_revision=self.revision,
                fallback_reason=("semantic_input_truncated" if input_truncated else "semantic_decision_uncertain"),
                trace=trace,
            )
        if not requested_ids:
            return SemanticRouteOutcome(
                "none", backend_revision=self.revision,
                fallback_reason="semantic_explicit_none", trace=trace,
            )
        return SemanticRouteOutcome("ready", tuple(requested_ids), tuple(scores), self.revision, trace=trace)

    def _parse_choice(self, payload: Any, criteria: Mapping[str, Any]) -> SemanticRouteOutcome:
        if not isinstance(payload, Mapping):
            return SemanticRouteOutcome("invalid_output", backend_revision=self.revision, fallback_reason="semantic_response_invalid")
        answers = payload.get("answers")
        answer = answers.get("route") if isinstance(answers, Mapping) else None
        if not isinstance(answer, Mapping) or answer.get("type") != "choice":
            return SemanticRouteOutcome("invalid_output", backend_revision=self.revision, fallback_reason="semantic_choice_missing")
        choice = answer.get("choice")
        if not isinstance(choice, str) or choice not in criteria:
            return SemanticRouteOutcome("invalid_output", backend_revision=self.revision, fallback_reason="semantic_choice_unknown")
        try:
            confidence_raw = answer.get("confidence")
            if isinstance(confidence_raw, bool) or not isinstance(confidence_raw, (int, float)):
                raise ValueError
            confidence = float(confidence_raw)
            probabilities_raw = answer.get("probabilities")
            if not math.isfinite(confidence) or not 0 <= confidence <= 1 or not isinstance(probabilities_raw, Mapping):
                raise ValueError
            if set(probabilities_raw) != set(criteria):
                raise ValueError
            probabilities: dict[str, float] = {}
            for key, value in probabilities_raw.items():
                if (
                    not isinstance(key, str)
                    or isinstance(value, bool)
                    or not isinstance(value, (int, float))
                ):
                    raise ValueError
                probabilities[key] = float(value)
            if any(not math.isfinite(value) or not 0 <= value <= 1 for value in probabilities.values()):
                raise ValueError
        except (OverflowError, TypeError, ValueError):
            return SemanticRouteOutcome("invalid_output", backend_revision=self.revision, fallback_reason="semantic_confidence_invalid")
        ordered = sorted(probabilities.items(), key=lambda row: (-row[1], row[0]))
        selected_probability = probabilities.get(choice, 0.0)
        next_probability = max((value for key, value in probabilities.items() if key != choice), default=0.0)
        scores = tuple(ordered)
        trace = {
            "choice": choice,
            "confidence": confidence,
            "probabilities": [[key, value] for key, value in ordered],
            "confidence_threshold": MIN_CONFIDENCE,
            "margin_threshold": MIN_MARGIN,
            "observed_margin": selected_probability - next_probability,
        }
        if (
            confidence < MIN_CONFIDENCE
            or selected_probability < MIN_CONFIDENCE
            or selected_probability - next_probability < MIN_MARGIN
        ):
            return SemanticRouteOutcome(
                "uncertain", scores=scores, backend_revision=self.revision,
                fallback_reason="semantic_decision_uncertain",
                trace=trace,
            )
        if choice == "none":
            return SemanticRouteOutcome(
                "none", scores=scores, backend_revision=self.revision,
                fallback_reason="semantic_explicit_none",
                trace=trace,
            )
        return SemanticRouteOutcome("ready", (choice,), scores, self.revision, trace=trace)
