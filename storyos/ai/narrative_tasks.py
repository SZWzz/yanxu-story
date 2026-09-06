"""Typed request builders and validators for narrative generation jobs."""

from __future__ import annotations

from typing import Any

from .provider import InvalidModelOutput, ModelRequest, ModelResult
from ..storage.db import json_dumps


def _context_text(context: dict) -> str:
    if not isinstance(context, dict) or not str(context.get("model_input", "")).strip():
        raise ValueError("context.model_input is required")
    return str(context["model_input"])


def build_direction_request(context: dict, cards: dict, *, option_count: int = 3) -> ModelRequest:
    _context_text(context)
    if not isinstance(cards, dict) or not isinstance(cards.get("cards"), list) or not cards["cards"]:
        raise ValueError("cards.cards is required")
    if not isinstance(option_count, int) or isinstance(option_count, bool) or option_count < 1 or option_count > 3:
        raise ValueError("option_count must be between 1 and 3")
    prompt = """You are StoryIDE's narrative director. Propose distinct chapter directions from the supplied cards and story context. Return JSON only with an options array. Each option must include title, logline, beats, character_impacts, thread_impacts, risks, canon_proposals, and next_hook. Do not alter canon directly; put changes in canon_proposals.\n\n""" + json_dumps({"option_count": option_count, "cards": cards, "context": context})
    return ModelRequest(prompt=prompt, output_mode="json", model="narrative-director", max_tokens=2400, metadata={"task": "chapter.direction.generate", "option_count": option_count})


def _list_field(option: dict, key: str) -> list:
    value = option.get(key, [])
    if not isinstance(value, list):
        raise InvalidModelOutput(f"direction option field must be a list: {key}")
    return value


def _validate_reference(item: object, key: str) -> None:
    if not isinstance(item, dict):
        raise InvalidModelOutput(f"{key} references must be objects")
    reference = item.get(key)
    if reference is not None and (not isinstance(reference, str) or not reference.startswith(f"{key.split('_')[0]}-")):
        raise InvalidModelOutput(f"invalid {key} reference")


def validate_direction_output(output: object) -> dict:
    if not isinstance(output, dict) or not isinstance(output.get("options"), list):
        raise InvalidModelOutput("direction output must contain options")
    options = output["options"]
    if not 1 <= len(options) <= 3:
        raise InvalidModelOutput("direction output must contain one to three options")
    normalized: list[dict[str, Any]] = []
    titles: set[str] = set()
    for raw in options:
        if not isinstance(raw, dict) or not str(raw.get("title", "")).strip():
            raise InvalidModelOutput("direction option title is required")
        title = str(raw["title"]).strip()
        if title in titles:
            raise InvalidModelOutput("direction option titles must be distinct")
        titles.add(title)
        character_impacts = _list_field(raw, "character_impacts")
        thread_impacts = _list_field(raw, "thread_impacts")
        canon_proposals = _list_field(raw, "canon_proposals")
        for item in character_impacts:
            _validate_reference(item, "entity_id")
        for item in thread_impacts:
            _validate_reference(item, "thread_id")
        normalized.append(
            {
                "title": title,
                "logline": str(raw.get("logline", "")),
                "beats": _list_field(raw, "beats"),
                "character_impacts": character_impacts,
                "thread_impacts": thread_impacts,
                "risks": _list_field(raw, "risks"),
                "canon_proposals": canon_proposals,
                "next_hook": str(raw.get("next_hook", "")),
            }
        )
    return {"options": normalized}


def build_outline_request(context: dict, decision: dict) -> ModelRequest:
    _context_text(context)
    if not isinstance(decision, dict) or not decision.get("selected_ids"):
        raise ValueError("decision.selected_ids is required")
    prompt = """Build a chapter outline from the author's selected direction. Return JSON only with ordered beats and a measurable exit_state. Keep all canon changes as proposals.\n\n""" + json_dumps({"decision": decision, "context": context})
    return ModelRequest(prompt=prompt, output_mode="json", model="narrative-outliner", max_tokens=2200, metadata={"task": "chapter.outline.generate"})


