"""Durable, author-visible checklists for story-material maintenance.

The workflow ledger records *coverage*, not canon. It freezes the IDs and labels
that belonged to a run when it started; all reads and writes still go through the
existing Agent tools, review flow, and Story Commit boundary.
"""

from __future__ import annotations

import json
import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Mapping

from .document_service import DocumentService
from .story_canonical import canonical_bytes
from .story_documents import content_fingerprint
from .story_engine_changes import StoryEngineChangeError, StoryEngineChangeService
from .story_engine_evidence import StoryEngineEvidenceService
from .story_engine_queries import StoryQueryScope
from .story_entity_kind_catalog import get_story_entity_kind_definition
from .story_state_base import RELATION_TYPE_ALIASES_BY_ID
from .story_timeline_rules import THREAD_NODE_STAGE_LABELS


WORKFLOW_KINDS = {"full_audit", "chapter_sync"}
BATCH_STATUSES = {"pending", "active", "awaiting_author", "completed", "skipped", "blocked"}
MAX_BATCH_SIZE = 8
MAX_INVENTORY_ITEMS = 12_000
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_NOTE_CHARS = 4_000


class StoryMaterialWorkflowError(ValueError):
    """Stable workflow errors mapped at the HTTP boundary."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _load_json(raw: Any, fallback: Any) -> Any:
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return fallback


def _bounded_label(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text[:240]


def _type_label(kind: str) -> str:
    definition = get_story_entity_kind_definition(kind.removeprefix("builtin:"))
    return definition.label if definition else "自定义资料"


def _related_record(row: Mapping[str, Any]) -> str:
    kind = {
        "entity": "资料条目", "fact": "事实", "relationship": "关系", "relationship_episode": "关系阶段",
        "event": "事件", "thread": "故事线", "thread_node": "故事线节点", "chapter": "章节",
    }.get(row.get("record_type"), "资料")
    return f"{kind}（{row.get('record_id')}）"


def _inventory_rows(store: Any, document_service: DocumentService | None = None) -> list[dict[str, Any]]:
    """Take a stable revision snapshot across structured materials and registered documents."""

    project_id = store.project_id
    groups: list[tuple[str, str, str, tuple[Any, ...]]] = []
    with store._connect() as connection:
        # All families in this manifest describe one start-of-run snapshot.
        connection.execute("BEGIN")
        queries = [
            (
                "entities", "资料条目与扩展属性",
                "SELECT id, kind, name, status, revision_id FROM entities "
                "WHERE project_id = ? ORDER BY kind, name, id",
            ),
            (
                "profiles", "资料档案",
                "SELECT p.profile_kind || '|' || p.entity_id AS id, p.profile_kind, "
                "e.name AS entity_name, p.updated_at FROM ("
                "SELECT project_id, entity_id, updated_at, '人物' AS profile_kind FROM story_entity_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '世界规则' AS profile_kind FROM story_world_rule_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '世界' AS profile_kind FROM story_world_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '组织' AS profile_kind FROM story_organization_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '阵营' AS profile_kind FROM story_faction_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '地点' AS profile_kind FROM story_place_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '术语' AS profile_kind FROM story_term_profiles UNION ALL "
                "SELECT project_id, entity_id, updated_at, '物件' AS profile_kind FROM story_object_profiles"
                ") p LEFT JOIN entities e ON e.id = p.entity_id AND e.project_id = p.project_id "
                "WHERE p.project_id = ? ORDER BY p.profile_kind, e.name, p.entity_id",
            ),
            (
                "relationships", "关系与关系类型",
                "SELECT r.id, r.relation_type, r.status, r.revision_id, "
                "s.name AS source_name, t.name AS target_name FROM relationships r "
                "LEFT JOIN entities s ON s.id = r.source_entity_id AND s.project_id = r.project_id "
                "LEFT JOIN entities t ON t.id = r.target_entity_id AND t.project_id = r.project_id "
                "WHERE r.project_id = ? ORDER BY r.relation_type, s.name, t.name, r.id",
            ),
            (
                "relation_type_definitions", "自定义关系类型",
                "SELECT id, label, direction, active, revision_id FROM project_relation_types "
                "WHERE project_id = ? ORDER BY label, id",
            ),
            (
                "world_rule_owners", "世界规则归属",
                "SELECT o.rule_id AS id, o.owner_world_id, o.revision_id, o.updated_at, "
                "r.name AS rule_name, w.name AS world_name FROM story_world_rule_owners o "
                "LEFT JOIN entities r ON r.id = o.rule_id AND r.project_id = o.project_id "
                "LEFT JOIN entities w ON w.id = o.owner_world_id AND w.project_id = o.project_id "
                "WHERE o.project_id = ? ORDER BY w.name, r.name, o.rule_id",
            ),
            (
                "facts", "事实与证据",
                "SELECT f.id, f.predicate, f.status, f.revision_id, s.name AS subject_name, "
                "COALESCE(o.name, f.object_value, '') AS object_label FROM facts f "
                "LEFT JOIN entities s ON s.id = f.subject_entity_id AND s.project_id = f.project_id "
                "LEFT JOIN entities o ON o.id = f.object_entity_id AND o.project_id = f.project_id "
                "WHERE f.project_id = ? ORDER BY s.name, f.predicate, f.id",
            ),
            (
                "threads", "故事线与伏笔",
                "SELECT id, title, status, revision_id FROM threads "
                "WHERE project_id = ? ORDER BY title, id",
            ),
            (
                "thread_nodes", "故事线节点",
                "SELECT n.id, n.stage, n.occurrence, n.revision_id, t.title AS thread_title, "
                "n.event_id, n.position_id FROM story_thread_nodes n "
                "LEFT JOIN threads t ON t.id = n.thread_id AND t.project_id = n.project_id "
                "WHERE n.project_id = ? ORDER BY t.title, n.created_at, n.id",
            ),
            (
                "events", "故事事件",
                "SELECT id, title, occurrence, position_id, revision_id FROM story_events "
                "WHERE project_id = ? ORDER BY title, id",
            ),
            (
                "positions", "故事时点",
                "SELECT id, label, chapter_id, ordinal, calendar_label, revision_id FROM story_positions "
                "WHERE project_id = ? ORDER BY ordinal, label, id",
            ),
            (
                "position_edges", "故事时点的先后与因果",
                "SELECT id, kind, from_position_id, to_position_id, note FROM story_position_edges "
                "WHERE project_id = ? ORDER BY kind, from_position_id, to_position_id",
            ),
            (
                "relationship_episodes", "关系阶段",
                "SELECT e.id, e.relationship_id, e.status, e.start_position_id, e.end_position_id, "
                "e.revision_id, r.relation_type FROM relationship_episodes e "
                "LEFT JOIN relationships r ON r.id = e.relationship_id AND r.project_id = e.project_id "
                "WHERE e.project_id = ? ORDER BY r.relation_type, e.id",
            ),
            (
                "state_changes", "资料随剧情的变化",
                "SELECT c.id, c.entity_id, c.field_kind, c.field_id, c.effective_position_id, "
                "c.created_at, e.name AS entity_name FROM story_state_changes c "
                "LEFT JOIN entities e ON e.id = c.entity_id AND e.project_id = c.project_id "
                "WHERE c.project_id = ? ORDER BY e.name, c.created_at, c.id",
            ),
            (
                "extension_fields", "扩展属性及适用范围",
                "SELECT f.id, f.type_key, f.label, f.value_type, f.active, f.revision_id, "
                "f.owner_entity_id, e.name AS owner_name FROM story_material_fields f "
                "LEFT JOIN entities e ON e.id = f.owner_entity_id AND e.project_id = f.project_id "
                "WHERE f.project_id = ? ORDER BY f.type_key, f.sort_order, f.label, f.id",
            ),
            (
                "material_types", "自定义资料类型",
                "SELECT id, label, base_kind, active, revision_id FROM story_material_types "
                "WHERE project_id = ? ORDER BY sort_order, label, id",
            ),
            (
                "material_bindings", "资料条目所属类型",
                "SELECT b.entity_id AS id, b.type_id, b.model_policy, e.name AS entity_name, "
                "t.label AS type_label FROM story_material_bindings b "
                "LEFT JOIN entities e ON e.id = b.entity_id AND e.project_id = b.project_id "
                "LEFT JOIN story_material_types t ON t.id = b.type_id AND t.project_id = b.project_id "
                "WHERE b.project_id = ? ORDER BY t.label, e.name, b.entity_id",
            ),
            (
                "extension_values", "扩展属性填写情况",
                "SELECT b.entity_id || '|' || b.field_id AS id, b.entity_id, b.field_id, "
                "e.name AS entity_name, f.label AS field_label, "
                "CASE WHEN v.value_json IS NULL THEN '未填写' ELSE '已填写' END AS value_state, "
                "COALESCE(v.reference_status, '') AS reference_status, v.updated_at "
                "FROM story_material_field_bindings b "
                "JOIN entities e ON e.id = b.entity_id AND e.project_id = b.project_id "
                "JOIN story_material_fields f ON f.project_id = b.project_id AND f.id = b.field_id "
                "LEFT JOIN story_material_values v ON v.project_id = b.project_id "
                "AND v.entity_id = b.entity_id AND v.field_id = b.field_id "
                "WHERE b.project_id = ? ORDER BY e.name, f.sort_order, f.label, b.field_id",
            ),
            (
                "extension_options", "扩展属性选项",
                "SELECT o.field_id || '|' || o.id AS id, o.field_id, o.label, f.label AS field_label FROM story_material_options o "
                "JOIN story_material_fields f ON f.project_id = o.project_id AND f.id = o.field_id "
                "WHERE o.project_id = ? ORDER BY f.label, o.sort_order, o.label, o.id",
            ),
            (
                "material_templates", "资料模板",
                "SELECT id, type_key, label, active, revision_id FROM story_material_templates "
                "WHERE project_id = ? ORDER BY type_key, label, id",
            ),
            (
                "time_settings", "全书时间约定",
                "SELECT project_id AS id, calendar_name, era_name, smallest_unit, revision_id "
                "FROM story_time_settings WHERE project_id = ?",
            ),
            (
                "chapters", "章节与正文版本",
                "SELECT id, title, status, current_revision_id, content_hash FROM chapters "
                "WHERE project_id = ? ORDER BY note_path, id",
            ),
            (
                "blueprints", "已采用的蓝图",
                "SELECT h.scope_key AS id, h.chapter_id, r.id AS revision_id, r.content_hash "
                "FROM story_blueprint_heads h JOIN story_blueprint_revisions r "
                "ON r.project_id = h.project_id AND r.id = h.current_revision_id "
                "WHERE h.project_id = ? ORDER BY h.scope_key",
            ),
            (
                "cognitions", "人物认知",
                "SELECT c.id, c.knower_entity_id, c.record_type, c.record_id, c.stance, "
                "e.name AS knower_name FROM story_cognitions c "
                "LEFT JOIN entities e ON e.id = c.knower_entity_id AND e.project_id = c.project_id "
                "WHERE c.project_id = ? ORDER BY e.name, c.record_type, c.record_id, c.id",
            ),
            (
                "disclosures", "信息揭晓时间",
                "SELECT id, record_type, record_id, audience, position_id, revision_id "
                "FROM story_disclosures WHERE project_id = ? ORDER BY record_type, record_id, id",
            ),
            (
                "visibility_grants", "资料可见范围",
                "SELECT g.id, g.record_type, g.record_id, g.entity_id, e.name AS entity_name "
                "FROM story_visibility_grants g LEFT JOIN entities e ON e.id = g.entity_id "
                "AND e.project_id = g.project_id WHERE g.project_id = ? "
                "ORDER BY g.record_type, g.record_id, e.name, g.id",
            ),
            (
                "catalogs", "资料目录",
                "SELECT id, name, parent_id, revision_id FROM story_catalogs "
                "WHERE project_id = ? ORDER BY parent_id, position, name, id",
            ),
            (
                "catalog_members", "目录中的资料",
                "SELECT m.id, m.record_type, m.record_id, c.name AS catalog_name "
                "FROM story_catalog_members m LEFT JOIN story_catalogs c ON c.id = m.catalog_id "
                "AND c.project_id = m.project_id WHERE m.project_id = ? "
                "ORDER BY c.name, m.record_type, m.record_id",
            ),
            (
                "assets", "资料图片",
                "SELECT id, record_type, record_id, role, label FROM story_assets "
                "WHERE project_id = ? ORDER BY record_type, record_id, role, id",
            ),
            (
                "proposals", "待审阅的提案",
                "SELECT id, kind, status, updated_at FROM proposals "
                "WHERE project_id = ? AND status = 'pending' ORDER BY kind, created_at, id",
            ),
        ]
        for record_type, category, sql in queries:
            rows = connection.execute(sql, (project_id,))
            for raw in rows:
                row = dict(raw)
                record_id = str(row.get("id") or "")
                if not record_id:
                    continue
                if record_type == "entities":
                    status = {"archived": "（已归档）", "stale": "（待核对）"}.get(row.get("status"), "")
                    label = f"{_type_label(row['kind'])} · {row.get('name') or '未命名条目'}{status}"
                elif record_type == "relationships":
                    relation = row.get("relation_type") or "未分类"
                    relation = RELATION_TYPE_ALIASES_BY_ID.get(relation, (relation,))[0]
                    label = f"{row.get('source_name') or '未知主体'} → {row.get('target_name') or '未知对象'} · {relation}"
                elif record_type == "profiles":
                    label = f"{row.get('entity_name') or '未命名条目'} · {row.get('profile_kind') or '资料'}档案"
                elif record_type == "world_rule_owners":
                    label = f"{row.get('rule_name') or record_id} · 归属世界 {row.get('world_name') or row.get('owner_world_id')}"
                elif record_type == "facts":
                    label = f"{row.get('subject_name') or '未知主体'} · {row.get('predicate') or '未命名事实'} · {row.get('object_label') or '未知对象'}"
                elif record_type == "thread_nodes":
                    stage = THREAD_NODE_STAGE_LABELS.get(row.get("stage"), "未命名阶段")
                    label = f"{row.get('thread_title') or '未命名故事线'} · {stage}"
                elif record_type == "relationship_episodes":
                    relation = row.get("relation_type") or "关系"
                    relation = RELATION_TYPE_ALIASES_BY_ID.get(relation, (relation,))[0]
                    status = {
                        "active": "持续中", "ended": "已结束", "rumored": "传闻", "secret": "保密",
                        "disputed": "有争议", "unknown": "状态不明",
                    }.get(row.get("status"), "状态不明")
                    label = f"{relation} · {status}"
                elif record_type == "state_changes":
                    field = {"core": "基本资料", "profile": "档案", "extension": "扩展属性"}.get(row.get("field_kind"), "资料")
                    label = f"{row.get('entity_name') or '未命名条目'} · {field}（{row.get('field_id')}）· 生效时点 {row.get('effective_position_id') or '未指定'}"
                elif record_type == "extension_fields":
                    owner = f" · {row.get('owner_name')}" if row.get("owner_name") else ""
                    label = f"{_type_label(row['type_key'])} · {row.get('label') or '未命名属性'}{owner}"
                elif record_type == "material_types":
                    label = f"{row.get('label') or '未命名类型'} · 基础类型 {_type_label(row['base_kind'])}"
                elif record_type == "relation_type_definitions":
                    direction = {"directed": "有方向", "symmetric": "双向"}.get(row.get("direction"), "未指定方向")
                    label = f"{row.get('label') or '未命名关系'} · {direction} · {'启用' if row.get('active') else '停用'}"
                elif record_type == "material_bindings":
                    label = f"{row.get('entity_name') or '未命名条目'} · {row.get('type_label') or _type_label(row['type_id'])}"
                elif record_type == "extension_values":
                    reference = "" if row.get("reference_status") in ("", "active") else " · 引用待核对"
                    label = f"{row.get('entity_name') or '未命名条目'} · {row.get('field_label') or '扩展属性'} · {row['value_state']}{reference}"
                elif record_type == "extension_options":
                    label = f"{row.get('field_label') or '扩展属性'} · 选项 {row.get('label') or '未命名'}"
                elif record_type == "material_templates":
                    label = f"{_type_label(row['type_key'])} · 模板 {row.get('label') or '未命名'}"
                elif record_type == "position_edges":
                    relation = "导致" if row.get("kind") == "cause" else "早于"
                    label = f"{row.get('from_position_id')} {relation} {row.get('to_position_id')}"
                elif record_type == "blueprints":
                    label = f"章节蓝图（{row['chapter_id']}）" if row.get("chapter_id") else "全书蓝图"
                elif record_type == "time_settings":
                    label = f"历法 {row.get('calendar_name') or '未设'} · 纪元 {row.get('era_name') or '未设'} · 最小单位 {row.get('smallest_unit') or '未设'}"
                elif record_type == "visibility_grants":
                    label = f"{row.get('entity_name') or '未命名人物'}可以看到{_related_record(row)}"
                elif record_type == "catalog_members":
                    label = f"{row.get('catalog_name') or '未归档目录'} · {_related_record(row)}"
                elif record_type == "assets":
                    role = {"portrait": "立绘", "illustration": "示意图", "scene": "场景图", "emblem": "徽记"}
                    label = f"{_related_record(row)} · {row.get('label') or role.get(row.get('role'), '图片')}"
                elif record_type == "cognitions":
                    stance = {"knows": "知道", "believes": "相信", "misbelieves": "误解", "doubts": "怀疑", "unaware": "不知道"}
                    label = f"{row.get('knower_name') or '未命名人物'} · {stance.get(row.get('stance'), '认知待核对')} · {_related_record(row)}"
                elif record_type == "disclosures":
                    audience = row.get("audience") or "reader"
                    label = f"向{'读者' if audience == 'reader' else audience}揭晓{_related_record(row)}"
                elif record_type == "proposals":
                    label = "待审阅的设定提案" if row.get("kind") == "story_changeset" else "待审阅的提案"
                else:
                    label = str(row.get("title") or row.get("label") or row.get("kind") or row.get("calendar_label") or row.get("predicate") or record_id)
                groups.append((category, record_type, record_id, (
                    _bounded_label(label),
                    str(row.get("revision_id") or row.get("current_revision_id") or row.get("content_hash") or row.get("updated_at") or ""),
                )))
                if len(groups) > MAX_INVENTORY_ITEMS:
                    raise StoryMaterialWorkflowError(
                        "workflow_inventory_limit",
                        f"全书至少有 {len(groups)} 条资料，一次最多可核对 {MAX_INVENTORY_ITEMS} 条。请改为按章节同步。",
                        413,
                    )

    if document_service is not None:
        for document in document_service.list_documents():
            document_id = str(document.get("document_id") or "")
            if not document_id:
                continue
            path = str(document.get("path") or document_id)
            content = document_service.read_text(document_id)
            revision = content_fingerprint(content) if content is not None else "missing"
            groups.append(("项目文稿", "document", document_id, (
                _bounded_label(path),
                f"{document.get('updated_at') or ''}:{revision}",
            )))
            if len(groups) > MAX_INVENTORY_ITEMS:
                raise StoryMaterialWorkflowError(
                    "workflow_inventory_limit",
                    f"全书至少有 {len(groups)} 条资料，一次最多可核对 {MAX_INVENTORY_ITEMS} 条。请改为按章节同步。",
                    413,
                )

    # Keep categories with zero rows visible: empty data is itself part of the audit scope.
    present = {row[0] for row in groups}
    empty_categories = [
        ("资料条目与扩展属性", "entities"), ("关系与关系类型", "relationships"),
        ("资料档案", "profiles"),
        ("事实与证据", "facts"), ("故事线与伏笔", "threads"), ("故事线节点", "thread_nodes"),
        ("自定义关系类型", "relation_type_definitions"),
        ("世界规则归属", "world_rule_owners"),
        ("故事事件", "events"), ("故事时点", "positions"), ("关系阶段", "relationship_episodes"),
        ("资料随剧情的变化", "state_changes"), ("扩展属性及适用范围", "extension_fields"),
        ("自定义资料类型", "material_types"), ("资料条目所属类型", "material_bindings"),
        ("扩展属性填写情况", "extension_values"), ("扩展属性选项", "extension_options"),
        ("资料模板", "material_templates"),
        ("资料可见范围", "visibility_grants"), ("资料目录", "catalogs"),
        ("目录中的资料", "catalog_members"), ("资料图片", "assets"),
        ("故事时点的先后与因果", "position_edges"), ("全书时间约定", "time_settings"),
        ("章节与正文版本", "chapters"), ("已采用的蓝图", "blueprints"), ("人物认知", "cognitions"),
        ("信息揭晓时间", "disclosures"), ("待审阅的提案", "proposals"),
        ("项目文稿", "document"),
    ]
    for category, record_type in empty_categories:
        if category not in present:
            groups.append((category, record_type, "", ("这类资料暂时为空，请检查是否有遗漏。", "")))
    groups.sort(key=lambda row: (row[0], row[2]))
    return [
        {"category": category, "record_type": record_type, "record_id": record_id,
         "label": label, "revision": revision}
        for category, record_type, record_id, (label, revision) in groups
    ]


def _build_full_audit_manifest(
    store: Any, document_service: DocumentService | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    inventory = _inventory_rows(store, document_service)
    if len(inventory) > MAX_INVENTORY_ITEMS:
        raise StoryMaterialWorkflowError(
            "workflow_inventory_limit",
            f"全书有 {len(inventory)} 条资料，一次最多可核对 {MAX_INVENTORY_ITEMS} 条。请改为按章节同步。",
            413,
        )
    batches: list[dict[str, Any]] = []
    categories: dict[str, list[dict[str, Any]]] = {}
    for item in inventory:
        categories.setdefault(item["category"], []).append(item)
    for category, items in categories.items():
        for index in range(0, len(items), MAX_BATCH_SIZE):
            chunk = items[index:index + MAX_BATCH_SIZE]
            start = index + 1
            end = index + len(chunk)
            batches.append({
                "id": f"b{len(batches) + 1}",
                "category": category,
                "label": f"{category} · {start}–{end}" if chunk[0]["record_id"] else category,
                "status": "pending",
                "note": "",
                "items": chunk,
                "created_at": _now(),
            })
    scope = {
        "snapshot_at": _now(),
        "inventory_count": sum(1 for item in inventory if item["record_id"]),
        "empty_category_count": sum(1 for item in inventory if not item["record_id"]),
        "categories": {key: sum(1 for item in rows if item["record_id"]) for key, rows in categories.items()},
    }
    return scope, batches


def _build_chapter_sync_manifest(store: Any, chapter_id: str, position_id: str | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryMaterialWorkflowError("chapter_not_found", "章节不存在或不属于当前项目。", 404)
    if position_id:
        position = store.get_position(position_id)
        if position is None:
            raise StoryMaterialWorkflowError("position_not_found", "故事位置不存在或不属于当前项目。", 404)
    else:
        position = None
    scope = {
        "chapter_id": chapter_id,
        "chapter_title": _bounded_label(chapter.get("title") or chapter_id),
        "chapter_revision_id": str(chapter.get("current_revision_id") or ""),
        "chapter_content_hash": str(chapter.get("content_hash") or ""),
        "effective_position_id": position_id,
        "effective_position_label": _bounded_label((position or {}).get("label")) if position else "",
        "snapshot_at": _now(),
    }
    checklist = [
        ("read", "查阅本章和相关资料", "对照本章正文、蓝图和直接相关的资料，确认要核对的版本和范围。"),
        ("extract", "找出资料变化", "逐项检查人物、关系、事实、世界规则、扩展属性、故事线和事件，分清本章新增、改动和尚未确定的内容。"),
        ("time", "核对发生时间", "以作者选定的故事时点为准。若未选择，分清哪些变化时间明确、哪些先后未定、哪些与时间无关，不要推测章节顺序。"),
        ("stage", "暂存修改建议，等待确认", "按作者的授权暂存修改建议，等作者审阅并采用后再更新设定，留下修改记录。新增或更改自定义属性等重要设置需单独请作者确认。"),
        ("verify", "核对保存结果", "逐条查看修改后的资料及其在各个时点的状态，核对引用，检查冲突。说明已检查的范围和尚未处理的问题。"),
    ]
    batches = [
        {"id": f"b{index + 1}", "category": "章节同步", "label": label,
         "status": "pending", "note": "", "items": [{"record_type": "chapter", "record_id": chapter_id,
         "label": f"{scope['chapter_title']} · {phase}", "revision": scope["chapter_revision_id"]}],
         "phase": phase, "instructions": instruction, "created_at": _now()}
        for index, (phase, label, instruction) in enumerate(checklist)
    ]
    return scope, batches


def _summary(
    row: Mapping[str, Any], *, include_batches: bool = True, include_recent_notes: bool = True,
) -> dict[str, Any]:
    batches = _load_json(row.get("manifest_json"), [])
    if not isinstance(batches, list):
        batches = []
    scope = _load_json(row.get("scope_json"), {})
    if not isinstance(scope, dict):
        scope = {}
    counts = {status: 0 for status in BATCH_STATUSES}
    for batch in batches:
        if isinstance(batch, dict) and batch.get("status") in counts:
            counts[batch["status"]] += 1
    payload = {
        "id": str(row["id"]), "project_id": str(row["project_id"]),
        "kind": str(row["kind"]), "status": str(row["status"]), "title": str(row["title"]),
        "scope": scope, "revision": int(row.get("revision") or 1),
        "created_at": str(row["created_at"]), "updated_at": str(row["updated_at"]),
        "batch_count": len(batches), "inventory_count": int(scope.get("inventory_count") or 0),
        "counts": counts,
    }
    if include_batches:
        payload["batches"] = [
            {key: batch.get(key) for key in ("id", "category", "label", "status")}
            | {"item_count": sum(1 for item in batch.get("items", []) if item.get("record_id"))}
            for batch in batches if isinstance(batch, dict)
        ]
    if include_recent_notes:
        noted_batches = [batch for batch in batches if isinstance(batch, dict) and str(batch.get("note") or "").strip()]
        noted_batches.sort(key=lambda batch: str(batch.get("updated_at") or batch.get("created_at") or ""), reverse=True)
        payload["recent_notes"] = [
            {"batch_id": batch.get("id"), "label": batch.get("label"), "status": batch.get("status"), "note": batch.get("note")}
            for batch in noted_batches[:5]
        ]
    return payload


class StoryMaterialWorkflowService:
    """Persisted project-scoped workflow runs with CAS-protected batch checkpoints."""

    def __init__(self, store: Any, *, notes_root: str | None = None) -> None:
        self.store = store
        self.notes_root = notes_root

    def create(self, kind: str, *, chapter_id: str = "", position_id: str = "") -> dict[str, Any]:
        if kind not in WORKFLOW_KINDS:
            raise StoryMaterialWorkflowError("workflow_kind_invalid", "请选择核对全书资料或同步章节资料。")
        if kind == "full_audit":
            documents = DocumentService(self.store, self.notes_root) if self.notes_root else None
            scope, batches = _build_full_audit_manifest(self.store, documents)
            title = "核对全书资料"
        else:
            if not chapter_id.strip():
                raise StoryMaterialWorkflowError("chapter_required", "请先选择要同步的章节。")
            scope, batches = _build_chapter_sync_manifest(
                self.store, chapter_id.strip(), position_id.strip() or None
            )
            title = f"章节资料同步 · {scope['chapter_title']}"
        encoded = canonical_bytes(batches)
        if len(encoded) > MAX_MANIFEST_BYTES:
            raise StoryMaterialWorkflowError(
                "workflow_manifest_limit", "资料清单太大，无法一次核对全书。请改为按章节同步。", 413
            )
        run_id = f"smw_{uuid.uuid4().hex}"
        now = _now()
        with self.store.transaction(immediate=True) as connection:
            connection.execute(
                "INSERT INTO story_material_workflow_runs "
                "(id, project_id, kind, status, title, scope_json, manifest_json, revision, created_at, updated_at) "
                "VALUES (?, ?, ?, 'active', ?, ?, ?, 1, ?, ?)",
                (run_id, self.store.project_id, kind, title,
                 json.dumps(scope, ensure_ascii=False, separators=(",", ":")),
                 encoded.decode("utf-8"), now, now),
            )
        return self.get(run_id) or {}

    def list(self, *, limit: int = 20) -> list[dict[str, Any]]:
        if not 1 <= limit <= 50:
            raise StoryMaterialWorkflowError("limit_invalid", "每次可以查看 1 到 50 个任务。")
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_material_workflow_runs WHERE project_id = ? "
                "ORDER BY updated_at DESC, id DESC LIMIT ?",
                (self.store.project_id, limit),
            ).fetchall()
        return [_summary(dict(row), include_batches=False, include_recent_notes=False) for row in rows]

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_material_workflow_runs WHERE project_id = ? AND id = ?",
                (self.store.project_id, run_id),
            ).fetchone()
        return _summary(dict(row)) if row is not None else None

    def get_batch(self, run_id: str, batch_id: str) -> dict[str, Any] | None:
        run = self.get(run_id)
        if run is None:
            return None
        batch = next((item for item in run["batches"] if item["id"] == batch_id), None)
        if batch is None:
            return None
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT manifest_json FROM story_material_workflow_runs WHERE project_id = ? AND id = ?",
                (self.store.project_id, run_id),
            ).fetchone()
        manifest = _load_json(row["manifest_json"], []) if row is not None else []
        full = next((item for item in manifest if item.get("id") == batch_id), None)
        result = {
            key: full.get(key)
            for key in ("id", "category", "label", "status", "note", "phase", "instructions",
                        "candidate_proposal_ids", "author_confirmed_no_changes", "readback")
        } | {
            "item_count": sum(1 for item in full.get("items", []) if item.get("record_id")),
            "items": full.get("items", []),
        } if isinstance(full, dict) else None
        if result is not None:
            result["candidate_proposal_ids"] = list(result.get("candidate_proposal_ids") or [])
        return result

    def stage_changeset(
        self,
        run_id: str,
        batch_id: str,
        request: Mapping[str, Any],
        *,
        actor: str,
        session_id: str,
        scope: StoryQueryScope | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Stage a chapter-bound candidate and attach it to the stage batch atomically."""

        clean_actor = str(actor or "").strip()
        clean_session = str(session_id or "").strip()
        if not clean_actor or len(clean_actor) > 200 or not clean_session or len(clean_session) > 200:
            raise StoryMaterialWorkflowError("workflow_identity_invalid", "无法确认你的身份或当前对话，请重新打开对话后再同步。")
        if self.notes_root is None:
            raise StoryMaterialWorkflowError("chapter_source_unavailable", "找不到本项目的章节文稿文件夹，请先检查文稿是否可用。", 409)

        with self.store.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM story_material_workflow_runs WHERE project_id = ? AND id = ?",
                (self.store.project_id, run_id),
            ).fetchone()
            if row is None:
                raise StoryMaterialWorkflowError("workflow_not_found", "找不到这次资料核对或同步任务，请查看任务列表。", 404)
            current = dict(row)
            if current.get("kind") != "chapter_sync":
                raise StoryMaterialWorkflowError("workflow_kind_invalid", "只有同步章节资料时才能这样操作。", 409)
            manifest = _load_json(current.get("manifest_json"), [])
            index = next((i for i, item in enumerate(manifest) if item.get("id") == batch_id), None)
            if index is None:
                raise StoryMaterialWorkflowError("workflow_batch_not_found", "找不到这一批资料，请重新打开任务。", 404)
            batch = manifest[index]
            if batch.get("phase") != "stage" or batch.get("status") not in {"active", "awaiting_author"}:
                raise StoryMaterialWorkflowError("workflow_stage_inactive", "当前步骤不能暂存建议。请先开始「暂存修改建议，等待确认」。", 409)

            scope_data = _load_json(current.get("scope_json"), {})
            chapter_id = str(scope_data.get("chapter_id") or "")
            revision_id = str(scope_data.get("chapter_revision_id") or "")
            content_hash = str(scope_data.get("chapter_content_hash") or "")
            if not chapter_id or not revision_id or not content_hash:
                raise StoryMaterialWorkflowError("chapter_source_stale", "无法确认本次同步依据的正文版本，请重新启动章节同步。", 409)
            active_scope = scope or StoryQueryScope(
                project_id=self.store.project_id,
                story_position_id=scope_data.get("effective_position_id"),
                session_id=clean_session,
            )
            if active_scope.project_id != self.store.project_id or active_scope.session_id != clean_session:
                raise StoryMaterialWorkflowError("scope_denied", "请回到启动章节同步的项目和对话中继续。", 403)
            evidence = StoryEngineEvidenceService(self.store, self.notes_root)
            frozen = evidence.verify_chapter_snapshot(
                chapter_id,
                revision_id=revision_id,
                content_hash=content_hash,
                scope=active_scope,
            )
            if frozen.get("status") != "verified":
                raise StoryMaterialWorkflowError("chapter_source_stale", "无法确认正文与同步开始时一致，请核对正文后重新启动章节同步。", 409)

            changes = StoryEngineChangeService(self.store, notes_root=self.notes_root)
            try:
                preview = changes.simulate(request, scope=active_scope)
            except StoryEngineChangeError as exc:
                raise StoryMaterialWorkflowError(exc.code, "无法确认本章的修改建议是否有效，请核对建议和引用的原文。", 409) from exc
            if preview.get("status") != "valid":
                diagnostic = next(iter(preview.get("diagnostics") or []), {})
                code = str(diagnostic.get("code") or "validation_blocked")
                raise StoryMaterialWorkflowError(code, "无法确认本章的修改建议是否有效，请核对建议和引用的原文。", 409)
            for action in preview.get("normalized_actions", []):
                action_evidence = action.get("evidence") if isinstance(action, Mapping) else None
                if not isinstance(action_evidence, list) or not any(
                    item.get("chapter_id") == chapter_id
                    and item.get("revision_id") == revision_id
                    and item.get("content_hash") == content_hash
                    for item in action_evidence if isinstance(item, Mapping)
                ):
                    raise StoryMaterialWorkflowError(
                        "chapter_sync_evidence_required", "每项修改都要引用本次同步所依据的章节原文。", 409
                    )

            chapter_source = {
                "chapter_id": chapter_id,
                "revision_id": revision_id,
                "content_hash": content_hash,
            }
            identity = {
                "project_id": self.store.project_id,
                "chapter_source": chapter_source,
                "scope": {
                    "viewer_entity_id": active_scope.viewer_entity_id,
                    "story_position_id": active_scope.story_position_id,
                    "reader_position_id": active_scope.reader_position_id,
                    "filtered": active_scope.filtered,
                    "session_id": active_scope.session_id,
                    "mode": active_scope.mode,
                },
                "request_hash": preview["request_hash"],
            }
            idem = "chapter-sync:" + hashlib.sha256(canonical_bytes(identity)).hexdigest()
            try:
                staged = changes.stage(
                    request,
                    idempotency_key=idem,
                    operation_id=operation_id,
                    scope=active_scope,
                    intent_category="chapter_analysis",
                    actor=clean_actor,
                    chapter_source=chapter_source,
                )
            except StoryEngineChangeError as exc:
                code = "chapter_source_stale" if exc.code in {"source_stale", "source_changed"} else exc.code
                raise StoryMaterialWorkflowError(code, "未能暂存本章的修改建议，请核对正文和建议后再试。", 409) from exc

            proposal_id = str(staged.get("proposal_id") or "")
            candidate_ids = list(batch.get("candidate_proposal_ids") or [])
            if proposal_id and proposal_id not in candidate_ids:
                candidate_ids.append(proposal_id)
            replay_committed = str(staged.get("status") or "") == "committed"
            if replay_committed:
                self._require_chapter_candidates_committed({
                    **batch, "candidate_proposal_ids": candidate_ids,
                })
            note = (
                "这份建议已采用，已核对修改记录。"
                if replay_committed
                else f"已暂存 {len(candidate_ids)} 项修改建议，请决定是否采用。"
            )
            updated_batch = {
                **batch,
                "status": "completed" if replay_committed else "awaiting_author",
                "note": note,
                "candidate_proposal_ids": candidate_ids,
                "updated_at": _now(),
            }
            updated_batch.pop("author_confirmed_no_changes", None)
            updated_batch.pop("no_changes_confirmed_at", None)
            manifest[index] = updated_batch
            new_status = (
                "completed" if manifest and all(item.get("status") == "completed" for item in manifest)
                else "needs_attention" if any(
                    item.get("status") in {"awaiting_author", "blocked", "skipped"} for item in manifest
                )
                else "active"
            )
            result = connection.execute(
                "UPDATE story_material_workflow_runs SET manifest_json = ?, status = ?, "
                "revision = revision + 1, updated_at = ? WHERE project_id = ? AND id = ? AND revision = ?",
                (canonical_bytes(manifest).decode("utf-8"), new_status, _now(), self.store.project_id,
                 run_id, int(current.get("revision") or 1)),
            )
            if result.rowcount != 1:
                raise StoryMaterialWorkflowError("workflow_stale", "其他窗口已更新同步进度，请刷新后再试。", 409)
            return {**staged, "workflow_run_id": run_id, "workflow_batch_id": batch_id}

    def update_batch(
        self, run_id: str, batch_id: str, *, expected_revision: int,
        status: str, note: str = "", author_confirmed_no_changes: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(expected_revision, int) or expected_revision < 1:
            raise StoryMaterialWorkflowError("workflow_revision_invalid", "无法确认当前进度，请刷新后再试。")
        if status not in BATCH_STATUSES:
            raise StoryMaterialWorkflowError("workflow_status_invalid", "无法识别这批资料的核对进度，请刷新后再试。")
        if not isinstance(author_confirmed_no_changes, bool):
            raise StoryMaterialWorkflowError(
                "workflow_no_change_confirmation_invalid", "请明确选择本章是否有变化。"
            )
        if author_confirmed_no_changes and status != "completed":
            raise StoryMaterialWorkflowError(
                "workflow_no_change_confirmation_invalid", "只有在完成修改建议这一步时，才能确认本章无变化。"
            )
        clean_note = note.strip()
        if len(clean_note) > MAX_NOTE_CHARS:
            raise StoryMaterialWorkflowError("workflow_note_too_long", f"本批备注不能超过 {MAX_NOTE_CHARS} 个字符。", 413)
        if status in {"completed", "skipped", "blocked", "awaiting_author"} and not clean_note:
            raise StoryMaterialWorkflowError(
                "workflow_note_required",
                "标记为完成、跳过、受阻或待确认前，请先填写备注。",
            )

        with self.store.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM story_material_workflow_runs WHERE project_id = ? AND id = ?",
                (self.store.project_id, run_id),
            ).fetchone()
            if row is None:
                raise StoryMaterialWorkflowError("workflow_not_found", "找不到这次资料核对或同步任务，请查看任务列表。", 404)
            current = dict(row)
            manifest = _load_json(current.get("manifest_json"), [])
            index = next((i for i, item in enumerate(manifest) if item.get("id") == batch_id), None)
            if index is None:
                raise StoryMaterialWorkflowError("workflow_batch_not_found", "找不到这一批资料，请重新打开任务。", 404)
            old_status = manifest[index].get("status", "pending")
            allowed = {
                "pending": {"active", "skipped", "blocked"},
                "active": {"active", "awaiting_author", "completed", "skipped", "blocked"},
                "awaiting_author": {"active", "completed", "skipped", "blocked"},
                "blocked": {"active", "skipped"},
                "skipped": {"active"},
                "completed": {"active"},
            }
            if status not in allowed.get(str(old_status), set()):
                raise StoryMaterialWorkflowError("workflow_transition_invalid", "当前进度下无法这样操作，请先核对这批资料的进度。", 409)
            if author_confirmed_no_changes:
                if (
                    current["kind"] != "chapter_sync"
                    or manifest[index].get("phase") != "stage"
                ):
                    raise StoryMaterialWorkflowError(
                        "workflow_no_change_confirmation_invalid",
                        "请在章节同步的「暂存修改建议，等待确认」这一步确认本章无变化。", 409,
                    )
                if manifest[index].get("candidate_proposal_ids"):
                    raise StoryMaterialWorkflowError(
                        "workflow_no_change_conflict", "本章已有修改建议，不能再确认本章无变化。", 409,
                    )
                if old_status != "active":
                    raise StoryMaterialWorkflowError(
                        "workflow_no_change_confirmation_invalid",
                        "请先开始「暂存修改建议，等待确认」，再确认本章无变化。", 409,
                    )
            if current["kind"] == "chapter_sync" and status == "active":
                if any(item.get("status") == "awaiting_author" for item in manifest[:index]):
                    raise StoryMaterialWorkflowError(
                        "workflow_author_decision_pending", "请先采用或拒绝前面步骤中的修改建议。", 409
                    )
                if any(item.get("status") not in {"completed", "skipped"} for item in manifest[:index]):
                    raise StoryMaterialWorkflowError("workflow_batch_out_of_order", "请按顺序完成前面的步骤，再继续同步章节资料。", 409)
            update = {**manifest[index], "status": status, "note": clean_note, "updated_at": _now()}
            if status == "active" and update.get("phase") == "stage":
                update.pop("author_confirmed_no_changes", None)
                update.pop("no_changes_confirmed_at", None)
            if current["kind"] == "chapter_sync" and status == "completed":
                if update.get("phase") == "stage":
                    if author_confirmed_no_changes:
                        update["author_confirmed_no_changes"] = True
                        update["no_changes_confirmed_at"] = _now()
                    self._require_chapter_candidates_committed(update)
                elif update.get("phase") == "verify":
                    update["readback"] = self._verify_chapter_sync_readback(manifest)
            manifest[index] = update
            new_status = (
                "completed" if manifest and all(item.get("status") == "completed" for item in manifest)
                else "needs_attention" if any(item.get("status") in {"awaiting_author", "blocked", "skipped"} for item in manifest)
                else "active"
            )
            now = _now()
            result = connection.execute(
                "UPDATE story_material_workflow_runs SET manifest_json = ?, status = ?, revision = revision + 1, updated_at = ? "
                "WHERE project_id = ? AND id = ? AND revision = ?",
                (canonical_bytes(manifest).decode("utf-8"), new_status, now,
                 self.store.project_id, run_id, expected_revision),
            )
            if result.rowcount != 1:
                latest = connection.execute(
                    "SELECT revision, manifest_json FROM story_material_workflow_runs WHERE project_id = ? AND id = ?",
                    (self.store.project_id, run_id),
                ).fetchone()
                if latest is None:
                    raise StoryMaterialWorkflowError("workflow_not_found", "找不到这次资料核对或同步任务，请查看任务列表。", 404)
                latest_manifest = _load_json(latest["manifest_json"], [])
                latest_batch = next((item for item in latest_manifest if item.get("id") == batch_id), {})
                if latest_batch.get("status") != status or latest_batch.get("note", "") != clean_note:
                    raise StoryMaterialWorkflowError("workflow_stale", "其他窗口已更新核对进度，请刷新后再试。", 409)
        return self.get(run_id) or {}

    def _require_chapter_candidates_committed(self, batch: Mapping[str, Any]) -> None:
        from .story_material_operations import get_operation

        proposal_ids = batch.get("candidate_proposal_ids")
        if not isinstance(proposal_ids, list) or not proposal_ids:
            if batch.get("author_confirmed_no_changes") is True:
                return
            raise StoryMaterialWorkflowError(
                "workflow_candidate_uncommitted", "请先暂存并审阅修改建议。若没有要补充的内容，请选择「确认本章无变化」。", 409
            )
        if batch.get("author_confirmed_no_changes") is True:
            raise StoryMaterialWorkflowError(
                "workflow_no_change_conflict", "本章已有修改建议，不能再确认本章无变化。", 409
            )
        for proposal_id in proposal_ids:
            proposal = self.store.get_proposal(str(proposal_id))
            operation = get_operation(self.store, f"story_changeset:{proposal_id}")
            if proposal is not None and proposal.get("status") == "rejected":
                if operation is not None:
                    raise StoryMaterialWorkflowError(
                        "workflow_candidate_uncommitted", "已拒绝的建议仍有关联的保存操作，请先核对修改记录。", 409
                    )
                continue
            if (
                proposal is None
                or proposal.get("status") != "committed"
                or operation is None
                or operation.get("status") != "completed"
            ):
                raise StoryMaterialWorkflowError(
                    "workflow_candidate_uncommitted", "暂时无法确认本章的修改建议是否已采用并保存，请查看建议和修改记录。", 409
                )
            result = operation.get("result") if isinstance(operation.get("result"), Mapping) else {}
            commit_id = str(result.get("commit_id") or "")
            if not commit_id or self.store.get_commit(commit_id) is None:
                raise StoryMaterialWorkflowError(
                    "workflow_candidate_uncommitted", "找不到这份建议的修改记录，请先核对资料是否已保存。", 409
                )

    def _verify_chapter_sync_readback(self, manifest: list[dict[str, Any]]) -> dict[str, Any]:
        from .story_material_field_service import MaterialFieldService
        from .story_material_operations import get_operation
        from .story_material_profile_schema import material_profile_values

        stage = next((item for item in manifest if item.get("phase") == "stage"), {})
        proposal_ids = stage.get("candidate_proposal_ids") or []
        if not proposal_ids:
            if stage.get("author_confirmed_no_changes") is True:
                return {
                    "status": "verified", "proposal_count": 0, "action_count": 0, "commit_ids": [],
                }
            raise StoryMaterialWorkflowError(
                "workflow_readback_unavailable", "还没有可核对的保存结果。请先处理本章的修改建议，或确认本章无变化。", 409
            )
        if stage.get("author_confirmed_no_changes") is True:
            raise StoryMaterialWorkflowError(
                "workflow_no_change_conflict", "本章已有修改建议，不能再确认本章无变化。", 409
            )
        commits: list[str] = []
        action_count = 0
        fields = MaterialFieldService(self.store)

        def require(condition: bool) -> None:
            if not condition:
                raise StoryMaterialWorkflowError(
                    "workflow_readback_mismatch", "当前资料与采用的修改建议不一致，请核对后再标记完成。", 409
                )

        for proposal_id in proposal_ids:
            proposal = self.store.get_proposal(str(proposal_id))
            operation = get_operation(self.store, f"story_changeset:{proposal_id}")
            if proposal is not None and proposal.get("status") == "rejected":
                require(operation is None)
                continue
            require(proposal is not None and proposal.get("status") == "committed")
            require(operation is not None and operation.get("status") == "completed")
            result = operation.get("result") if isinstance(operation.get("result"), Mapping) else {}
            commit_id = str(result.get("commit_id") or "")
            require(bool(commit_id) and self.store.get_commit(commit_id) is not None)
            commits.append(commit_id)
            applied = result.get("applied") if isinstance(result.get("applied"), Mapping) else {}
            applied_actions = {
                str(item.get("action_id") or ""): item
                for item in applied.get("actions", []) if isinstance(item, Mapping)
            }
            payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
            actions = payload.get("actions") if isinstance(payload.get("actions"), list) else []
            require(len(actions) > 0 and len(applied_actions) == len(actions))
            for action in actions:
                require(isinstance(action, Mapping))
                action_id = str(action.get("action_id") or "")
                actual = applied_actions.get(action_id)
                require(actual is not None and actual.get("type") == action.get("type"))
                action_type = str(action.get("type") or "")
                if action_type == "set_material_fields":
                    entity_id = str(action.get("entity_id") or "")
                    entity = self.store.get_entity(entity_id)
                    require(entity is not None and str(actual.get("entity_id") or "") == entity_id)
                    for key, value in (action.get("core") or {}).items():
                        require(entity.get(key) == value)
                    if action.get("profile"):
                        values = material_profile_values(self.store, entity_id, str(entity.get("kind") or ""))
                        for key, value in action["profile"].items():
                            require(values.get(str(key).removeprefix("builtin:")) == value)
                    if action.get("extensions"):
                        values = fields.read_values(entity_id).get("values") or {}
                        for key, value in action["extensions"].items():
                            require(values.get(key) == value)
                    position_id = action.get("effective_position_id")
                    if position_id:
                        changes = self.store.list_story_state_changes(entity_id)
                        for key, value in (action.get("core") or {}).items():
                            require(any(
                                item.get("effective_position_id") == position_id
                                and item.get("field_kind") == "core" and item.get("field_id") == key
                                and item.get("after") == value for item in changes
                            ))
                else:
                    created_id = str(actual.get("created_id") or "")
                    require(bool(created_id))
                    if action_type == "record_event":
                        row = next((item for item in self.store.list_events() if item.get("id") == created_id), None)
                        require(row is not None and row.get("title") == action.get("title")
                                and row.get("position_id") == action.get("position_id"))
                    elif action_type == "record_relationship_episode":
                        rows = self.store.list_relationship_episodes(str(action.get("relationship_id") or ""))
                        row = next((item for item in rows if item.get("id") == created_id), None)
                        require(row is not None and row.get("status") == action.get("status")
                                and row.get("start_position_id") == action.get("start_position_id")
                                and row.get("end_position_id") == action.get("end_position_id"))
                    elif action_type == "record_cognition":
                        rows = self.store.list_cognitions(
                            knower_entity_id=str(action.get("knower_entity_id") or ""),
                            record_type=str(action.get("record_type") or ""),
                            record_id=str(action.get("record_id") or ""),
                        )
                        row = next((item for item in rows if item.get("id") == created_id), None)
                        require(row is not None and row.get("stance") == action.get("stance")
                                and row.get("from_position_id") == action.get("from_position_id"))
                    elif action_type == "record_disclosure":
                        rows = self.store.list_disclosures(
                            record_type=str(action.get("record_type") or ""),
                            record_id=str(action.get("record_id") or ""), audience="reader",
                        )
                        row = next((item for item in rows if item.get("id") == created_id), None)
                        require(row is not None and row.get("position_id") == action.get("position_id"))
                    elif action_type == "link_storyline_event":
                        rows = self.store.list_thread_nodes(str(action.get("thread_id") or ""))
                        row = next((item for item in rows if item.get("id") == created_id), None)
                        require(row is not None and row.get("event_id") == action.get("event_id")
                                and row.get("position_id") == action.get("position_id"))
                    elif action_type == "record_fact":
                        fact = self.store.get_fact(created_id)
                        expected_predicate = str(action.get("predicate") or "fact").strip() or "fact"
                        require(fact is not None
                                and fact.get("subject_entity_id") == action.get("subject_entity_id")
                                and fact.get("predicate") == expected_predicate)
                    elif action_type == "update_thread_status":
                        thread = self.store.get_thread(str(action.get("thread_id") or ""))
                        expected_status = str(action.get("status") or "").strip().lower()
                        require(thread is not None and thread.get("status") == expected_status)
                    else:
                        require(False)
                action_count += 1
        return {
            "status": "verified",
            "proposal_count": len(proposal_ids),
            "action_count": action_count,
            "commit_ids": sorted(set(commits)),
        }
