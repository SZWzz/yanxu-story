"""0.6.0 P02：宿主 envelope 的契约测试。

`suspended` 与 `outcome_unknown` 是 StoryIDE 加在 pi 语义之上的（计划 §5.1、§5.2），所以
它们最容易在「对齐上游」的过程中被悄悄削弱。这里钉住四件事：五个终态是闭集、unknown
不能被改写成成功、unknown 必须带副作用证据、checkpoint 里没有裸凭据。
"""

import pytest

from backend.agent_runtime.envelope import (
    ENGINE_ID,
    HOST_TERMINAL_STATUSES,
    HostOutcome,
    PendingInteraction,
    RunCheckpoint,
    SecretReference,
    is_terminal,
)


def outcome(status: str = "suspended", **kwargs) -> HostOutcome:
    return HostOutcome(status=status, run_id="run-1", **kwargs)


def test_terminal_status_set_is_closed() -> None:
    assert HOST_TERMINAL_STATUSES == ("completed", "suspended", "failed", "canceled", "outcome_unknown")
    assert is_terminal("outcome_unknown") and not is_terminal("running")
    with pytest.raises(ValueError):
        outcome("timeout")


def test_outcome_unknown_requires_side_effect_evidence() -> None:
    """没有证据就报 unknown，等于让恢复层去猜「写没写进去」。"""
    with pytest.raises(ValueError):
        outcome("outcome_unknown")
    assert outcome("outcome_unknown", side_effect_evidence={"operation_id": "op-1"}).status == "outcome_unknown"


def test_unknown_can_never_be_promoted_to_success() -> None:
    """计划 §5.2：unknown 不自动重试，也不由 hook 或模型文字改成成功。"""
    unknown = outcome("outcome_unknown", side_effect_evidence={"operation_id": "op-1"})
    with pytest.raises(ValueError) as excinfo:
        unknown.with_terminal("completed")
    assert "outcome_unknown" in str(excinfo.value)


def test_suspended_may_close_to_any_other_terminal() -> None:
    for status in ("completed", "failed", "canceled"):
        assert outcome("suspended").with_terminal(status).status == status


def test_migration_to_unknown_still_requires_evidence() -> None:
    """「必须带证据」这条规则不能从迁移后门绕过去。"""
    with pytest.raises(ValueError):
        outcome("suspended").with_terminal("outcome_unknown")

    with_evidence = outcome("suspended", side_effect_evidence={"operation_id": "op-1"})
    moved = with_evidence.with_terminal("outcome_unknown")
    assert moved.status == "outcome_unknown"
    assert moved.side_effect_evidence == {"operation_id": "op-1"}


def test_terminal_states_are_not_reopened_except_suspension() -> None:
    for status in ("completed", "failed", "canceled"):
        closed = HostOutcome(status=status, run_id="run-1")
        with pytest.raises(ValueError):
            closed.with_terminal("completed")


def test_checkpoint_refuses_foreign_engine_and_missing_version() -> None:
    base = dict(run_id="run-1", outcome=outcome(), engine_id=ENGINE_ID, schema_version=1)
    RunCheckpoint(**base)
    with pytest.raises(ValueError):
        RunCheckpoint(**{**base, "engine_id": "pydantic-ai"})
    with pytest.raises(ValueError):
        RunCheckpoint(**{**base, "schema_version": 0})


def test_checkpoint_never_holds_a_bare_secret() -> None:
    with pytest.raises(TypeError):
        RunCheckpoint(
            run_id="run-1",
            outcome=outcome(),
            engine_id=ENGINE_ID,
            schema_version=1,
            secret="sk-real-key",
        )
    checkpoint = RunCheckpoint(
        run_id="run-1",
        outcome=outcome(),
        engine_id=ENGINE_ID,
        schema_version=1,
        secret=SecretReference(source="provider_config", version="v3"),
    )
    assert checkpoint.without_secrets() == ("<secret:provider_config>",)
    assert "sk-real-key" not in repr(checkpoint.without_secrets())


def test_resumable_requires_pending_interactions() -> None:
    pending = PendingInteraction(interaction_id="i1", tool_call_id="c1", tool_name="write_chapter", args_hash="h1")
    resumable = RunCheckpoint(
        run_id="run-1",
        outcome=outcome(),
        engine_id=ENGINE_ID,
        schema_version=1,
        pending_interactions=(pending,),
    )
    assert resumable.resumable is True
    empty = RunCheckpoint(
        run_id="run-1", outcome=outcome(), engine_id=ENGINE_ID, schema_version=1
    )
    assert empty.resumable is False, "挂起但没有任何待批项 = 恢复不了，不能假装可续"


def test_checkpoint_must_carry_a_host_outcome() -> None:
    with pytest.raises(TypeError):
        RunCheckpoint(run_id="run-1", outcome="suspended", engine_id=ENGINE_ID, schema_version=1)
