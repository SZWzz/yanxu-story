"""TA01 audit: every write-capable tool's gateway coverage.

Read-only and deterministic. For each registered tool with ``access != "read"``
it reports whether the single gateway (``AgentToolRegistry._invoke_definition``)
gives it

* an authorization decision derived from the session/author record rather than
  from the route profile (``route_free``),
* a server-owned preview (``has_preview``),
* a durable operation journal row (``journaled``), and
* a resource-version check it actually consumes (``consumes_baseline``).

``consumes_baseline`` is a static fact: the handler source mentions the frozen
``approval_baseline``. It is a coverage signal, not a behavioural proof - the
behavioural proofs live in ``tests/test_tool_access_authorization.py`` and the
existing gateway suites.

    .venv/bin/python scripts/ta01_write_gateway_audit.py --out /tmp/ta01.json
    .venv/bin/python scripts/ta01_write_gateway_audit.py --markdown
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.agent_tool_contracts import DOMAIN_RECEIPT_KEYS, JOURNALED_REPORTS, effective_tool_effects  # noqa: E402

# Candidate staging is deliberately non-canonical: it records a reviewable
# proposal and never touches canon, so it does not take an approval card. The
# candidate layer keeps its own idempotency key. Recorded here so "no gateway
# journal row" cannot be mistaken for an unaudited write path.
STAGING_EXEMPTIONS = {
    "stage_material_change": "candidate staging is non-canonical and idempotent at story_material_candidates",
    "stage_story_draft_candidate": "candidate staging is non-canonical",
    "stage_chapter_draft_segment": "chapter draft segments are session/project-scoped, non-canonical, and idempotent",
    "finalize_chapter_draft": "chapter draft finalization freezes session/project-scoped content without writing canon",
    "stage_plot_graph": "unconfirmed plot graphs use a per-turn creation key and idempotent batch operations",
    "stage_story_changeset": (
        "candidate staging is non-canonical; the pending proposal carries its own "
        "operation_id/session:turn:tool_call_id idempotency key and never writes canon"
    ),
    "delegate_staged_task": (
        "delegates a staged-collaboration child run whose outputs remain staged/reviewable and never write canon"
    ),
    "run_chapter_settlement": (
        "appends a continuity settlement observation row from prose without mutating canon, prose, or adopted blueprints"
    ),
    "run_chapter_seam_review": (
        "persists non-canonical seam review findings into story_audits/story_findings with waiver deduplication"
    ),
    "propose_canon_from_settlement": (
        "stages a pending story_changeset candidate from a fresh settlement via StoryEngineChangeService with "
        "operation-id idempotency; never commits canon and requires author adoption"
    ),
    "run_blind_reader_review": (
        "persists a blind-reader audit report and info/warning findings into story_audits/story_findings; "
        "never edits prose or canon and findings can be waived"
    ),
}


# How each registered preview binds the call to server-side resource state.
# "resource_version" means the preview freezes the target's revision/fingerprint
# and the write path re-checks it; "additive" means the operation creates a new
# record and has no prior version to bind to; "gateway_hash" means the gateway's
# own before/expected-hash binding covers it.
PREVIEW_BINDING: dict[str, str] = {
    "_preview_reviewed_action": "resource_version",
    "_preview_direct_story_write": "resource_version",
    "_preview_write_chapter": "resource_version",
    "_preview_apply_story_proposals": "recorded_versions",
    "_preview_write_file": "gateway_hash",
    "_preview_apply_patch": "gateway_hash",
    "preview_manage_skill": "gateway_hash",
    "_preview_run_bash": "command_allowlist",
    "_preview_propose_agent_memory": "additive",
    "_preview_forget_agent_memory": "resource_version",
    "_preview_run_story_narrative": "job_lease",
    "_preview_stage_story_change": "additive",
    "preview_create_goal": "additive",
    "preview_update_goal": "resource_version",
    "preview_install_attached_skill_archive": "archive_hash",
    "preview_create_story_relation_type": "additive",
    "preview_create_material_extension_field": "resource_version",
    "_preview_reject_story_proposals": "recorded_versions",
    "preview_plot_patch": "resource_version",
    "preview_plot_confirmation": "resource_version",
}

# Handlers which append a new record behind a shared preview implementation.
ADDITIVE_TOOLS = frozenset(
    {
        "create_story_audit",
        "create_story_card_set",
        "create_story_delivery",
        "create_story_narrative_run",
        "create_story_setting_run",
        "create_story_position",
        "add_story_position_precedence",
        "stage_story_draft_candidate",
        "stage_story_setting_candidates",
    }
)

TOOL_BINDINGS = {
    "stage_blueprint_proposal": "target_fingerprint",
    "update_story_card": "legacy_record_id",
    "select_story_card": "legacy_record_id",
    "replace_story_card": "legacy_record_id",
    "discard_story_card_set": "legacy_record_id",
}

ACTION_BINDINGS = {
    **{
        f"{verb}_{subject}_change": {
            "create": "additive", "update": "resource_version", "delete": "resource_version",
        }
        for verb in ("write", "stage")
        for subject in ("entity", "relationship", "fact", "thread")
    },
    **{
        name: {"create": "additive", "update": "resource_version", "archive": "resource_version"}
        for name in ("manage_chapter", "stage_chapter_change")
    },
    "manage_skill": {
        "create": "additive", "update": "gateway_hash", "edit": "gateway_hash",
        "delete": "gateway_hash", "write_file": "gateway_hash", "remove_file": "gateway_hash",
    },
    "stage_plot_graph": {"create": "turn_key", "append": "resource_version"},
}


def _source_of(function: Any) -> str:
    try:
        return inspect.getsource(function)
    except (OSError, TypeError):
        return ""


def _row(definition: Any) -> dict[str, Any]:
    handler_source = _source_of(definition.handler)
    preview_source = _source_of(definition.preview) if definition.preview is not None else ""
    journaled = bool(definition.requires_approval or definition.access == "author_action")
    consumes = "approval_baseline" in handler_source
    preview_freezes = "approval_baseline" in preview_source
    exemption = STAGING_EXEMPTIONS.get(definition.name, "")
    if journaled and definition.preview is not None:
        verdict = "covered"
    elif exemption:
        verdict = "exempt"
    else:
        verdict = "uncovered"
    preview_name = getattr(definition.preview, "__name__", "") if definition.preview else ""
    binding = TOOL_BINDINGS.get(definition.name, PREVIEW_BINDING.get(preview_name, "unknown"))
    if binding == "resource_version" and definition.name in ADDITIVE_TOOLS:
        binding = "additive"
    receipt_key = DOMAIN_RECEIPT_KEYS.get(definition.name)
    if definition.name in ACTION_BINDINGS:
        binding = "by_action"
    elif receipt_key:
        binding = "domain_receipt"
    return {
        "binding": binding,
        "action_bindings": ACTION_BINDINGS.get(definition.name, {}),
        "receipt_key": receipt_key or ("operation_id + args_hash" if journaled else ""),
        "journaled_on_new_turns": journaled or definition.name in JOURNALED_REPORTS,
        "effective_effects": list(effective_tool_effects(definition)),
        "name": definition.name,
        "access": definition.access,
        "category": definition.category,
        "requires_approval": definition.requires_approval,
        "risk_level": definition.risk_level,
        "side_effects": list(definition.side_effects),
        "auto_commit_on_approval": definition.auto_commit_on_approval,
        "model_visible": definition.model_visible,
        "legacy": definition.legacy,
        "preview_handler": getattr(definition.preview, "__name__", "") if definition.preview else "",
        "handler": getattr(definition.handler, "__name__", ""),
        "journaled": journaled,
        "has_preview": definition.preview is not None,
        "preview_freezes_baseline": preview_freezes,
        "consumes_baseline": consumes,
        "exemption": exemption,
        "verdict": verdict,
    }


def collect() -> dict[str, Any]:
    registry = build_story_tool_registry()
    rows = [_row(item) for item in registry.definitions() if item.access != "read"]
    rows.sort(key=lambda item: item["name"])
    counts: dict[str, int] = {}
    bindings: dict[str, int] = {}
    for row in rows:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        bindings[row["binding"]] = bindings.get(row["binding"], 0) + 1
    return {
        "scope": "ta01",
        "total_tools": len(registry.definitions()),
        "write_capable": len(rows),
        "verdict_counts": counts,
        "binding_counts": bindings,
        "read_effects": {
            item.name: list(effective_tool_effects(item))
            for item in registry.definitions() if item.access == "read" and effective_tool_effects(item)
        },
        "uncovered": [row["name"] for row in rows if row["verdict"] == "uncovered"],
        "rows": rows,
    }


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows)
    return "\n".join(lines)


def render_markdown(report: dict[str, Any]) -> str:
    rows = [
        [
            item["name"],
            item["access"],
            "yes" if item["requires_approval"] else "no",
            item["risk_level"],
            item["preview_handler"] or "-",
            "yes" if item["journaled"] else ("v1" if item["journaled_on_new_turns"] else "no"),
            ", ".join(f"{k}={v}" for k, v in item["action_bindings"].items()) or item["binding"],
            item["receipt_key"],
            "yes" if item["consumes_baseline"] else "no",
            item["verdict"],
        ]
        for item in report["rows"]
    ]
    table = _md_table(
        ["tool", "access", "approval", "risk", "preview", "journaled", "binding", "receipt", "handler_reads_baseline", "verdict"],
        rows,
    )
    summary = json.dumps(report["verdict_counts"], ensure_ascii=False, sort_keys=True)
    bindings = json.dumps(report["binding_counts"], ensure_ascii=False, sort_keys=True)
    reads = _md_table(
        ["read tool", "additional effects"],
        [[name, ", ".join(effects)] for name, effects in sorted(report["read_effects"].items())],
    )
    return (
        f"write-capable tools: {report['write_capable']} / {report['total_tools']}\n"
        f"verdicts: {summary}\nbindings: {bindings}\nuncovered: {report['uncovered']}\n\n{table}\n\n{reads}\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="write the full JSON report here")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    report = collect()
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.markdown or not args.out:
        sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
