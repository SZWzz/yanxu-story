#!/usr/bin/env python3
"""Read-only contract probe: does the installed yanxu_harness satisfy the host?

Background
==========

HA00 (``docs/superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md``)
had to find out what actually breaks when StoryIDE's virtual environment moves
from the in-tree ``packages/agent-harness`` (0.1.0a1) to the independent
``yanxu-harness`` release artifact (0.2.0a1). Running the whole suite answers
"how many tests fail"; this probe answers "which host-facing names and fields
the host still reaches for", which is what the adaptation work has to close.

It imports exactly the names the host adapter imports (``backend/agent_runtime``,
``backend/agent_service.py``, ``backend/agent_tool_outcomes.py``) plus the module
identities the ``backend.agent_core`` shim promises, and prints a JSON report. It
never writes anything, never opens a project database and never calls a provider.

Usage::

    .venv/bin/python scripts/ha00_harness_contract_probe.py            # installed package
    PYTHONPATH=packages/agent-harness/src .venv/bin/python scripts/ha00_harness_contract_probe.py

Exit codes: 0 every checked name resolved, 1 at least one host-facing name is
missing (the report names it). A non-zero exit is expected while HA01/HA03 are
still open; it is a measurement, not a gate on its own.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import sys
from typing import Any

#: ``(module, names)`` the host adapter imports today.
HOST_IMPORTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("yanxu_harness", ("__version__",)),
    ("yanxu_harness.core", (
        "AgentContext",
        "AssistantMessage",
        "ToolCall",
        "ToolResultMessage",
        "UserMessage",
        "TextContent",
        "Model",
        "StopReason",
    )),
    ("yanxu_harness.core.agent_loop", ("AgentLoopConfig",)),
    ("yanxu_harness.core.messages", ("content_text", "get_current_tools")),
    ("yanxu_harness.core.types", ("block_from_json", "message_from_json", "message_to_json")),
    ("yanxu_harness.core.cancellation", ("CancellationToken",)),
    ("yanxu_harness.decisions", ("DecisionBudget", "DecisionCache", "ModelDecisionRouter")),
    ("yanxu_harness.errors", ("ContractError", "OutcomeUnknown")),
    ("yanxu_harness.runtime", ("Cancellation", "Principal", "RunContext", "RunIdentity")),
    ("yanxu_harness.tools", (
        "EffectState",
        "InvocationStatus",
        "ToolDefinition",
        "ToolEffect",
        "ToolGateway",
        "ToolInvocation",
        "ToolRegistry",
    )),
    ("yanxu_harness.tools.execution", (
        "AdmissionDecision",
        "AdmissionResult",
        "EffectState",
        "ObservedOperation",
        "OperationObservation",
        "ToolIntent",
        "ToolReceipt",
    )),
    ("yanxu_harness.tools", ("RecoverableLedger",)),
    ("yanxu_harness.tools.outcomes", ("ToolArgsInvalid", "ToolCancelled", "ToolDeferred", "ToolRejected")),
    ("yanxu_harness.tools.policy", ("Approval",)),
)

#: ``backend.agent_core`` shim: the legacy path must resolve to the *same module
#: object* as the package, or ``monkeypatch.setattr`` and ``isinstance`` split.
SHIM_MODULES: tuple[str, ...] = (
    "agent",
    "agent_loop",
    "cancellation",
    "events",
    "messages",
    "queues",
    "stream",
    "tool_execution",
    "types",
)

#: Names the host reaches for on the loop module. HA00 found the private `_run_loop` gone in
#: 0.2.0a1 and the boundary test re-anchored onto the public entry points (see D2 in
#: `docs/implementation/standalone-harness-adoption-contracts.md`).
HOST_LOOP_ENTRY_POINTS: tuple[str, ...] = (
    "run_agent_loop",
    "run_agent_loop_continue",
)

#: Keyword arguments the host passes to ``AgentLoopConfig`` today. `project_context` used to be
#: in this list: 0.2.0a1 removed it (HA00 difference D1) and the host now calls its own budget
#: gate instead (HA01 bridge), so an entry that still demanded it would report a failure the
#: product does not have any more.
HOST_LOOP_CONFIG_KWARGS: tuple[str, ...] = (
    "stream_fn",
    "tools",
    "argument_validator",
    "should_stop_after_turn",
    "max_turns",
    "model",
    "reasoning",
    "on_tool_batch_complete",
    "get_follow_ups",
)

#: HA00 differences this probe deliberately does **not** flag as failures, with the reason. Kept in
#: the report so a reader of the JSON does not mistake “absent here” for “no such difference exists”.
KNOWN_CONTRACT_DELTAS: dict[str, str] = {
    "AgentLoopConfig.project_context": (
        "0.2.0a1 removed it (D1); the host projects inside its own budget gate instead (HA01)"
    ),
    "core.agent_loop._run_loop": (
        "0.2.0a1 dropped the private helper (D2); hosts use run_agent_loop/_result/_continue"
    ),
    "AgentLoopConfig.prepare_context": (
        "0.2.0a1's managed context path (D6); the host does NOT wire it yet — HA03"
    ),
}


def _resolved(module_name: str) -> str:
    try:
        return str(getattr(importlib.import_module(module_name), "__file__", ""))
    except Exception as exc:  # pragma: no cover - diagnostic path
        return f"<import error: {type(exc).__name__}: {exc}>"


def main() -> int:
    report: dict[str, Any] = {
        "host_imports": {},
        "shim_identity": {},
        "loop_entry_points": {},
        "loop_config": {},
        "known_contract_deltas": KNOWN_CONTRACT_DELTAS,
    }
    missing: list[str] = []

    import yanxu_harness

    report["version"] = getattr(yanxu_harness, "__version__", None)
    report["file"] = _resolved("yanxu_harness")

    for module_name, names in HOST_IMPORTS:
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            report["host_imports"][module_name] = {"error": f"{type(exc).__name__}: {exc}"}
            missing.extend(f"{module_name}:{name}" for name in names)
            continue
        entry: dict[str, str] = {}
        for name in names:
            if hasattr(module, name):
                entry[name] = "ok"
            else:
                entry[name] = "MISSING"
                missing.append(f"{module_name}:{name}")
        report["host_imports"][module_name] = entry

    try:
        legacy = importlib.import_module("backend.agent_core")
        authoritative = importlib.import_module("yanxu_harness.core")
    except Exception as exc:  # pragma: no cover - diagnostic path
        report["shim_identity"]["error"] = f"{type(exc).__name__}: {exc}"
    else:
        for name in SHIM_MODULES:
            try:
                same = importlib.import_module(f"backend.agent_core.{name}") is importlib.import_module(
                    f"yanxu_harness.core.{name}"
                )
            except Exception as exc:
                report["shim_identity"][name] = f"{type(exc).__name__}: {exc}"
                missing.append(f"backend.agent_core.{name}")
                continue
            report["shim_identity"][name] = "same module object" if same else "SPLIT"
            if not same:
                missing.append(f"backend.agent_core.{name}")
        report["shim_identity"]["AgentContext"] = legacy.AgentContext is authoritative.AgentContext

    for entry in HOST_LOOP_ENTRY_POINTS:
        module = importlib.import_module("yanxu_harness.core.agent_loop")
        present = hasattr(module, entry)
        report["loop_entry_points"][entry] = "ok" if present else "MISSING"
        if not present:
            missing.append(f"yanxu_harness.core.agent_loop.{entry}")

    for module_name in ("yanxu_harness.core", "yanxu_harness.core.agent_loop", "yanxu_harness.core.loop_config"):
        try:
            loop_config = getattr(importlib.import_module(module_name), "AgentLoopConfig")
        except AttributeError:
            continue
        break
    fields = [f.name for f in dataclasses.fields(loop_config)] if dataclasses.is_dataclass(loop_config) else []
    report["loop_config"]["fields"] = fields
    report["loop_config"]["host_kwargs"] = {
        name: ("ok" if name in fields else "MISSING") for name in HOST_LOOP_CONFIG_KWARGS
    }
    missing.extend(f"AgentLoopConfig.{name}" for name in HOST_LOOP_CONFIG_KWARGS if name not in fields)

    report["missing"] = missing
    print(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