def validate_outline_output(output: object) -> dict:
    if not isinstance(output, dict):
        raise InvalidModelOutput("outline output must be an object")
    beats = output.get("beats", output.get("sections"))
    if not isinstance(beats, list) or not beats:
        raise InvalidModelOutput("outline output must contain beats")
    return {"beats": beats, "exit_state": output.get("exit_state", ""), "proposals": output.get("proposals", []) if isinstance(output.get("proposals", []), list) else []}


def build_draft_request(context: dict, outline: dict) -> ModelRequest:
    _context_text(context)
    if not isinstance(outline, dict) or not isinstance(outline.get("beats"), list) or not outline["beats"]:
        raise ValueError("outline.beats is required")
    prompt = """Write a chapter draft that follows the approved outline and context. Return plain text only. Do not invent canon facts outside the supplied outline; flag uncertain additions for review in metadata rather than changing canon.\n\n""" + json_dumps({"outline": outline, "context": context})
    return ModelRequest(prompt=prompt, output_mode="text", model="narrative-drafter", max_tokens=6000, metadata={"task": "chapter.draft.generate"})


def validate_draft_output(result: ModelResult) -> str:
    if not isinstance(result, ModelResult):
        raise InvalidModelOutput("draft result is invalid")
    text = result.output
    if not isinstance(text, str) or not text.strip():
        raise InvalidModelOutput("draft output must be non-empty plain text")
    return text


def build_audit_request(context: dict, draft: str) -> ModelRequest:
    _context_text(context)
    if not isinstance(draft, str) or not draft.strip():
        raise ValueError("draft is required")
    prompt = """Audit this draft against the story context. Return JSON only with findings containing rule_id, severity, message, and source_refs. Never rewrite the draft.\n\n""" + json_dumps({"context": context, "draft": draft})
    return ModelRequest(prompt=prompt, output_mode="json", model="narrative-auditor", max_tokens=2400, metadata={"task": "chapter.continuity.audit"})


def validate_audit_output(output: object) -> dict:
    """Validate the review-only shape returned by a continuity auditor."""

    if not isinstance(output, dict):
        raise InvalidModelOutput("audit output must be an object")
    findings = output.get("findings")
    proposals = output.get("proposals")
    if not isinstance(findings, list) or not isinstance(proposals, list):
        raise InvalidModelOutput("audit output must contain findings and proposals")
    normalized_findings: list[dict[str, Any]] = []
    for finding in findings:
        if not isinstance(finding, dict):
            raise InvalidModelOutput("audit findings must be objects")
        rule_id = str(finding.get("rule_id", "")).strip()
        severity = str(finding.get("severity", "")).strip()
        message = str(finding.get("message", "")).strip()
        source_refs = finding.get("source_refs", [])
        if not rule_id or not severity or not message or not isinstance(source_refs, list):
            raise InvalidModelOutput("audit finding requires rule_id, severity, message, and source_refs")
        normalized_findings.append(
            {
                "rule_id": rule_id,
                "rule_version": str(finding.get("rule_version", "1")),
                "severity": severity,
                "message": message,
                "source_refs": source_refs,
            }
        )
    normalized_proposals: list[dict[str, Any]] = []
    for proposal in proposals:
        if not isinstance(proposal, dict):
            raise InvalidModelOutput("audit proposals must be objects")
        proposal_type = str(proposal.get("proposal_type", "")).strip()
        payload = proposal.get("payload")
        source_refs = proposal.get("source_refs", [])
        if not proposal_type or not isinstance(payload, dict) or not isinstance(source_refs, list):
            raise InvalidModelOutput("audit proposal requires proposal_type, payload, and source_refs")
        normalized_proposals.append(
            {"proposal_type": proposal_type, "payload": payload, "source_refs": source_refs}
        )
    return {"findings": normalized_findings, "proposals": normalized_proposals}
