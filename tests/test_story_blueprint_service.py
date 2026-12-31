"""蓝图服务读取面：虚拟全书、live 章节映射、目录分页、只读性与项目隔离（B03）。"""

from __future__ import annotations

import hashlib

import pytest

from backend import story_blueprint_repository as repo
from backend.story_blueprint_rules import (
    BlueprintCursorStale,
    BlueprintValidationError,
    blueprint_content_hash,
    chapter_blueprint_projection,
    empty_book_content,
)
from backend.story_blueprint_service import BlueprintNotFound
from backend.story_state import StoryStateStore
from backend.document_service import DocumentService


def db_snapshot(store: StoryStateStore) -> dict[str, object]:
    digest = hashlib.sha256(store.db_path.read_bytes()).hexdigest() if store.db_path.is_file() else ""
    with store._connect() as connection:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        counts = {
            name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            for name in tables
        }
    return {"file": digest, "counts": counts}


def test_directory_hides_trashed_chapter_and_restore_preserves_identity_and_blueprint(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    other = StoryStateStore(tmp_path, project_id="beta")
    notes = tmp_path / "alpha"
    notes.mkdir()
    (notes / "1.md").write_text("作者正文", encoding="utf-8")
    documents = DocumentService(store=store, notes_root=notes)
    chapter = store.create_chapter(note_path="1.md", title="第一章", contract={"blueprint": {"purpose": "守住灯塔"}})
    other_chapter = other.create_chapter(note_path="1.md", title="另一项目的章")
    missing = store.create_chapter(note_path="external-missing.md", title="外部缺失仍可核对")
    blueprint = store.blueprint_service().current(f"chapter:{chapter['id']}")
    before = store.get_chapter(chapter["id"])
    first_page = store.blueprint_service().chapters(limit=1)

    documents.trash("1.md", operation_id="delete-one")

    assert [row["chapter_id"] for row in store.blueprint_service().chapters()["items"]] == [missing["id"]]
    assert store.get_chapter(chapter["id"]) == before
    assert store.blueprint_service().current(f"chapter:{chapter['id']}") == blueprint
    assert other.blueprint_service().chapters()["items"][0]["chapter_id"] == other_chapter["id"]
    with pytest.raises(BlueprintCursorStale):
        store.blueprint_service().chapters(limit=1, cursor=first_page["next_cursor"])

    documents.restore("delete-one", operation_id="restore-one")
    assert store.blueprint_service().chapters()["items"][0]["chapter_id"] == chapter["id"]


    assert (notes / "1.md").read_text(encoding="utf-8") == "作者正文"
    assert store.blueprint_service().current(f"chapter:{chapter['id']}") == blueprint

    # 同路径创建了新的 live 文稿，旧回收项不能继续把它藏起来。
    documents.trash("1.md", operation_id="delete-again")
    (notes / "1.md").write_text("新正文", encoding="utf-8")
    documents.register_existing()
    assert store.blueprint_service().chapters()["items"][0]["chapter_id"] == chapter["id"]


def test_directory_trash_check_does_not_initialize_document_registry(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_chapter(note_path="1.md", title="第一章")
    before = db_snapshot(store)
    assert len(store.blueprint_service().chapters()["items"]) == 1
    assert db_snapshot(store) == before
    assert "documents" not in before["counts"]


def test_outline_aggregates_chapter_purpose_and_beats_without_mutating(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    (tmp_path / "1.md").write_text("第一章正文", encoding="utf-8")
    (tmp_path / "2.md").write_text("第二章正文", encoding="utf-8")
    first = store.create_chapter(note_path="1.md", title="第一章")
    second = store.create_chapter(note_path="2.md", title="第二章")
    service = store.blueprint_service()
    scope_key = f"chapter:{first['id']}"
    current = service.current(scope_key)
    draft = service.save_draft(
        scope_key=scope_key,
        content={
            "kind": "chapter",
            "title": "第一章",
            "purpose": "让主角第一次看见灯塔",
            "goals": [],
            "direction": "",
            "outline": [
                {"id": "beat-1", "text": "雾里先听见钟声"},
                {"id": "beat-2", "text": "灯火才亮"},
            ],
            "conflict_and_emotion": "",
            "author_notes": "",
            "references": [],
            "thread_plans": [],
        },
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_outline_save",
    )
    service.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_outline_adopt",
    )

    before = db_snapshot(store)
    page = service.outline()

    assert [item["chapter_id"] for item in page["items"]] == [first["id"], second["id"]]
    adopted = page["items"][0]
    assert adopted["alignment"] == "adopted"
    assert adopted["purpose"] == "让主角第一次看见灯塔"
    assert [beat["text"] for beat in adopted["outline"]] == ["雾里先听见钟声", "灯火才亮"]
    assert page["items"][1]["alignment"] == "empty"
    assert page["items"][1]["outline"] == []
    assert db_snapshot(store) == before

    first_page = service.outline(limit=1)
    assert first_page["has_more"] is True
    second_page = service.outline(limit=1, cursor=first_page["next_cursor"])
    assert [item["chapter_id"] for item in second_page["items"]] == [second["id"]]


def test_book_read_is_virtual_and_never_mutates(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = store.blueprint_service()
    before = db_snapshot(store)

    first = service.current("book")

    assert first["alignment"] == "empty"
    assert first["adopted_revision_id"] is None
    assert first["content"] == empty_book_content()
    assert first["content_hash"] == blueprint_content_hash(empty_book_content())
    assert first["target_ref"]["scope_key"] == "book"
    assert service.current("book") == first

    assert db_snapshot(store) == before
    assert repo.scope_row_counts(store, "book")["story_blueprint_heads"] == 0


def test_chapter_current_composes_live_fields_and_marks_a_legacy_chapter(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        note_path="章节/1.md",
        title="第一章",
        contract={"goals": [{"id": "goal-1", "text": "目标一"}]},
    )

    current = store.blueprint_service().current(f"chapter:{chapter['id']}")

    assert current["scope"] == {"kind": "chapter", "chapter_id": chapter["id"]}
    assert current["alignment"] == "legacy"
    assert current["adopted_revision_id"] is None
    assert [goal["id"] for goal in current["content"]["goals"]] == ["goal-1"]
    assert current["chapter_revision_id"] == chapter["current_revision_id"]
    assert current["chapter_updated_at"] == chapter["updated_at"]


def test_chapter_alignment_is_adopted_only_while_the_ledger_matches_the_live_chapter(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    content, _ = chapter_blueprint_projection(chapter)
    repo.insert_revision(
        store,
        revision_id="rev_1",
        scope_key=f"chapter:{chapter['id']}",
        content=content,
        content_hash=blueprint_content_hash(content),
        parent_revision_id=None,
        draft_id=None,
        source=None,
    )
    store.update_chapter(chapter["id"], contract={"blueprint": {"adopted_revision_id": "rev_1"}})

    adopted = store.blueprint_service().current(f"chapter:{chapter['id']}")
    assert adopted["alignment"] == "adopted"
    assert adopted["adopted_revision_id"] == "rev_1"

    # 另一个入口改了目标：仍以 live 字段为准，但采用关系立刻显式失效。
    store.update_chapter(
        chapter["id"],
        contract={
            "goals": [{"id": "g1", "text": "目标"}],
            "blueprint": {"adopted_revision_id": "rev_1"},
        },
    )

    changed = store.blueprint_service().current(f"chapter:{chapter['id']}")
    assert changed["alignment"] == "external-change"
    assert [goal["id"] for goal in changed["content"]["goals"]] == ["g1"]


def test_missing_chapter_scope_is_not_found_instead_of_empty(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")

    with pytest.raises(BlueprintNotFound):
        store.blueprint_service().current("chapter:chapter_missing")


def test_chapter_directory_delegates_order_and_rejects_a_stale_cursor(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_chapter(note_path="章节/2.md", title="第二章")
    store.create_chapter(note_path="章节/10.md", title="第十章")
    service = store.blueprint_service()

    expected_order = [row["id"] for row in store.chapter_sequence()]
    page = service.chapters(limit=1)

    assert page["has_more"] is True
    assert [item["chapter_id"] for item in page["items"]] == [expected_order[0]]
    assert page["items"][0]["scope_key"].startswith("chapter:")
    assert page["items"][0]["alignment"] == "empty"
    assert page["items"][0]["note_path"] == store.get_chapter(expected_order[0])["note_path"]
    assert page["next_cursor"]

    # 列表在游标之后变了：翻页必须显式 409，而不是跳过或重复一行。
    store.create_chapter(note_path="章节/3.md", title="第三章")
    with pytest.raises(BlueprintCursorStale):
        service.chapters(limit=1, cursor=page["next_cursor"])


def test_directory_paging_walks_the_whole_list_without_repeats(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    for index in range(5):
        store.create_chapter(note_path=f"章节/{index:02d}.md", title=f"第{index}章")
    service = store.blueprint_service()

    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = service.chapters(limit=2, cursor=cursor)
        seen.extend(item["chapter_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break

    assert len(seen) == 5
    assert len(set(seen)) == 5


def test_reads_do_not_cross_projects(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    chapter = alpha.create_chapter(note_path="章节/1.md", title="第一章")
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta.create_chapter(note_path="章节/1.md", title="Beta 第一章")

    with pytest.raises(BlueprintNotFound):
        beta.blueprint_service().current(f"chapter:{chapter['id']}")

    titles = [item["title"] for item in beta.blueprint_service().chapters()["items"]]
    assert titles == ["Beta 第一章"]


def test_draft_and_history_reads_are_summaries_with_detail_on_demand(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    repo.insert_draft(
        store,
        draft_id="draft_1",
        scope_key="book",
        revision=1,
        origin="manual",
        status="editing",
        content={"kind": "book", "premise": "草稿前提"},
        content_hash="h1",
        base_content_hash=blueprint_content_hash(empty_book_content()),
        base_adopted_revision_id=None,
        base_book_revision_id=None,
    )
    repo.insert_revision(
        store,
        revision_id="rev_1",
        scope_key="book",
        content={"kind": "book", "premise": "采用前提"},
        content_hash="h1",
        parent_revision_id=None,
        draft_id="draft_1",
        source={"kind": "manual"},
    )
    service = store.blueprint_service()

    drafts = service.drafts("book", limit=10)
    assert [item["id"] for item in drafts["items"]] == ["draft_1"]
    assert "content" not in drafts["items"][0]
    assert drafts["items"][0]["freshness"] == {"state": "fresh", "reason": ""}
    assert service.draft("draft_1")["content"]["premise"] == "草稿前提"

    history = service.history("book", limit=10)
    assert [item["id"] for item in history["items"]] == ["rev_1"]
    assert "content" not in history["items"][0]
    assert service.revision("rev_1")["content"]["premise"] == "采用前提"

    with pytest.raises(BlueprintNotFound):
        service.draft("missing")
    with pytest.raises(BlueprintNotFound):
        service.revision("missing")
    with pytest.raises(BlueprintValidationError):
        service.drafts("not-a-scope")


def test_every_read_path_is_side_effect_free(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    repo.insert_draft(
        store,
        draft_id="draft_1",
        scope_key=f"chapter:{chapter['id']}",
        revision=1,
        origin="manual",
        status="editing",
        content={"kind": "chapter"},
        content_hash="h1",
        base_content_hash="",
        base_adopted_revision_id=None,
        base_book_revision_id=None,
    )
    repo.insert_revision(
        store,
        revision_id="rev_1",
        scope_key="book",
        content={"kind": "book"},
        content_hash="h1",
        parent_revision_id=None,
        draft_id=None,
        source=None,
    )
    service = store.blueprint_service()
    before = db_snapshot(store)

    service.current("book")
    service.current(f"chapter:{chapter['id']}")
    service.chapters(limit=20)
    service.drafts(f"chapter:{chapter['id']}")
    service.draft("draft_1")
    service.history("book")
    service.revision("rev_1")

    assert db_snapshot(store) == before
