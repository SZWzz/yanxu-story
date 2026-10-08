from __future__ import annotations

import asyncio

import pytest

from backend.agent_runtime.tool_semantic_router import SemanticCalibration, ToolSemanticRouter


def run(coro):
    return asyncio.run(coro)


class _Retriever:
    revision = "local-test-r1"

    def __init__(self, vector=(1.0, 0.0, 0.0), *, delay=0.0, error=None):
        self.vector = vector
        self.delay = delay
        self.error = error
        self.calls = 0
        self.cancelled = False

    async def encode(self, text, *, cancellation_token=None):
        self.calls += 1
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self.error:
            raise self.error
        return self.vector


def _router(*, calibrated=True, vector=(1.0, 0.0, 0.0), delay=0.0, revision="local-test-r1"):
    retriever = _Retriever(vector, delay=delay)
    retriever.revision = revision
    router = ToolSemanticRouter(
        retriever=retriever,
        profile_vectors={
            "chapter_read": ((1.0, 0.0, 0.0),),
            "materials_read": ((0.0, 1.0, 0.0),),
            "workspace_change": ((0.0, 0.0, 1.0),),
        },
        calibration=SemanticCalibration(
            revision="local-test-r1",
            thresholds={"chapter_read": 0.7, "materials_read": 0.7, "workspace_change": 0.7},
            minimum_margin=0.05,
            calibrated=calibrated,
        ),
        timeout_ms=250,
    )
    return router, retriever


def test_unconfigured_semantic_routing_is_explicit_and_does_not_call_a_backend():
    outcome = run(ToolSemanticRouter().route("读第三章", author_phase="read"))

    assert outcome.status == "not_configured"
    assert outcome.profile_ids == ()
    assert outcome.fallback_reason == "semantic_backend_not_configured"


def test_calibrated_semantic_candidates_are_bounded_and_cannot_raise_author_phase():
    router, _retriever = _router(vector=(0.0, 0.0, 1.0))

    outcome = run(router.route("查看一下", author_phase="read"))

    assert outcome.status == "phase_filtered"
    assert outcome.profile_ids == (), "workspace_change is apply-only and semantic similarity cannot authorize it"
    assert outcome.fallback_reason == "semantic_phase_forbidden"


def test_semantic_similarity_cannot_establish_a_propose_phase():
    router = ToolSemanticRouter(
        retriever=_Retriever(),
        profile_vectors={"materials_propose": ((1.0, 0.0, 0.0),)},
        calibration=SemanticCalibration(
            revision="local-test-r1",
            thresholds={"materials_propose": 0.7},
            calibrated=True,
        ),
    )

    outcome = run(router.route("先帮我处理一下", author_phase="propose"))

    assert outcome.status == "phase_filtered"
    assert outcome.profile_ids == ()
    assert outcome.fallback_reason == "semantic_phase_forbidden"


def test_calibrated_semantic_below_threshold_is_an_explicit_rules_fallback():
    router, _retriever = _router(vector=(1.0, 1.0, 1.0))

    outcome = run(router.route("不好判断", author_phase="read"))

    assert outcome.status == "below_threshold"
    assert outcome.profile_ids == ()
    assert outcome.fallback_reason == "semantic_below_threshold"


def test_uncalibrated_scores_remain_shadow_only():
    router, _retriever = _router(calibrated=False)

    outcome = run(router.route("第三章", author_phase="read"))

    assert outcome.status == "uncalibrated"
    assert outcome.profile_ids == ()
    assert outcome.scores[0][0] == "chapter_read"


def test_semantic_timeout_returns_a_rules_fallback_status():
    router, _retriever = _router(delay=0.3)

    outcome = run(router.route("第三章", author_phase="read"))

    assert outcome.status == "timeout"
    assert outcome.profile_ids == ()
    assert outcome.fallback_reason == "semantic_timeout"


@pytest.mark.parametrize("vector", [(float("nan"), 0.0, 1.0), (1.0, 0.0), (0.0, 0.0, 0.0)])
def test_invalid_query_vectors_fail_closed(vector):
    router, _retriever = _router(vector=vector)

    outcome = run(router.route("第三章", author_phase="read"))

    assert outcome.status == "invalid_output"
    assert outcome.profile_ids == ()


def test_backend_revision_mismatch_prevents_stale_profile_vectors_from_being_used():
    router, retriever = _router(revision="local-test-r2")

    outcome = run(router.route("第三章", author_phase="read"))

    assert outcome.status == "revision_mismatch"
    assert outcome.profile_ids == ()
    assert retriever.calls == 0


def test_profile_example_vectors_must_share_one_dimension():
    with pytest.raises(ValueError, match="dimension"):
        ToolSemanticRouter(
            retriever=_Retriever(),
            profile_vectors={"chapter_read": ((1.0, 0.0), (1.0, 0.0, 0.0))},
            calibration=SemanticCalibration(revision="local-test-r1", thresholds={"chapter_read": 0.7}),
        )


def test_cancellation_propagates_instead_of_falling_back_and_continuing():
    class _Canceled:
        cancelled = True

    router, retriever = _router()

    with pytest.raises(asyncio.CancelledError):
        run(router.route("第三章", author_phase="read", cancellation_token=_Canceled()))
    assert retriever.calls == 0


def test_cancellation_during_local_encoding_stops_the_query():
    from backend.agent_core.cancellation import CancellationToken

    async def scenario():
        router, retriever = _router(delay=0.2)
        token = CancellationToken("semantic-cancel")
        task = asyncio.create_task(router.route("第三章", author_phase="read", cancellation_token=token))
        await asyncio.sleep(0.02)
        token.cancel("author_cancelled")
        with pytest.raises(asyncio.CancelledError):
            await task
        assert retriever.cancelled is True

    run(scenario())
