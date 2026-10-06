"""Agent 资料变更候选（AM21）。

作者资料库这一侧的铁律在 Agent 工具上同样成立：**候选只落 pending**，等作者预览/采用。
本模块不碰 `entities`（除了作者采用那一步）、不碰字段表，也从不读扩展值；工具结果
不带 `before`/`after`/全文，隐藏值只在作者预览路径里读。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .agent_limits import serialized_size
from .story_material_operations import operation_hash, run_with_receipt
from .story_material_scope import material_model_decision
from .story_state_base import StoryStateError

CANDIDATE_KIND = "material_update"
MAX_TEXT = 12_000
MAX_SUGGESTIONS = 10
MAX_SUGGESTION_TEXT = 200
MAX_ALLOWED_SUGGESTION_KIND = 40
MAX_PAYLOAD = 100_000

ALLOWED_CHANGE_KEYS: tuple[str, ...] = ("name", "summary", "new_attribute_suggestions")
# 还能被作者采用的候选状态：`accepted` 只是“点过接受”，通用审批面板只改状态、不写资料。
ADOPTABLE_STATUSES: frozenset[str] = frozenset({"pending", "accepted"})
ALLOWED_SUGGESTION_KEYS: tuple[str, ...] = ("name", "kind", "note")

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


def bounded_changes(changes: Any) -> dict[str, Any]:
    """白名单：`name` / `summary` / `new_attribute_suggestions`；未知键**拒绝**而不是忽略。"""

    if changes is None:
        return {}
    if not isinstance(changes, Mapping):
        raise StoryStateError("material changes must be an object")
    unknown = sorted({str(key) for key in changes} - set(ALLOWED_CHANGE_KEYS))
    if unknown:
        raise StoryStateError(f"material_change_unsupported_field: {unknown[0]}")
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
    if "new_attribute_suggestions" in changes:
        bounded["new_attribute_suggestions"] = bounded_suggestions(
            changes["new_attribute_suggestions"]
        )
    return bounded


def bounded_suggestions(raw: Any) -> list[dict[str, str]]:
    """新属性建议只是**候选定义**：有界、只含名字/类型/说明，不写字段表。"""

    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise StoryStateError("new_attribute_suggestions must be a list")
    if len(raw) > MAX_SUGGESTIONS:
        raise StoryStateError("too_many_new_attribute_suggestions")
    suggestions: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise StoryStateError("new attribute suggestion must be an object")
        unknown = sorted({str(key) for key in item} - set(ALLOWED_SUGGESTION_KEYS))
        if unknown:
            raise StoryStateError(f"material_suggestion_unsupported_field: {unknown[0]}")
        name = _text(item.get("name"))
        if not name:
            raise StoryStateError("new_attribute_suggestion_requires_name")
        kind = _text(item.get("kind")) or "text"
        note = _text(item.get("note"))
        if (
            len(name) > MAX_SUGGESTION_TEXT
            or len(note) > MAX_SUGGESTION_TEXT
            or len(kind) > MAX_ALLOWED_SUGGESTION_KIND
        ):
            raise StoryStateError("new_attribute_suggestion_too_long")
        suggestions.append({"name": name, "kind": kind, "note": note})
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
    bounded = bounded_changes(changes)
    if not bounded:
        raise StoryStateError("material_change_requires_a_change")
    payload = {
        "entity_id": str(entity["id"]),
        "changes": bounded,
        "reason": _text(reason),
        # 作者预览时按这一版做 CAS：候选看到的是哪一版，采用时就写哪一版。
        "expected_revision_id": revision,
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
    bounded = bounded_changes(changes)
    if not bounded:
        raise StoryStateError("material candidate requires a change")
    expected = _text(payload.get("expected_revision_id")) or _text(
        (proposal.get("before") or {}).get("revision_id")
    )
    if not expected:
        raise StoryStateError("material candidate requires expected_revision_id")
    load_apply_target(store, entity_id)
    return {"entity_id": entity_id, "changes": bounded, "expected_revision_id": expected}


def apply_candidate(
    store: Any,
    proposal: Mapping[str, Any],
    *,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """作者采用：把候选的 `name`/`summary` 写进正典（带 revision CAS）。

    带**持久回执**：同一张候选重放（同一 `operation_id` + 同一指纹）直接回原结果，
    不会写第二遍；回执与正典写入同处一个连接，失败一起回滚。
    """

    validated = validate_candidate(store, proposal)
    changes = dict(validated["changes"])
    entity_id = str(validated["entity_id"])
    expected = str(validated["expected_revision_id"])
    write = {key: changes[key] for key in ("name", "summary") if key in changes}

    def action() -> dict[str, Any]:
        entity = (
            store.update_entity(entity_id, expected_revision_id=expected, **write)
            if write
            else load_apply_target(store, entity_id)
        )
        return {
            "entity": entity,
            "applied_suggestions": [],
            # 建议仍是建议：采用候选不会顺手建字段，作者在字段界面里逐项决定。
            "pending_suggestions": list(changes.get("new_attribute_suggestions") or []),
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
            }
        ),
        action=action,
    )
    return {"replayed": receipt["kind"] == "replayed", **dict(receipt["result"] or {})}


FIELD_LABELS: dict[str, str] = {"name": "名称", "summary": "简介"}
SELECTABLE_PATHS: tuple[str, ...] = ("name", "summary")
CANDIDATE_LIST_LIMIT = 20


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


def candidate_row(proposal: Mapping[str, Any]) -> dict[str, Any]:
    """作者侧列表行：**不读实体**，所以不可能带出隐藏值。"""

    payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
    changes = payload.get("changes") if isinstance(payload.get("changes"), Mapping) else {}
    return {
        "proposal_id": str(proposal.get("id") or ""),
        "entity_id": _text(payload.get("entity_id")),
        "kind": str(proposal.get("kind") or ""),
        "status": str(proposal.get("status") or ""),
        "source_revision": str(proposal.get("source_revision") or ""),
        "reason": _text(payload.get("reason")),
        "changed_fields": [key for key in SELECTABLE_PATHS if key in changes],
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
        rows.append(candidate_row(proposal))
        if len(rows) >= max(1, int(limit)):
            break
    return rows


def preview_candidate(
    store: Any, proposal_id: Any, selected_paths: Any = None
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
    available = [key for key in SELECTABLE_PATHS if key in changes]
    selected = clean_selection(selected_paths, available)
    resolved = {key: changes[key] for key in selected}
    entity_revision = _text(current.get("revision_id"))
    updated_at = _text(current.get("updated_at"))
    preview_hash = operation_hash(
        {
            "proposal_id": clean_id,
            "payload_hash": _text(proposal.get("payload_hash")),
            "entity_revision": entity_revision,
            "updated_at": updated_at,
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
        "preview_hash": preview_hash,
        "available_paths": available,
        "selected_paths": selected,
        "fields": [
            {
                "path": key,
                "label": FIELD_LABELS.get(key, key),
                "before": current.get(key),
                "after": changes[key],
            }
            for key in available
        ],
        "requested": {key: changes[key] for key in available},
        "new_attribute_suggestions": list(changes.get("new_attribute_suggestions") or []),
        # 建议永远只能是建议：采用候选不会顺手建字段。
        "suggestions_state": "author_only",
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
        preview = preview_candidate(store, clean_id, selected_paths)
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
        changes = {key: preview["requested"][key] for key in selected}
        expected = str(preview["entity_revision"])
        derived = store.create_proposal(
            kind=CANDIDATE_KIND,
            payload={
                "entity_id": preview["entity_id"],
                "changes": changes,
                "reason": _text((proposal.get("payload") or {}).get("reason")),
                "expected_revision_id": expected,
            },
            source_revision=expected,
            before={"revision_id": expected},
            after=changes,
            affected={"entity_id": preview["entity_id"], "changed_fields": sorted(changes)},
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
            "pending_suggestions": list(preview["new_attribute_suggestions"]),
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
    return {
        "proposal_id": str(proposal["id"]),
        "status": str(proposal.get("status") or ""),
        "source_revision": str(proposal.get("source_revision") or ""),
        "before": {"name": current.get("name"), "summary": current.get("summary")},
        "after": {
            key: changes[key]
            for key in ("name", "summary")
            if key in changes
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
