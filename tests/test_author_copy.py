"""The catalog and the creation dialog must use the same writing vocabulary."""

from backend.agent_environment import AVAILABLE_VERIFIERS, SOUL_TEMPLATES
from backend.story_simulation_rules import SIMULATION_PRESETS


def test_chapter_helper_explains_that_changes_are_proposed_for_review():
    template = next(item for item in SOUL_TEMPLATES if item["id"] == "settlement_steward")
    assert template["label"] == "章末回顾与设定核对员"
    assert "衔接" in template["description"]
    assert "待审" in template["description"]


def test_role_preview_explains_checks_without_internal_names():
    checks = {item["id"]: item["label"] for item in AVAILABLE_VERIFIERS}
    assert checks["pov_leak_guard"] == "检查角色是否说漏了秘密"
    assert checks["non_empty"] == "检查空白回复"
    assert all("Agent" not in item["description"] for item in SIMULATION_PRESETS)


def test_approval_modes_explain_when_editing_requires_confirmation(monkeypatch):
    from backend.http.routers import simulations

    monkeypatch.setattr(simulations, "_require_project_exists", lambda project_id: None)
    modes = simulations.get_agent_capabilities("draft")["approval_modes"]
    hints = {mode["id"]: mode["description"] for mode in modes}
    assert "修改前先问你" in hints["ask"]
    assert "改正文" in hints["auto"]
    assert "删除" in hints["full"]


def test_disabled_provider_points_to_the_settings_label(monkeypatch):
    from backend import agent_environment

    monkeypatch.setattr(agent_environment, "is_provider_disabled", lambda name: True)
    endpoint, error = agent_environment._resolve_single_provider_endpoint(
        "openai", "", profile_overrides={}
    )
    assert endpoint is None
    assert "已停用" in error
    assert "模型服务" in error
    assert "凭据池" not in error
