"""Explicit caller caps must survive required/optional material selection.

These independent boundary probes use no model or filesystem data.
"""

from types import SimpleNamespace

from backend.agent_runtime.request_budget import estimate_context_tokens
from backend.agent_runtime.step_execution import render_manifest_prompt
from yanxu_harness.context import StepContextRefused


def test_explicit_max_bytes_cannot_be_increased_by_the_renderer() -> None:
    manifest = SimpleNamespace(
        materials=(
            SimpleNamespace(source_id="a", content="A", required=True),
            SimpleNamespace(source_id="b", content="B", required=True),
        )
    )
    try:
        rendered = render_manifest_prompt(manifest, max_bytes=10)
    except StepContextRefused:
        return
    assert rendered.byte_length <= 10, (
        f"caller limit=10, actual={rendered.byte_length}, "
        f"renderer changed its reported budget to {rendered.budget_bytes}"
    )


def test_optional_material_cannot_consume_tokens_reserved_for_later_required_material() -> None:
    manifest = SimpleNamespace(
        materials=(
            SimpleNamespace(source_id="optional", content="A" * 100, required=False),
            SimpleNamespace(source_id="required", content="B" * 100, required=True),
        )
    )
    rendered = render_manifest_prompt(manifest, max_bytes=1000, max_tokens=40)
    assert "B" * 100 in rendered.text
    assert estimate_context_tokens(rendered.text) <= 40, rendered.to_record()
