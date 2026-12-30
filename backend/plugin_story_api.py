"""Host-mediated structured story access for sandboxed plugins.

Plugins never open the story database. They call these methods through the host-call
RPC; the host resolves the project, applies the plugin's declared permissions, caps
result sizes, and for writes only stages a candidate proposal. Commit remains an
author action in the existing review UI.
"""

from __future__ import annotations

import uuid
from typing import Any

from .plugin_tool_errors import PluginToolError
from .project_context import notes_dir_for_runtime, story_store_for_runtime

#: Host call behind the ``provider:read`` permission. Only the providers the
#: plugin platform actually integrates with are exposed; the value returned is
#: the author's saved key, so the plugin-side permission is the whole boundary.
PROVIDER_CREDENTIAL_METHOD = "provider.credential"
PROVIDER_CREDENTIAL_PROVIDERS = frozenset({"command-code"})

READ_METHODS = frozenset({
    "story.snapshot",
    "story.list_entities",
    "story.get_entity",
    "story.list_chapters",
    "story.get_chapter",
    "story.list_relationships",
    "story.chapter_audit_snapshot",
})

MAX_ITEMS = 100


def _limit(arguments: dict[str, Any]) -> int:
    value = arguments.get("limit", 50)
    if not isinstance(value, int) or isinstance(value, bool):
        raise PluginToolError("invalid_arguments", "limit 必须是整数")
    return max(1, min(value, MAX_ITEMS))


def _offset(arguments: dict[str, Any]) -> int:
    value = arguments.get("offset", 0)
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool):
        raise PluginToolError("invalid_arguments", "offset 必须是整数")
    if value < 0:
        raise PluginToolError("invalid_arguments", "offset 不能为负数")
    return value


def _text(arguments: dict[str, Any], name: str, *, required: bool = True) -> str | None:
    value = arguments.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PluginToolError("invalid_arguments", f"{name} 必须是非空字符串")
    return value.strip()


