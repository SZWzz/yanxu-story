from __future__ import annotations

import json

import pytest

from backend.agent_policy import AgentPolicy, AgentPolicyError
from backend.agent_tools import AgentToolRegistry, TOOL_SPECS, truncate_tool_result


def test_model_visible_tool_schemas_do_not_accept_server_authority_fields() -> None:
    forbidden = {"project_id", "approval_id", "actor", "idempotency_key", "confirm", "override_args"}
    for spec in TOOL_SPECS.values():
        fields = set(spec.args_model.model_fields)
        assert fields.isdisjoint(forbidden), spec.name


def test_invalid_tool_args_are_rejected_before_domain_service_call() -> None:
    class ExplodingService:
        def run_tool(self, *_args, **_kwargs):  # pragma: no cover
            raise AssertionError("domain service must not be called")

    registry = AgentToolRegistry(
        service=ExplodingService(),
        context={"project_id": "alpha"},
        policy=AgentPolicy(project_id="alpha", session_id="session", run_id="run", attempt_id="attempt"),
    )
    with pytest.raises(AgentPolicyError, match="query"):
        registry.execute("search_project", {"query": 123})


def test_policy_blocks_third_identical_successful_call_and_cancellation() -> None:
    policy = AgentPolicy(project_id="alpha", session_id="session", run_id="run", attempt_id="attempt")
    args = {"query": "灯塔"}
    for _ in range(2):
        policy.before_tool("search_project", args)
        policy.after_tool("search_project", args, {"results": [1]})
    with pytest.raises(AgentPolicyError, match="repeat"):
        policy.before_tool("search_project", args)

    policy.cancel()
    with pytest.raises(AgentPolicyError, match="canceled"):
        policy.before_tool("search_project", args)


def test_tool_result_truncation_remains_valid_structured_json() -> None:
    result = truncate_tool_result({"results": ["灯塔" * 10000]}, max_chars=120)
    assert result["truncated"] is True
    assert result["original_length"] > 120
    json.dumps(result, ensure_ascii=False)


def test_registry_keeps_server_project_scope_out_of_model_arguments() -> None:
    class Service:
        def __init__(self):
            self.calls = []

        def run_tool(self, name, arguments, context):
            self.calls.append((name, arguments, context))
            return {"project_id": context["project_id"], "results": []}

    service = Service()
    registry = AgentToolRegistry(
        service=service,
        context={"project_id": "alpha"},
        policy=AgentPolicy(project_id="alpha", session_id="session", run_id="run", attempt_id="attempt"),
    )
    result = registry.execute("search_project", {"query": "灯塔"})
    assert result["project_id"] == "alpha"
    assert service.calls[0][1]["query"] == "灯塔"
    assert "project_id" not in service.calls[0][1]
    assert service.calls[0][2]["project_id"] == "alpha"
