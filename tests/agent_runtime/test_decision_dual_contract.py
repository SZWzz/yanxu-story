"""双路决策合同：宿主 `DecisionModelSemanticRouter` 与包内 `ModelDecisionRouter` 对同一份模型答复做同一件决定。

这不是把宿主换成包内实现 —— 四模式政策、Jev 配置、每作者回合最多一次调用都是**宿主政策**，
按方案不搬进通用包。这条用例量的是两条路共有的**通用语义**：

* 候选有界：请求只带候选 id/描述，不带正文/凭据/权限；
* 只有「模型明确选了」「模型明确说都不选」「模型没答好」三种结果，且后两者是显式状态而不是空成功；
* 无效输出 / 供应商失败 → 显式降级，绝不冒充「模型选择了无」；
* 结果结构**无法表达**批准、执行成功或工具授权（谁也不能拿一条建议当许可）。

把它写成双路对照，是为了在真正回接之前先证明两条路判定一致；不一致就先修，别先接线。
"""

from __future__ import annotations

import asyncio
import dataclasses
from urllib.error import URLError

import pytest

from backend.agent_runtime.decision_model_router import (
    ROUTING_PROFILES,
    DecisionModelSemanticRouter,
)
from yanxu_harness.decisions import (
    DecisionCandidate,
    DecisionKind,
    DecisionRequest,
    DecisionStatus,
    ModelDecisionRouter,
)

# 两条路共用同一份候选：宿主的工作流 profile id 就是包内候选 id。
_PROFILES = tuple(sorted(ROUTING_PROFILES, key=lambda profile: profile.id))
_CHOSEN = _PROFILES[0].id
_OTHER = _PROFILES[1].id

# 「审批 / 执行 / 授权」这一类能力不许出现在结果**结构**里：
# 一条建议只能是建议，不能携带许可。按字段名判，不按描述文本里的词。
_AUTHORITY_FIELDS = (
    "approved", "approval", "authorized", "authorization", "grant", "granted",
    "permission", "executed", "execution", "succeeded", "commit",
)


def _host_router(*, request) -> DecisionModelSemanticRouter:
    router = DecisionModelSemanticRouter(
        provider="typesafe", model="typesafe/jev", api_key="test-key", timeout_seconds=5,
    )
    router._request = request  # noqa: SLF001 - 只换掉网络那一层，解析与判定照跑
    return router


def _choice(choice: str, *, confidence: float = 0.96) -> dict:
    probabilities = {"requested": 0.02, "not_requested": 0.02, "uncertain": 0.02}
    probabilities[choice] = 0.96
    return {
        "type": "choice",
        "choice": choice,
        "confidence": confidence,
        "probabilities": probabilities,
    }


def _answers(**choices: str) -> dict:
    return {
        "answers": {
            profile.id: _choice(choices.get(profile.id, "not_requested"))
            for profile in _PROFILES
        }
    }


def _harness_router(*, call) -> ModelDecisionRouter:
    return ModelDecisionRouter(call)


def _harness_request() -> DecisionRequest:
    return DecisionRequest(
        task="挑一个工作流",
        kind=DecisionKind.SKILL,
        candidates=tuple(
            DecisionCandidate(
                candidate_id=profile.id,
                kind=DecisionKind.SKILL,
                description=profile.description,
            )
            for profile in _PROFILES
        ),
    )


def _assert_no_authority(value: object) -> None:
    """结果结构里不能有任何表达「已批准/已执行/已授权」的字段。"""

    names = {field.name for field in dataclasses.fields(value)}  # type: ignore[arg-type]
    hit = names & set(_AUTHORITY_FIELDS)
    assert not hit, f"决策结果结构出现了授权/执行字段：{sorted(hit)}"
    for attribute in _AUTHORITY_FIELDS:
        assert not hasattr(value, attribute), f"决策结果暴露了 {attribute!r}"


def test_both_paths_choose_the_same_candidate_without_granting_anything():
    host_choice = (_answers(**{_CHOSEN: "requested"}),)
    host = _host_router(request=lambda _body: (200, host_choice[0]))

    async def call(_payload):
        return {"suggestions": [{"kind": "skill", "candidate_id": _CHOSEN}]}

    harness = _harness_router(call=call)

    host_outcome = asyncio.run(host.route("挑一个工作流", author_phase="read"))
    harness_outcome = asyncio.run(harness.route(_harness_request()))

    assert host_outcome.status == "ready", host_outcome
    assert host_outcome.profile_ids == (_CHOSEN,), host_outcome
    assert harness_outcome.status is DecisionStatus.OK, harness_outcome
    assert harness_outcome.ids() == (_CHOSEN,), harness_outcome
    _assert_no_authority(host_outcome)
    _assert_no_authority(harness_outcome)


