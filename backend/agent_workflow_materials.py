"""Bounded, read-only evidence for one step of an author's creative workflow."""
from __future__ import annotations

import json
from typing import Any, Mapping

from .agent_tool_contracts import AgentToolContext
from .story_blueprint_rules import blueprint_content_hash, normalize_style_profile
from .story_blueprint_service import BlueprintNotFound
from .story_canonical import canonical_hash
from .story_character_profile_rules import VOICE_FIELDS
from .story_scope_repository import author_visible_records
from .story_state_base import SCOPE_RECORD_TYPES, StoryStateError

_LIMIT = 3400
_ENTITY_LIMIT = 10
_MATERIAL_READS = {"list_story_entities", "list_story_facts", "list_story_relationships", "list_story_threads"}
_STALE = "作品或蓝图版本已变化，请重新核对创作进度。"


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _excerpt(content: Mapping[str, Any], *, settings: bool = False) -> dict[str, Any]:
    # Keep planning text separate from unadopted suggestions. Omit author notes,
    # sample prose, source/dependency metadata, and unfiltered reference fields.
    selected: dict[str, Any] = {}
    fields = [("premise", 150), ("style_requirements", 140), ("synopsis", 190)]
    if settings:
        fields.append(("themes", 100))
    for key, limit in [*fields, ("structure", 370)]:
        text = content.get(key)
        if not isinstance(text, str) or not text.strip():
            continue
        fragment = text[:limit]
        while fragment and _size({**selected, key: fragment, "truncated": True}) > 980:
            fragment = fragment[:len(fragment) // 2]
        if fragment:
            selected[key] = fragment
        if fragment != text:
            selected["truncated"] = True
    return selected


def _settings(content: Mapping[str, Any]) -> dict[str, Any]:
    present = [key for key in ("premise", "synopsis", "themes", "structure") if content[key].strip()]
    if content["author_notes"].strip():
        present.append("notes")
    profile = content.get("style_profile")
    if content["style_requirements"].strip() or (profile and profile != normalize_style_profile({})):
        present.append("style")
    if any((content.get("reference_isolation") or {}).values()):
        present.append("reference")
    return {"present": present}


def _book_evidence(ctx: AgentToolContext, guide: Mapping[str, Any]) -> tuple[dict[str, Any], set[str]]:
    service = ctx.store.blueprint_service()
    book = service.current("book")
    expected = guide["blueprint"]
    if (book["project_id"] != ctx.project_id
            or book["alignment"] != guide["facts"]["book_alignment"]
            or book["content_hash"] != expected.get("content_hash")
            or book["adopted_revision_id"] != expected.get("adopted_revision_id")):
        raise StoryStateError(_STALE)
    result = {"alignment": book["alignment"], "adopted_revision_id": book["adopted_revision_id"]}
    if book["alignment"] not in {"empty", "adopted"}:
        return {**result, "review_required": True}, set()
    settings = ctx.context_snapshot["_creation_request"].get("book_steps") == 1
    if settings:
        result["settings"] = _settings(book["content"])
    if book["alignment"] == "adopted":
        result["excerpt"] = _excerpt(book["content"], settings=settings)
    if draft_id := expected.get("draft_id"):
        try:
            draft = service.draft(draft_id)
        except BlueprintNotFound as exc:
            raise StoryStateError(_STALE) from exc
        source = draft.get("source")
        if (draft["scope_key"] != "book" or draft["status"] != "proposed"
                or draft["revision"] != expected.get("draft_revision")
                or not isinstance(source, Mapping) or source.get("session_id") != ctx.session_id
                or draft["freshness"].get("state") != "fresh"
                or blueprint_content_hash(draft["content"]) != draft["content_hash"]):
            raise StoryStateError(_STALE)
        result["pending"] = {
            "id": draft_id, "revision": draft["revision"], "status": "proposed",
            "excerpt": _excerpt(draft["content"], settings=settings),
            **({"settings": _settings(draft["content"])} if settings else {}),
        }
    referenced = {r["id"] for r in book["content"]["references"] if r["kind"] == "entity"}
    return result, referenced


def _materials(ctx: AgentToolContext, db: Any, referenced: set[str]) -> dict[str, Any]:
    # Count visible rows in small batches, under the same snapshot as the
    # adopted version. Private/author-only rows contribute neither names nor counts.
    counts = {}
    active = configured = 0
    preferred, recent = [], []
    for kind in ("entity", "fact", "relationship", "thread"):
        table = SCOPE_RECORD_TYPES[kind]
        columns = "id"
        if kind == "entity":
            # Count only presence. Workflow preparation must not expose any
            # profile text, even when the character's name is visible.
            fields = " OR ".join(f"p.{field} IS NOT NULL" for field in VOICE_FIELDS)
            columns = (
                "id, name, kind, status, EXISTS(SELECT 1 FROM story_entity_profiles p "
                "WHERE p.project_id=entities.project_id AND p.entity_id=entities.id "
                f"AND ({fields})) AS has_voice"
            )
        order = " ORDER BY updated_at DESC, id" if kind == "entity" else ""
        rows = db.execute(
            f"SELECT {columns} FROM {table} WHERE project_id=? AND status!='archived'{order}",  # noqa: S608
            (ctx.project_id,),
        )
        counts[table] = 0
        while page := rows.fetchmany(256):
            visible = author_visible_records(ctx.store, ((kind, row["id"]) for row in page))
            for row in page:
                if not visible.get((kind, row["id"])):
                    continue
                counts[table] += 1
                if kind == "entity":
                    if row["kind"] == "character" and row["status"] == "active":
                        active += 1
                        configured += row["has_voice"]
                    bucket = preferred if row["id"] in referenced else recent
                    if len(bucket) < _ENTITY_LIMIT:
                        bucket.append({"name": row["name"], "kind": row["kind"]})
    entities = (preferred + recent)[:_ENTITY_LIMIT]
    result = {"visible_counts": counts, "entities": entities, "entities_truncated": counts["entities"] > len(entities)}
    result["voices"] = {"active": active, "configured": configured}
    return result


def prepare_workflow_materials(
    ctx: AgentToolContext, guide: Mapping[str, Any], workflow: str,
) -> dict[str, Any]:
    """Prepare model-visible evidence without mutating guidance or invoking another model."""
    from .story_creation_guidance import can_use_workflow

    snapshot = ctx.context_snapshot
    if (workflow not in {"book_creation", "book_blueprint", "material_building"}
            or not can_use_workflow(snapshot) or ctx.store.project_id != ctx.project_id
            or guide.get("project_id") != ctx.project_id
            or guide.get("instance") != snapshot["_creation_request"].get("instance")):
        raise StoryStateError("当前范围无法读取创作工作流资料。")
    include_materials = workflow == "material_building" or (
        workflow == "book_creation" and guide["phase"] != "chapter_planning"
    )
    required = {"read_blueprint"}
    if include_materials:
        required.update(_MATERIAL_READS)
    for ceiling in (ctx.allowed_tool_names, ctx.deployable_tool_names):
        if ceiling is not None and not required.issubset(ceiling):
            raise StoryStateError("当前助手缺少对应的蓝图或资料读取权限。")
    with ctx.store.transaction() as db:
        project = ctx.store.get_project(create_if_missing=False)
        if project["is_implicit"] or project["onboarding_instance"] != guide["instance"]:
            raise StoryStateError(_STALE)
        book, referenced = _book_evidence(ctx, guide)
        if db.execute(
            "SELECT 1 FROM story_blueprint_drafts WHERE project_id=? AND scope_key='book' "
            "AND origin='manual' AND status='editing' LIMIT 1",
            (ctx.project_id,),
        ).fetchone():
            book["manual_draft"] = {"status": "editing", "review_required": True}
        result = {"book": book}
        if include_materials:
            materials = result["materials"] = _materials(ctx, db, referenced)
            available = _LIMIT - _size({"fingerprint": "0" * 64})
            while materials["entities"] and _size(result) > available:
                materials["entities"].pop()
                materials["entities_truncated"] = True
    result["fingerprint"] = canonical_hash(result)
    if _size(result) > _LIMIT:
        raise StoryStateError("当前工作流资料较多，请缩小读取范围。")
    return result
