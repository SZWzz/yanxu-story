"""Agent adapters for reading material extensions and proposing field definitions."""

from __future__ import annotations

from typing import Any, Mapping

from .agent_limits import serialized_size
from .agent_tool_contracts import AgentToolContext
from .agent_tool_schemas import CreateMaterialExtensionFieldArgs, MaterialExtensionPropertiesArgs
from .agent_tool_scope import _record_verdict, tool_scope as _tool_scope
from .agent_tool_scope_filters import _DIRECT_SCOPE_LOOKUP_UNAVAILABLE
from .story_material_candidates import load_target as _load_model_material
from .story_material_field_service import MaterialFieldService
from .story_material_field_rules import clean_field_label, clean_value_type
from .story_state_base import StoryStateError

MAX_EXTENSION_TOOL_RESULT_CHARS = 24_000


def _visible_target(ctx: AgentToolContext, entity_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    entity = _load_model_material(ctx.store, entity_id)
    scope = _tool_scope(ctx)
    blocked = _record_verdict(ctx, scope, "entity", str(entity["id"]))
    if blocked is not None:
        raise StoryStateError("material target is outside the current story scope")
    snapshot = MaterialFieldService(ctx.store).read_values(str(entity["id"]))
    return entity, snapshot


def _applicable_fields(service: MaterialFieldService, type_key: str, entity_id: str) -> list[dict[str, Any]]:
    return [
        field
        for field in service.list_fields(type_key, include_inactive=True)
        if field.get("owner_entity_id") is None
        or str(field.get("owner_entity_id") or "") == entity_id
    ]


async def get_material_extension_properties(
    ctx: AgentToolContext, args: MaterialExtensionPropertiesArgs
) -> dict[str, Any]:
    """Read project-defined extension values for a model-visible material."""

    entity = _load_model_material(ctx.store, args.entity_id)
    scope = _tool_scope(ctx)
    blocked = _record_verdict(ctx, scope, "entity", str(entity["id"]))
    if blocked is not None:
        # 2026-11-27：被挡时**不许回显实体 id**。同族的 `get_material_schema`
        # 挡下时回的是 `{"available": false, "message": "requested material unavailable"}`，
        # 而这里以前把 `entity_id` 端在顶层 —— 调用方本来不该知道那个 id 存在。
        # 判据 `tests/test_tool_scope_inventory.py#test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows` 抓到的。
        return dict(_DIRECT_SCOPE_LOOKUP_UNAVAILABLE)

    service = MaterialFieldService(ctx.store)
    snapshot = service.read_values(str(entity["id"]))
    fields = [
        field
        for field in _applicable_fields(service, str(snapshot["type_key"]), str(entity["id"]))
        if field.get("active")
    ]
    requested = {str(field_id).strip() for field_id in (args.field_ids or [])}
    if requested:
        available_ids = {str(field["id"]) for field in fields}
        if requested - available_ids:
            raise StoryStateError("material extension field is not available for this entry")
        fields = [field for field in fields if str(field["id"]) in requested]

    bound_ids = {str(field["id"]) for field in snapshot.get("definitions") or []}
    values = snapshot.get("values") if isinstance(snapshot.get("values"), Mapping) else {}
    options = snapshot.get("options") if isinstance(snapshot.get("options"), Mapping) else {}
    references = snapshot.get("references") if isinstance(snapshot.get("references"), Mapping) else {}
    properties: list[dict[str, Any]] = []
    for field in fields:
        field_id = str(field["id"])
        value_type = str(field["value_type"])
        value = values.get(field_id)
        reference = references.get(field_id)
        value_withheld = False
        if value_type == "reference" and (value is not None or isinstance(reference, Mapping)):
            target_id = str(
                (reference.get("target_entity_id") if isinstance(reference, Mapping) else None)
                or value
            )
            target = ctx.store.get_entity(target_id)
            if target is None:
                value = None
                reference = {"status": "suspended"}
            elif _record_verdict(ctx, scope, "entity", target_id) is not None:
                # A visible source dossier must not reveal a hidden target through a custom reference.
                value = None
                reference = {"status": "unavailable"}
                value_withheld = True
        if field_id in options:
            field_options = list(options.get(field_id) or [])
        elif value_type == "choice":
            field_options = service.list_options(field_id)
        else:
            field_options = []
        properties.append(
            {
                "field_id": field_id,
                "label": str(field["label"]),
                "value_type": value_type,
                "scope": "entity" if field.get("owner_entity_id") is not None else "type",
                "config": dict(field.get("config") or {}),
                "field_revision_id": str(field["revision_id"]),
                "bound": field_id in bound_ids,
                "has_value": field_id in values and not value_withheld and value is not None,
                "value": value,
                "options": field_options[:50],
                "options_truncated": len(field_options) > 50,
                **({"reference": reference} if isinstance(reference, Mapping) else {}),
                **({"value_withheld": True} if value_withheld else {}),
            }
        )

    base = {
        "project_id": ctx.project_id,
        "entity_id": str(entity["id"]),
        "type_key": str(snapshot["type_key"]),
        "entity_revision_id": str(snapshot["revision_id"]),
        "scope": scope,
        "withheld": [],
    }
    page = properties[args.offset:args.offset + args.limit]
    included: list[dict[str, Any]] = []
    for property_value in page:
        candidate = {**base, "properties": [*included, property_value]}
        if serialized_size(candidate) > MAX_EXTENSION_TOOL_RESULT_CHARS:
            break
        included.append(property_value)
    next_offset = args.offset + len(included)
    has_more = next_offset < len(properties)
    return {
        **base,
        "properties": included,
        "total_fields": len(properties),
        "has_more": has_more,
        "next_offset": next_offset if has_more else None,
        "truncated": len(included) < len(page),
        "next_step": "用返回的 next_offset 继续读取。" if has_more else None,
    }


def preview_material_extension_values(
    ctx: AgentToolContext, entity_id: str, values: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Resolve stable field IDs into a human-readable author approval preview."""

    entity, snapshot = _visible_target(ctx, entity_id)
    service = MaterialFieldService(ctx.store)
    validated = service.validate_values(str(entity["id"]), values)
    _ensure_reference_values_in_scope(ctx, validated["values"], validated["definitions"])
    existing_values = snapshot.get("values") if isinstance(snapshot.get("values"), Mapping) else {}
    fields = validated.get("definitions") if isinstance(validated.get("definitions"), Mapping) else {}
    return [
        {
            "field_id": field_id,
            "label": str(fields[field_id]["label"]),
            "value_type": str(fields[field_id]["value_type"]),
            "before": existing_values.get(field_id),
            "after": validated["values"][field_id],
        }
        for field_id in validated["values"]
    ]


def _ensure_reference_values_in_scope(
    ctx: AgentToolContext,
    values: Mapping[str, Any],
    definitions: Mapping[str, Any],
) -> None:
    scope = _tool_scope(ctx)
    for field_id, value in values.items():
        definition = definitions.get(field_id)
        if value is None or not isinstance(definition, Mapping):
            continue
        if str(definition.get("value_type") or "") != "reference":
            continue
        if _record_verdict(ctx, scope, "entity", str(value)) is not None:
            raise StoryStateError("material reference target is outside the current story scope")


def _normalized_field_request(
    ctx: AgentToolContext, args: CreateMaterialExtensionFieldArgs
) -> tuple[dict[str, Any], dict[str, Any], str]:
    entity, snapshot = _visible_target(ctx, args.entity_id)
    label = clean_field_label(args.label)
    value_type = clean_value_type(args.value_type)
    type_key = str(snapshot["type_key"])
    service = MaterialFieldService(ctx.store)
    existing = _applicable_fields(service, type_key, str(entity["id"]))
    if any(str(field["label"]).casefold() == label.casefold() for field in existing):
        raise StoryStateError(f"material_attribute_already_exists: {label}")
    if len(snapshot.get("definitions") or []) >= int(snapshot.get("binding_limit") or 32):
        raise StoryStateError("material field binding limit reached for this entry")
    config = {"unit": args.unit} if args.unit is not None else {}
    options: list[str] = []
    if value_type == "choice":
        from .story_material_option_service import clean_option_label, normalize_option_label

        options = [clean_option_label(option) for option in args.options]
        normalized_options = [normalize_option_label(option) for option in options]
        if not options or len(options) > 50:
            raise StoryStateError("choice extension fields require between 1 and 50 options")
        if len(set(normalized_options)) != len(normalized_options):
            raise StoryStateError("choice extension field options must be unique")
    # Run the same config validator as the author-facing material API.
    from .story_material_field_rules import clean_field_config

    definition = {
        "type_key": type_key,
        "label": label,
        "value_type": value_type,
        "scope": args.scope,
        "owner_entity_id": str(entity["id"]) if args.scope == "entity" else None,
        "config": clean_field_config(config, value_type=value_type),
    }
    if options:
        definition["options"] = options
    return entity, definition, type_key


def preview_create_material_extension_field(
    ctx: AgentToolContext, args: CreateMaterialExtensionFieldArgs
) -> Mapping[str, Any]:
    entity, definition, type_key = _normalized_field_request(ctx, args)
    return {
        "operation": "create_material_extension_field",
        "summary": "新增实体扩展属性定义；字段定义需单独高风险授权。",
        "target": str(entity.get("name") or entity["id"]),
        "before": {},
        "after": {
            **definition,
            "type_key": type_key,
            "scope_label": "当前资料类型共用" if args.scope == "type" else "仅当前资料",
        },
        "changed_fields": ["material_extension_field_definition"],
        "risk": "high",
        "reversible": False,
        "approval_scope": "project_material_field_catalog",
        "approval_baseline": {
            "target_id": str(entity["id"]),
            "record_type": "entity",
            "record_revision": str(entity.get("revision_id") or ""),
            "material_type_key": type_key,
        },
    }


async def create_material_extension_field(
    ctx: AgentToolContext, args: CreateMaterialExtensionFieldArgs
) -> dict[str, Any]:
    """Create and bind a separately approved project extension field."""

    entity, definition, type_key = _normalized_field_request(ctx, args)
    baseline = ctx.approval_baseline if isinstance(ctx.approval_baseline, Mapping) else {}
    expected_target_id = str(baseline.get("target_id") or "")
    expected_record_revision = str(baseline.get("record_revision") or "")
    expected_type_key = str(baseline.get("material_type_key") or "")
    if expected_target_id and expected_target_id != str(entity["id"]):
        raise StoryStateError("approval_stale: material field target changed")
    if expected_record_revision and expected_record_revision != str(entity.get("revision_id") or ""):
        raise StoryStateError("approval_stale: material changed after field preview")
    if expected_type_key and expected_type_key != type_key:
        raise StoryStateError("approval_stale: material type changed after field preview")
    service = MaterialFieldService(ctx.store)
    entity_id = str(entity["id"])
    # Keep a shared definition and its first binding atomic. Private fields are
    # bound by create_field itself; the outer transaction also serializes the
    # binding-capacity and duplicate-name checks against concurrent writes.
    with ctx.store.transaction(immediate=True):
        current = service.read_values(entity_id)
        if str(current.get("revision_id") or "") != str(entity.get("revision_id") or ""):
            raise StoryStateError("approval_stale: material changed during field creation")
        if str(current.get("type_key") or "") != type_key:
            raise StoryStateError("approval_stale: material type changed during field creation")
        if len(current.get("definitions") or []) >= int(current.get("binding_limit") or 32):
            raise StoryStateError("material field binding limit reached for this entry")
        fields = _applicable_fields(service, type_key, entity_id)
        if any(str(field["label"]).casefold() == definition["label"].casefold() for field in fields):
            raise StoryStateError(f"material_attribute_already_exists: {definition['label']}")
        field = service.create_field(
            type_key,
            definition["label"],
            definition["value_type"],
            owner_entity_id=definition["owner_entity_id"],
            config=definition["config"],
        )
        field_revision_id = str(field["revision_id"])
        for option in definition.get("options") or []:
            created_option = service.create_option(str(field["id"]), str(option), field_revision_id)
            field_revision_id = str(created_option["field_revision_id"])
        if definition.get("options"):
            field["revision_id"] = field_revision_id
            field["options"] = service.list_options(str(field["id"]))
        if args.scope == "type":
            current = ctx.store.get_entity(entity_id)
            if current is None:
                raise StoryStateError("material target not found")
            service.attach_fields(entity_id, [str(field["id"])], str(current["revision_id"]))
    return {
        "project_id": ctx.project_id,
        "entity_id": entity_id,
        "field": field,
        "next_step": "用 get_material_extension_properties 读取字段 ID；写入值时使用 write_material_change 的 changes.extension_values。",
    }
