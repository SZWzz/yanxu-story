"""Agent 资料变更候选（AM21）。

候选只落 pending，等作者预览/采用。模型暂存时只能使用模型可见资料和字段；
扩展字段值采用时重新检查字段定义版本，避免把过期值写进正典。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .agent_limits import serialized_size
from .story_material_operations import operation_hash, run_with_receipt
from .story_material_profile_schema import (
    PROFILE_FIELDS,
    material_profile_values,
    normalize_profile_patch,
    schema_revision,
)
from .story_material_field_rules import MATERIAL_FIELD_LABEL_MAX_CHARS, normalize_value
from .story_material_scope import material_model_decision
from .story_state_base import StoryStateError

CANDIDATE_KIND = "material_update"
MAX_TEXT = 12_000
MAX_SUGGESTIONS = 10
MAX_SUGGESTION_TEXT = 200
MAX_ALLOWED_SUGGESTION_KIND = 40
MAX_PAYLOAD = 100_000
NEW_ATTRIBUTE_PATH_PREFIX = "new_attribute:"
EXTENSION_VALUE_PATH_PREFIX = "extension_value:"

ALLOWED_CHANGE_KEYS: tuple[str, ...] = (
    "name", "summary", "profile", "new_attribute_suggestions", "extension_values"
)
# 还能被作者采用的候选状态：`accepted` 只是“点过接受”，通用审批面板只改状态、不写资料。
ADOPTABLE_STATUSES: frozenset[str] = frozenset({"pending", "accepted"})
ALLOWED_SUGGESTION_KEYS: tuple[str, ...] = ("name", "kind", "note", "value")

AUTHOR_ONLY_REFUSAL = (
    "material_not_model_visible: author-only material is not available to the model"
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def load_target(store: Any, entity_id: Any) -> dict[str, Any]:
    """模型侧读候选目标：条目必须在，**而且必须对模型可用**。

    作者 custom（`author_only` 绑定）与 `generic` 条目一律拒绝，理由固定、不回显
    名字/正文/候选内容 —— 模型连“这里有一条叫什么的资料”都不该知道。
    """

    clean_id = _text(entity_id)
    if not clean_id:
        raise StoryStateError("material_change_requires_entity_id")
    entity = store.get_entity(clean_id)
    if entity is None:
        raise StoryStateError("material target not found")
    decision = material_model_decision(store, "entity", clean_id)
    if decision is not None and not decision.get("allowed"):
        raise StoryStateError(AUTHOR_ONLY_REFUSAL)
    return entity


def load_apply_target(store: Any, entity_id: Any) -> dict[str, Any]:
    """作者侧（预览/采用）读目标：**只问条目还在不在**，不问模型可见性。

    模型可见性闸门属于**暂存**那一侧（`load_target`）；作者预览/采用是自己的决定，
    而候选能出现在这里，说明它暂存时已经过闸门（或作者自己经审批入口造的）。
    混用会把作者挡在自己的资料外面 —— 实测就是这样被浏览器端到端用例逮住的。
    """

    clean_id = _text(entity_id)
    if not clean_id:
        raise StoryStateError("material_change_requires_entity_id")
    entity = store.get_entity(clean_id)
    if entity is None:
        raise StoryStateError("material target not found")
    return entity


def bounded_changes(changes: Any, *, entity_kind: str | None = None) -> dict[str, Any]:
    """Validate scalar, preset-profile, and staged custom-field changes."""

    if changes is None:
        return {}
    if not isinstance(changes, Mapping):
        raise StoryStateError("material changes must be an object")
    unknown = sorted({str(key) for key in changes} - set(ALLOWED_CHANGE_KEYS))
    if unknown:
        allowed = ", ".join(ALLOWED_CHANGE_KEYS)
        if any(key.startswith("builtin:") for key in unknown):
            raise StoryStateError(
                f"material_change_unsupported_field: {unknown[0]}; "
                f"place builtin:* fields inside changes.profile (allowed top-level keys: {allowed})"
            )
        raise StoryStateError(
            f"material_change_unsupported_field: {unknown[0]}; "
            f"allowed top-level keys: {allowed}"
        )
    bounded: dict[str, Any] = {}
    for key in ("name", "summary"):
        if key not in changes or changes[key] is None:
            continue
        value = _text(changes[key])
        if not value:
            raise StoryStateError(f"material_change_empty_{key}")
        if len(value) > MAX_TEXT:
            raise StoryStateError("material_change_text_too_long")
        bounded[key] = value
    if "profile" in changes:
        if entity_kind is None:
            raise StoryStateError("material profile changes require a target entity kind")
        bounded["profile"] = normalize_profile_patch(entity_kind, changes["profile"])
    if "new_attribute_suggestions" in changes:
        bounded["new_attribute_suggestions"] = bounded_suggestions(
            changes["new_attribute_suggestions"], entity_kind=entity_kind
        )
    if "extension_values" in changes:
        raw_values = changes["extension_values"]
        if not isinstance(raw_values, Mapping):
            raise StoryStateError("extension_values must be an object keyed by field ID")
        if not raw_values or len(raw_values) > 32:
            raise StoryStateError("extension_values must contain between 1 and 32 fields")
        clean_values: dict[str, Any] = {}
        for raw_field_id, value in raw_values.items():
            field_id = _text(raw_field_id)
            if not field_id or len(field_id) > 200:
                raise StoryStateError("extension_values contains an invalid field ID")
            if isinstance(value, bool) or not (value is None or isinstance(value, (str, int, float))):
                raise StoryStateError("extension field values must be scalar strings, numbers, or null")
            clean_values[field_id] = value
        if serialized_size(clean_values) > 20_000:
            raise StoryStateError("extension_values exceeds the material change budget")
        bounded["extension_values"] = clean_values
    return bounded


def _validated_extension_values(
    store: Any, entity_id: str, values: Mapping[str, Any]
) -> dict[str, Any]:
    if not values:
        return {"values": {}, "definition_revisions": {}}
    from .story_material_field_service import MaterialFieldService

    validated = MaterialFieldService(store).validate_values(entity_id, values)
    definitions = validated["definitions"]
    return {
        "values": dict(validated["values"]),
        "definition_revisions": {
            str(field_id): str(field["revision_id"])
            for field_id, field in definitions.items()
        },
    }


def bounded_suggestions(raw: Any, *, entity_kind: str | None = None) -> list[dict[str, Any]]:
    """Bound custom field definitions and values without writing either one."""

    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise StoryStateError("new_attribute_suggestions must be a list")
    if len(raw) > MAX_SUGGESTIONS:
        raise StoryStateError("too_many_new_attribute_suggestions")
    suggestions: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    builtin_labels = {
        name.casefold()
        for field, label, _value_type in PROFILE_FIELDS.get(str(entity_kind or ""), ())
        for name in (field, label)
    }
    builtin_labels.update({"name", "summary", "名称", "简介"})
    for item in raw:
        if not isinstance(item, Mapping):
            raise StoryStateError("new attribute suggestion must be an object")
        unknown = sorted({str(key) for key in item} - set(ALLOWED_SUGGESTION_KEYS))
        if unknown:
            raise StoryStateError(f"material_suggestion_unsupported_field: {unknown[0]}")
        name = _text(item.get("name"))
        if not name:
            raise StoryStateError("new_attribute_suggestion_requires_name")
        normalized_name = name.casefold()
        if normalized_name in builtin_labels:
            raise StoryStateError("new_attribute_duplicates_builtin_profile_field")
        if normalized_name in seen_names:
            raise StoryStateError("duplicate_new_attribute_suggestion_name")
        seen_names.add(normalized_name)
        kind = _text(item.get("kind")).lower() or "text"
        note = _text(item.get("note"))
        if (
            len(name) > MATERIAL_FIELD_LABEL_MAX_CHARS
            or len(note) > MAX_SUGGESTION_TEXT
            or len(kind) > MAX_ALLOWED_SUGGESTION_KIND
        ):
            raise StoryStateError("new_attribute_suggestion_too_long")
        suggestion: dict[str, Any] = {"name": name, "kind": kind, "note": note}
        if "value" in item:
            if kind not in {"text", "long_text", "number"}:
                raise StoryStateError("new_attribute_suggestion_unsupported_value_type")
            raw_value = item.get("value")
            if raw_value is None or isinstance(raw_value, bool) or not isinstance(raw_value, (str, int, float)):
                raise StoryStateError("new_attribute_suggestion_value_must_be_scalar")
            try:
                normalized_value = normalize_value(kind, str(raw_value))
            except StoryStateError as exc:
                raise StoryStateError("new_attribute_suggestion_value_invalid") from exc
            if normalized_value is None or normalized_value == "":
                raise StoryStateError("new_attribute_suggestion_value_required")
            suggestion["value"] = normalized_value
        suggestions.append(suggestion)
    return suggestions


def stage(
    store: Any,
    entity_id: Any,
    source_revision: Any = None,
    changes: Any = None,
    *,
    reason: str = "",
    commit_message: str = "",
    actor: str = "agent",
    effective_position_id: str | None = None,
    operation_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """暂存一张资料候选；**不改资料**，返回落库后的提案行。"""

    entity = load_target(store, entity_id)
    revision = _text(entity.get("revision_id"))
    claimed = _text(source_revision)
    if claimed and claimed != revision:
        raise StoryStateError(
            "material_source_revision_stale: the candidate must be based on the current "
            "material revision"
        )
    bounded = bounded_changes(changes, entity_kind=str(entity.get("kind") or ""))
    if not bounded:
        raise StoryStateError("material_change_requires_a_change")
    effective_position = _text(effective_position_id) or None
    if effective_position is not None and store.get_position(effective_position) is None:
        raise StoryStateError("story state change position not found in this project")
    extension_baseline = _validated_extension_values(
        store, str(entity["id"]), dict(bounded.get("extension_values") or {})
    )
    if "extension_values" in bounded:
        latest_entity = store.get_entity(str(entity["id"]))
        if latest_entity is None or str(latest_entity.get("revision_id") or "") != revision:
            raise StoryStateError("material_source_revision_stale: the material changed while staging")
        bounded["extension_values"] = extension_baseline["values"]
    payload = {
        "entity_id": str(entity["id"]),
        "changes": bounded,
        "effective_position_id": effective_position,
        "reason": _text(reason),
        # 作者预览时按这一版做 CAS：候选看到的是哪一版，采用时就写哪一版。
        "expected_revision_id": revision,
        "expected_extension_definition_revisions": extension_baseline["definition_revisions"],
    }
    if serialized_size(payload) > MAX_PAYLOAD:
        raise StoryStateError("payload_too_large: proposal exceeds the aggregate tool argument limit")
    before = {
        key: entity.get(key)
        for key in ("id", "kind", "name", "summary", "revision_id", "updated_at")
        if key in entity
    }
    after = {key: value for key, value in bounded.items() if key != "new_attribute_suggestions"}
    return store.create_proposal(
        kind=CANDIDATE_KIND,
        payload=payload,
        source_revision=revision,
        before=before,
        after=after,
        affected={"entity_id": str(entity["id"]), "changed_fields": sorted(after)},
        commit_message=_text(commit_message),
        actor=actor,
        operation_id=operation_id,
        idempotency_key=_text(idempotency_key),
    )


def validate_candidate(store: Any, proposal: Mapping[str, Any]) -> dict[str, Any]:
    """审批边界上重新校验一次载荷（提案行是 JSON，暂存时的校验不能当数）。"""

    payload = proposal.get("payload")
    if not isinstance(payload, Mapping):
        raise StoryStateError("material candidate payload must be an object")
    entity_id = _text(payload.get("entity_id"))
    if not entity_id:
        raise StoryStateError("material candidate requires entity_id")
    changes = payload.get("changes")
    if not isinstance(changes, Mapping):
        raise StoryStateError("material candidate changes must be an object")
    entity = load_apply_target(store, entity_id)
    bounded = bounded_changes(changes, entity_kind=str(entity.get("kind") or ""))
    effective_position_id = _text(payload.get("effective_position_id")) or None
    if effective_position_id is not None and store.get_position(effective_position_id) is None:
        raise StoryStateError("material_candidate_position_stale: story position is unavailable")
    if not bounded:
        raise StoryStateError("material candidate requires a change")
    extension_baseline = _validated_extension_values(
        store, entity_id, dict(bounded.get("extension_values") or {})
    )
    expected_extensions = payload.get("expected_extension_definition_revisions")
    if "extension_values" in bounded:
        if not isinstance(expected_extensions, Mapping) or dict(expected_extensions) != extension_baseline["definition_revisions"]:
            raise StoryStateError("proposal_stale: material extension field definition changed")
        bounded["extension_values"] = extension_baseline["values"]
    expected = _text(payload.get("expected_revision_id")) or _text(
        (proposal.get("before") or {}).get("revision_id")
    )
    if not expected:
        raise StoryStateError("material candidate requires expected_revision_id")
    return {
        "entity_id": entity_id,
        "changes": bounded,
        "expected_revision_id": expected,
        "effective_position_id": effective_position_id,
    }


def apply_candidate(
    store: Any,
    proposal: Mapping[str, Any],
    *,
    operation_id: str | None = None,
    notes_root: Any = None,
) -> dict[str, Any]:
    """作者采用候选字段与扩展属性（带 revision CAS）。

    带**持久回执**：同一张候选重放（同一 `operation_id` + 同一指纹）直接回原结果，
    不会写第二遍；回执与正典写入同处一个连接，失败一起回滚。
    """

    validated = validate_candidate(store, proposal)
    changes = dict(validated["changes"])
    entity_id = str(validated["entity_id"])
    expected = str(validated["expected_revision_id"])
    write = {key: changes[key] for key in ("name", "summary") if key in changes}
    extension_values = dict(changes.get("extension_values") or {})
    profile_changes = dict(changes.get("profile") or {})
    suggestions = list(changes.get("new_attribute_suggestions") or [])
    extension_suggestions = [item for item in suggestions if "value" in item]
    pending_suggestions = [item for item in suggestions if "value" not in item]

    def action() -> dict[str, Any]:
        from .story_write_coordinator import commit_material_candidate_change

        coordinated = commit_material_candidate_change(
            store,
            notes_root,
            proposal,
            expected_revision_id=expected,
            changes=write,
            profile_changes=profile_changes,
            extension_suggestions=extension_suggestions,
            extension_values=extension_values,
        )
        return {
            "entity": coordinated["entity"],
            "document_sync": coordinated.get("document_sync"),
            "extension_document_sync": coordinated.get("extension_document_sync"),
            "applied_suggestions": list(coordinated.get("applied_suggestions") or []),
            "pending_suggestions": pending_suggestions,
        }

    receipt = run_with_receipt(
        store,
        operation_id=_text(operation_id) or f"{_text(proposal.get('id'))}:apply",
        kind=CANDIDATE_KIND,
        payload_hash=operation_hash(
            {
                "proposal_id": _text(proposal.get("id")),
                "entity_id": entity_id,
                "changes": changes,
                "expected_revision_id": expected,
                "effective_position_id": (proposal.get("payload") or {}).get("effective_position_id"),
            }
        ),
        action=action,
    )
    return {"replayed": receipt["kind"] == "replayed", **dict(receipt["result"] or {})}


FIELD_LABELS: dict[str, str] = {"name": "名称", "summary": "简介"}
SELECTABLE_PATHS: tuple[str, ...] = ("name", "summary")
CANDIDATE_LIST_LIMIT = 20


def _candidate_paths(changes: Mapping[str, Any], entity_kind: str) -> list[str]:
    paths = [key for key in SELECTABLE_PATHS if key in changes]
    profile = changes.get("profile") if isinstance(changes.get("profile"), Mapping) else {}
    profile_order = [f"builtin:{field}" for field, _label, _value_type in PROFILE_FIELDS.get(entity_kind, ())]
    paths.extend(path for path in profile_order if path in profile)
    suggestions = changes.get("new_attribute_suggestions")
    if isinstance(suggestions, (list, tuple)):
        paths.extend(
            f"{NEW_ATTRIBUTE_PATH_PREFIX}{index}"
            for index, item in enumerate(suggestions)
            if isinstance(item, Mapping) and "value" in item
        )
    extension_values = changes.get("extension_values")
    if isinstance(extension_values, Mapping):
        paths.extend(f"{EXTENSION_VALUE_PATH_PREFIX}{field_id}" for field_id in extension_values)
    return paths


def _field_label(
    path: str,
    entity_kind: str,
    changes: Mapping[str, Any] | None = None,
    extension_labels: Mapping[str, str] | None = None,
) -> str:
    if path in FIELD_LABELS:
        return FIELD_LABELS[path]
    for field, label, _value_type in PROFILE_FIELDS.get(entity_kind, ()):
        if path == f"builtin:{field}":
            return label
    if path.startswith(NEW_ATTRIBUTE_PATH_PREFIX):
        try:
            index = int(path[len(NEW_ATTRIBUTE_PATH_PREFIX):])
        except ValueError:
            return path
        suggestions = (changes or {}).get("new_attribute_suggestions")
        if isinstance(suggestions, (list, tuple)) and 0 <= index < len(suggestions):
            item = suggestions[index]
            if isinstance(item, Mapping):
                return f"新增属性：{_text(item.get('name'))}"
    if path.startswith(EXTENSION_VALUE_PATH_PREFIX):
        field_id = path[len(EXTENSION_VALUE_PATH_PREFIX):]
        label = (extension_labels or {}).get(field_id)
        return f"扩展属性：{label}" if label else f"扩展属性（{field_id}）"
    return path


def _field_definition_revision(path: str, entity_kind: str) -> str:
    if path.startswith("builtin:"):
        return operation_hash(
            {"kind": entity_kind, "schema_revision": schema_revision(entity_kind), "path": path}
        )
    return operation_hash({"path": path, "label": FIELD_LABELS.get(path, path), "kind": "built_in_material_field"})


def clean_selection(selected_paths: Any, available: Sequence[str]) -> list[str]:
    """作者勾的字段子集：默认全选；空选择或未知路径拒绝（不写半份）。"""

    if selected_paths is None:
        return sorted(available)
    if isinstance(selected_paths, str):
        raw: Sequence[Any] = [selected_paths]
    elif isinstance(selected_paths, (list, tuple)):
        raw = selected_paths
    else:
        raise StoryStateError("selected_paths must be a list")
    clean = sorted({_text(path) for path in raw if _text(path)})
    if not clean:
        raise StoryStateError("material_candidate_no_selection: select at least one field")
    unknown = sorted(set(clean) - set(available))
    if unknown:
        raise StoryStateError(f"material_candidate_unsupported_path: {unknown[0]}")
    return clean


def candidate_row(
    proposal: Mapping[str, Any], *, entity_kind: str | None = None
) -> dict[str, Any]:
    """作者侧列表行只公开字段身份；profile before/after 只在预览接口读取。"""

    payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
    changes = payload.get("changes") if isinstance(payload.get("changes"), Mapping) else {}
    before = proposal.get("before") if isinstance(proposal.get("before"), Mapping) else {}
    kind = _text(before.get("kind")) or _text(entity_kind)
    return {
        "proposal_id": str(proposal.get("id") or ""),
        "entity_id": _text(payload.get("entity_id")),
        "kind": str(proposal.get("kind") or ""),
        "status": str(proposal.get("status") or ""),
        "source_revision": str(proposal.get("source_revision") or ""),
        "reason": _text(payload.get("reason")),
        "changed_fields": _candidate_paths(changes, kind),
        "new_attribute_suggestions": len(changes.get("new_attribute_suggestions") or []),
        "applyable": str(proposal.get("status") or "") == "pending",
        "created_at": str(proposal.get("created_at") or ""),
        "updated_at": str(proposal.get("updated_at") or ""),
    }


def list_pending_candidates(
    store: Any, *, entity_id: Any = None, limit: int = CANDIDATE_LIST_LIMIT
) -> list[dict[str, Any]]:
    """本项目里待采用的资料候选（可按条目过滤）；只给作者接口用。"""

    wanted = _text(entity_id)
    rows: list[dict[str, Any]] = []
    for proposal in store.list_proposals(status="pending"):
        if str(proposal.get("kind") or "") != CANDIDATE_KIND:
            continue
        payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
        if wanted and _text(payload.get("entity_id")) != wanted:
            continue
        before = proposal.get("before") if isinstance(proposal.get("before"), Mapping) else {}
        entity_kind = _text(before.get("kind"))
        if not entity_kind:
            # Older author-created proposals don't carry a before snapshot. Read only the target kind
            # so profile identities can be listed; never return entity or profile values here.
            entity_id = _text(payload.get("entity_id"))
            entity = store.get_entity(entity_id) if entity_id else None
            entity_kind = _text((entity or {}).get("kind"))
        rows.append(candidate_row(proposal, entity_kind=entity_kind))
        if len(rows) >= max(1, int(limit)):
            break
    return rows


def preview_candidate(
    store: Any, proposal_id: Any, selected_paths: Any = None, *, notes_root: Any = None
) -> dict[str, Any]:
    """作者预览：比较 before/after、算出这一版选择的指纹。**只读**。"""

    clean_id = _text(proposal_id)
    if not clean_id:
        raise StoryStateError("material candidate requires proposal_id")
    proposal = store.get_proposal(clean_id)
    if proposal is None:
        raise StoryStateError("material candidate not found")
    validated = validate_candidate(store, proposal)
    changes = dict(validated["changes"])
    entity_id = str(validated["entity_id"])
    current = load_apply_target(store, entity_id)
    kind = str(current.get("kind") or "")
    available = _candidate_paths(changes, kind)
    selected = clean_selection(selected_paths, available)
    profile_changes = dict(changes.get("profile") or {})
    suggestions = list(changes.get("new_attribute_suggestions") or [])
    extension_values = dict(changes.get("extension_values") or {})
    from .story_material_field_service import MaterialFieldService

    field_service = MaterialFieldService(store)
    extension_snapshot = field_service.read_values(entity_id)
    extension_fields = field_service.list_fields(
        str(extension_snapshot["type_key"]), include_inactive=True
    )
    extension_labels = {
        str(field["id"]): str(field["label"])
        for field in extension_fields
        if field.get("owner_entity_id") is None
        or str(field.get("owner_entity_id") or "") == entity_id
    }
    resolved: dict[str, Any] = {}
    for path in available:
        if path.startswith("builtin:"):
            resolved[path] = profile_changes[path]
        elif path.startswith(NEW_ATTRIBUTE_PATH_PREFIX):
            index = int(path[len(NEW_ATTRIBUTE_PATH_PREFIX):])
            resolved[path] = suggestions[index]["value"]
        elif path.startswith(EXTENSION_VALUE_PATH_PREFIX):
            field_id = path[len(EXTENSION_VALUE_PATH_PREFIX):]
            resolved[path] = extension_values[field_id]
        else:
            resolved[path] = changes[path]
    profile_before = material_profile_values(store, entity_id, kind)
    entity_revision = _text(current.get("revision_id"))
    updated_at = _text(current.get("updated_at"))
    from .story_write_coordinator import preview_record_change

    source_changes = {
        key: value
        for key, value in resolved.items()
        if not key.startswith(EXTENSION_VALUE_PATH_PREFIX)
    }
    source_preview = preview_record_change(
        store,
        notes_root,
        {
            "kind": "entity_update",
            "payload": {"entity_id": entity_id, "changes": source_changes},
        },
    )
    approval_baseline = dict(source_preview.get("approval_baseline") or {})
    source_fingerprint = str(approval_baseline.get("source_fingerprint") or "")
    extension_definition_revisions = dict(
        (proposal.get("payload") or {}).get("expected_extension_definition_revisions") or {}
    )
    field_definition_revisions = {}
    for path in available:
        if path.startswith(NEW_ATTRIBUTE_PATH_PREFIX):
            continue
        if path.startswith(EXTENSION_VALUE_PATH_PREFIX):
            field_id = path[len(EXTENSION_VALUE_PATH_PREFIX):]
            field_definition_revisions[path] = str(extension_definition_revisions.get(field_id) or "")
        else:
            field_definition_revisions[path] = _field_definition_revision(path, kind)
    approval_baseline["field_definition_revisions"] = field_definition_revisions
    preview_hash = operation_hash(
        {
            "proposal_id": clean_id,
            "payload_hash": _text(proposal.get("payload_hash")),
            "entity_revision": entity_revision,
            "updated_at": updated_at,
            "source_fingerprint": source_fingerprint,
            "profile_revisions": dict(approval_baseline.get("profile_revisions") or {}),
            "field_definition_revisions": field_definition_revisions,
            "selected": selected,
            "values": resolved,
        }
    )
    status = str(proposal.get("status") or "")
    return {
        "proposal_id": clean_id,
        "entity_id": entity_id,
        "status": status,
        "source_revision": str(proposal.get("source_revision") or ""),
        "entity_revision": entity_revision,
        "updated_at": updated_at,
        "source_fingerprint": source_fingerprint,
        "approval_baseline": approval_baseline,
        "field_definition_revisions": field_definition_revisions,
        "preview_hash": preview_hash,
        "available_paths": available,
        "selected_paths": selected,
        "fields": [
            {
                "path": key,
                "label": _field_label(key, kind, changes, extension_labels),
                "before": (
                    "（尚未创建）"
                    if key.startswith(NEW_ATTRIBUTE_PATH_PREFIX)
                    else profile_before.get(key) if key.startswith("builtin:")
                    else extension_snapshot.get("values", {}).get(key[len(EXTENSION_VALUE_PATH_PREFIX):])
                    if key.startswith(EXTENSION_VALUE_PATH_PREFIX)
                    else current.get(key)
                ),
                "after": resolved[key],
                **(
                    {"field_id": key[len(EXTENSION_VALUE_PATH_PREFIX):]}
                    if key.startswith(EXTENSION_VALUE_PATH_PREFIX)
                    else {}
                ),
            }
            for key in available
        ],
        "requested": resolved,
        "new_attribute_suggestions": list(changes.get("new_attribute_suggestions") or []),
        "suggestions_state": "author_selectable",
        "applyable": status in ADOPTABLE_STATUSES,
        "blocked_reason": None if status in ADOPTABLE_STATUSES else f"proposal_{status}",
    }


def apply_selection(
    store: Any,
    proposal_id: Any,
    selected_paths: Any = None,
    entity_revision: Any = None,
    preview_hash: Any = None,
    operation_id: Any = None,
    *,
    notes_root: Any = None,
    author: str = "author",
    message: str = "",
) -> dict[str, Any]:
    """作者逐项采用：只把勾选的那几项提交成一个 Story Commit。"""

    from .story_review import ReviewService  # 延迟导入：story_review 反向依赖本模块

    clean_id = _text(proposal_id)
    if not clean_id:
        raise StoryStateError("material candidate requires proposal_id")

    def action() -> dict[str, Any]:
        proposal = store.get_proposal(clean_id)
        if proposal is None:
            raise StoryStateError("material candidate not found")
        status = str(proposal.get("status") or "")
        if status not in ADOPTABLE_STATUSES:
            # 已采用/已拒绝/已过期的候选不得自动复活重试；`accepted` 只是“作者点过接受”，
            # 还没有写入，仍可在这里逐项采用（通用审批面板只改状态，不会写资料）。
            raise StoryStateError(f"proposal_stale: {clean_id}")
        preview = preview_candidate(store, clean_id, selected_paths, notes_root=notes_root)
        claimed_revision = _text(entity_revision)
        if claimed_revision and claimed_revision != str(preview["entity_revision"]):
            raise StoryStateError(
                "material_candidate_revision_moved: the material changed after this preview; "
                "refresh the preview before adopting"
            )
        claimed_hash = _text(preview_hash)
        if claimed_hash and claimed_hash != str(preview["preview_hash"]):
            raise StoryStateError(
                "material_candidate_preview_stale: this preview no longer matches the material; "
                "refresh it before adopting"
            )
        selected = list(preview["selected_paths"])
        selected_values = {key: preview["requested"][key] for key in selected}
        suggestion_changes = dict((proposal.get("payload") or {}).get("changes") or {})
        all_suggestions = list(suggestion_changes.get("new_attribute_suggestions") or [])
        selected_attribute_indexes = {
            int(path[len(NEW_ATTRIBUTE_PATH_PREFIX):])
            for path in selected
            if path.startswith(NEW_ATTRIBUTE_PATH_PREFIX)
        }
        changes = {
            key: value
            for key, value in selected_values.items()
            if not key.startswith("builtin:")
            and not key.startswith(NEW_ATTRIBUTE_PATH_PREFIX)
            and not key.startswith(EXTENSION_VALUE_PATH_PREFIX)
        }
        selected_extension_values = {
            path[len(EXTENSION_VALUE_PATH_PREFIX):]: value
            for path, value in selected_values.items()
            if path.startswith(EXTENSION_VALUE_PATH_PREFIX)
        }
        if selected_extension_values:
            changes["extension_values"] = selected_extension_values
        selected_suggestions = [
            item for index, item in enumerate(all_suggestions)
            if index in selected_attribute_indexes and isinstance(item, Mapping) and "value" in item
        ]
        pending_suggestions = [
            item for index, item in enumerate(all_suggestions)
            if isinstance(item, Mapping)
            and ("value" not in item or index not in selected_attribute_indexes)
        ]
        if selected_suggestions:
            changes["new_attribute_suggestions"] = selected_suggestions
        profile = {key: value for key, value in selected_values.items() if key.startswith("builtin:")}
        if profile:
            changes["profile"] = profile
        expected = str(preview["entity_revision"])
        derived = store.create_proposal(
            kind=CANDIDATE_KIND,
            payload={
                "entity_id": preview["entity_id"],
                "changes": changes,
                "effective_position_id": (proposal.get("payload") or {}).get("effective_position_id"),
                "reason": _text((proposal.get("payload") or {}).get("reason")),
                "expected_revision_id": expected,
                "expected_source_fingerprint": preview.get("source_fingerprint"),
                "expected_profile_revisions": dict(
                    (preview.get("approval_baseline") or {}).get("profile_revisions") or {}
                ),
                "expected_field_definition_revisions": {
                    path: preview["field_definition_revisions"][path]
                    for path in selected
                    if path.startswith("builtin:") and path in preview["field_definition_revisions"]
                },
                "expected_extension_definition_revisions": {
                    path[len(EXTENSION_VALUE_PATH_PREFIX):]: preview["field_definition_revisions"][path]
                    for path in selected
                    if path.startswith(EXTENSION_VALUE_PATH_PREFIX)
                    and path in preview["field_definition_revisions"]
                },
            },
            source_revision=expected,
            before={"revision_id": expected},
            after=selected_values,
            affected={"entity_id": preview["entity_id"], "changed_fields": selected},
            commit_message=_text(proposal.get("commit_message")),
            actor="author",
            idempotency_key=f"{clean_id}:{preview['preview_hash']}",
        )
        committed = ReviewService(store, notes_root=notes_root).commit_agent_proposal(
            proposal_id=derived["id"],
            message=message or f"作者采用资料候选（{clean_id}）",
            author=author,
        )
        # 原候选标记为已采用：旧候选不得再被采用一次。
        store.set_proposal_status(clean_id, "committed")
        return {
            "proposal_id": clean_id,
            "selection_proposal_id": derived["id"],
            "story_commit_id": str((committed.get("commit") or {}).get("id") or ""),
            "entity": store.get_entity(preview["entity_id"]),
            "applied_paths": selected,
            "pending_suggestions": pending_suggestions,
            "preview_hash": preview["preview_hash"],
        }

    def run() -> dict[str, Any]:
        return {"replayed": False, **action()}

    clean_operation = _text(operation_id)
    if not clean_operation:
        return run()
    # 同一 operation_id + 同一指纹重放：直接回原 Story Commit，不重复应用。
    receipt = run_with_receipt(
        store,
        operation_id=clean_operation,
        kind="material_candidate_apply",
        payload_hash=operation_hash(
            {
                "proposal_id": clean_id,
                "selected_paths": [str(path) for path in selected_paths]
                if isinstance(selected_paths, (list, tuple))
                else _text(selected_paths),
                "entity_revision": _text(entity_revision),
                "preview_hash": _text(preview_hash),
            }
        ),
        action=run,
    )
    return {**dict(receipt["result"] or {}), "replayed": receipt["kind"] == "replayed"}


def candidate_preview(store: Any, proposal: Mapping[str, Any]) -> dict[str, Any]:
    """**作者预览**路径：这里才读 before/after（模型侧永远看不到这份）。"""

    validated = validate_candidate(store, proposal)
    current = load_apply_target(store, validated["entity_id"])
    changes = dict(validated["changes"])
    kind = str(current.get("kind") or "")
    profile_before = material_profile_values(store, validated["entity_id"], kind)
    from .story_material_field_service import MaterialFieldService

    field_service = MaterialFieldService(store)
    extension_snapshot = field_service.read_values(validated["entity_id"])
    extension_fields = field_service.list_fields(
        str(extension_snapshot["type_key"]), include_inactive=True
    )
    extension_labels = {
        str(field["id"]): str(field["label"])
        for field in extension_fields
        if field.get("owner_entity_id") is None
        or str(field.get("owner_entity_id") or "") == validated["entity_id"]
    }
    extension_changes = dict(changes.get("extension_values") or {})
    extension_preview = {
        field_id: {
            "field_id": field_id,
            "label": extension_labels.get(field_id, field_id),
            "before": extension_snapshot.get("values", {}).get(field_id),
            "after": value,
        }
        for field_id, value in extension_changes.items()
    }
    return {
        "proposal_id": str(proposal["id"]),
        "status": str(proposal.get("status") or ""),
        "source_revision": str(proposal.get("source_revision") or ""),
        "before": {"name": current.get("name"), "summary": current.get("summary"), "profile": profile_before},
        "after": {
            key: changes[key]
            for key in ("name", "summary")
            if key in changes
        } | {
            "profile": dict(changes.get("profile") or {}),
            "extension_values": extension_preview,
        },
        "new_attribute_suggestions": list(changes.get("new_attribute_suggestions") or []),
    }


def result_payload(proposal: Mapping[str, Any], *, project_id: str) -> dict[str, Any]:
    """交给模型看的工具结果：只有候选的元数据，没有 before/after/全文。"""

    return {
        "project_id": project_id,
        "proposal_id": str(proposal["id"]),
        "kind": str(proposal.get("kind") or ""),
        "status": str(proposal.get("status") or ""),
        "source_revision": str(proposal.get("source_revision") or ""),
        "affected": dict(proposal.get("affected") or {}),
        "message": "已生成资料候选，未改动资料；作者预览并采用后才会写入正典。",
    }
