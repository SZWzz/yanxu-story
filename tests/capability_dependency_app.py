"""Isolated browser-test app with one missing capability dependency edge."""

from dataclasses import replace

from backend.agent_runtime import declaration_plan, runner, tool_exposure_controller
from backend.main import app


# Keep the normal app, registry, router, Provider, and settlement path. Only this
# test process's catalog says story.semantics depends on an unregistered group.
_PATCHED_CAPABILITIES = tuple(
    replace(capability, requires=(*capability.requires, "test.missing_dependency"))
    if capability.id == "story.semantics"
    else capability
    for capability in runner.ROUTING_CAPABILITIES
)
runner.ROUTING_CAPABILITIES = _PATCHED_CAPABILITIES
tool_exposure_controller.ROUTING_CAPABILITIES = _PATCHED_CAPABILITIES
# DeclarationPlan.resolve reads this index, built once when the module was imported.
declaration_plan._CAPABILITIES = {item.id: item for item in _PATCHED_CAPABILITIES}
