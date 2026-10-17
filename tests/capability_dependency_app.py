"""Isolated browser-test app with one missing capability dependency edge."""

from dataclasses import replace

from backend.agent_runtime import runner
from backend.main import app


# Keep the normal app, registry, router, Provider, and settlement path. Only this
# test process's catalog says story.semantics depends on an unregistered group.
runner.ROUTING_CAPABILITIES = tuple(
    replace(capability, requires=(*capability.requires, "test.missing_dependency"))
    if capability.id == "story.semantics"
    else capability
    for capability in runner.ROUTING_CAPABILITIES
)
