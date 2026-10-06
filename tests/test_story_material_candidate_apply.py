"""AM22：候选逐项采用、原子写入与来源/提交。

边界：① 只写作者勾的那几项（不选字段不改）；② 版本/预览指纹变了整次拒绝，不写半份；
③ 非法子集整次拒绝；④ 同一 `operation_id` 重放返回原 Story Commit，不重复应用；
⑤ 已采用/已作废的候选不得复活；⑥ 新属性建议永远不会被“采用候选”顺手写成字段。
"""

from __future__ import annotations

import pytest

from backend.story_material_candidates import (
    apply_selection,
    list_pending_candidates,
    preview_candidate,
    stage,
)
from backend.story_state_base import StoryStateError
from material_fixtures import material_notes, material_store


def _entity(store, name: str = "林默", summary: str = "旧简介"):
    return store.create_entity(kind="character", name=name, summary=summary)


def _stage(store, entity, changes, *, reason: str = "整理"):
    return stage(store, entity["id"], None, changes, reason=reason)


def _count(store, table: str) -> int:
    with store._connect() as connection:
        return int(
            connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE project_id = ?",  # noqa: S608 - 常量表名
                (store.project_id,),
            ).fetchone()[0]
        )


def test_preview_compares_before_and_after_without_writing(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = _stage(store, entity, {"summary": "候选简介", "name": "苏砚"})

    preview = preview_candidate(store, proposal["id"])

    assert preview["proposal_id"] == proposal["id"]
    assert preview["available_paths"] == ["name", "summary"]
    assert preview["selected_paths"] == ["name", "summary"]
    assert preview["applyable"] is True
    assert preview["entity_revision"] == store.get_entity(entity["id"])["revision_id"]
    assert preview["preview_hash"]

    fields = {row["path"]: row for row in preview["fields"]}
    assert fields["summary"]["before"] == "旧简介"
    assert fields["summary"]["after"] == "候选简介"
    assert fields["name"]["before"] == "林默"
    assert fields["name"]["after"] == "苏砚"

    # 预览只看不写。
    current = store.get_entity(entity["id"])
    assert current["summary"] == "旧简介"
    assert current["name"] == "林默"


def test_preview_can_select_a_subset_and_refuses_an_unknown_path(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = _stage(store, entity, {"summary": "候选简介", "name": "苏砚"})

    subset = preview_candidate(store, proposal["id"], ["summary"])
    assert subset["selected_paths"] == ["summary"]
    assert subset["preview_hash"] != preview_candidate(store, proposal["id"])["preview_hash"]

    with pytest.raises(StoryStateError) as exc:
        preview_candidate(store, proposal["id"], ["metadata"])
    assert "metadata" in str(exc.value)
    with pytest.raises(StoryStateError):
        preview_candidate(store, proposal["id"], [])
    with pytest.raises(StoryStateError):
        preview_candidate(store, "proposal_missing")


def test_apply_writes_only_the_selected_fields_and_records_a_commit(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = _stage(store, entity, {"summary": "候选简介", "name": "苏砚"})
    preview = preview_candidate(store, proposal["id"], ["summary"])

    result = apply_selection(
        store,
        proposal["id"],
        ["summary"],
        preview["entity_revision"],
        preview["preview_hash"],
        "op-apply-1",
    )

    assert result["replayed"] is False
    assert result["story_commit_id"]
    assert result["applied_paths"] == ["summary"]
    current = store.get_entity(entity["id"])
    assert current["summary"] == "候选简介"
    # 没勾的字段一个字都不动。
    assert current["name"] == "林默"
    # 作者选择的采用留下一个正常的 Story Commit。
    assert [commit["id"] for commit in store.list_commits()][:1] == [result["story_commit_id"]]
    # 原候选被标记为已采用，不能再次采用。
    assert store.get_proposal(proposal["id"])["status"] == "committed"


def test_apply_refuses_a_stale_revision_or_preview_hash(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = _stage(store, entity, {"summary": "候选简介"})
    preview = preview_candidate(store, proposal["id"])

    # 作者在预览之后又改了这条资料：版本变了，拒绝，且不覆盖作者的手改。
    store.update_entity(
        entity["id"], expected_revision_id=preview["entity_revision"], summary="作者后改的"
    )
    with pytest.raises(StoryStateError) as exc:
        apply_selection(
            store,
            proposal["id"],
            ["summary"],
            preview["entity_revision"],
            preview["preview_hash"],
            "op-stale-1",
        )
    assert "revision" in str(exc.value)
    assert store.get_entity(entity["id"])["summary"] == "作者后改的"
    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert store.list_commits() == []

    # 指纹对不上也一样拒绝。
    fresh = preview_candidate(store, proposal["id"])
    with pytest.raises(StoryStateError) as exc:
        apply_selection(
            store, proposal["id"], ["summary"], fresh["entity_revision"], "deadbeef", "op-stale-2"
        )
    assert "preview" in str(exc.value)
    assert store.get_entity(entity["id"])["summary"] == "作者后改的"
    assert store.list_commits() == []


def test_invalid_selected_value_is_refused_whole(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    # 绕过工具直接落一张载荷非法的候选（审批边界必须重新校验）。
    proposal = store.create_proposal(
        kind="material_update",
        payload={
            "entity_id": entity["id"],
            "changes": {"summary": "   "},
            "reason": "被改过的载荷",
            "expected_revision_id": store.get_entity(entity["id"])["revision_id"],
        },
        source_revision=store.get_entity(entity["id"])["revision_id"],
    )

    with pytest.raises(StoryStateError):
        preview_candidate(store, proposal["id"])
    with pytest.raises(StoryStateError):
        apply_selection(store, proposal["id"], ["summary"], None, None, "op-invalid-1")

    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert store.list_commits() == []


def test_reapplying_the_same_operation_returns_the_original_commit(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    entity = _entity(store)
    proposal = _stage(store, entity, {"summary": "候选简介"})
    preview = preview_candidate(store, proposal["id"])

    first = apply_selection(
        store, proposal["id"], ["summary"], preview["entity_revision"], preview["preview_hash"], "op-replay-1"
    )
    second = apply_selection(
        store, proposal["id"], ["summary"], preview["entity_revision"], preview["preview_hash"], "op-replay-1"
    )

    assert second["replayed"] is True
    assert second["story_commit_id"] == first["story_commit_id"]
    assert len(store.list_commits()) == 1
    assert store.get_entity(entity["id"])["revision_id"] == first["entity"]["revision_id"]
    assert notes.exists()


def test_a_committed_or_discarded_candidate_is_never_revived(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)

    for status in ("stale", "rejected", "committed"):
        proposal = _stage(store, entity, {"summary": f"候选-{status}"})
        store.set_proposal_status(proposal["id"], status)
        with pytest.raises(StoryStateError) as exc:
            apply_selection(store, proposal["id"], ["summary"], None, None, f"op-{status}")
        assert "proposal_stale" in str(exc.value)
    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert store.list_commits() == []


def test_a_candidate_marked_accepted_can_still_be_adopted(tmp_path):
    """通用审批面板只能改状态、不写资料；所以 `accepted` 的候选仍可逐项采用。"""

    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = _stage(store, entity, {"summary": "候选简介"})
    store.set_proposal_status(proposal["id"], "accepted")

    preview = preview_candidate(store, proposal["id"])
    assert preview["applyable"] is True

    result = apply_selection(
        store, proposal["id"], ["summary"], preview["entity_revision"], preview["preview_hash"], "op-acc-1"
    )

    assert result["story_commit_id"]
    assert store.get_entity(entity["id"])["summary"] == "候选简介"
    assert store.get_proposal(proposal["id"])["status"] == "committed"


def test_suggestions_are_never_registered_as_fields_by_apply(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = _stage(
        store,
        entity,
        {"summary": "候选简介", "new_attribute_suggestions": [{"name": "出身", "kind": "text"}]},
    )
    preview = preview_candidate(store, proposal["id"])

    result = apply_selection(
        store, proposal["id"], ["summary"], preview["entity_revision"], preview["preview_hash"], "op-sug-1"
    )

    assert result["pending_suggestions"] == [{"name": "出身", "kind": "text", "note": ""}]
    assert _count(store, "story_material_fields") == 0
    assert store.get_entity(entity["id"])["summary"] == "候选简介"
    # 预览里建议也只能是建议。
    assert preview["new_attribute_suggestions"] == [{"name": "出身", "kind": "text", "note": ""}]
    assert preview["available_paths"] == ["summary"]


def test_pending_candidates_are_listed_for_the_author_without_hidden_values(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store, summary="旧简介-内部")
    other = _entity(store, name="顾遥")
    proposal = _stage(store, entity, {"summary": "候选简介"})
    _stage(store, other, {"summary": "别人的候选"})

    rows = list_pending_candidates(store, entity_id=entity["id"])

    assert [row["proposal_id"] for row in rows] == [proposal["id"]]
    assert rows[0]["changed_fields"] == ["summary"]
    assert rows[0]["applyable"] is True
    assert "旧简介-内部" not in str(rows[0])
