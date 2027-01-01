"""Permission-gated staged proposal creation for author group chats.

Group chat agents NEVER write directly to live story records, chapters, or
blueprints. Members explicitly granted ``propose_story_changes`` or
``propose_blueprint_changes`` may stage reviewable pending proposals into the
existing Version Management queue so the author explicitly reviews and adopts
every change.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .story_state_base import ENTITY_KINDS, THREAD_STATUSES

PROPOSE_STORY_TOOL = "propose_story_changes"
PROPOSE_BLUEPRINT_TOOL = "propose_blueprint_changes"


def allowed_group_effects(tools: Sequence[str], limits: Sequence[str]) -> list[str]:
    """Apply the same author ceiling to the JSON and harness proposal paths."""
    denied = set()
    if "no_write" in limits:
        denied.add("blackboard_post")
    if "no_write" in limits or "no_candidate" in limits:
        denied.update((PROPOSE_STORY_TOOL, PROPOSE_BLUEPRINT_TOOL))
    if "no_material_write" in limits:
        denied.add(PROPOSE_STORY_TOOL)
    if "no_blueprint_write" in limits:
        denied.add(PROPOSE_BLUEPRINT_TOOL)
    return [tool for tool in tools if tool not in denied]


PROPOSAL_TOOLS: tuple[str, ...] = (PROPOSE_STORY_TOOL, PROPOSE_BLUEPRINT_TOOL)
MAX_PROPOSALS_PER_TURN = 5

_STORY_PROPOSAL_TYPES = {"entity_create", "entity_update", "thread_create"}
_BLUEPRINT_PROPOSAL_TYPES = {"blueprint_proposal"}


def _source_revision(story_store: Any, chapter_id: str) -> str:
    if chapter_id:
        try:
            chapter = story_store.get_chapter(chapter_id)
            if isinstance(chapter, Mapping) and chapter.get("current_revision_id"):
                return str(chapter["current_revision_id"])
        except Exception:
            pass
    return "group-chat"


def _stage_story_item(
    story_store: Any,
    item: Mapping[str, Any],
    *,
    item_type: str,
    actor: str,
    operation_id: str,
    chapter_id: str,
) -> dict[str, Any]:
    source_rev = _source_revision(story_store, chapter_id)
    commit_message = str(item.get("commit_message") or "").strip()[:240]

    if item_type == "entity_create":
        kind = str(item.get("kind") or "").strip().lower()
        name = str(item.get("name") or "").strip()
        if not name:
            raise ValueError("entity_create 缺少 name")
        if kind not in ENTITY_KINDS:
            raise ValueError(f"不支持的实体类型：{kind or '空'}")
        aliases_raw = item.get("aliases")
        aliases = (
            [str(a).strip() for a in aliases_raw if str(a).strip()]
            if isinstance(aliases_raw, list)
            else []
        )
        status = str(item.get("status") or "active").strip().lower()
        if status not in {"active", "archived", "stale"}:
            status = "active"
        entity = {
            "kind": kind,
            "name": name,
            "summary": str(item.get("summary") or "").strip(),
            "aliases": aliases,
            "status": status,
            "metadata": dict(item.get("metadata") or {}) if isinstance(item.get("metadata"), Mapping) else {},
        }
        proposal = story_store.create_proposal(
            kind="entity_create",
            payload={"action": "create", "entity": entity},
            source_revision=source_rev,
            after=entity,
            affected={"entity_kind": kind, "entity_name": name},
            commit_message=commit_message or f"群聊提案：新增 {kind}「{name}」",
            actor=actor,
            operation_id=operation_id,
            idempotency_key=operation_id,
        )
        return {
            "type": item_type,
            "target": "proposals",
            "status": "staged",
            "proposal_id": str(proposal["id"]),
            "label": f"新增 {kind}「{name}」",
        }

    if item_type == "entity_update":
        entity_id = str(item.get("entity_id") or "").strip()
        if not entity_id:
            raise ValueError("entity_update 缺少 entity_id")
        current = story_store.get_entity(entity_id)
        if not isinstance(current, Mapping):
            raise ValueError(f"找不到实体：{entity_id}")
        changes: dict[str, Any] = {}
        if item.get("kind") is not None:
            k = str(item.get("kind")).strip().lower()
            if k not in ENTITY_KINDS:
                raise ValueError(f"不支持的实体类型：{k}")
            changes["kind"] = k
        if item.get("name") is not None and str(item.get("name")).strip():
            changes["name"] = str(item.get("name")).strip()
        if item.get("summary") is not None:
            changes["summary"] = str(item.get("summary")).strip()
        if isinstance(item.get("aliases"), list):
            changes["aliases"] = [str(a).strip() for a in item["aliases"] if str(a).strip()]
        if item.get("status") is not None:
            st = str(item.get("status")).strip().lower()
            if st not in {"active", "archived", "stale"}:
                raise ValueError(f"不支持的实体状态：{st}")
            changes["status"] = st
        if isinstance(item.get("metadata"), Mapping):
            changes["metadata"] = dict(item["metadata"])
        if not changes:
            raise ValueError("entity_update 至少需要一项变更字段")
        proposal = story_store.create_proposal(
            kind="entity_update",
            payload={
                "action": "update",
                "entity_id": entity_id,
                "changes": changes,
                "expected_revision_id": current.get("revision_id"),
                "expected_updated_at": current.get("updated_at"),
            },
            source_revision=source_rev,
            before=dict(current),
            after=changes,
            affected={"entity_id": entity_id, "entity_name": str(current.get("name") or entity_id)},
            commit_message=commit_message or f"群聊提案：更新「{current.get('name') or entity_id}」",
            actor=actor,
            operation_id=operation_id,
            idempotency_key=operation_id,
        )
        return {
            "type": item_type,
            "target": "proposals",
            "status": "staged",
            "proposal_id": str(proposal["id"]),
            "label": f"更新「{current.get('name') or entity_id}」",
        }

    # thread_create
    title = str(item.get("title") or "").strip()
    if not title:
        raise ValueError("thread_create 缺少 title")
    status = str(item.get("status") or "open").strip().lower()
    if status not in THREAD_STATUSES:
        status = "open"
    values: dict[str, Any] = {
        "title": title,
        "summary": str(item.get("summary") or "").strip(),
        "status": status,
        "entity_ids": list(item.get("entity_ids") or ()) if isinstance(item.get("entity_ids"), list) else [],
        "chapter_ids": list(item.get("chapter_ids") or ()) if isinstance(item.get("chapter_ids"), list) else [],
        "payoff_min_chapter": item.get("payoff_min_chapter"),
        "payoff_max_chapter": item.get("payoff_max_chapter"),
        "payoff_priority": str(item.get("payoff_priority") or "normal"),
        "thread_kind": str(item.get("thread_kind") or "plot"),
    }
    proposal = story_store.create_proposal(
        kind="thread_create",
        payload={"action": "create", "thread_id": None, "changes": values},
        source_revision=source_rev,
        after=values,
        affected={"title": title, "chapter_ids": values["chapter_ids"], "entity_ids": values["entity_ids"]},
        commit_message=commit_message or f"群聊提案：新增故事线「{title}」",
        actor=actor,
        operation_id=operation_id,
        idempotency_key=operation_id,
    )
    return {
        "type": item_type,
        "target": "proposals",
        "status": "staged",
        "proposal_id": str(proposal["id"]),
        "label": f"新增故事线「{title}」",
    }


def _stage_blueprint_item(
    story_store: Any,
    item: Mapping[str, Any],
    *,
    group_id: str,
    run_id: str,
    actor_id: str,
    actor_name: str,
    operation_id: str,
) -> dict[str, Any]:
    scope_key = str(item.get("scope_key") or "book").strip() or "book"
    content = item.get("content")
    if not isinstance(content, Mapping) or not content:
        raise ValueError("blueprint_proposal 需要非空 content 对象")
    service = story_store.blueprint_service()
    current = service.current(scope_key)
    target_ref = current.get("target_ref")
    if isinstance(target_ref, Mapping):
        target_snapshot = dict(target_ref)
    else:
        target_snapshot = {
            "scope_key": scope_key,
            "current_content_hash": current.get("content_hash"),
            "adopted_revision_id": current.get("adopted_revision_id"),
            "book_revision_id": current.get("book_revision_id"),
        }
    staged = service.stage_proposal(
        target_snapshot=target_snapshot,
        content=dict(content),
        source={
            "kind": "group_chat",
            "id": f"{group_id}:{run_id}:{actor_id}",
            "label": f"群聊成员 {actor_name}",
        },
        operation_id=operation_id,
    )
    proposal = staged.get("proposal") if isinstance(staged.get("proposal"), Mapping) else {}
    draft_id = str(proposal.get("id") or staged.get("draft_id") or staged.get("id") or "")
    label = "全书蓝图提案" if scope_key == "book" else f"蓝图提案（{scope_key}）"
    return {
        "type": "blueprint_proposal",
        "target": "blueprint",
        "status": "staged",
        "proposal_id": draft_id,
        "label": label,
    }


def stage_group_chat_proposals(
    *,
    project_id: str,
    group_id: str,
    run_id: str,
    round_index: int,
    actor_id: str,
    actor_name: str,
    effective_tools: Sequence[str],
    story_store: Any,
    raw_proposals: Any,
    chapter_id: str = "",
) -> list[dict[str, Any]]:
    """Validate and stage up to MAX_PROPOSALS_PER_TURN pending proposals for author review."""
    if not isinstance(raw_proposals, (list, tuple)) or not raw_proposals:
        return []
    tool_set = {str(t).strip() for t in effective_tools if str(t).strip()}
    results: list[dict[str, Any]] = []
    actor_tag = f"group_chat:{actor_id}"
    for idx, raw in enumerate(raw_proposals[:MAX_PROPOSALS_PER_TURN]):
        if not isinstance(raw, Mapping):
            results.append({"type": "unknown", "status": "failed", "label": "格式无效", "reason": "提案项必须是对象"})
            continue
        item_type = str(raw.get("type") or raw.get("kind_action") or "").strip().lower()
        op_id = f"group_chat:{project_id}:{group_id}:{run_id}:{round_index}:{actor_id}:{idx}"
        if item_type in _STORY_PROPOSAL_TYPES:
            if PROPOSE_STORY_TOOL not in tool_set:
                results.append({
                    "type": item_type,
                    "target": "proposals",
                    "status": "denied",
                    "label": str(raw.get("name") or raw.get("title") or item_type),
                    "reason": "未授权「提交故事资料待审提案」权限",
                })
                continue
            try:
                results.append(
                    _stage_story_item(
                        story_store,
                        raw,
                        item_type=item_type,
                        actor=actor_tag,
                        operation_id=op_id,
                        chapter_id=chapter_id,
                    )
                )
            except Exception as exc:
                results.append({
                    "type": item_type,
                    "target": "proposals",
                    "status": "failed",
                    "label": str(raw.get("name") or raw.get("title") or item_type),
                    "reason": str(exc) or type(exc).__name__,
                })
            continue
        if item_type in _BLUEPRINT_PROPOSAL_TYPES:
            if PROPOSE_BLUEPRINT_TOOL not in tool_set:
                results.append({
                    "type": item_type,
                    "target": "blueprint",
                    "status": "denied",
                    "label": str(raw.get("scope_key") or "book"),
                    "reason": "未授权「提交蓝图待审提案」权限",
                })
                continue
            try:
                results.append(
                    _stage_blueprint_item(
                        story_store,
                        raw,
                        group_id=group_id,
                        run_id=run_id,
                        actor_id=actor_id,
                        actor_name=actor_name,
                        operation_id=op_id,
                    )
                )
            except Exception as exc:
                results.append({
                    "type": item_type,
                    "target": "blueprint",
                    "status": "failed",
                    "label": str(raw.get("scope_key") or "book"),
                    "reason": str(exc) or type(exc).__name__,
                })
            continue
        results.append({
            "type": item_type or "unknown",
            "status": "failed",
            "label": item_type or "未知提案",
            "reason": f"不支持的提案类型：{item_type or '空'}",
        })
    return results