class PluginStoryApi:
    def __init__(self, runtime: Any) -> None:
        self.runtime = runtime

    def call(
        self,
        *,
        plugin_id: str,
        permissions: tuple[str, ...],
        project_id: str,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        if name == "story.propose":
            if "story:propose" not in permissions:
                raise PluginToolError("permission_denied", "插件没有 story:propose 权限")
            return self._propose(plugin_id, project_id, arguments)
        if name == PROVIDER_CREDENTIAL_METHOD:
            if "provider:read" not in permissions:
                raise PluginToolError("permission_denied", "插件没有 provider:read 权限")
            return self._provider_credential(arguments)
        if name not in READ_METHODS:
            raise PluginToolError("unknown_host_method", f"未知的宿主方法：{name}")
        if "story:read" not in permissions:
            raise PluginToolError("permission_denied", "插件没有 story:read 权限")
        return self._read(project_id, name, arguments)

    def _provider_credential(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Return the author's saved key for one allow-listed provider.

        The result crosses only the plugin's stdio RPC; it must never be
        serialized into an HTTP response, a log line or an error message.
        """

        from .provider_credentials import get_provider_api_key, normalize_provider_name

        raw = arguments.get("provider")
        if not isinstance(raw, str):
            raise PluginToolError("invalid_arguments", "provider 必须是字符串")
        provider = normalize_provider_name(raw)
        if provider not in PROVIDER_CREDENTIAL_PROVIDERS:
            raise PluginToolError("invalid_arguments", f"不支持的 provider：{raw!r}")
        key = get_provider_api_key(provider)
        return {"provider": provider, "configured": bool(key), "api_key": key}

    def chapter_audit_snapshot(self, chapter_id: str, project_id: str) -> dict[str, Any]:
        """Host-side snapshot builder for the chapter audit hook."""
        store = story_store_for_runtime(self.runtime, project_id)
        return self._chapter_audit_snapshot(store, project_id, chapter_id)

    def _read(self, project_id: str, name: str, arguments: dict[str, Any]) -> Any:
        store = story_store_for_runtime(self.runtime, project_id)
        if name == "story.snapshot":
            return {
                "project_id": project_id,
                "entities": store.list_entities(limit=50),
                "chapters": store.list_chapters()[:50],
            }
        if name == "story.list_entities":
            return store.list_entities(
                kind=_text(arguments, "kind", required=False),
                query=_text(arguments, "query", required=False),
                status=_text(arguments, "status", required=False),
                limit=_limit(arguments),
                offset=_offset(arguments),
            )
        if name == "story.get_entity":
            entity = store.get_entity(_text(arguments, "entity_id"))
            if entity is None:
                raise PluginToolError("not_found", "实体不存在")
            return entity
        if name == "story.list_chapters":
            chapters = store.list_chapters(status=_text(arguments, "status", required=False))
            return chapters[:_limit(arguments)]
        if name == "story.get_chapter":
            chapter = store.get_chapter(_text(arguments, "chapter_id"))
            if chapter is None:
                raise PluginToolError("not_found", "章节不存在")
            return chapter
        if name == "story.list_relationships":
            return store.list_relationships(
                entity_id=_text(arguments, "entity_id", required=False),
                relation_type=_text(arguments, "relation_type", required=False),
                limit=_limit(arguments),
                offset=_offset(arguments),
            )
        if name == "story.chapter_audit_snapshot":
            chapter_id = _text(arguments, "chapter_id")
            return self._chapter_audit_snapshot(store, project_id, chapter_id)
        raise PluginToolError("unknown_host_method", f"未知的宿主方法：{name}")

    def _chapter_audit_snapshot(self, store: Any, project_id: str, chapter_id: str) -> dict[str, Any]:
        """Read-only snapshot handed to ``on_chapter_audit`` plugins.

        Contains the current chapter prose, its blueprint projection and bounded
        summaries of linked entities/resources. It never includes provider keys,
        other projects, or write handles.
        """
        from .story_resource_repository import project_entity_resources
        from .vault_notes import get_note_content

        chapter = store.get_chapter(chapter_id)
        if chapter is None:
            raise PluginToolError("not_found", "章节不存在")
        notes_root = notes_dir_for_runtime(self.runtime, project_id, create=False)
        prose = get_note_content(notes_root, str(chapter.get("note_path") or "")) or ""
        blueprint_current = store.blueprint_service().current(f"chapter:{chapter_id}")
        participant_ids = [
            str(item) for item in (chapter.get("participant_entity_ids") or []) if str(item)
        ]
        pov = chapter.get("pov_entity_id")
        linked_ids: list[str] = []
        for item in ([pov] if pov else []) + participant_ids:
            if item and item not in linked_ids:
                linked_ids.append(str(item))
        entities: list[dict[str, Any]] = []
        resources: list[dict[str, Any]] = []
        for entity_id in linked_ids[:32]:
            entity = store.get_entity(entity_id)
            if entity is None:
                continue
            entities.append({
                "id": entity.get("id"),
                "kind": entity.get("kind"),
                "name": entity.get("name"),
                "summary": str(entity.get("summary") or "")[:500],
                "status": entity.get("status"),
            })
            try:
                snapshot = project_entity_resources(
                    store, entity_id=entity_id, up_to_chapter_id=chapter_id
                )
                raw_items = snapshot.get("items")
                if raw_items is None:
                    raw_items = snapshot.get("resources")
                resources.append({
                    "entity_id": entity_id,
                    "resources": list(raw_items or [])[:20],
                })
            except Exception:  # noqa: BLE001 - optional enrichment; never fail snapshot
                resources.append({"entity_id": entity_id, "resources": []})
        materials: list[dict[str, Any]] = []
        try:
            from .story_material_field_service import MaterialFieldService
            from .story_material_type_service import MaterialTypeService

            field_service = MaterialFieldService(store)
            type_service = MaterialTypeService(store)
            with store._connect() as connection:
                custom_types = connection.execute(
                    "SELECT id, label FROM story_material_types WHERE project_id = ? AND active = 1 "
                    "ORDER BY sort_order ASC, id ASC LIMIT 50",
                    (store.project_id,),
                ).fetchall()
                for type_row in custom_types:
                    type_id = str(type_row["id"])
                    entity_rows = connection.execute(
                        "SELECT e.id, e.name FROM story_material_bindings b "
                        "JOIN entities e ON e.id = b.entity_id AND e.project_id = b.project_id "
                        "WHERE b.project_id = ? AND b.type_id = ? ORDER BY e.id LIMIT 50",
                        (store.project_id, type_id),
                    ).fetchall()
                    for entity_row in entity_rows:
                        entity_id = str(entity_row["id"])
                        try:
                            values = field_service.read_values(entity_id)
                        except Exception:  # noqa: BLE001
                            continue
                        fields_by_label = {
                            str(definition["label"]): values.get("values", {}).get(str(definition["id"]))
                            for definition in values.get("definitions", [])
                        }
                        materials.append({
                            "type_key": type_id,
                            "type_label": str(type_row["label"]),
                            "entity_id": entity_id,
                            "name": str(entity_row["name"]),
                            "fields": fields_by_label,
                        })
                        if len(materials) >= 100:
                            break
                    if len(materials) >= 100:
                        break
        except Exception:  # noqa: BLE001 - optional enrichment; snapshot stays available
            materials = []
        return {
            "project_id": store.project_id,
            "chapter_id": chapter_id,
            "chapter": {
                "id": chapter.get("id"),
                "title": chapter.get("title"),
                "status": chapter.get("status"),
                "current_revision_id": chapter.get("current_revision_id"),
                "pov_entity_id": pov,
                "participant_entity_ids": participant_ids,
            },
            "prose": prose,
            "blueprint": blueprint_current.get("content") or {"kind": "chapter"},
            "entities": entities,
            "resources": resources,
            "materials": materials,
        }

    def _propose(self, plugin_id: str, project_id: str, arguments: dict[str, Any]) -> Any:
        actions = arguments.get("actions")
        if not isinstance(actions, list) or not actions:
            raise PluginToolError("invalid_arguments", "actions 必须是非空数组")
        from .agent_tool_schemas import StageStoryChangesetArgs
        from .story_engine_changes import SCHEMA_VERSION, StoryEngineChangeError, StoryEngineChangeService
        from .story_engine_queries import StoryQueryScope

        try:
            payload = StageStoryChangesetArgs.model_validate({"actions": actions})
        except Exception as exc:  # noqa: BLE001 - Pydantic error text is the useful message
            raise PluginToolError("invalid_arguments", f"变更提案不合法：{exc}") from exc
        store = story_store_for_runtime(self.runtime, project_id)
        operation_id = f"plugin:{plugin_id}:{uuid.uuid4().hex}"
        scope = StoryQueryScope(project_id=store.project_id, mode="author")
        try:
            staged = StoryEngineChangeService(
                store, notes_dir_for_runtime(self.runtime, project_id)
            ).stage(
                {"schema_version": SCHEMA_VERSION, "actions": payload.actions},
                idempotency_key=operation_id,
                operation_id=operation_id,
                scope=scope,
                intent_category="candidate",
                actor=f"plugin:{plugin_id}",
            )
        except StoryEngineChangeError as exc:
            raise PluginToolError(exc.code, str(exc)) from exc
        return {
            **staged,
            "project_id": project_id,
            "message": "已暂存为插件提交的故事变更候选；正典未修改，等待作者采用。",
        }