def test_both_paths_accept_an_explicit_choice_of_nothing():
    """模型明确说「都不选」是**有效答案**，不是失败：两条路都要说得出这是显式拒绝。"""

    host = _host_router(request=lambda _body: (200, _answers()))

    async def call(_payload):
        return {"suggestions": []}

    harness = _harness_router(call=call)

    host_outcome = asyncio.run(host.route("什么都不做", author_phase="read"))
    harness_outcome = asyncio.run(harness.route(_harness_request()))

    assert host_outcome.status == "none", host_outcome
    assert host_outcome.profile_ids == (), host_outcome
    assert host_outcome.fallback_reason == "semantic_explicit_none", host_outcome
    assert harness_outcome.status is DecisionStatus.ABSENT, harness_outcome
    assert harness_outcome.ids() == (), harness_outcome


def test_both_paths_degrade_instead_of_guessing_on_invalid_output():
    """模型答得读不懂时，两条路都不许把它读成「都不选」。"""

    host = _host_router(request=lambda _body: (200, {"answers": "不是对象"}))

    async def call(_payload):
        return ["不是对象"]

    harness = _harness_router(call=call)

    host_outcome = asyncio.run(host.route("挑一个工作流", author_phase="read"))
    harness_outcome = asyncio.run(harness.route(_harness_request()))

    assert host_outcome.status == "invalid_output", host_outcome
    assert host_outcome.fallback_reason, host_outcome
    assert host_outcome.profile_ids == (), host_outcome
    assert harness_outcome.status is DecisionStatus.DEGRADED, harness_outcome
    assert harness_outcome.failure, harness_outcome
    assert harness_outcome.ids() == (), harness_outcome


def test_both_paths_report_a_provider_failure_as_failure_not_as_nothing():
    def boom(_body):
        raise URLError("provider down")

    host = _host_router(request=boom)

    async def call(_payload):
        raise RuntimeError("provider down")

    harness = _harness_router(call=call)

    host_outcome = asyncio.run(host.route("挑一个工作流", author_phase="read"))
    harness_outcome = asyncio.run(harness.route(_harness_request()))

    assert host_outcome.status == "failed", host_outcome
    assert host_outcome.fallback_reason == "semantic_provider_unavailable", host_outcome
    assert harness_outcome.status is DecisionStatus.DEGRADED, harness_outcome
    assert "RuntimeError" in str(harness_outcome.failure), harness_outcome


def test_both_paths_reject_an_id_that_was_never_offered():
    """模型编出一个不存在的 id：两条路都拒绝，且不让结果整体变成功。"""

    unknown = _answers()
    unknown["answers"]["__nope__"] = _choice("requested")
    host = _host_router(request=lambda _body: (200, unknown))

    async def call(_payload):
        return {"suggestions": [{"kind": "skill", "candidate_id": "not-a-real-profile"}]}

    harness = _harness_router(call=call)

    host_outcome = asyncio.run(host.route("挑一个工作流", author_phase="read"))
    harness_outcome = asyncio.run(harness.route(_harness_request()))

    assert host_outcome.status == "invalid_output", host_outcome
    assert host_outcome.fallback_reason == "semantic_response_unknown_question", host_outcome
    assert harness_outcome.status is DecisionStatus.DEGRADED, harness_outcome
    assert harness_outcome.ids() == (), harness_outcome


def test_both_paths_keep_the_candidate_set_bounded_to_ids_and_descriptions():
    """请求里只能有候选的 id/描述 —— 不能带正文、凭据或权限字段。"""

    seen: dict[str, object] = {}

    def host_request(body):
        seen["host"] = body
        return 200, _answers(**{_CHOSEN: "requested"})

    host = _host_router(request=host_request)

    async def call(payload):
        seen["harness"] = payload
        return {"suggestions": [{"kind": "skill", "candidate_id": _CHOSEN}]}

    harness = _harness_router(call=call)

    asyncio.run(host.route("挑一个工作流", author_phase="read"))
    asyncio.run(harness.route(_harness_request()))

    host_questions = seen["host"]["questions"]
    assert set(host_questions) == {profile.id for profile in _PROFILES}
    for question in host_questions.values():
        assert set(question) == {"type", "instructions", "criteria"}, question

    harness_requests = seen["harness"]["requests"]
    assert len(harness_requests) == 1, harness_requests
    assert {candidate["id"] for candidate in harness_requests[0]["candidates"]} == {
        profile.id for profile in _PROFILES
    }
    for candidate in harness_requests[0]["candidates"]:
        assert set(candidate) == {"id", "version", "description"}, candidate


def test_the_noop_router_still_lets_a_host_run_without_a_decision_model():
    """默认无决策模型时，包内 no-op 明确回 absent，而不是伪造一个选择。"""

    from yanxu_harness.decisions import NoopDecisionRouter

    outcome = asyncio.run(NoopDecisionRouter().route(_harness_request()))

    assert outcome.status is DecisionStatus.ABSENT, outcome
    assert outcome.ids() == (), outcome
