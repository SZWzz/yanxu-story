"""蓝图四表生命周期：备份往返、旧备份兼容、项目删除、Story Commit 后重新核对（B05）。"""

from __future__ import annotations

import json
import sqlite3
import zipfile

import pytest

from backend import story_blueprint_repository as repo
from backend.story_backup import (
    BackupError,
    counted_table_names,
    create_story_backup,
    restore_story_backup,
)
from backend.story_blueprint_schema import BLUEPRINT_TABLES
from backend.story_state import StoryStateStore

ZERO_COUNTS = {
    "story_blueprint_drafts": 0,
    "story_blueprint_revisions": 0,
    "story_blueprint_heads": 0,
}


def _service(store: StoryStateStore):
    return store.blueprint_service()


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


def _adopt(service, draft_id: str, scope_key: str, operation_id: str) -> dict:
    current = service.current(scope_key)
    draft = service.draft(draft_id)
    return service.adopt(
        draft_id=draft_id,
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id=operation_id,
    )


def _populate(tmp_path, project_id: str = "alpha"):
    """A project that has every blueprint shape: manual, proposal, rejected, adopted, operation."""

    store = StoryStateStore(tmp_path, project_id=project_id)
    # 真实（非隐式）项目行：删除/备份都把它当项目，而不是隐式默认项目。
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("章节正文原样。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    service = _service(store)
    scope = f"chapter:{chapter['id']}"

    manual = _save(service, scope, {"kind": "chapter", "title": "第一章", "purpose": "手工草稿"}, "op_manual_1")
    proposal = _save(service, scope, {"kind": "chapter", "purpose": "AI 提案"}, "op_ai_1")
    repo.update_draft(store, proposal["draft_id"], expected_revision=1, status="proposed")
    rejected = _save(service, scope, {"kind": "chapter", "purpose": "被拒绝的提案"}, "op_ai_2")
    repo.update_draft(store, rejected["draft_id"], expected_revision=1, status="proposed")
    service.reject(draft_id=rejected["draft_id"], expected_draft_revision=2, operation_id="op_reject_1")

    adopted = _save(
        service,
        scope,
        {"kind": "chapter", "title": "第一章", "goals": [{"id": "g1", "text": "采用的目标"}]},
        "op_manual_2",
    )
    adoption = _adopt(service, adopted["draft_id"], scope, "op_adopt_1")

    book = _save(service, "book", {"kind": "book", "premise": "全书前提"}, "op_book_1")
    book_adoption = _adopt(service, book["draft_id"], "book", "op_book_adopt_1")

    operations = [
        "op_manual_1", "op_ai_1", "op_ai_2", "op_reject_1",
        "op_manual_2", "op_adopt_1", "op_book_1", "op_book_adopt_1",
    ]
    return {
        "store": store,
        "service": service,
        "chapter": chapter,
        "scope": scope,
        "adoption": adoption,
        "book_adoption": book_adoption,
        "operations": operations,
    }


def _rows(store: StoryStateStore, scope_key: str) -> dict:
    return {
        "head": repo.get_head(store, scope_key),
        "drafts": [
            (item["id"], item["revision"], item["status"], item["origin"], item["content_hash"])
            for item in sorted(
                repo.list_drafts(store, scope_key, limit=50), key=lambda row: (row["created_at"], row["id"])
            )
        ],
        "revisions": [
            (item["id"], item["content_hash"], item["source"])
            for item in sorted(
                repo.list_revisions(store, scope_key, limit=50), key=lambda row: (row["adopted_at"], row["id"])
            )
        ],
    }


def _operations(service, operation_ids) -> dict:
    return {operation_id: service.operation(operation_id) for operation_id in operation_ids}


def test_backup_restore_round_trips_every_blueprint_row(tmp_path):
    env = _populate(tmp_path)
    store, service, scope = env["store"], env["service"], env["scope"]
    before = {
        "chapter": _rows(store, scope),
        "book": _rows(store, "book"),
        "operations": _operations(service, env["operations"]),
    }
    before["chapter"]["head"].pop("updated_at", None)

    artifact = create_story_backup(store, tmp_path, tmp_path / "backup.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))

    assert set(BLUEPRINT_TABLES) <= set(counted_table_names())
    assert set(BLUEPRINT_TABLES) <= set(manifest["counted_tables"])
    for table in BLUEPRINT_TABLES:
        assert manifest["counts"][table] > 0, table

    target = tmp_path / "restored"
    restore_story_backup(artifact, target, project_id="alpha")
    restored = StoryStateStore(target, project_id="alpha")
    restored_service = _service(restored)

    restored_chapter = _rows(restored, scope)
    restored_chapter["head"].pop("updated_at", None)
    assert restored_chapter == before["chapter"]
    assert _rows(restored, "book")["revisions"] == before["book"]["revisions"]
    assert _operations(restored_service, env["operations"]) == before["operations"]

    # 恢复后读取仍能证明「采用版本与当前规划一致」，且不需要任何模型调用。
    assert restored_service.current(scope)["alignment"] == "adopted"
    assert restored_service.current("book")["alignment"] == "adopted"
    assert restored_service.draft(env["adoption"]["adopted_from_draft_id"])["status"] == "adopted"


def test_an_older_backup_without_blueprint_tables_still_restores(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="旧章")

    # 模拟「蓝图之前」的备份：库里根本没有这四张表。
    with store._connect() as connection:
        for table in BLUEPRINT_TABLES:
            connection.execute(f"DROP TABLE IF EXISTS {table}")
    artifact = create_story_backup(store, tmp_path, tmp_path / "legacy.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert not set(BLUEPRINT_TABLES) & set(manifest["counted_tables"])

    target = tmp_path / "legacy-restored"
    restore_story_backup(artifact, target, project_id="alpha")
    restored = StoryStateStore(target, project_id="alpha")

    assert restored.get_chapter(chapter["id"])["title"] == "旧章"
    assert repo.scope_row_counts(restored, "book") == ZERO_COUNTS
    assert _service(restored).current("book")["alignment"] == "empty"


def test_deleting_a_project_removes_every_blueprint_row(tmp_path):
    env = _populate(tmp_path)
    store, scope = env["store"], env["scope"]
    # 另一个项目的数据必须原样活着。
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta.create_project(project_id="beta", name="Beta")
    beta_chapter = beta.create_chapter(note_path="章节/beta.md", title="Beta 章")
    _save(_service(beta), f"chapter:{beta_chapter['id']}", {"kind": "chapter", "purpose": "Beta"}, "op_beta_1")
    beta_before = _rows(beta, f"chapter:{beta_chapter['id']}")

    summary = store.delete_project("alpha")

    assert summary["deleted_rows"]["story_blueprint_heads"] == 2  # 章 + 全书
    for table in ("story_blueprint_drafts", "story_blueprint_revisions", "story_blueprint_operations"):
        assert summary["deleted_rows"][table] > 0, table

    assert repo.scope_row_counts(store, scope) == ZERO_COUNTS
    assert _rows(beta, f"chapter:{beta_chapter['id']}") == beta_before

    # 同名新项目零旧数据。
    fresh = StoryStateStore(tmp_path, project_id="alpha")
    assert repo.scope_row_counts(fresh, scope) == ZERO_COUNTS
    assert _service(fresh).current("book")["alignment"] == "empty"
    # 章节本身也随项目一起删掉了，同名新项目看不到任何旧章。
    assert _service(fresh).chapters()["items"] == []


def test_story_commit_restore_revalidates_the_adoption_without_rewriting_ledger(tmp_path):
    env = _populate(tmp_path)
    store, service, scope = env["store"], env["service"], env["scope"]
    before_rows = _rows(store, scope)
    commit = store.create_commit(message="采用蓝图之后")

    # 另一个入口改了目标（这正是 Story Commit 恢复会做的事），采用关系立即显式失效。
    store.update_chapter(
        env["chapter"]["id"],
        contract={"goals": [{"id": "g_changed", "text": "别处改过"}]},
    )
    changed = service.current(scope)
    assert changed["alignment"] == "external-change"
    # contract 里的指针被这次外部修改拿掉了：DTO 如实报「没有指针」，而不是拿台账冒充当前采用。
    assert changed["adopted_revision_id"] is None
    assert {item["code"] for item in changed["diagnostics"]} == {"adopted_pointer_missing"}
    assert "已采用" in changed["diagnostics"][0]["detail"]
    assert "比较" in changed["diagnostics"][0]["detail"]
    assert repo.get_head(store, scope)["current_revision_id"] == env["adoption"]["revision_id"]

    # 恢复到采用时的状态：读取重新比较 live 字段，蓝图自动重新对齐。
    commit_id = commit.get("id") or commit.get("commit", {}).get("id")
    store.restore_commit(commit_id, message="恢复")

    after_rows = _rows(store, scope)
    assert after_rows["revisions"] == before_rows["revisions"]
    assert after_rows["drafts"] == before_rows["drafts"]
    assert after_rows["head"] == before_rows["head"]

    restored = service.current(scope)
    assert restored["alignment"] == "adopted"
    assert restored["content_hash"] == env["adoption"]["content_hash"]
    # 提案/手工副本/被拒绝的提案都还在，恢复不把它们当正典回写或清掉。
    statuses = {item["status"] for item in service.drafts(scope)["items"]}
    assert {"editing", "proposed", "rejected", "adopted"} <= statuses
    assert service.operation("op_ai_1")["status"] == "applied"


def test_a_backup_that_lost_a_blueprint_table_is_refused_instead_of_published(tmp_path):
    """备份声称数过一表、实际库里没有 → 拒绝恢复，且不留下半个目标目录。"""

    env = _populate(tmp_path)
    artifact = create_story_backup(env["store"], tmp_path, tmp_path / "backup.zip")

    workdir = tmp_path / "tamper"
    workdir.mkdir()
    with zipfile.ZipFile(artifact) as source:
        source.extractall(workdir)
    connection = sqlite3.connect(workdir / "story.sqlite3")
    try:
        connection.execute("DROP TABLE story_blueprint_drafts")
        connection.commit()
    finally:
        connection.close()

    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(tampered, "w", zipfile.ZIP_DEFLATED) as target:
        for path in sorted(workdir.rglob("*")):
            if path.is_file():
                target.write(path, path.relative_to(workdir).as_posix())

    destination = tmp_path / "refused"
    with pytest.raises(BackupError):
        restore_story_backup(tampered, destination, project_id="alpha")

    assert not (destination / "story.sqlite3").exists()
    assert not destination.exists() or not any(destination.iterdir())


def test_blueprint_dtos_never_carry_provider_or_tool_payload_fields(tmp_path):
    """蓝图 DTO 只带作者规划与来源身份：provider/工具载荷字段不出现。"""

    env = _populate(tmp_path)
    service, scope = env["service"], env["scope"]

    payloads = [
        service.current(scope),
        service.current("book"),
        service.chapters(limit=5),
        service.drafts(scope, limit=5),
        service.history(scope, limit=5),
        service.draft(env["adoption"]["adopted_from_draft_id"]),
        service.revision(env["adoption"]["revision_id"]),
        service.operation("op_adopt_1"),
    ]
    blob = json.dumps(payloads, ensure_ascii=False, sort_keys=True)
    for forbidden in ("provider", "api_key", "tool_call", "authorization_mode", "headers", "base_url"):
        assert forbidden not in blob, forbidden
