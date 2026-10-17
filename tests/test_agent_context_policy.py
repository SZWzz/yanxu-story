from __future__ import annotations

import pytest

from backend.agent_context_policy import ContextPolicyError, resolve_context_policy


def test_one_million_window_uses_fixed_reserve_and_strict_trigger_boundary():
    policy = resolve_context_policy(1_000_000, output_tokens=16_384)

    assert policy.reserve_tokens == 16_384
    assert policy.safety_tokens == 512
    assert policy.trigger_threshold == 983_104
    assert policy.decide(983_104).needs_compaction is False
    assert policy.decide(983_104).dispatch_allowed is True
    assert policy.decide(983_105).needs_compaction is True
    assert policy.decide(983_105).dispatch_allowed is False


def test_small_window_scales_only_the_default_reserve_and_respects_output_cap():
    policy = resolve_context_policy(4_096, output_tokens=1_024)

    assert policy.reserve_tokens == 1_024
    assert policy.safety_tokens == 512
    assert policy.trigger_threshold == 2_560


def test_explicit_model_policy_override_is_exact_and_beats_global_default():
    policy = resolve_context_policy(
        1_000_000,
        output_tokens=16_384,
        provider="Command-Code",
        model="deepseek-v4.1-flash",
        global_overrides={"reserve_tokens": 12_000},
        model_overrides={
            "command-code/deepseek-v4.1-flash": {"reserve_tokens": 24_576},
            "command-code/*": {"reserve_tokens": 40_000},
        },
    )
    other_model = resolve_context_policy(
        1_000_000,
        output_tokens=16_384,
        provider="command-code",
        model="another-model",
        global_overrides={"reserve_tokens": 12_000},
        model_overrides={
            "command-code/deepseek-v4.1-flash": {"reserve_tokens": 24_576},
            "command-code/*": {"reserve_tokens": 40_000},
        },
    )

    assert policy.reserve_tokens == 24_576
    assert policy.trigger_threshold == 974_912
    assert other_model.reserve_tokens == 16_384
    assert other_model.trigger_threshold == 983_104


def test_unknown_window_does_not_fabricate_a_dispatch_or_compaction_decision():
    policy = resolve_context_policy(None, output_tokens=16_384)
    decision = policy.decide(100_000)

    assert policy.trigger_threshold is None
    assert decision.needs_compaction is None
    assert decision.dispatch_allowed is None


def test_inconsistent_explicit_output_or_reserve_is_a_configuration_error():
    with pytest.raises(ContextPolicyError, match="output|reserve|window"):
        resolve_context_policy(4_096, output_tokens=4_096)

    with pytest.raises(ContextPolicyError, match="reserve|window"):
        resolve_context_policy(
            4_096,
            output_tokens=1_024,
            global_overrides={"reserve_tokens": 4_096},
        )
