"""Optional, injected semantic profile retrieval for Agent tool routing.

There is deliberately no bundled model, download path, provider call, project
index access, or query cache here. A deployment may inject a vetted local
encoder and precomputed profile vectors; without calibrated thresholds this
module reports shadow scores only.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence

from ..agent_tool_routing import MAX_ROUTING_TEXT_CHARS, ROUTING_PROFILES

__all__ = [
    "SemanticCalibration",
    "SemanticRouteOutcome",
    "SemanticIntentRetriever",
    "ToolSemanticRouter",
    "bound_semantic_query",
]

MAX_QUERY_CHARS = MAX_ROUTING_TEXT_CHARS
MAX_HOT_TIMEOUT_MS = 250
MAX_SEMANTIC_PROFILES = 3
_VALID_PHASES = frozenset({"read", "propose", "generate", "apply"})
_PROFILE_BY_ID = {profile.id: profile for profile in ROUTING_PROFILES}


class SemanticIntentRetriever(Protocol):
    """A caller-owned local encoder. Implementations must honor cancellation."""

    @property
    def revision(self) -> str: ...

    async def encode(self, text: str, *, cancellation_token: Any = None) -> Sequence[float]: ...


@dataclass(frozen=True)
class SemanticCalibration:
    revision: str
    thresholds: Mapping[str, float]
    minimum_margin: float = 0.0
    calibrated: bool = False

    def __post_init__(self) -> None:
        if not self.revision or len(self.revision) > 240:
            raise ValueError("semantic calibration requires a bounded backend revision")
        if not math.isfinite(float(self.minimum_margin)) or not 0 <= self.minimum_margin <= 2:
            raise ValueError("semantic minimum_margin must be finite and in [0, 2]")
        for profile_id, threshold in self.thresholds.items():
            if profile_id not in _PROFILE_BY_ID:
                raise ValueError(f"unknown semantic profile: {profile_id}")
            if not math.isfinite(float(threshold)) or not -1 <= float(threshold) <= 1:
                raise ValueError(f"invalid semantic threshold for {profile_id}")


@dataclass(frozen=True)
class SemanticRouteOutcome:
    status: str
    profile_ids: tuple[str, ...] = ()
    scores: tuple[tuple[str, float], ...] = ()
    backend_revision: str = ""
    fallback_reason: str = ""
    trace: Mapping[str, Any] = field(default_factory=dict)


def _vector(value: Any, *, expected_dimension: int | None = None) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("embedding must be a non-empty numeric vector")
    if expected_dimension is not None and len(value) != expected_dimension:
        raise ValueError("embedding dimension changed")
    normalized: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("embedding contains a non-numeric value")
        number = float(item)
        if not math.isfinite(number):
            raise ValueError("embedding contains a non-finite value")
        normalized.append(number)
    norm = math.sqrt(sum(item * item for item in normalized))
    if not math.isfinite(norm) or norm <= 1e-12:
        raise ValueError("embedding has zero or invalid norm")
    return tuple(item / norm for item in normalized)


def bound_semantic_query(value: Any) -> tuple[str, bool]:
    text = str(value or "").strip()
    if len(text) <= MAX_QUERY_CHARS:
        return text, False
    marker = "\n[中间内容已省略]\n"
    available = MAX_QUERY_CHARS - len(marker)
    head_size = available // 2
    tail_size = available - head_size
    return f"{text[:head_size]}{marker}{text[-tail_size:]}", True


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


class ToolSemanticRouter:
    """Score precomputed task profiles using one bounded query embedding."""

    def __init__(
        self,
        *,
        retriever: SemanticIntentRetriever | None = None,
        profile_vectors: Mapping[str, Sequence[Sequence[float]]] | None = None,
        calibration: SemanticCalibration | None = None,
        timeout_ms: int = MAX_HOT_TIMEOUT_MS,
        max_profiles: int = MAX_SEMANTIC_PROFILES,
    ) -> None:
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or not 1 <= timeout_ms <= MAX_HOT_TIMEOUT_MS:
            raise ValueError(f"semantic timeout must be between 1 and {MAX_HOT_TIMEOUT_MS} ms")
        if not isinstance(max_profiles, int) or isinstance(max_profiles, bool) or not 1 <= max_profiles <= MAX_SEMANTIC_PROFILES:
            raise ValueError(f"semantic profile limit must be between 1 and {MAX_SEMANTIC_PROFILES}")
        self.retriever = retriever
        self.calibration = calibration
        self.timeout_ms = timeout_ms
        self.max_profiles = max_profiles
        self._profile_vectors: dict[str, tuple[tuple[float, ...], ...]] = {}
        self._dimension: int | None = None
        if profile_vectors is not None:
            for profile_id, examples in profile_vectors.items():
                if profile_id not in _PROFILE_BY_ID:
                    raise ValueError(f"unknown semantic profile: {profile_id}")
                if not isinstance(examples, (list, tuple)) or not examples:
                    raise ValueError(f"semantic profile {profile_id} requires precomputed examples")
                rows: list[tuple[float, ...]] = []
                for example in examples:
                    vector = _vector(example, expected_dimension=self._dimension)
                    if self._dimension is None:
                        self._dimension = len(vector)
                    rows.append(vector)
                self._profile_vectors[profile_id] = tuple(rows)

    async def route(
        self,
        author_text: str,
        *,
        author_phase: str,
        cancellation_token: Any = None,
    ) -> SemanticRouteOutcome:
        if self.retriever is None:
            return SemanticRouteOutcome("not_configured", fallback_reason="semantic_backend_not_configured")
        if self.calibration is None or not self._profile_vectors or self._dimension is None:
            return SemanticRouteOutcome("not_ready", fallback_reason="semantic_catalog_not_ready")
        revision = str(getattr(self.retriever, "revision", "") or "")
        if revision != self.calibration.revision:
            return SemanticRouteOutcome(
                "revision_mismatch",
                backend_revision=revision,
                fallback_reason="semantic_revision_mismatch",
            )
        if _cancelled(cancellation_token):
            raise asyncio.CancelledError
        text, _ = bound_semantic_query(author_text)
        if not text:
            return SemanticRouteOutcome("invalid_input", backend_revision=revision, fallback_reason="empty_author_query")
        query_task = asyncio.create_task(
            self.retriever.encode(text, cancellation_token=cancellation_token)
        )
        cancel_task = (
            asyncio.create_task(_wait_for_cancellation(cancellation_token))
            if cancellation_token is not None
            else None
        )
        wait_tasks = [query_task, *([cancel_task] if cancel_task is not None else [])]
        try:
            done, _pending = await asyncio.wait(
                wait_tasks,
                timeout=self.timeout_ms / 1000,
                return_when=asyncio.FIRST_COMPLETED,
            )
        except BaseException:
            for task in wait_tasks:
                task.cancel()
            await asyncio.gather(*wait_tasks, return_exceptions=True)
            raise
        if cancel_task is not None and cancel_task in done:
            query_task.cancel()
            await asyncio.gather(query_task, return_exceptions=True)
            raise asyncio.CancelledError
        if query_task not in done:
            query_task.cancel()
            if cancel_task is not None:
                cancel_task.cancel()
            await asyncio.gather(*wait_tasks, return_exceptions=True)
            return SemanticRouteOutcome("timeout", backend_revision=revision, fallback_reason="semantic_timeout")
        if cancel_task is not None:
            cancel_task.cancel()
            await asyncio.gather(cancel_task, return_exceptions=True)
        try:
            raw_query = query_task.result()
        except asyncio.CancelledError:
            raise
        except Exception:
            return SemanticRouteOutcome("failed", backend_revision=revision, fallback_reason="semantic_backend_failed")
        if _cancelled(cancellation_token):
            raise asyncio.CancelledError
        try:
            query = _vector(raw_query, expected_dimension=self._dimension)
        except (TypeError, ValueError):
            return SemanticRouteOutcome(
                "invalid_output", backend_revision=revision, fallback_reason="semantic_vector_invalid"
            )
        scores = tuple(
            sorted(
                (
                    (profile_id, max(sum(left * right for left, right in zip(query, example)) for example in rows))
                    for profile_id, rows in self._profile_vectors.items()
                ),
                key=lambda item: (-item[1], item[0]),
            )
        )
        if not self.calibration.calibrated:
            return SemanticRouteOutcome(
                "uncalibrated",
                scores=scores,
                backend_revision=revision,
                fallback_reason="semantic_calibration_not_verified",
            )
        phase = author_phase if author_phase in _VALID_PHASES else "read"
        above_threshold = [
            (profile_id, score)
            for profile_id, score in scores
            if profile_id in self.calibration.thresholds
            and score >= float(self.calibration.thresholds[profile_id])
        ]
        selected = [
            (profile_id, score)
            for profile_id, score in above_threshold
            if _phase_safe(_PROFILE_BY_ID[profile_id].phase, phase)
        ]
        status = "ready"
        fallback = ""
        if not selected:
            if above_threshold:
                status = "phase_filtered"
                fallback = "semantic_phase_forbidden"
            else:
                status = "below_threshold"
                fallback = "semantic_below_threshold"
        if len(selected) > 1:
            first_phase = _PROFILE_BY_ID[selected[0][0]].phase
            second_phase = _PROFILE_BY_ID[selected[1][0]].phase
            if first_phase != second_phase and selected[0][1] - selected[1][1] < self.calibration.minimum_margin:
                safer_phase = "read"
                selected = [row for row in selected if _PROFILE_BY_ID[row[0]].phase == safer_phase]
                status = "ambiguous"
                fallback = "semantic_phase_ambiguity"
        return SemanticRouteOutcome(
            status,
            tuple(profile_id for profile_id, _score in selected[: self.max_profiles]),
            scores,
            revision,
            fallback,
        )


def _phase_safe(profile_phase: str, author_phase: str) -> bool:
    # Semantic similarity can supplement a read or same-phase generate route,
    # but it can never establish a proposal or apply workflow.
    if profile_phase == "apply":
        return False
    if profile_phase == "propose":
        return False
    if profile_phase == "generate":
        return author_phase == "generate"
    return profile_phase == "read"
