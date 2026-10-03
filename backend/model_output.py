"""Story task output protocol and validation of provider output."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .provider_contracts import InvalidModelOutput, ModelRequest


STORY_TASK_OUTPUT_PROTOCOL_VERSION = 2


STORY_TASK_OUTPUT_SHAPES: dict[str, dict[str, str]] = {
    "setting": {"candidates": "non_empty_array"},
    "direction": {"direction": "non_empty_string"},
    "outline": {"outline": "non_empty_string"},
    "draft": {"draft": "non_empty_string"},
    "review": {"findings": "array", "goal_results": "array"},
}


STORY_SETTING_CANDIDATE_FIELDS = ("kind", "type", "payload", "risks")


STORY_SETTING_PAYLOAD_FIELDS = {
    "entity": ("kind", "entity_kind", "name", "summary", "aliases", "status", "metadata"),
    "relationship": (
        "source_entity_id", "source_name", "target_entity_id", "target_name",
        "relation_type", "type", "direction", "evidence", "status", "valid_from",
        "valid_to", "visibility", "confidence", "notes", "metadata",
    ),
    "fact": (
        "subject_entity_id", "subject_name", "predicate", "object_entity_id",
        "object_value", "status", "evidence", "valid_from", "valid_to",
        "confidence", "notes", "metadata",
    ),
    "thread": ("title", "name", "summary", "status", "entity_ids", "chapter_ids", "metadata"),
}


STORY_SETTING_PAYLOAD_REQUIRED_ANY = {
    "entity": (("kind", "entity_kind"), ("name",)),
    "relationship": (
        ("source_entity_id", "source_name"),
        ("target_entity_id", "target_name"),
        ("relation_type", "type"),
    ),
    "fact": (
        ("subject_entity_id", "subject_name"),
        ("predicate",),
        ("object_entity_id", "object_value"),
    ),
    "thread": (("title", "name"),),
}


STORY_SETTING_RISK_FIELDS = ("code", "severity", "message")


STORY_REVIEW_FINDING_FIELDS = ("rule_id", "severity", "message", "source")


STORY_REVIEW_SEVERITIES = ("error", "warning", "info")


STORY_REVIEW_GOAL_RESULT_FIELDS = ("goal_id", "status", "reason", "evidence")


STORY_REVIEW_GOAL_STATUSES = ("completed", "unmet", "unknown")


STORY_REVIEW_GOAL_EVIDENCE_FIELDS = ("quote", "start", "end", "revision_id")


STORY_TASK_CONTRACTS: dict[str, tuple[str, ...]] = {
    task: tuple(fields) for task, fields in STORY_TASK_OUTPUT_SHAPES.items()
}


def story_task_output_protocol(task: str) -> dict[str, Any]:
    normalized = str(task or "").strip()
    if normalized not in STORY_TASK_OUTPUT_SHAPES:
        raise ValueError(f"unsupported story task: {normalized}")
    fields = STORY_TASK_OUTPUT_SHAPES[normalized]
    is_text = normalized == "draft"
    protocol: dict[str, Any] = {
        "version": 3 if normalized == "review" else STORY_TASK_OUTPUT_PROTOCOL_VERSION,
        "format": "markdown_text" if is_text else "json_object",
        "required_fields": [] if is_text else list(fields),
        "allowed_fields": [] if is_text else list(fields),
        "field_types": {} if is_text else dict(fields),
    }
    if normalized == "setting":
        protocol["nested_schemas"] = {
            "candidates": {
                "items": {
                    "required_any": [["kind", "type"], ["payload"]],
                    "allowed_fields": list(STORY_SETTING_CANDIDATE_FIELDS),
                    "payload_by_kind": {
                        kind: {
                            "required_any": [list(group) for group in groups],
                            "allowed_fields": list(allowed),
                        }
                        for kind, allowed in STORY_SETTING_PAYLOAD_FIELDS.items()
                        for groups in (STORY_SETTING_PAYLOAD_REQUIRED_ANY[kind],)
                    },
                    "risks": {
                        "item_required_fields": ["code"],
                        "item_allowed_fields": list(STORY_SETTING_RISK_FIELDS),
                    },
                }
            }
        }
    elif normalized == "review":
        protocol["nested_schemas"] = {
            "findings": {
                "items": {
                    "required_fields": ["rule_id", "severity", "message"],
                    "allowed_fields": list(STORY_REVIEW_FINDING_FIELDS),
                    "severity_values": list(STORY_REVIEW_SEVERITIES),
                    "source_type": "object",
                }
            },
            "goal_results": {
                "items": {
                    "required_fields": list(STORY_REVIEW_GOAL_RESULT_FIELDS),
                    "allowed_fields": list(STORY_REVIEW_GOAL_RESULT_FIELDS),
                    "status_values": list(STORY_REVIEW_GOAL_STATUSES),
                    "evidence": {
                        "item_required_fields": list(STORY_REVIEW_GOAL_EVIDENCE_FIELDS),
                        "item_allowed_fields": list(STORY_REVIEW_GOAL_EVIDENCE_FIELDS),
                        "locator": "zero-based Python string offsets into the frozen chapter revision",
                    },
                }
            },
        }
        protocol["report_rules"] = {
            "goal_ids": "use only the frozen ids in chapter_goal_review; cover each configured goal exactly once",
            "no_configured_goals": "return an empty goal_results array; never invent targets",
            "statuses": list(STORY_REVIEW_GOAL_STATUSES),
            "evidence": "completed and unmet require verbatim current-body evidence; unknown may have no evidence",
            "assessment": "model status is a proposal for author review, not a verified semantic fact",
        }
    elif normalized == "draft":
        protocol["response_constraints"] = {"non_empty": True}
    return protocol


@dataclass(frozen=True)
class StoryTaskContract:
    """Typed metadata binding an AI result to author-visible source state."""

    task: str
    project_id: str
    input_fingerprint: str
    prompt: str
    chapter_id: str | None = None
    chapter_revision_id: str | None = None
    story_commit_id: str | None = None

    def request(self, *, output_mode: str = "json", model: str = "") -> ModelRequest:
        if self.task not in STORY_TASK_CONTRACTS:
            raise ValueError(f"unsupported story task: {self.task}")
        if not self.input_fingerprint.strip():
            raise ValueError("input_fingerprint is required")
        return ModelRequest(
            task=self.task,
            prompt=self.prompt,
            output_mode=output_mode,
            model=model,
            project_id=self.project_id,
            input_fingerprint=self.input_fingerprint,
            chapter_id=self.chapter_id,
            chapter_revision_id=self.chapter_revision_id,
            story_commit_id=self.story_commit_id,
        )


def _reject_unknown_fields(value: Mapping[str, Any], allowed: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise InvalidModelOutput(
            f"story task {label} has unsupported fields: " + ", ".join(str(item) for item in unknown)
        )


def _require_any_non_empty_text(
    value: Mapping[str, Any], groups: tuple[tuple[str, ...], ...], label: str
) -> None:
    for group in groups:
        if not any(isinstance(value.get(field), str) and value[field].strip() for field in group):
            raise InvalidModelOutput(
                f"story task {label} requires one non-empty field from: " + ", ".join(group)
            )


def _validate_evidence_items(value: Any, label: str) -> None:
    if not isinstance(value, list):
        raise InvalidModelOutput(f"story task {label} must be an array")
    allowed = ("source", "locator", "quote", "revision_id", "start", "end")
    for index, item in enumerate(value):
        item_label = f"{label}[{index}]"
        if not isinstance(item, Mapping):
            raise InvalidModelOutput(f"story task {item_label} must be an object")
        _reject_unknown_fields(item, allowed, item_label)
        if not isinstance(item.get("source"), str) or not item["source"].strip():
            raise InvalidModelOutput(f"story task {item_label}.source must be non-empty text")
        for field in allowed[1:]:
            member = item.get(field)
            if member is not None and not isinstance(member, (str, int)):
                raise InvalidModelOutput(f"story task {item_label}.{field} must be text or an integer")


def _validate_setting_candidate(candidate: Any, index: int) -> None:
    label = f"setting candidate[{index}]"
    if not isinstance(candidate, Mapping):
        raise InvalidModelOutput(f"story task {label} must be an object")
    _reject_unknown_fields(candidate, STORY_SETTING_CANDIDATE_FIELDS, label)
    if "kind" in candidate and "type" in candidate and candidate["kind"] != candidate["type"]:
        raise InvalidModelOutput(f"story task {label}.kind and type cannot disagree")
    kind = candidate.get("kind", candidate.get("type"))
    if not isinstance(kind, str) or kind not in STORY_SETTING_PAYLOAD_FIELDS:
        raise InvalidModelOutput(f"story task {label}.kind is unsupported")
    payload = candidate.get("payload")
    if not isinstance(payload, Mapping):
        raise InvalidModelOutput(f"story task {label}.payload must be an object")
    _reject_unknown_fields(payload, STORY_SETTING_PAYLOAD_FIELDS[kind], f"{label}.payload")
    _require_any_non_empty_text(
        payload, STORY_SETTING_PAYLOAD_REQUIRED_ANY[kind], f"{label}.payload"
    )
    for left, right in (
        ("kind", "entity_kind"),
        ("relation_type", "type"),
        ("source_entity_id", "source_name"),
        ("target_entity_id", "target_name"),
        ("subject_entity_id", "subject_name"),
        ("title", "name"),
    ):
        if left in payload and right in payload:
            raise InvalidModelOutput(
                f"story task {label}.payload cannot include both {left} and {right}"
            )
    text_fields = {
        "entity": ("kind", "entity_kind", "name", "summary", "status"),
        "relationship": (
            "source_entity_id", "source_name", "target_entity_id", "target_name",
            "relation_type", "type", "direction", "status", "valid_from", "valid_to",
            "visibility", "confidence", "notes",
        ),
        "fact": (
            "subject_entity_id", "subject_name", "predicate", "object_entity_id",
            "object_value", "status", "valid_from", "valid_to", "confidence", "notes",
        ),
        "thread": ("title", "name", "summary", "status"),
    }[kind]
    for field in text_fields:
        member = payload.get(field)
        if member is not None and not isinstance(member, str):
            raise InvalidModelOutput(f"story task {label}.payload.{field} must be text")
    for field in ("metadata",):
        if field in payload and not isinstance(payload[field], Mapping):
            raise InvalidModelOutput(f"story task {label}.payload.{field} must be an object")
    list_fields = {
        "entity": ("aliases",),
        "relationship": (),
        "fact": (),
        "thread": ("entity_ids", "chapter_ids"),
    }[kind]
    for field in list_fields:
        if field in payload and (
            not isinstance(payload[field], list)
            or any(not isinstance(item, str) or not item.strip() for item in payload[field])
        ):
            raise InvalidModelOutput(f"story task {label}.payload.{field} must be an array of non-empty strings")
    if "evidence" in payload:
        _validate_evidence_items(payload["evidence"], f"{label}.payload.evidence")
    risks = candidate.get("risks", [])
    if not isinstance(risks, list):
        raise InvalidModelOutput(f"story task {label}.risks must be an array")
    for risk_index, risk in enumerate(risks):
        risk_label = f"{label}.risks[{risk_index}]"
        if not isinstance(risk, Mapping):
            raise InvalidModelOutput(f"story task {risk_label} must be an object")
        _reject_unknown_fields(risk, STORY_SETTING_RISK_FIELDS, risk_label)
        if not isinstance(risk.get("code"), str) or not risk["code"].strip():
            raise InvalidModelOutput(f"story task {risk_label}.code must be non-empty text")
        for field in ("severity", "message"):
            if field in risk and not isinstance(risk[field], str):
                raise InvalidModelOutput(f"story task {risk_label}.{field} must be text")


def _validate_review_findings(findings: list[Any]) -> None:
    for index, finding in enumerate(findings):
        label = f"review finding[{index}]"
        if not isinstance(finding, Mapping):
            raise InvalidModelOutput(f"story task {label} must be an object")
        _reject_unknown_fields(finding, STORY_REVIEW_FINDING_FIELDS, label)
        for field in ("rule_id", "severity", "message"):
            if not isinstance(finding.get(field), str) or not finding[field].strip():
                raise InvalidModelOutput(f"story task {label}.{field} must be non-empty text")
        if finding["severity"] not in STORY_REVIEW_SEVERITIES:
            raise InvalidModelOutput(f"story task {label}.severity is unsupported")
        if "source" in finding and not isinstance(finding["source"], Mapping):
            raise InvalidModelOutput(f"story task {label}.source must be an object")


def _validate_review_goal_results(goal_results: list[Any]) -> None:
    for index, result in enumerate(goal_results):
        label = f"review goal result[{index}]"
        if not isinstance(result, Mapping):
            raise InvalidModelOutput(f"story task {label} must be an object")
        _reject_unknown_fields(result, STORY_REVIEW_GOAL_RESULT_FIELDS, label)
        for field in ("goal_id", "status", "reason"):
            if not isinstance(result.get(field), str) or not result[field].strip():
                raise InvalidModelOutput(f"story task {label}.{field} must be non-empty text")
        if result["status"] not in STORY_REVIEW_GOAL_STATUSES:
            raise InvalidModelOutput(f"story task {label}.status is unsupported")
        evidence = result.get("evidence")
        if not isinstance(evidence, list):
            raise InvalidModelOutput(f"story task {label}.evidence must be an array")
        for evidence_index, item in enumerate(evidence):
            evidence_label = f"{label}.evidence[{evidence_index}]"
            if not isinstance(item, Mapping):
                raise InvalidModelOutput(f"story task {evidence_label} must be an object")
            _reject_unknown_fields(item, STORY_REVIEW_GOAL_EVIDENCE_FIELDS, evidence_label)
            if not isinstance(item.get("quote"), str) or not item["quote"]:
                raise InvalidModelOutput(f"story task {evidence_label}.quote must be non-empty text")
            if (
                isinstance(item.get("start"), bool)
                or not isinstance(item.get("start"), int)
                or isinstance(item.get("end"), bool)
                or not isinstance(item.get("end"), int)
            ):
                raise InvalidModelOutput(f"story task {evidence_label} start and end must be integers")
            if not isinstance(item.get("revision_id"), str) or not item["revision_id"].strip():
                raise InvalidModelOutput(f"story task {evidence_label}.revision_id must be non-empty text")


def validate_story_output(contract: StoryTaskContract, output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise InvalidModelOutput("story task output must be an object")
    fields = STORY_TASK_OUTPUT_SHAPES.get(contract.task)
    if fields is None:
        raise InvalidModelOutput(f"unsupported story task: {contract.task}")
    missing = [field for field in fields if field not in output]
    if missing:
        raise InvalidModelOutput("story task output is missing: " + ", ".join(missing))
    unknown = sorted(set(output) - set(fields))
    if unknown:
        raise InvalidModelOutput("story task output has unsupported fields: " + ", ".join(unknown))
    for field, shape in fields.items():
        value = output[field]
        if shape == "non_empty_string" and (not isinstance(value, str) or not value.strip()):
            raise InvalidModelOutput(f"story task output field {field} must be a non-empty string")
        if shape == "array" and not isinstance(value, list):
            raise InvalidModelOutput(f"story task output field {field} must be an array")
        if shape == "non_empty_array" and (not isinstance(value, list) or not value):
            raise InvalidModelOutput(f"story task output field {field} must be a non-empty array")
    if contract.task == "setting":
        for index, candidate in enumerate(output["candidates"]):
            _validate_setting_candidate(candidate, index)
    elif contract.task == "review":
        _validate_review_findings(output["findings"])
        _validate_review_goal_results(output["goal_results"])
    return dict(output)
