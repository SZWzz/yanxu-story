"""蓝图幂等与操作核对：同 operation 原回执、异参 409、只读核对（B04）。"""

from __future__ import annotations

import pytest

from backend.story_blueprint_service import BlueprintConflict, BlueprintValidationError
from backend.story_state import StoryStateStore


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter['id']}"
    return store, service, scope_key, chapter


def _content(text: str = "目标一") -> dict:
    return {"kind": "chapter", "title": "第一章", "goals": [{"id": "g1", "text": text}]}


def _save(service, scope_key: str, content: dict, operation_id: str, **overrides) -> dict:
    current = service.current(scope_key)
    args = {
        "scope_key": scope_key,
        "content": content,
        "base_content_hash": current["content_hash"],
        "base_adopted_revision_id": current["adopted_revision_id"],
        "base_book_revision_id": None,
        "operation_id": operation_id,
    }
    args.update(overrides)
    return service.save_draft(**args)


def test_saving_the_same_operation_twice_returns_the_original_receipt(tmp_path):
    _store, service, scope_key, _chapter = _env(tmp_path)
    args = {
        "scope_key": scope_key,
        "content": _content(),
        "base_content_hash": service.current(scope_key)["content_hash"],
        "base_adopted_revision_id": None,
        "base_book_revision_id": None,
        "operation_id": "op_save_1",
    }

    first = service.save_draft(**args)
    second = service.save_draft(**args)

    assert second == first
    # 只有一份草稿，且 revision 没有被重放推高。
    assert [item["id"] for item in service.drafts(scope_key)["items"]] == [first["draft_id"]]
    assert service.draft(first["draft_id"])["revision"] == first["revision"]


def test_one_operation_id_cannot_be_reused_for_different_input(tmp_path):
    _store, service, scope_key, _chapter = _env(tmp_path)
    _save(service, scope_key, _content("目标一"), "op_save_1")

    with pytest.raises(BlueprintConflict) as conflict:
        _save(service, scope_key, _content("完全不同的目标"), "op_save_1")

    assert conflict.value.code == "operation_conflict"
    assert "核对" in conflict.value.message
    assert "操作号" not in conflict.value.message


def test_editing_a_draft_requires_the_revision_it_read(tmp_path):
    _store, service, scope_key, _chapter = _env(tmp_path)
    saved = _save(service, scope_key, _content(), "op_save_1")
    current = service.current(scope_key)
    base = {
        "scope_key": scope_key,
        "content": _content("改过的目标"),
        "base_content_hash": current["content_hash"],
        "base_adopted_revision_id": current["adopted_revision_id"],
        "base_book_revision_id": None,
        "draft_id": saved["draft_id"],
    }

    with pytest.raises(BlueprintValidationError) as missing:
        service.save_draft(**base, operation_id="op_missing_revision")
    assert missing.value.code == "revision_required"
    assert "蓝图草稿的版本" in missing.value.message
    assert "expected_draft_revision" not in missing.value.message

    updated = service.save_draft(**base, expected_draft_revision=1, operation_id="op_save_2")
    assert updated["revision"] == 2
    assert service.draft(saved["draft_id"])["content"]["goals"][0]["text"] == "改过的目标"

    with pytest.raises(BlueprintConflict) as conflict:
        service.save_draft(**base, expected_draft_revision=1, operation_id="op_save_3")
    assert conflict.value.code == "draft_conflict"


def test_saving_against_a_moved_blueprint_is_refused(tmp_path):
    _store, service, scope_key, chapter = _env(tmp_path)
    stale_base = service.current(scope_key)["content_hash"]
    _store.update_chapter(chapter["id"], contract={"goals": [{"id": "g9", "text": "别处改过"}]})

    with pytest.raises(BlueprintConflict) as conflict:
        _save(
            service,
            scope_key,
            _content("新目标"),
            "op_save_1",
            base_content_hash=stale_base,
        )
    assert conflict.value.code == "blueprint_stale"


def test_operation_lookup_is_read_only_and_reports_absent_then_applied(tmp_path):
    _store, service, scope_key, _chapter = _env(tmp_path)
    before = service.operation("op_missing")

    assert before["status"] == "absent"
    assert "receipt" not in before

    saved = _save(service, scope_key, _content(), "op_save_1")
    applied = service.operation("op_save_1")

    assert applied["status"] == "applied"
    assert applied["kind"] == "save_draft"
    assert applied["receipt"]["draft_id"] == saved["draft_id"]
    assert applied["input_fingerprint"] == service.operation("op_save_1")["input_fingerprint"]
    # 核对不写入：再查一次仍是同一份，且不产生新草稿。
    assert len(service.drafts(scope_key)["items"]) == 1


def test_adopt_replay_does_not_add_a_second_revision(tmp_path):
    _store, service, scope_key, _chapter = _env(tmp_path)
    saved = _save(service, scope_key, _content(), "op_save_1")
    current = service.current(scope_key)
    args = {
        "draft_id": saved["draft_id"],
        "expected_draft_revision": 1,
        "expected_current_hash": current["content_hash"],
        "expected_adopted_revision_id": None,
        "operation_id": "op_adopt_1",
    }

    first = service.adopt(**args)
    second = service.adopt(**args)

    assert second == first
    assert len(service.history(scope_key)["items"]) == 1
    assert service.operation("op_adopt_1")["receipt"] == first


def test_no_operation_id_is_refused_rather_than_written_unidempotently(tmp_path):
    _store, service, scope_key, _chapter = _env(tmp_path)

    with pytest.raises(Exception) as refused:
        _save(service, scope_key, _content(), "")

    assert getattr(refused.value, "code", None) == "operation_required"
    assert service.drafts(scope_key)["items"] == []
