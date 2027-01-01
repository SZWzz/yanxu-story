"""Document workspace: T06 identity/fingerprints and T07 conditional writes.

Identity is the record; the path is only where it currently lives. These tests
pin the guarantees main plan §5.1 makes to the author: registration never moves
their files, identity survives restart, projects never share an identity for the
same path, and an external rename is *not* silently merged into another document.
"""

import hashlib
import json
import os
import sqlite3
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from path_links import directory_link, linked_file
from backend.document_service import DocumentService
from backend.story_state import StoryStateStore, StoryStateError


def make_service(vault_root, project_id, notes_root=None):
    store = StoryStateStore(vault_root, project_id=project_id)
    root = notes_root if notes_root is not None else vault_root / project_id
    root.mkdir(parents=True, exist_ok=True)
    return DocumentService(store=store, notes_root=root), root


def write(root, relative, content="# 标题\n"):
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    # newline=""：夹具要写出**产品自己会写出的那些字节**。默认的文本模式在 Windows 上把每个
    # `\n` 翻成 `\r\n`，于是指纹、大小、版本探测全跟上文对不上（本轮 Windows 那 6 条同族红）。
    target.write_text(content, encoding="utf-8", newline="")
    return target


# ── registration is additive and idempotent ────────────────────────────────
def test_register_existing_creates_one_identity_per_markdown_file(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "章节/第一章.md", "# 第一章\n")
    write(root, "资料/人物设定.md", "# 人物\n")
    write(root, "notes.txt", "not markdown")

    summary = service.register_existing()

    assert summary["registered"] == 2
    # Compared as a set: ordering CJK paths needs a collation decision the product
    # has not made yet, and this test is about which files got an identity.
    assert {document["path"] for document in service.list_documents()} == {
        "章节/第一章.md",
        "资料/人物设定.md",
    }


def test_search_documents_filters_project_paths_and_obeys_its_result_limit(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "资料/人物设定.md", "# 人物\n")
    write(root, "资料/潮汐规则.md", "# 潮汐\n")
    write(root, "章节/第一章.md", "# 第一章\n")
    service.register_existing()

    rows = service.search_documents("资料", limit=1)
    absent = service.search_documents("不存在", limit=3)

    assert len(rows) == 1
    assert rows[0]["path"].startswith("资料/")
    assert absent == []


def test_repeated_registration_never_creates_a_second_identity(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "章节/第一章.md", "# 第一章\n")

    first = service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    second = service.register_existing()
    third = service.register_existing()

    assert first["registered"] == 1
    assert second["registered"] == 0
    assert third["registered"] == 0
    assert [document["document_id"] for document in service.list_documents()] == [document_id]


def test_registration_does_not_move_or_rewrite_any_file(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    target = write(root, "章节/第一章.md", "# 第一章\n原文\n")
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    tree_before = sorted(str(p.relative_to(root)) for p in root.rglob("*"))

    service.register_existing()
    service.register_existing()

    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == tree_before


def test_identity_survives_a_reopened_store(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "章节/第一章.md", "# 第一章\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    reopened = make_service(tmp_path, "alpha")[0]
    reopened.register_existing()

    assert reopened.get(document_id)["path"] == "章节/第一章.md"


# ── project isolation ──────────────────────────────────────────────────────
def test_same_path_in_two_projects_yields_two_identities(tmp_path):
    alpha, alpha_root = make_service(tmp_path, "alpha")
    beta, beta_root = make_service(tmp_path, "beta")
    write(alpha_root, "章节/第一章.md", "# A\n")
    write(beta_root, "章节/第一章.md", "# B\n")
    alpha.register_existing()
    beta.register_existing()

    alpha_id = alpha.list_documents()[0]["document_id"]
    beta_id = beta.list_documents()[0]["document_id"]

    assert alpha_id != beta_id
    assert alpha.get(alpha_id)["path"] == "章节/第一章.md"
    assert beta.get(alpha_id) is None


def test_resolve_path_is_scoped_to_the_owning_project(tmp_path):
    alpha, alpha_root = make_service(tmp_path, "alpha")
    beta, _ = make_service(tmp_path, "beta")
    write(alpha_root, "章节/第一章.md", "# A\n")
    alpha.register_existing()

    assert alpha.resolve_path("章节/第一章.md") is not None
    assert beta.resolve_path("章节/第一章.md") is None


# ── fingerprints ──────────────────────────────────────────────────────────
def test_fingerprint_is_stable_for_identical_bytes_and_changes_on_edit(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "# 同一内容\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    first = service.current_fingerprint(document_id)
    assert first == service.current_fingerprint(document_id)

    (root / "a.md").write_text("# 同一内容\n改了一个字\n", encoding="utf-8")
    assert service.current_fingerprint(document_id) != first


def test_fingerprint_is_accepted_by_the_existing_tag_write_guard(tmp_path):
    """The document facade and the only existing optimistic-concurrency guard must
    agree, or T07 would add a second, incompatible notion of "unchanged".

    `story_knowledge._content_fingerprint` and `story_documents.content_fingerprint`
    are two separate sha256 implementations, so this is checked behaviourally
    through a real tag write rather than by comparing the two functions.
    """
    from backend.story_knowledge import update_note_tags

    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "---\ntags: []\n---\n\n# 第一章\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    result = update_note_tags(
        root,
        "a.md",
        add=["定稿"],
        expected_fingerprint=service.current_fingerprint(document_id),
        document_service=service,
        operation_id="tag-write-1",
    )
    assert result["changed"] is True

    # The fingerprint the facade reports now matches the file the guard just wrote.
    assert service.current_fingerprint(document_id) == result["content_fingerprint"]

    with pytest.raises(StoryStateError, match="fingerprint conflict"):
        update_note_tags(
            root,
            "a.md",
            add=["再改"],
            expected_fingerprint="stale-value",
            document_service=service,
            operation_id="tag-write-stale",
        )


def test_note_tag_operation_replays_its_recorded_result_before_stale_fingerprint_check(tmp_path):
    from backend.story_knowledge import update_note_tags

    service, root = make_service(tmp_path, "tag-replay")
    write(root, "a.md", "---\ntags: []\n---\n\n# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    fingerprint = service.current_fingerprint(document_id)

    first = update_note_tags(
        root,
        "a.md",
        add=["定稿"],
        expected_fingerprint=fingerprint,
        document_service=service,
        operation_id="tag-replay-1",
    )
    replay = update_note_tags(
        root,
        "a.md",
        add=["定稿"],
        expected_fingerprint=fingerprint,
        document_service=service,
        operation_id="tag-replay-1",
    )

    assert first["changed"] is True
    assert replay == first
    assert service.operation_status("tag-replay-1")["status"] == "applied"


def test_tag_batch_operation_replays_even_after_its_preview_has_been_applied(tmp_path):
    from backend.story_knowledge import apply_tag_batch, preview_tag_batch

    service, root = make_service(tmp_path, "tag-batch-replay")
    write(root, "a.md", "---\ntags: [旧标签]\n---\n\n# A\n")
    service.register_existing()
    preview = preview_tag_batch(
        root, operation="rename", source_tag="旧标签", target_tag="新标签", paths=["a.md"]
    )
    args = {
        "operation": "rename",
        "source_tag": "旧标签",
        "target_tag": "新标签",
        "preview_id": preview["preview_id"],
        "paths": ["a.md"],
        "document_service": service,
        "operation_id": "tag-batch-replay-1",
    }

    first = apply_tag_batch(root, **args)
    replay = apply_tag_batch(root, **args)

    assert first["changed_count"] == 1
    assert replay["replayed"] is True
    assert replay["paths"] == ["a.md"]
    assert "新标签" in (root / "a.md").read_text(encoding="utf-8")


def test_missing_file_reports_missing_instead_of_raising(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    (root / "a.md").unlink()

    assert service.current_fingerprint(document_id) is None


# ── external rename must not merge identities ──────────────────────────────
def test_external_rename_requires_reassociation_and_does_not_merge(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "章节/第一章.md", "# 第一章\n完全相同的正文\n")
    service.register_existing()
    original_id = service.list_documents()[0]["document_id"]

    # The author renames the file with an outside tool: same bytes, new path.
    (root / "章节/第一章.md").rename(root / "章节/第一章-修订.md")
    report = service.reconcile()

    assert report["missing"] == [original_id]
    documents = service.list_documents()
    # No auto-merge: the old identity is still there (marked), and the new path
    # gets its own identity rather than inheriting the old one.
    assert {document["document_id"] for document in documents} == {original_id}
    assert service.get(original_id)["needs_reassociation"] is True

    added = service.register_existing()
    assert added["registered"] == 1
    new_id = service.resolve_path("章节/第一章-修订.md")["document_id"]
    assert new_id != original_id


def test_reconcile_clears_the_flag_when_the_path_returns(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    (root / "a.md").rename(root / "gone.md")
    service.reconcile()
    assert service.get(document_id)["needs_reassociation"] is True

    (root / "gone.md").rename(root / "a.md")
    service.reconcile()
    assert service.get(document_id)["needs_reassociation"] is False


# ── path safety ────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "bad_path",
    [
        "../outside.md",
        "/etc/passwd",
        "章节/../../escape.md",
        "sub/../../../etc/passwd",
        "",
    ],
)
def test_paths_outside_the_project_root_are_rejected(tmp_path, bad_path):
    service, root = make_service(tmp_path, "alpha")
    (tmp_path / "outside.md").write_text("# outside\n", encoding="utf-8")

    with pytest.raises(StoryStateError):
        service.resolve_path(bad_path)


def test_symlinked_files_are_not_registered(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    outside = tmp_path / "outside" / "elsewhere.md"
    outside.parent.mkdir()
    outside.write_text("# outside\n", encoding="utf-8")
    linked_file(root / "link.md", outside)

    summary = service.register_existing()

    assert summary["registered"] == 0
    assert summary["skipped_links"] == 1
    assert service.list_documents() == []


def test_nested_directories_and_chinese_names_are_registered_by_relative_path(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "第一卷/草稿/第 1 章.md", "# 空格与中文\n")
    service.register_existing()

    document = service.list_documents()[0]
    assert document["path"] == "第一卷/草稿/第 1 章.md"
    assert service.resolve_path("第一卷/草稿/第 1 章.md")["document_id"] == document["document_id"]


# ── migration safety ───────────────────────────────────────────────────────
def test_documents_table_creation_is_idempotent(tmp_path):
    # DocumentStore owns its own DDL, following the AgentStore precedent, so the
    # documents table appears when the document store is built rather than by
    # editing the 3000-line story_state initializer.
    store = StoryStateStore(tmp_path, project_id="alpha")
    DocumentService(store=store, notes_root=tmp_path / "alpha")
    DocumentService(store=store, notes_root=tmp_path / "alpha")

    connection = sqlite3.connect(tmp_path / ".storyide" / "story.sqlite3")
    tables = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    indexes = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")
    }
    connection.close()

    assert "documents" in tables
    assert any("documents" in name and "project" in name for name in indexes)


def test_migration_preserves_existing_story_rows(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna", summary="制图师")

    service = DocumentService(store=store, notes_root=tmp_path / "alpha")
    (tmp_path / "alpha").mkdir(parents=True, exist_ok=True)
    service.register_existing()

    assert store.get_entity(entity["id"])["name"] == "Luna"


def test_duplicate_path_cannot_be_inserted_twice(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = DocumentService(store=store, notes_root=tmp_path / "alpha")
    (tmp_path / "alpha").mkdir(parents=True, exist_ok=True)
    service.register_document("a.md")

    with pytest.raises(StoryStateError):
        service.register_document("a.md")


# ── HTTP facade (T06: reads + additive scan only) ──────────────────────────
def _client_for_vault(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    return TestClient(main.app)


def _create_project(client, project_id: str) -> str:
    """`create_project` needs an explicit id; it does not generate one."""
    response = client.post("/api/story/projects", json={"project_id": project_id, "name": project_id})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _notes_dir(vault_root, project_id: str):
    notes = vault_root / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return notes


def test_scan_then_read_document_by_stable_id(monkeypatch, tmp_path):
    client = _client_for_vault(monkeypatch, tmp_path)
    project_id = _create_project(client, "doc-alpha")
    (_notes_dir(tmp_path, project_id) / "第一章.md").write_text("# 第一章\n正文\n", encoding="utf-8")

    scanned = client.post("/api/documents/scan", params={"project_id": project_id})
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["registered"] == 1

    listed = client.get("/api/documents", params={"project_id": project_id}).json()
    assert listed["total"] == 1
    document_id = listed["documents"][0]["document_id"]

    fetched = client.get(f"/api/documents/{document_id}", params={"project_id": project_id})
    assert fetched.status_code == 200
    body = fetched.json()["document"]
    assert body["path"] == "第一章.md"
    assert len(body["content_fingerprint"]) == 64

    with_content = client.get(
        f"/api/documents/{document_id}",
        params={"project_id": project_id, "include": "content"},
    ).json()["document"]
    assert with_content["content"] == "# 第一章\n正文\n"
    assert with_content["content_truncated"] is False


def test_the_content_the_http_face_hands_out_hashes_to_the_fingerprint_it_returns(monkeypatch, tmp_path):
    """同一份回包里，`content` 与 `content_fingerprint` 必须描述同一串文本。

    盘上是 CRLF 的笔记（别的编辑器写的；Windows 上 `write_text` 也会写成那样）在服务侧
    按"换行归一后的文本"算指纹，而 HTTP 面原来直接把字节解出来 —— 于是前端拿到的正文
    重新哈希不等于它自己的版本戳，"盘上没变"这句话在 Windows 上根本没法核对。
    """

    client = _client_for_vault(monkeypatch, tmp_path)
    project_id = _create_project(client, "doc-crlf")
    (_notes_dir(tmp_path, project_id) / "潮水.md").write_bytes("# 潮水\r\n甲板上只剩风声\r\n".encode("utf-8"))

    scanned = client.post("/api/documents/scan", params={"project_id": project_id})
    assert scanned.json()["registered"] == 1, scanned.text
    listed = client.get("/api/documents", params={"project_id": project_id}).json()
    document_id = listed["documents"][0]["document_id"]

    body = client.get(
        f"/api/documents/{document_id}",
        params={"project_id": project_id, "include": "content"},
    ).json()["document"]
    assert body["content"] == "# 潮水\n甲板上只剩风声\n", repr(body["content"])
    assert hashlib.sha256(body["content"].encode("utf-8")).hexdigest() == body["content_fingerprint"], (
        "正文与指纹对不上：指纹算的是归一后的文本，HTTP 面却把原始字节端出去"
    )


def test_second_scan_registers_nothing_new(monkeypatch, tmp_path):
    client = _client_for_vault(monkeypatch, tmp_path)
    project_id = _create_project(client, "doc-beta")
    (_notes_dir(tmp_path, project_id) / "a.md").write_text("# A\n", encoding="utf-8")

    assert client.post("/api/documents/scan", params={"project_id": project_id}).json()["registered"] == 1
    second = client.post("/api/documents/scan", params={"project_id": project_id})
    assert second.json()["registered"] == 0
    assert second.json()["already_registered"] == 1


def test_unknown_document_id_is_a_structured_404(monkeypatch, tmp_path):
    client = _client_for_vault(monkeypatch, tmp_path)
    project_id = _create_project(client, "doc-gamma")

    response = client.get("/api/documents/doc_does_not_exist", params={"project_id": project_id})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"


def test_a_document_is_not_readable_through_another_project(monkeypatch, tmp_path):
    client = _client_for_vault(monkeypatch, tmp_path)
    alpha_id = _create_project(client, "doc-one")
    beta_id = _create_project(client, "doc-two")

    (_notes_dir(tmp_path, alpha_id) / "a.md").write_text("# A\n", encoding="utf-8")
    client.post("/api/documents/scan", params={"project_id": alpha_id})
    document_id = client.get("/api/documents", params={"project_id": alpha_id}).json()["documents"][0][
        "document_id"
    ]

    # The other project has no such identity, and must not learn it exists.
    assert client.get(f"/api/documents/{document_id}", params={"project_id": beta_id}).status_code == 404
    assert client.get("/api/documents", params={"project_id": beta_id}).json()["total"] == 0


# ── T07: conditional write, replay, and the notes/chapter bypass ───────────
def _service_for(tmp_path, project_id="alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    root = tmp_path / project_id
    root.mkdir(parents=True, exist_ok=True)
    return DocumentService(store=store, notes_root=root), root


def test_save_requires_a_precondition_and_writes_only_on_match(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    stale = "0" * 64

    with pytest.raises(StoryStateError, match="fingerprint conflict"):
        service.save(document_id, "# A 改写\n", expected_fingerprint=stale, operation_id="op-stale")

    # Nothing was written by the rejected attempt.
    assert (root / "a.md").read_text(encoding="utf-8") == "# A\n"

    result = service.save(
        document_id, "# A 改写\n",
        expected_fingerprint=service.current_fingerprint(document_id),
        operation_id="op-ok",
    )
    assert result["status"] == "applied"
    assert (root / "a.md").read_text(encoding="utf-8") == "# A 改写\n"


def test_windows_newlines_in_a_save_round_trip_with_the_visible_fingerprint(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# 初稿\r\n")
    service.register_existing()
    document = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document)
    content = "# 新稿\r\n一封信。\r一条船。\r\n"
    expected = "# 新稿\n一封信。\n一条船。\n"
    for _ in range(2):
        result = service.save(document, content, expected_fingerprint=base, operation_id="paste-crlf")
        assert result["status"] == "applied"
        assert result["content_fingerprint"] == hashlib.sha256(expected.encode("utf-8")).hexdigest()
        assert service.read_text(document) == expected
        assert service.current_fingerprint(document) == result["content_fingerprint"]


def test_manuscript_import_with_crlf_keeps_revision_and_document_in_sync(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    service, root = _service_for(tmp_path)
    adapter = ChapterDocumentAdapter(root, service.store)
    chapter = adapter.create(note_path="章节/信.md", title="信", content="序章\r\n渡口。\r\n")
    text = "序章\n渡口。\n"
    assert chapter["content"] == text
    assert chapter["content_hash"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    revision = service.store.get_chapter_revision(chapter["id"], chapter["current_revision_id"])
    assert revision["content_length"] == len(text)
    assert revision["content"] == text
    assert revision["content_hash"] == chapter["content_hash"]


def test_two_writers_carrying_the_same_base_are_not_both_applied(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# 原文\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document_id)

    first = service.save(document_id, "# 甲改\n", expected_fingerprint=base, operation_id="op-a")
    assert first["status"] == "applied"

    # Second writer still holds the pre-edit fingerprint: it must be rejected,
    # not silently win, and must not clobber the first write.
    with pytest.raises(StoryStateError, match="fingerprint conflict"):
        service.save(document_id, "# 乙改\n", expected_fingerprint=base, operation_id="op-b")
    assert (root / "a.md").read_text(encoding="utf-8") == "# 甲改\n"


def test_replaying_an_operation_id_applies_the_write_once(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document_id)

    first = service.save(document_id, "# B\n", expected_fingerprint=base, operation_id="op-replay")
    on_disk_after_first = (root / "a.md").read_text(encoding="utf-8")

    # A replay must return the recorded outcome even though the file has since
    # moved on and the original precondition no longer matches.
    replay = service.save(document_id, "# B\n", expected_fingerprint=base, operation_id="op-replay")

    assert first["status"] == "applied"
    assert replay["status"] == "applied"
    assert replay["replayed"] is True
    assert (root / "a.md").read_text(encoding="utf-8") == on_disk_after_first


def test_applied_save_operation_id_cannot_be_reused_for_different_arguments(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document_id)

    service.save(document_id, "# B\n", expected_fingerprint=base, operation_id="op-collision")
    with pytest.raises(StoryStateError, match="operation id.*(arguments|different|reused)"):
        service.save(document_id, "# C\n", expected_fingerprint=base, operation_id="op-collision")

    assert (root / "a.md").read_text(encoding="utf-8") == "# B\n"
    assert service.operation_status("op-collision")["status"] == "applied"


def test_save_operation_hash_includes_absent_precondition_mode(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document_id)

    service.save_path(
        "a.md", "# B\n", expected_fingerprint=base, if_absent=False,
        operation_id="op-precondition-kind",
    )
    with pytest.raises(StoryStateError, match="different save arguments"):
        service.save_path(
            "a.md", "# B\n", expected_fingerprint=base, if_absent=True,
            operation_id="op-precondition-kind",
        )

    assert (root / "a.md").read_text(encoding="utf-8") == "# B\n"


def test_legacy_applied_save_journal_still_answers_an_identical_replay(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document_id)
    content = "# B\n"
    operation_id = "op-legacy-replay"
    legacy_hash = hashlib.sha256(
        f"a.md|{operation_id}|{base}|{content}".encode("utf-8")
    ).hexdigest()
    service.documents.begin_operation(
        operation_id,
        document_id=document_id,
        path="a.md",
        kind="save",
        args_hash=legacy_hash,
    )
    service._atomic_write(root / "a.md", content)
    service.documents.finish_operation(
        operation_id,
        "applied",
        result_json=json.dumps({"content_fingerprint": hashlib.sha256(content.encode("utf-8")).hexdigest()}),
    )

    replay = service.save(
        document_id, content, expected_fingerprint=base, operation_id=operation_id
    )

    assert replay["replayed"] is True
    assert replay["content_fingerprint"] == hashlib.sha256(content.encode("utf-8")).hexdigest()


def test_failed_create_operation_id_cannot_be_reused_after_precondition_changes(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# Existing\n")

    with pytest.raises(StoryStateError, match="already exists"):
        service.save_path(
            "a.md", "# Replacement\n", expected_fingerprint=None, if_absent=True,
            operation_id="op-failed-create",
        )
    assert service.operation_status("op-failed-create")["status"] == "failed"

    (root / "a.md").unlink()
    with pytest.raises(StoryStateError, match="operation id.*(failed|abandoned|already used)"):
        service.save_path(
            "a.md", "# Replacement\n", expected_fingerprint=None, if_absent=True,
            operation_id="op-failed-create",
        )

    assert not (root / "a.md").exists()
    assert service.operation_status("op-failed-create")["status"] == "failed"


def test_new_document_requires_an_explicit_absent_precondition(tmp_path):
    service, root = _service_for(tmp_path)

    created = service.save_path("新文件.md", "# 新建\n", expected_fingerprint=None, if_absent=True,
                                operation_id="op-new")
    assert created["status"] == "applied"
    assert (root / "新文件.md").read_text(encoding="utf-8") == "# 新建\n"

    # Same call again must not silently overwrite the file it just created.
    with pytest.raises(StoryStateError, match="already exists"):
        service.save_path("新文件.md", "# 覆盖\n", expected_fingerprint=None, if_absent=True,
                          operation_id="op-new-2")
    assert (root / "新文件.md").read_text(encoding="utf-8") == "# 新建\n"


def test_concurrent_independent_document_creates_are_all_journalled(tmp_path):
    service, root = _service_for(tmp_path)
    ready = Barrier(8)

    def create_one(index):
        ready.wait(timeout=5)
        try:
            result = service.save_path(
                f"parallel/note-{index:02d}.md",
                f"# Note {index}\n",
                expected_fingerprint=None,
                if_absent=True,
                operation_id=f"op-parallel-{index:02d}",
            )
            return str(result.get("status") or "")
        except Exception as exc:
            return f"error:{type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(create_one, range(8)))

    assert outcomes == ["applied"] * 8
    assert len(service.list_documents()) == 8
    assert len(list((root / "parallel").glob("note-*.md"))) == 8


def test_save_never_leaves_a_temp_file_behind_and_is_atomic(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    service.save(document_id, "# B\n" * 50,
                 expected_fingerprint=service.current_fingerprint(document_id),
                 operation_id="op-atomic")

    leftovers = [p.name for p in root.iterdir() if p.name != "a.md"]
    assert leftovers == []


def test_interrupted_write_is_reported_as_outcome_unknown(tmp_path, monkeypatch):
    """A crash between the atomic replace and the journal update must be visible."""
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    base = service.current_fingerprint(document_id)

    import backend.document_service as module

    real_replace = os.replace

    def crashing_replace(src, dst, *args, **kwargs):
        real_replace(src, dst, *args, **kwargs)
        raise OSError("simulated crash after rename")

    monkeypatch.setattr(module.os, "replace", crashing_replace)
    with pytest.raises(OSError):
        service.save(document_id, "# B\n",
                     expected_fingerprint=service.current_fingerprint(document_id),
                     operation_id="op-crash")
    monkeypatch.undo()

    # The bytes did land, but the journal never recorded success: the outcome is
    # unknown, not "failed", and not silently retried.
    status = service.operation_status("op-crash")["status"]
    assert status == "outcome_unknown"
    assert (root / "a.md").read_text(encoding="utf-8") == "# B\n"
    with pytest.raises(StoryStateError, match="operation outcome unknown"):
        service.save(
            document_id,
            "# B\n",
            expected_fingerprint=base,
            operation_id="op-crash",
        )


def test_document_registration_failure_restores_the_file_and_marks_failed(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path, "register-failure")

    def fail_register(*_args, **_kwargs):
        raise sqlite3.OperationalError("simulated registry failure")

    monkeypatch.setattr(service.documents, "register", fail_register)
    with pytest.raises(sqlite3.OperationalError, match="registry failure"):
        service.save_path(
            "new.md",
            "# 新稿\n",
            expected_fingerprint=None,
            if_absent=True,
            operation_id="register-failure-1",
        )

    assert not (root / "new.md").exists()
    assert service.operation_status("register-failure-1")["status"] == "failed"
    assert service.find_live_by_path("new.md") is None


def test_result_journal_failure_rolls_back_the_file_and_database(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path, "result-journal-failure")
    real_finish = service.documents.finish_operation

    def fail_applied(operation_id, status, **kwargs):
        if status == "applied":
            raise sqlite3.OperationalError("simulated result journal failure")
        return real_finish(operation_id, status, **kwargs)

    monkeypatch.setattr(service.documents, "finish_operation", fail_applied)
    with pytest.raises(sqlite3.OperationalError, match="result journal failure"):
        service.save_path(
            "new.md",
            "# 新稿\n",
            expected_fingerprint=None,
            if_absent=True,
            operation_id="result-journal-failure-1",
        )

    assert not (root / "new.md").exists()
    assert service.find_live_by_path("new.md") is None
    assert service.operation_status("result-journal-failure-1")["status"] == "failed"
    with pytest.raises(StoryStateError, match="failed outcome"):
        service.save_path(
            "new.md",
            "# 新稿\n",
            expected_fingerprint=None,
            if_absent=True,
            operation_id="result-journal-failure-1",
        )


def test_operation_status_is_scoped_per_project(tmp_path):
    service, root = _service_for(tmp_path, "alpha")
    write(root, "a.md", "# A\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]
    service.save(document_id, "# B\n",
                 expected_fingerprint=service.current_fingerprint(document_id),
                 operation_id="op-scope")

    other = DocumentService(
        store=StoryStateStore(tmp_path, project_id="beta"),
        notes_root=tmp_path / "beta",
    )
    assert other.operation_status("op-scope") is None


def test_notes_route_rejects_a_missing_precondition(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "notes-precondition")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "a.md").write_text("# A\n", encoding="utf-8")

    response = client.post(
        f"/api/notes/a.md?project_id={project_id}",
        json={"content": "# 无条件覆盖\n"},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "precondition_required"
    assert (notes / "a.md").read_text(encoding="utf-8") == "# A\n"


def test_notes_route_creates_with_an_explicit_absent_precondition(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "notes-create")

    created = client.post(
        f"/api/notes/新章.md?project_id={project_id}",
        json={"content": "# 新建\n", "if_absent": True, "operation_id": "http-new"},
    )
    assert created.status_code == 200, created.text
    assert (tmp_path / ".storyide" / "projects" / project_id / "notes" / "新章.md").exists()

    again = client.post(
        f"/api/notes/新章.md?project_id={project_id}",
        json={"content": "# 再建一次\n", "if_absent": True, "operation_id": "http-new-2"},
    )
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "already_exists"


def test_notes_route_cannot_overwrite_a_registered_chapter(tmp_path, monkeypatch):
    """The whole point of T07: a chapter must not be editable behind its revision."""
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "chapter-bypass")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "chapter.md").write_text("# 第一章\n", encoding="utf-8")

    created = client.post(
        "/api/story/chapters",
        params={"project_id": project_id},
        json={"title": "第一章", "content": "# 第一章\n", "note_path": "chapter.md"},
    )
    assert created.status_code == 200, created.text
    chapter = created.json()

    fingerprint = hashlib.sha256((notes / "chapter.md").read_text(encoding="utf-8").encode()).hexdigest()
    response = client.post(
        "/api/notes/chapter.md?project_id=" + project_id,
        json={"content": "# 绕过章节版本\n", "expected_fingerprint": fingerprint,
              "operation_id": "bypass-1"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "chapter_write_requires_revision"
    assert (notes / "chapter.md").read_text(encoding="utf-8") == "# 第一章\n"
    assert chapter["id"]


def test_chapter_update_without_a_revision_is_rejected(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "chapter-revision")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "c.md").write_text("# C\n", encoding="utf-8")
    chapter = client.post(
        "/api/story/chapters", params={"project_id": project_id},
        json={"title": "C", "content": "# C\n", "note_path": "c.md"},
    ).json()

    response = client.patch(
        f"/api/story/chapters/{chapter['id']}?project_id={project_id}",
        json={"content": "# 没有版本号的改写\n"},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "revision_precondition_required"
    assert (notes / "c.md").read_text(encoding="utf-8") == "# C\n"


def test_rejected_chapter_write_does_not_clobber_a_concurrent_commit(tmp_path):
    """Audit F05, turned into a permanent test.

    The store can reject our update *after* a concurrent commit already landed on
    disk. The adapter used to restore its own `old_content` on any store failure,
    which silently deleted the other author's text.
    """
    from backend.story_documents import ChapterDocumentAdapter, content_fingerprint

    store = StoryStateStore(tmp_path, project_id="gamma")
    root = tmp_path / "gamma"
    root.mkdir(parents=True, exist_ok=True)
    (root / "c.md").write_text("# 基线\n", encoding="utf-8")
    base = "# 基线\n"
    chapter = store.create_chapter(
        note_path="c.md",
        title="第一章",
        content_hash=content_fingerprint(base),
        content_length=len(base),
    )

    adapter = ChapterDocumentAdapter(root, store)
    real_update = store.update_chapter
    concurrent = "# 并发提交的新稿\n"
    our_revision = chapter["current_revision_id"]

    def racing_update(chapter_id, **kwargs):
        # We are rejected only *after* our bytes reached the disk: a concurrent
        # author commits first, so the store no longer accepts our revision.
        (root / "c.md").write_text(concurrent, encoding="utf-8")
        real_update(
            chapter_id,
            expected_revision_id=our_revision,
            content_hash=content_fingerprint(concurrent),
            content_length=len(concurrent),
            author="other",
        )
        raise StoryStateError("revision conflict: expected ours, current theirs")

    store.update_chapter = racing_update
    with pytest.raises(StoryStateError):
        adapter.update(
            chapter["id"],
            expected_revision_id=our_revision,
            content="# 我的旧稿改写\n",
            content_supplied=True,
        )

    # The concurrent text must survive. Before the fix the rollback restored this
    # adapter's stale `old_content`, leaving "# 基线" on disk and deleting the
    # other author's commit (audit F05).
    assert (root / "c.md").read_text(encoding="utf-8") == concurrent


def test_chapter_adapter_content_write_uses_document_journal_and_replays_once(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter, content_fingerprint

    store = StoryStateStore(tmp_path, project_id="chapter-journal")
    root = tmp_path / "chapter-journal"
    root.mkdir()
    baseline = "# 基线\n"
    write(root, "c.md", baseline)
    chapter = store.create_chapter(
        note_path="c.md",
        title="第一章",
        content_hash=content_fingerprint(baseline),
        content_length=len(baseline),
    )
    adapter = ChapterDocumentAdapter(root, store)
    expected_revision = chapter["current_revision_id"]
    expected_fingerprint = content_fingerprint(baseline)

    updated = adapter.update(
        chapter["id"],
        expected_revision_id=expected_revision,
        expected_content_fingerprint=expected_fingerprint,
        content="# 新稿\n",
        content_supplied=True,
        operation_id="chapter-save-once",
    )
    revision_count = len(store.list_chapter_revisions(chapter["id"]))
    file_mtime = (root / "c.md").stat().st_mtime_ns
    replay = adapter.update(
        chapter["id"],
        expected_revision_id=expected_revision,
        expected_content_fingerprint=expected_fingerprint,
        content="# 新稿\n",
        content_supplied=True,
        operation_id="chapter-save-once",
    )

    operation = DocumentService(store, root).operation_status("chapter-save-once")
    assert operation is not None and operation["status"] == "applied"
    assert updated["current_revision_id"] == replay["current_revision_id"]
    assert len(store.list_chapter_revisions(chapter["id"])) == revision_count == 2
    assert (root / "c.md").stat().st_mtime_ns == file_mtime


def test_chapter_adapter_create_journals_content_and_chapter_identity_together(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="chapter-create-journal")
    root = tmp_path / "chapter-create-journal"
    root.mkdir()
    adapter = ChapterDocumentAdapter(root, store)

    chapter = adapter.create(
        note_path="c.md",
        title="第一章",
        content="# 第一章\n",
        operation_id="chapter-create-once",
    )

    operation = DocumentService(store, root).operation_status("chapter-create-once")
    assert operation is not None and operation["status"] == "applied"
    assert store.find_chapter_by_note_path("c.md")["id"] == chapter["id"]
    assert (root / "c.md").read_text(encoding="utf-8") == "# 第一章\n"
    revision_count = len(store.list_chapter_revisions(chapter["id"]))
    file_mtime = (root / "c.md").stat().st_mtime_ns

    replay = adapter.create(
        note_path="c.md",
        title="第一章",
        content="# 第一章\n",
        operation_id="chapter-create-once",
    )

    assert replay["id"] == chapter["id"]
    assert len(store.list_chapter_revisions(chapter["id"])) == revision_count == 1
    assert (root / "c.md").stat().st_mtime_ns == file_mtime


# ── T08: move / rename with identity and chapter mapping ───────────────────
def _chapter(store, root, relative="章节/第一章.md", title="第一章"):
    root_join = root / relative
    root_join.parent.mkdir(parents=True, exist_ok=True)
    root_join.write_text(f"# {title}\n正文\n", encoding="utf-8")
    store.register_existing() if hasattr(store, "register_existing") else None
    return store


def test_move_keeps_the_document_identity_and_updates_its_path(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "草稿/第一章.md", "# 第一章\n")
    service.register_existing()
    before = service.list_documents()[0]["document_id"]

    result = service.move("草稿/第一章.md", "定稿/第一章.md", operation_id="mv-1")

    assert result["status"] == "applied"
    assert result["document_id"] == before
    assert service.get(before)["path"] == "定稿/第一章.md"
    assert (root / "定稿/第一章.md").read_text(encoding="utf-8") == "# 第一章\n"
    assert not (root / "草稿/第一章.md").exists()


def test_move_updates_the_chapter_note_path_and_content_stays_available(tmp_path):
    """Audit F04: moving a chapter file used to leave `chapters.note_path` stale."""
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    (root / "chapter.md").write_text("# 第一章\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="chapter.md", title="第一章")

    service = DocumentService(store=store, notes_root=root)
    service.register_existing()
    service.move("chapter.md", "renamed.md", operation_id="mv-chapter")

    adapter = ChapterDocumentAdapter(root, store)
    loaded = adapter.get(chapter["id"])
    assert loaded is not None
    assert loaded["note_path"] == "renamed.md"
    # The whole point: the chapter can still read its own text.
    assert loaded["content_available"] is True
    assert loaded["content"] == "# 第一章\n"


def test_move_rejects_descendant_cycles(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "第一卷/a.md", "# A\n")
    service.register_existing()

    with pytest.raises(StoryStateError, match="descendant"):
        service.move_folder("第一卷", "第一卷/子目录/第一卷", operation_id="mv-cycle")


def test_move_rejects_overwriting_an_existing_target(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    write(root, "b.md", "# B\n")
    service.register_existing()

    with pytest.raises(StoryStateError, match="already exists"):
        service.move("a.md", "b.md", operation_id="mv-collide")

    assert (root / "a.md").exists() and (root / "b.md").exists()


def test_move_operation_id_cannot_be_replayed_for_a_different_mapping(tmp_path):
    service, root = _service_for(tmp_path, "move-operation-args")
    write(root, "a.md", "# A\n")
    service.register_existing()

    first = service.move("a.md", "moved.md", operation_id="same-move-id")
    assert first["status"] == "applied"

    with pytest.raises(StoryStateError, match="different move arguments"):
        service.move("moved.md", "other.md", operation_id="same-move-id")

    assert (root / "moved.md").read_text(encoding="utf-8") == "# A\n"
    assert not (root / "other.md").exists()


def test_move_database_failure_restores_the_file_and_marks_operation_failed(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path, "move-database-failure")
    write(root, "a.md", "# A\n")
    service.register_existing()
    original = service.documents.find_by_path("a.md")

    def fail_relocate(*_args, **_kwargs):
        raise sqlite3.OperationalError("simulated document path update failure")

    monkeypatch.setattr(service.documents, "relocate", fail_relocate)
    with pytest.raises(sqlite3.OperationalError, match="path update failure"):
        service.move("a.md", "moved.md", operation_id="move-db-failure-1")

    assert (root / "a.md").read_text(encoding="utf-8") == "# A\n"
    assert not (root / "moved.md").exists()
    assert service.documents.find_by_path("a.md")["document_id"] == original["document_id"]
    assert service.documents.find_by_path("moved.md") is None
    assert service.operation_status("move-db-failure-1")["status"] == "failed"
    with pytest.raises(StoryStateError, match="failed outcome"):
        service.move("a.md", "moved.md", operation_id="move-db-failure-1")


def test_move_rejects_escaping_the_project_root(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()

    with pytest.raises(StoryStateError, match="invalid document path"):
        service.move("a.md", "../escape.md", operation_id="mv-escape")

    assert (root / "a.md").exists()
    assert not (tmp_path / "escape.md").exists()


def test_folder_rename_rewrites_every_child_path_and_keeps_ids(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "第一卷/甲 章.md", "# 甲\n")
    write(root, "第一卷/子/乙.md", "# 乙\n")
    service.register_existing()
    ids_before = {doc["document_id"] for doc in service.list_documents()}

    result = service.move_folder("第一卷", "第二卷", operation_id="mv-dir")

    assert result["status"] == "applied"
    assert result["moved_documents"] == 2
    paths = {doc["path"] for doc in service.list_documents()}
    assert paths == {"第二卷/甲 章.md", "第二卷/子/乙.md"}
    assert {doc["document_id"] for doc in service.list_documents()} == ids_before
    assert (root / "第二卷/子/乙.md").read_text(encoding="utf-8") == "# 乙\n"
    assert not (root / "第一卷").exists()


def test_folder_move_database_failure_restores_subtree_and_path_records(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path, "folder-move-database-failure")
    write(root, "第一卷/a.md", "# A\n")
    service.register_existing()
    original = service.documents.find_by_path("第一卷/a.md")

    def fail_relocate(*_args, **_kwargs):
        raise sqlite3.OperationalError("simulated folder path update failure")

    monkeypatch.setattr(service.documents, "relocate", fail_relocate)
    with pytest.raises(sqlite3.OperationalError, match="folder path update failure"):
        service.move_folder("第一卷", "第二卷", operation_id="folder-move-db-failure-1")

    assert (root / "第一卷/a.md").read_text(encoding="utf-8") == "# A\n"
    assert not (root / "第二卷").exists()
    assert service.documents.find_by_path("第一卷/a.md")["document_id"] == original["document_id"]
    assert service.documents.find_by_path("第二卷/a.md") is None
    assert service.operation_status("folder-move-db-failure-1")["status"] == "failed"


def test_folder_rename_updates_chapter_paths_in_the_subtree(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="delta")
    root = tmp_path / "delta"
    (root / "卷一").mkdir(parents=True)
    (root / "卷一/c1.md").write_text("# 一\n", encoding="utf-8")
    (root / "卷一/c2.md").write_text("# 二\n", encoding="utf-8")
    first = store.create_chapter(note_path="卷一/c1.md", title="一")
    second = store.create_chapter(note_path="卷一/c2.md", title="二")

    service = DocumentService(store=store, notes_root=root)
    service.register_existing()
    service.move_folder("卷一", "卷贰", operation_id="mv-dir-chapters")

    adapter = ChapterDocumentAdapter(root, store)
    for chapter in (first, second):
        loaded = adapter.get(chapter["id"])
        assert loaded["content_available"] is True
        assert loaded["note_path"].startswith("卷贰/")


def test_folder_rename_rejects_a_collision(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "src/a.md", "# A\n")
    write(root, "dst/a.md", "# existing A\n")
    service.register_existing()

    with pytest.raises(StoryStateError, match="already exists"):
        service.move_folder("src", "dst", operation_id="mv-dir-collide")

    assert (root / "src/a.md").exists()
    assert (root / "dst/a.md").read_text(encoding="utf-8") == "# existing A\n"


def test_move_is_replayed_from_the_journal(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()

    first = service.move("a.md", "b.md", operation_id="mv-replay")
    replay = service.move("a.md", "b.md", operation_id="mv-replay")

    assert first["status"] == "applied"
    assert replay["replayed"] is True
    assert (root / "b.md").exists()


def test_move_of_an_unregistered_document_creates_its_identity(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "loose.md", "# L\n")
    service.register_existing()
    before = service.list_documents()[0]["document_id"]

    service.move("loose.md", "归档/loose.md", operation_id="mv-new")

    assert service.get(before)["path"] == "归档/loose.md"


def test_notes_move_route_keeps_the_chapter_mapping(monkeypatch, tmp_path):
    """The legacy route must not be able to strand a chapter any more."""
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "route-move")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "ch.md").write_text("# 章\n", encoding="utf-8")
    chapter = client.post(
        "/api/story/chapters", params={"project_id": project_id},
        json={"title": "章", "note_path": "ch.md", "content": "# 章\n"},
    ).json()

    moved = client.post(
        "/api/notes/move",
        params={"project_id": project_id},
        json={"oldPath": "ch.md", "newPath": "章节/ch.md"},
    )
    assert moved.status_code == 200, moved.text
    assert (notes / "章节/ch.md").exists()

    loaded = client.get(f"/api/story/chapters/{chapter['id']}", params={"project_id": project_id})
    assert loaded.status_code == 200
    assert loaded.json()["note_path"] == "章节/ch.md"
    assert loaded.json()["content_available"] is True


def test_folder_rename_route_repoints_chapters_and_keeps_ids(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "route-rename")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "卷一").mkdir(parents=True)
    (notes / "卷一/c1.md").write_text("# 一\n", encoding="utf-8")
    chapter = client.post(
        "/api/story/chapters", params={"project_id": project_id},
        json={"title": "一", "note_path": "卷一/c1.md", "content": "# 一\n"},
    ).json()
    client.post("/api/documents/scan", params={"project_id": project_id})
    doc_id = client.get("/api/documents", params={"project_id": project_id}).json()["documents"][0][
        "document_id"
    ]

    renamed = client.post(
        "/api/folders/rename",
        params={"project_id": project_id},
        json={"oldPath": "卷一", "newPath": "卷贰"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["moved_documents"] == 1
    assert renamed.json()["moved_chapters"] == 1

    # Identity survived, path moved, chapter still reads its own text.
    fetched = client.get(f"/api/documents/{doc_id}", params={"project_id": project_id})
    assert fetched.json()["document"]["path"] == "卷贰/c1.md"
    loaded = client.get(f"/api/story/chapters/{chapter['id']}", params={"project_id": project_id})
    assert loaded.json()["note_path"] == "卷贰/c1.md"
    assert loaded.json()["content_available"] is True


def test_folder_move_rejects_a_cycle_through_the_route(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "route-cycle")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "外层" / "内层").mkdir(parents=True)
    (notes / "外层" / "a.md").write_text("# A\n", encoding="utf-8")

    response = client.post(
        "/api/folders/move",
        params={"project_id": project_id},
        json={"oldPath": "外层", "newPath": "外层/内层/外层"},
    )

    assert response.status_code == 400
    assert "descendant" in response.json()["detail"]["message"]
    assert (notes / "外层" / "a.md").exists()


# ── T09: trash / restore ───────────────────────────────────────────────────
def _revision_count(store, chapter_id):
    connection = store._connect()
    try:
        return connection.execute(
            "SELECT COUNT(*) FROM chapter_revisions WHERE chapter_id = ?", (chapter_id,)
        ).fetchone()[0]
    finally:
        connection.close()


def test_trash_moves_the_file_out_of_the_project_and_keeps_its_identity(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "草稿.md", "# 草稿\n")
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    result = service.trash("草稿.md", operation_id="trash-1")

    assert result["status"] == "trashed"
    assert not (root / "草稿.md").exists()
    # The bytes are recoverable, not gone.
    assert (service.trash_root / result["trash_path"]).read_text(encoding="utf-8") == "# 草稿\n"
    # Identity survives trashing: same row, same id, original path remembered.
    assert service.get(document_id)["path"] == "草稿.md"
    assert service.get(document_id)["trashed_at"]


def test_trashed_documents_leave_the_live_listing(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    write(root, "b.md", "# B\n")
    service.register_existing()

    service.trash("a.md", operation_id="trash-a")

    assert [doc["path"] for doc in service.list_documents()] == ["b.md"]
    assert service.resolve_path("a.md") is None


def test_trash_does_not_write_anything_under_the_project_root(tmp_path):
    """The trash lives outside the author's tree, so a scan can never pick it up.

    If it did, a trashed file would reappear as a live document on the next scan
    and the tree UI would show deleted text as if it were still being written.
    """
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# A\n")
    service.register_existing()
    tree_before = {str(p.relative_to(root)) for p in root.rglob("*")}

    service.trash("a.md", operation_id="trash-scan")

    assert {str(p.relative_to(root)) for p in root.rglob("*")} == tree_before - {"a.md"}
    assert service.register_existing()["registered"] == 0


def test_trashing_frees_the_path_for_a_new_document_with_its_own_identity(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# 旧稿\n")
    service.register_existing()
    old_id = service.list_documents()[0]["document_id"]

    service.trash("a.md", operation_id="trash-old")
    service.save_path("a.md", "# 新稿\n", expected_fingerprint=None, if_absent=True,
                      operation_id="recreate")

    new_id = service.find_live_by_path("a.md")["document_id"]
    assert new_id != old_id
    assert (root / "a.md").read_text(encoding="utf-8") == "# 新稿\n"
    # Both are still recoverable: the old draft in the trash, the new one live.
    assert len(service.list_trash()) == 1


def test_restore_puts_the_file_back_under_its_original_identity(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="trash-chapter")
    root = tmp_path / "trash-chapter"
    root.mkdir(parents=True)
    (root / "ch.md").write_text("# 第一章\n正文\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="ch.md", title="第一章")
    service = DocumentService(store=store, notes_root=root)
    service.register_existing()
    document_id = service.list_documents()[0]["document_id"]

    trashed = service.trash("ch.md", operation_id="trash-ch", confirm_children=True)
    assert ChapterDocumentAdapter(root, store).get(chapter["id"])["content_available"] is False

    restored = service.restore(trashed["trash_id"], operation_id="restore-ch")

    assert restored["status"] == "applied"
    assert (root / "ch.md").read_text(encoding="utf-8") == "# 第一章\n正文\n"
    assert service.get(document_id)["trashed_at"] is None
    loaded = ChapterDocumentAdapter(root, store).get(chapter["id"])
    assert loaded["content_available"] is True
    assert service.list_trash() == []


def test_restore_refuses_to_overwrite_a_file_that_reappeared(tmp_path):
    service, root = _service_for(tmp_path)
    write(root, "a.md", "# 原稿\n")
    service.register_existing()
    entry = service.trash("a.md", operation_id="trash-collide")

    write(root, "a.md", "# 同名新稿\n")
    service.register_existing()

    with pytest.raises(StoryStateError, match="restore target exists"):
        service.restore(entry["trash_id"], operation_id="restore-collide")

    assert (root / "a.md").read_text(encoding="utf-8") == "# 同名新稿\n"
    assert len(service.list_trash()) == 1


def test_trash_of_a_non_empty_folder_requires_confirmation_and_reports_impact(tmp_path):
    store = StoryStateStore(tmp_path, project_id="folder-trash")
    root = tmp_path / "folder-trash"
    (root / "卷一" / "子").mkdir(parents=True)
    (root / "卷一" / "c1.md").write_text("# 一\n", encoding="utf-8")
    (root / "卷一" / "子" / "c2.md").write_text("# 二\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="卷一/c1.md", title="一")
    service = DocumentService(store=store, notes_root=root)
    service.register_existing()

    with pytest.raises(StoryStateError) as refused:
        service.trash("卷一", operation_id="trash-dir")
    impact = str(refused.value)
    assert "confirmation required" in impact
    # The refusal has to be actionable, so the dialog can say what it is about.
    assert "2 documents" in impact
    assert "1 chapters" in impact
    assert (root / "卷一" / "c1.md").exists()

    result = service.trash("卷一", operation_id="trash-dir-2", confirm_children=True)
    assert result["trashed_documents"] == 2
    assert result["affected_chapters"] == [chapter["id"]]
    assert not (root / "卷一").exists()
    assert service.list_documents() == []


def test_folder_restore_brings_back_the_whole_subtree_with_its_ids(tmp_path):
    service, root = _service_for(tmp_path, "dir-restore")
    write(root, "卷一/甲.md", "# 甲\n")
    write(root, "卷一/子/乙.md", "# 乙\n")
    service.register_existing()
    ids_before = {doc["document_id"] for doc in service.list_documents()}

    entry = service.trash("卷一", operation_id="trash-all", confirm_children=True)
    restored = service.restore(entry["trash_id"], operation_id="restore-all")

    assert restored["restored_documents"] == 2
    assert {doc["path"] for doc in service.list_documents()} == {
        "卷一/甲.md",
        "卷一/子/乙.md",
    }
    assert {doc["document_id"] for doc in service.list_documents()} == ids_before
    assert (root / "卷一/子/乙.md").read_text(encoding="utf-8") == "# 乙\n"


def test_trashing_a_chapter_file_does_not_purge_its_history(tmp_path):
    """「不顺带永久清理历史」: soft delete must leave revisions and commits alone."""
    store = StoryStateStore(tmp_path, project_id="keep-history")
    root = tmp_path / "keep-history"
    root.mkdir(parents=True)
    (root / "c.md").write_text("# 初稿\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="c.md", title="第一章")
    store.update_chapter(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        content_hash="x",
        content_length=1,
        author="author",
    )
    service = DocumentService(store=store, notes_root=root)
    service.register_existing()
    before = _revision_count(store, chapter["id"])

    entry = service.trash("c.md", operation_id="trash-hist", confirm_children=True)
    assert _revision_count(store, chapter["id"]) == before

    service.restore(entry["trash_id"], operation_id="restore-hist")
    assert _revision_count(store, chapter["id"]) == before


def test_trash_is_isolated_per_project(tmp_path):
    alpha, alpha_root = _service_for(tmp_path, "iso-alpha")
    beta, beta_root = _service_for(tmp_path, "iso-beta")
    write(alpha_root, "a.md", "# A\n")
    write(beta_root, "a.md", "# B\n")
    alpha.register_existing()
    beta.register_existing()

    entry = alpha.trash("a.md", operation_id="iso-trash")
    assert len(beta.list_trash()) == 0
    with pytest.raises(StoryStateError, match="not found"):
        beta.restore(entry["trash_id"], operation_id="iso-restore")
    assert (beta_root / "a.md").read_text(encoding="utf-8") == "# B\n"
    assert (alpha_root / "a.md").exists() is False


def test_trash_replays_from_the_journal_instead_of_failing_twice(tmp_path):
    service, root = _service_for(tmp_path, "replay-trash")
    write(root, "a.md", "# A\n")
    service.register_existing()

    first = service.trash("a.md", operation_id="same-trash")
    again = service.trash("a.md", operation_id="same-trash")

    assert again["replayed"] is True
    assert again["trash_id"] == first["trash_id"]
    assert len(service.list_trash()) == 1


def test_trash_operation_id_cannot_be_replayed_for_a_different_path(tmp_path):
    service, root = _service_for(tmp_path, "trash-operation-args")
    write(root, "a.md", "# A\n")
    write(root, "b.md", "# B\n")
    service.register_existing()
    service.trash("a.md", operation_id="same-trash-id")

    with pytest.raises(StoryStateError, match="different trash arguments"):
        service.trash("b.md", operation_id="same-trash-id")

    assert (root / "b.md").read_text(encoding="utf-8") == "# B\n"
    assert len(service.list_trash()) == 1


def test_trash_database_failure_restores_the_file_and_marks_operation_failed(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path, "trash-database-failure")
    write(root, "a.md", "# A\n")
    service.register_existing()

    def fail_mark(*_args, **_kwargs):
        raise sqlite3.OperationalError("simulated trash registry failure")

    monkeypatch.setattr(service.documents, "mark_trashed", fail_mark)
    with pytest.raises(sqlite3.OperationalError, match="trash registry failure"):
        service.trash("a.md", operation_id="trash-db-failure-1")

    assert (root / "a.md").read_text(encoding="utf-8") == "# A\n"
    assert service.documents.find_by_path("a.md")["trashed_at"] is None
    assert service.list_trash() == []
    assert service.operation_status("trash-db-failure-1")["status"] == "failed"


def test_restoring_twice_reports_replayed_not_a_second_move(tmp_path):
    service, root = _service_for(tmp_path, "replay-restore")
    write(root, "a.md", "# A\n")
    service.register_existing()
    entry = service.trash("a.md", operation_id="x-trash")

    first = service.restore(entry["trash_id"], operation_id="x-restore")
    again = service.restore(entry["trash_id"], operation_id="x-restore")

    assert first["status"] == "applied"
    assert again["replayed"] is True
    assert (root / "a.md").read_text(encoding="utf-8") == "# A\n"


def test_restore_operation_id_cannot_be_replayed_for_a_different_trash_entry(tmp_path):
    service, root = _service_for(tmp_path, "restore-operation-args")
    write(root, "a.md", "# A\n")
    write(root, "b.md", "# B\n")
    service.register_existing()
    trash_a = service.trash("a.md", operation_id="trash-a")
    trash_b = service.trash("b.md", operation_id="trash-b")
    service.restore(trash_a["trash_id"], operation_id="same-restore-id")

    with pytest.raises(StoryStateError, match="different restore arguments"):
        service.restore(trash_b["trash_id"], operation_id="same-restore-id")

    assert (root / "a.md").read_text(encoding="utf-8") == "# A\n"
    assert not (root / "b.md").exists()


def test_restore_database_failure_returns_the_file_to_trash(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path, "restore-database-failure")
    write(root, "a.md", "# A\n")
    service.register_existing()
    entry = service.trash("a.md", operation_id="restore-db-prep")
    stored_path = service._trash_target(entry["trash_path"])

    def fail_clear(*_args, **_kwargs):
        raise sqlite3.OperationalError("simulated trash record clear failure")

    monkeypatch.setattr(service.documents, "clear_trash_batch", fail_clear)
    with pytest.raises(sqlite3.OperationalError, match="record clear failure"):
        service.restore(entry["trash_id"], operation_id="restore-db-failure-1")

    assert not (root / "a.md").exists()
    assert stored_path.read_text(encoding="utf-8") == "# A\n"
    assert service.get_by_trash(entry["trash_id"])["trashed_at"] is not None
    assert service.operation_status("restore-db-failure-1")["status"] == "failed"


# ── T09: batch markdown import / export ────────────────────────────────────
def test_import_reports_every_item_and_keeps_going_after_a_failure(tmp_path):
    service, root = _service_for(tmp_path, "import-mixed")

    report = service.import_batch(
        [
            {"path": "资料/人物.md", "content": "# 人物\n"},
            {"path": "../越界.md", "content": "# nope\n"},
            {"path": "不是markdown.txt", "content": "text\n"},
            {"path": "资料/地点.md", "content": "# 地点\n"},
        ],
        batch_id="batch-1",
    )

    assert report["imported"] == 2
    assert [item["status"] for item in report["items"]] == [
        "imported",
        "rejected",
        "rejected",
        "imported",
    ]
    assert report["items"][1]["error_code"] == "invalid_path"
    assert report["items"][2]["error_code"] == "unsupported_type"
    assert (root / "资料/人物.md").read_text(encoding="utf-8") == "# 人物\n"
    assert (root / "资料/地点.md").exists()
    assert not (tmp_path / "越界.md").exists()
    assert not (root / "不是markdown.txt").exists()


def test_import_never_overwrites_silently(tmp_path):
    service, root = _service_for(tmp_path, "import-clash")
    write(root, "a.md", "# 作者的原文\n")
    service.register_existing()

    report = service.import_batch(
        [{"path": "a.md", "content": "# 覆盖它\n"}], batch_id="batch-clash"
    )

    assert report["items"][0]["status"] == "conflict"
    assert report["items"][0]["error_code"] == "already_exists"
    assert (root / "a.md").read_text(encoding="utf-8") == "# 作者的原文\n"


def test_import_conflict_can_be_resolved_by_an_explicit_choice(tmp_path):
    service, root = _service_for(tmp_path, "import-conflict")
    write(root, "a.md", "# 作者\n")
    service.register_existing()

    renamed = service.import_batch(
        [{"path": "a.md", "content": "# 导入\n"}], batch_id="b-r", conflict="rename"
    )
    assert renamed["items"][0]["status"] == "imported"
    assert renamed["items"][0]["path"] == "a (2).md"
    assert (root / "a.md").read_text(encoding="utf-8") == "# 作者\n"
    assert (root / "a (2).md").read_text(encoding="utf-8") == "# 导入\n"

    skipped = service.import_batch(
        [{"path": "a.md", "content": "# 再导入\n"}], batch_id="b-s", conflict="skip"
    )
    assert skipped["items"][0]["status"] == "skipped"

    # The second rename lands after the first, so the numbering has to keep walking.
    again = service.import_batch(
        [{"path": "a.md", "content": "# 三\n"}], batch_id="b-r2", conflict="rename"
    )
    assert again["items"][0]["path"] == "a (3).md"

    # Overwriting stays the one explicit, preconditioned choice.
    fingerprint = service.current_fingerprint_by_path("a.md")
    forced = service.import_batch(
        [{"path": "a.md", "content": "# 覆盖\n", "expected_fingerprint": fingerprint}],
        batch_id="b-o",
        conflict="overwrite",
    )
    assert forced["items"][0]["status"] == "imported"
    assert (root / "a.md").read_text(encoding="utf-8") == "# 覆盖\n"

    stale = service.import_batch(
        [{"path": "a.md", "content": "# 迟到\n", "expected_fingerprint": "0" * 64}],
        batch_id="b-o2",
        conflict="overwrite",
    )
    assert stale["items"][0]["error_code"] == "conflict_fingerprint"


def test_import_replays_the_same_batch_without_writing_twice(tmp_path):
    service, root = _service_for(tmp_path, "import-replay")
    items = [{"path": "a.md", "content": "# A\n"}, {"path": "b.md", "content": "# B\n"}]

    first = service.import_batch(items, batch_id="dup-batch")
    again = service.import_batch(items, batch_id="dup-batch")

    assert first["imported"] == 2
    assert all(item["replayed"] for item in again["items"])
    assert sorted(doc["path"] for doc in service.list_documents()) == ["a.md", "b.md"]


def test_import_batch_id_cannot_turn_changed_content_into_a_replay(tmp_path):
    service, root = _service_for(tmp_path, "import-operation-args")
    first = service.import_batch(
        [{"path": "a.md", "content": "# Original\n"}], batch_id="same-import-id"
    )
    assert first["imported"] == 1

    changed = service.import_batch(
        [{"path": "a.md", "content": "# Changed\n"}], batch_id="same-import-id"
    )

    assert changed["items"][0]["status"] == "conflict"
    assert changed["items"][0]["error_code"] == "operation_id_conflict"
    assert (root / "a.md").read_text(encoding="utf-8") == "# Original\n"


def test_import_caps_the_batch_and_the_individual_document(tmp_path):
    service, root = _service_for(tmp_path, "import-limits")

    with pytest.raises(StoryStateError, match="too many"):
        service.import_batch(
            [{"path": f"f{i}.md", "content": "# x\n"} for i in range(service.IMPORT_MAX_ITEMS + 1)],
            batch_id="huge-batch",
        )

    report = service.import_batch(
        [{"path": "big.md", "content": "a" * (service.IMPORT_MAX_ITEM_BYTES + 1)}],
        batch_id="big-item",
    )
    assert report["items"][0]["status"] == "rejected"
    assert report["items"][0]["error_code"] == "too_large"
    assert not (root / "big.md").exists()


def test_export_returns_text_per_item_and_reports_what_is_not_there(tmp_path):
    service, root = _service_for(tmp_path, "export")
    write(root, "a.md", "# A\n")
    write(root, "b.md", "# B\n")
    service.register_existing()
    trashed = service.trash("b.md", operation_id="export-trash")
    ids = {doc["path"]: doc["document_id"] for doc in service.list_documents()}

    report = service.export_batch(document_ids=[ids["a.md"], "doc_missing"], paths=["nope.md"])

    statuses = [(item["status"], item.get("path")) for item in report["items"]]
    assert statuses == [("exported", "a.md"), ("not_found", None), ("not_found", "nope.md")]
    assert report["items"][0]["content"] == "# A\n"
    assert report["total_bytes"] == len("# A\n".encode())

    # A trashed document is exported by id on purpose: the author gets their text
    # back rather than a silent 404.
    by_trash = service.export_batch(
        document_ids=[service.get_by_trash(trashed["trash_id"])["document_id"]]
    )
    assert by_trash["items"][0]["status"] == "exported"
    assert by_trash["items"][0]["content"] == "# B\n"


def test_export_stops_adding_text_once_the_total_cap_is_reached(tmp_path):
    service, root = _service_for(tmp_path, "export-cap")
    for index in range(3):
        write(root, f"{index}.md", "a" * 100 + "\n")
    service.register_existing()

    report = service.export_batch(paths=[f"{i}.md" for i in range(3)], total_limit_bytes=250)

    exported = [item for item in report["items"] if item["status"] == "exported"]
    assert len(exported) == 2
    assert report["truncated"] is True
    assert report["items"][2]["status"] == "too_large"


# ── T09: backup manifest coverage ──────────────────────────────────────────
def test_backup_counts_cover_the_document_tables(tmp_path):
    from backend.story_backup import _counts, create_story_backup

    service, root = _service_for(tmp_path, "backup-docs")
    write(root, "a.md", "# A\n")
    service.register_existing()
    service.save_path("a.md", "# A2\n", expected_fingerprint=service.current_fingerprint_by_path("a.md"),
                      operation_id="backup-op-1")

    counts = _counts(service.store)
    assert counts["documents"] == 1
    assert counts["document_operations"] == 1

    target = tmp_path / "backup.zip"
    create_story_backup(service.store, root, target)
    manifest = json.loads(zipfile.ZipFile(target).read("manifest.json"))
    assert manifest["counts"]["documents"] == 1
    assert manifest["counts"]["document_operations"] == 1


def test_old_backup_without_the_new_count_keys_still_restores(tmp_path):
    """「旧备份兼容」: a manifest predating the document tables must not be rejected.

    Restoring creates those tables, so the restored database reports them with zero
    rows while the older manifest says nothing about them. A strict dictionary
    comparison fails every restore of a pre-T09 backup on exactly that.
    """
    from backend.story_backup import create_story_backup, restore_story_backup

    service, root = _service_for(tmp_path, "backup-old")
    write(root, "a.md", "# A\n")

    artifact = tmp_path / "backup.zip"
    create_story_backup(service.store, root, artifact)

    legacy = tmp_path / "legacy.zip"
    with zipfile.ZipFile(artifact) as source, zipfile.ZipFile(legacy, "w") as out:
        for member in source.namelist():
            data = source.read(member)
            if member == "manifest.json":
                manifest = json.loads(data)
                # An older program wrote neither the counts nor the claim about which
                # tables it counted; dropping only the counts would be an edit, not age.
                manifest.pop("counted_tables", None)
                for key in ("documents", "document_operations"):
                    removed = manifest["counts"].pop(key, None)
                    # Guard the premise: the backup really did carry the new fields.
                    assert removed == 0
                data = json.dumps(manifest).encode()
            out.writestr(member, data)

    restored = tmp_path / "restored"
    result = restore_story_backup(legacy, restored, project_id="backup-old")

    assert result["counts"]["documents"] == 0
    assert (restored / "a.md").read_text(encoding="utf-8") == "# A\n"


def test_a_missing_count_field_never_excuses_rows_that_are_not_empty(tmp_path):
    """The compatibility rule is only for tables a backup could not know about."""
    from backend.story_backup import create_story_backup, restore_story_backup

    service, root = _service_for(tmp_path, "backup-hidden")
    write(root, "a.md", "# A\n")
    service.register_existing()

    artifact = tmp_path / "backup.zip"
    create_story_backup(service.store, root, artifact)

    stripped = tmp_path / "stripped.zip"
    with zipfile.ZipFile(artifact) as source, zipfile.ZipFile(stripped, "w") as out:
        for member in source.namelist():
            data = source.read(member)
            if member == "manifest.json":
                manifest = json.loads(data)
                assert manifest["counts"]["documents"] == 1
                manifest["counts"].pop("documents")
                data = json.dumps(manifest).encode()
            out.writestr(member, data)

    with pytest.raises(Exception) as refused:
        restore_story_backup(stripped, tmp_path / "restored2", project_id="backup-hidden")
    assert "counts do not match" in str(refused.value)


def test_restore_still_refuses_a_known_count_that_does_not_match(tmp_path):
    """The compatibility rule must not turn the checksum gate into a rubber stamp."""
    from backend.story_backup import create_story_backup, restore_story_backup

    service, root = _service_for(tmp_path, "backup-tamper")
    write(root, "a.md", "# A\n")
    service.register_existing()

    artifact = tmp_path / "backup.zip"
    create_story_backup(service.store, root, artifact)

    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(artifact) as source, zipfile.ZipFile(tampered, "w") as out:
        for member in source.namelist():
            data = source.read(member)
            if member == "manifest.json":
                manifest = json.loads(data)
                manifest["counts"]["chapters"] = 99
                data = json.dumps(manifest).encode()
            out.writestr(member, data)

    with pytest.raises(Exception) as refused:
        restore_story_backup(tampered, tmp_path / "restored", project_id="backup-tamper")
    assert "counts do not match" in str(refused.value)


# ── T09: routes ────────────────────────────────────────────────────────────
def test_delete_note_route_soft_deletes_and_restore_route_recovers_it(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "route-trash")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "ch.md").write_text("# 章\n", encoding="utf-8")
    chapter = client.post(
        "/api/story/chapters", params={"project_id": project_id},
        json={"title": "章", "note_path": "ch.md", "content": "# 章\n"},
    ).json()

    deleted = client.request(
        "DELETE", f"/api/notes/ch.md?project_id={project_id}",
        json={"operation_id": "route-trash-1"},
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["hard_deleted"] is False
    body = deleted.json()
    assert body["affected_chapters"] == [chapter["id"]]
    trash_id = body["trash_id"]
    assert not (notes / "ch.md").exists()

    listed = client.get("/api/documents/trash", params={"project_id": project_id})
    assert [entry["trash_id"] for entry in listed.json()["entries"]] == [trash_id]

    restored = client.post(
        "/api/documents/restore",
        params={"project_id": project_id},
        json={"trash_id": trash_id, "operation_id": "route-restore-1"},
    )
    assert restored.status_code == 200, restored.text
    assert (notes / "ch.md").read_text(encoding="utf-8") == "# 章\n"
    fetched = client.get(f"/api/story/chapters/{chapter['id']}", params={"project_id": project_id})
    assert fetched.json()["content_available"] is True


def test_delete_folder_route_refuses_a_non_empty_folder_until_confirmed(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "route-folder-trash")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "卷一").mkdir(parents=True)
    (notes / "卷一" / "a.md").write_text("# A\n", encoding="utf-8")
    client.post("/api/documents/scan", params={"project_id": project_id})

    refused = client.request("DELETE", f"/api/folders/卷一?project_id={project_id}", json={})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "confirmation_required"
    assert refused.json()["detail"]["impact"]["documents"] == 1
    assert (notes / "卷一" / "a.md").exists()

    confirmed = client.request(
        "DELETE", f"/api/folders/卷一?project_id={project_id}",
        json={"confirm_children": True, "operation_id": "folder-trash"},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert not (notes / "卷一").exists()


def test_import_and_export_routes_answer_per_item_results(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "route-import")
    notes = _notes_dir(tmp_path, project_id)

    imported = client.post(
        "/api/documents/import",
        params={"project_id": project_id},
        json={
            "batch_id": "ui-drop",
            "items": [
                {"path": "导入/一章.md", "content": "# 一\n"},
                {"path": "导入/x.exe", "content": "binary"},
            ],
        },
    )
    assert imported.status_code == 200, imported.text
    payload = imported.json()
    assert payload["imported"] == 1
    assert [item["status"] for item in payload["items"]] == ["imported", "rejected"]
    assert (notes / "导入/一章.md").exists()

    listed = client.get("/api/documents", params={"project_id": project_id}).json()["documents"]
    exported = client.post(
        "/api/documents/export",
        params={"project_id": project_id},
        json={"document_ids": [listed[0]["document_id"], "doc_gone"]},
    )
    assert exported.status_code == 200, exported.text
    assert [item["status"] for item in exported.json()["items"]] == ["exported", "not_found"]


# ── T09 guards found while writing the above ───────────────────────────────
def test_folder_operations_do_not_sweep_up_a_similar_looking_sibling(tmp_path):
    """`_` is a LIKE wildcard, so a prefix match in SQL is not a path match.

    `my_notes` once swept `myXnotes/计划.md` into a folder rename that never
    touched it, rewriting that document's registered path to nonsense.
    """
    service, root = _service_for(tmp_path, "like-wildcard")
    write(root, "my_notes/a.md", "# A\n")
    write(root, "myXnotes/b.md", "# B\n")
    service.register_existing()

    result = service.move_folder("my_notes", "your_notes", operation_id="mv-like")

    assert result["moved_documents"] == 1
    assert {doc["path"] for doc in service.list_documents()} == {"your_notes/a.md", "myXnotes/b.md"}
    assert (root / "myXnotes/b.md").read_text(encoding="utf-8") == "# B\n"


def test_one_operation_id_cannot_be_reused_for_a_different_operation(tmp_path):
    """Replaying is keyed on the id, so the id has to name the same operation.

    Without this, a client that reused a move's id for a trash would be told its
    trash was a replay of a move that already finished — and the move's journal row
    would be overwritten, destroying the evidence of what actually happened.
    """
    service, root = _service_for(tmp_path, "id-reuse")
    write(root, "a.md", "# A\n")
    service.register_existing()
    service.move("a.md", "b.md", operation_id="shared-id")

    with pytest.raises(StoryStateError, match="already used by a move operation"):
        service.trash("b.md", operation_id="shared-id")
    with pytest.raises(StoryStateError, match="already used by a move operation"):
        service.save_path(
            "b.md", "# 改\n", expected_fingerprint=service.current_fingerprint_by_path("b.md"),
            operation_id="shared-id",
        )
    assert (root / "b.md").read_text(encoding="utf-8") == "# A\n"


def test_the_trash_namespaces_each_operation_so_the_same_path_can_be_deleted_twice(tmp_path):
    """Deleting, recreating and deleting again must leave both drafts recoverable.

    Trashing to a fixed path would have the second delete overwrite the first one's
    bytes in the trash, which turns a reversible delete back into the loss the
    recycle bin exists to prevent.
    """
    service, root = _service_for(tmp_path, "double-trash")
    write(root, "a.md", "# 旧稿\n")
    service.register_existing()

    first = service.trash("a.md", operation_id="t-1")
    service.save_path("a.md", "# 新稿\n", expected_fingerprint=None, if_absent=True, operation_id="w-new")
    second = service.trash("a.md", operation_id="t-2")

    assert len(service.list_trash()) == 2
    assert (service.trash_root / first["trash_path"]).read_text(encoding="utf-8") == "# 旧稿\n"
    assert (service.trash_root / second["trash_path"]).read_text(encoding="utf-8") == "# 新稿\n"

    restored = service.restore(first["trash_id"], operation_id="r-old")
    assert restored["status"] == "applied"
    assert (root / "a.md").read_text(encoding="utf-8") == "# 旧稿\n"
    # The second copy has nowhere to go, so it waits rather than replacing it.
    with pytest.raises(StoryStateError, match="restore target exists"):
        service.restore(second["trash_id"], operation_id="r-new")
    assert (root / "a.md").read_text(encoding="utf-8") == "# 旧稿\n"


def test_an_operation_id_carrying_one_trash_cannot_be_reused_by_a_move_or_restore(tmp_path):
    """`_replayable`'s kind check is what move and restore answer through."""
    service, root = _service_for(tmp_path, "kind-guard")
    write(root, "a.md", "# A\n")
    service.register_existing()
    entry = service.trash("a.md", operation_id="used-once")

    with pytest.raises(StoryStateError, match="already used by a trash operation"):
        service.move("a.md", "b.md", operation_id="used-once")
    with pytest.raises(StoryStateError, match="already used by a trash operation"):
        service.restore(entry["trash_id"], operation_id="used-once")
    assert len(service.list_trash()) == 1


def test_an_older_documents_table_is_upgraded_in_place(tmp_path):
    """M-01 in practice: a vault opened by the pre-T09 code must keep working.

    The table it leaves behind has no trash columns and a *total* unique index on
    (project_id, path), which would reject the "path freed by trashing" insert. Both
    are repaired by ALTER plus a rebuilt index, never by dropping the table: an
    author's existing identities have to survive the upgrade.
    """
    store = StoryStateStore(tmp_path, project_id="legacy-schema")
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE documents (
                document_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                path TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'note',
                needs_reassociation INTEGER NOT NULL DEFAULT 0,
                registered_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE UNIQUE INDEX idx_documents_project_path ON documents(project_id, path)"
        )
        connection.execute(
            "INSERT INTO documents VALUES ('doc_old', 'legacy-schema', '旧稿.md', 'note', 0, "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
        )
    root = tmp_path / "legacy-schema"
    root.mkdir(parents=True, exist_ok=True)

    service = DocumentService(store=store, notes_root=root)

    assert service.list_documents()[0]["document_id"] == "doc_old"
    assert service.list_documents()[0]["trashed_at"] is None

    write(root, "旧稿.md", "# 旧\n")
    service.trash("旧稿.md", operation_id="legacy-trash")
    service.save_path("旧稿.md", "# 新\n", expected_fingerprint=None, if_absent=True,
                      operation_id="legacy-write")

    live = service.list_documents()
    assert [document["document_id"] for document in live] != ["doc_old"]
    assert service.get("doc_old")["path"] == "旧稿.md"
    assert len(service.list_trash()) == 1


# ── T09 scope addition: the last unconditional write entry point ───────────
def _notes_client(monkeypatch, tmp_path, project_name: str):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, project_name)
    return client, project_id, _notes_dir(tmp_path, project_id)


def test_append_route_still_appends_to_a_quiet_note(monkeypatch, tmp_path):
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "append-quiet")
    (notes / "日志.md").write_text("# 日志\n", encoding="utf-8")

    appended = client.patch(
        f"/api/notes/日志.md?project_id={project_id}", json={"content": "- 今天写了回收区"}
    )

    assert appended.status_code == 200, appended.text
    assert (notes / "日志.md").read_text(encoding="utf-8").startswith("# 日志\n")
    assert "- 今天写了回收区" in (notes / "日志.md").read_text(encoding="utf-8")


def test_append_route_does_not_lose_a_concurrent_write(monkeypatch, tmp_path):
    """The route read the file, concatenated in memory and wrote it back unconditionally.

    A concurrent save that landed between the read and the write was overwritten
    without any error. §5.1 forbids leaving an unconditional overwrite on a legacy
    route, so the append now commits through the same compare-and-swap as every
    other write: the loser is told, rather than silently deleting the winner.
    """
    from backend import main

    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "append-race")
    target = notes / "日志.md"
    stale = "# 日志\n"
    target.write_text(stale, encoding="utf-8")
    concurrent = "# 日志\n另一个人先保存的长文\n"

    def read_then_lose_the_race(notes_dir, note_path):
        # Exactly the interleaving that used to cost text: this request is handed
        # the text it asked for, while somebody else's save has already reached the
        # disk underneath it.
        target.write_text(concurrent, encoding="utf-8")
        return stale

    from backend.http.routers import workspace as workspace_routes

    monkeypatch.setattr(workspace_routes, "get_note_content", read_then_lose_the_race)

    appended = client.patch(
        f"/api/notes/日志.md?project_id={project_id}", json={"content": "- 我的追加"}
    )

    assert appended.status_code == 409, appended.text
    assert appended.json()["detail"]["code"] == "conflict_fingerprint"
    assert target.read_text(encoding="utf-8") == concurrent


def test_timestamped_append_replay_does_not_generate_a_second_timestamp(tmp_path, monkeypatch):
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "append-operation-replay")
    target = notes / "日志.md"
    target.write_text("# 日志\n", encoding="utf-8")
    payload = {
        "content": "- 一次追加",
        "add_timestamp": True,
        "operation_id": "append-replay-1",
    }

    first = client.patch(f"/api/notes/日志.md?project_id={project_id}", json=payload)
    replay = client.patch(f"/api/notes/日志.md?project_id={project_id}", json=payload)

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["replayed"] is True
    assert target.read_text(encoding="utf-8").count("- 一次追加") == 1
    assert replay.json()["content_fingerprint"] == first.json()["content_fingerprint"]


def test_the_document_route_saves_a_chapter_and_moves_its_revision(monkeypatch, tmp_path):
    """T17 第 3 步：作者在编辑器里手改章节正文要能写，但必须留下版本痕迹。

    T07 的处置是这条路由直接拒绝，理由是「章节正文走章节 API」。但编辑器只有
    `PUT /api/documents/{id}/content` 一条写路径，拒绝的实际效果是**作者改不动自己的
    章节**；T17 把版本链接进写入层之后，拒绝不再保护任何东西。现在断言的是更强的性质：
    写可以发生，`chapter_revisions` 必须多一行，陈旧指纹仍然被拒且不多一行。
    """
    import hashlib

    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "chapter-hand-edit")
    (notes / "ch.md").write_text("# 第一章\n", encoding="utf-8")
    chapter = client.post(
        "/api/story/chapters",
        params={"project_id": project_id},
        json={"title": "第一章", "note_path": "ch.md", "content": "# 第一章\n"},
    ).json()
    client.post("/api/documents/scan", params={"project_id": project_id})
    listed = client.get("/api/documents", params={"project_id": project_id, "limit": 500}).json()
    document_id = next(row["document_id"] for row in listed["documents"] if row["path"] == "ch.md")
    fingerprint = hashlib.sha256((notes / "ch.md").read_bytes()).hexdigest()

    saved = client.put(
        f"/api/documents/{document_id}/content?project_id={project_id}",
        json={
            "content": "# 第一章（作者手改）\n",
            "expected_fingerprint": fingerprint,
            "operation_id": "hand-edit-1",
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["chapter_id"] == chapter["id"]
    assert body["chapter_revision_id"] != chapter["current_revision_id"]
    assert (notes / "ch.md").read_text(encoding="utf-8") == "# 第一章（作者手改）\n"
    revisions = client.get(
        f"/api/story/chapters/{chapter['id']}/revisions", params={"project_id": project_id}
    ).json()["revisions"]
    assert len(revisions) == 2, revisions
    # 两版都在：创建时那一版和作者手改这一版（列表顺序不是断言的一部分）。
    assert {row["content_hash"] for row in revisions} == {
        hashlib.sha256("# 第一章\n".encode()).hexdigest(),
        hashlib.sha256("# 第一章（作者手改）\n".encode()).hexdigest(),
    }

    # 前置条件仍然是真的：拿旧指纹再写一次必须被拒，而且不再产生版本行。
    stale = client.put(
        f"/api/documents/{document_id}/content?project_id={project_id}",
        json={
            "content": "# 拿旧版本覆盖\n",
            "expected_fingerprint": fingerprint,
            "operation_id": "hand-edit-2",
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "conflict_fingerprint"
    assert (notes / "ch.md").read_text(encoding="utf-8") == "# 第一章（作者手改）\n"
    again = client.get(
        f"/api/story/chapters/{chapter['id']}/revisions", params={"project_id": project_id}
    ).json()["revisions"]
    assert len(again) == 2


def test_the_editor_save_of_a_root_rule_document_reaches_story_materials(monkeypatch, tmp_path):
    """编辑器唯一的写路径也要反向同步，否则手改 `人物.md` 故事资料永远不变。

    0.3.3 把 markdown → 索引 的同步挂在 `/api/notes/{path}` 上；0.4.0 把编辑器保存搬到
    `PUT /api/documents/{id}/content` 时没有带过来。于是作者在文稿里改 `人物.md`：盘上和
    `GET /api/story/rules` 都是新的一版，故事资料读的索引却停在旧数据 —— 面板上那颗
    「重新读取」怎么按都没用，因为它只是把那份旧索引再读一遍。
    """
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "rule-doc-save")
    write(notes, "人物.md", "# 人物设定\n\n## 人物\n\n### 顾宁\n- 类型：character\n- 状态：active\n")
    write(notes, "资料/人物.md", "# 资料夹里的人物\n")
    client.post("/api/documents/scan", params={"project_id": project_id})
    document_ids = {
        row["path"]: row["document_id"]
        for row in client.get(
            "/api/documents", params={"project_id": project_id, "limit": 500}
        ).json()["documents"]
    }

    def entity_names() -> set[str]:
        rows = client.get(
            "/api/story/entities", params={"project_id": project_id, "status": ""}
        ).json()["entities"]
        return {row["name"] for row in rows}

    def save(path: str, content: str, operation_id: str):
        return client.put(
            f"/api/documents/{document_ids[path]}/content?project_id={project_id}",
            json={
                "content": content,
                "expected_fingerprint": hashlib.sha256((notes / path).read_bytes()).hexdigest(),
                "operation_id": operation_id,
            },
        )

    assert entity_names() == set()
    saved = save(
        "人物.md",
        "# 人物设定\n\n## 人物\n\n### 顾宁\n- 类型：character\n- 状态：active\n\n"
        "### 紫月\n- 类型：character\n- 状态：active\n",
        "rule-doc-save-1",
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["story_sync"]["created"]["entities"] == 2
    assert saved.json()["story_commit"]["message"].endswith(
        "[document-operation:rule-doc-save-1]"
    )
    assert entity_names() == {"顾宁", "紫月"}
    # 保存之后盘上的那份**不再等于**作者发来的版本：回执里的 promotion 会补写 marker。
    # 于是回执必须同时给两个指纹（§1.2）：`source_fingerprint` 是作者这次保存的快照
    # （marker 之前，编辑器下一版的底），`content_fingerprint` 是补写之后的盘上版本。
    # 从前这里断言的是"盘上哈希 == 保存的 content_fingerprint"，那在补写之后必然不成立；
    # 真正要钉住的是 marker 确实落了盘，以及两个指纹各自描述哪一份文本。
    receipt_document = saved.json()["story_receipt"]["promotion"]["documents"]["人物.md"]
    assert receipt_document["content_fingerprint"] == hashlib.sha256(
        (notes / "人物.md").read_bytes()
    ).hexdigest()
    assert receipt_document["source_fingerprint"] == saved.json()["content_fingerprint"]
    assert "<!-- storyide:entity:" in (notes / "人物.md").read_text(encoding="utf-8")

    # 同名的嵌套文件是普通正文（只有项目根那四份参与反同步），普通文稿也不带这份回执。
    quiet = save("资料/人物.md", "# 资料夹里的人物\n\n### 不是设定\n- 类型：character\n", "rule-doc-save-2")
    assert quiet.status_code == 200, quiet.text
    assert "story_sync" not in quiet.json()
    assert entity_names() == {"顾宁", "紫月"}


def test_a_failed_rule_sync_rolls_back_the_editor_save(monkeypatch, tmp_path):
    """文件和索引共用一个操作结果；可验证回滚时不能宣称规则保存成功。"""
    from backend.http.routers import documents as documents_router

    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "rule-doc-sync-error")
    write(notes, "人物.md", "# 人物设定\n\n## 人物\n\n### 顾宁\n- 类型：character\n- 状态：active\n")
    client.post("/api/documents/scan", params={"project_id": project_id})
    document_id = next(
        row["document_id"]
        for row in client.get(
            "/api/documents", params={"project_id": project_id, "limit": 500}
        ).json()["documents"]
        if row["path"] == "人物.md"
    )

    def explode(*args, **kwargs):
        raise RuntimeError("rule index is on fire")

    monkeypatch.setattr(documents_router, "sync_story_rule_documents", explode)
    saved = client.put(
        f"/api/documents/{document_id}/content?project_id={project_id}",
        json={
            "content": "# 人物设定\n\n## 人物\n\n### 顾宁\n- 类型：character\n- 状态：active\n\n### 紫月\n",
            "expected_fingerprint": hashlib.sha256((notes / "人物.md").read_bytes()).hexdigest(),
            "operation_id": "rule-doc-sync-error-1",
        },
    )

    assert saved.status_code == 400, saved.text
    assert saved.json()["detail"]["code"] == "document_error"
    assert "紫月" not in (notes / "人物.md").read_text(encoding="utf-8")
    from backend.document_service import DocumentService

    operation = DocumentService(documents_router.get_story_store(project_id), notes).operation_status(
        "rule-doc-sync-error-1"
    )
    assert operation is not None and operation["status"] == "failed"


def test_a_lost_chapter_chain_race_answers_conflict_revision(monkeypatch, tmp_path):
    """并发抢下章节版本时，路由要给机器可读的 409，不是含糊的 400。"""
    import hashlib

    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "chapter-race")
    (notes / "race.md").write_text("# 原稿\n", encoding="utf-8")
    chapter = client.post(
        "/api/story/chapters",
        params={"project_id": project_id},
        json={"title": "第一章", "note_path": "race.md", "content": "# 原稿\n"},
    ).json()
    client.post("/api/documents/scan", params={"project_id": project_id})
    listed = client.get("/api/documents", params={"project_id": project_id, "limit": 500}).json()
    document_id = next(row["document_id"] for row in listed["documents"] if row["path"] == "race.md")

    from backend import story_state

    def losing_update(*args, **kwargs):
        raise story_state.StoryStateError("revision conflict: chapter changed before it was saved")

    monkeypatch.setattr(story_state.StoryStateStore, "update_chapter", losing_update)
    response = client.put(
        f"/api/documents/{document_id}/content?project_id={project_id}",
        json={
            "content": "# 抢输的一版\n",
            "expected_fingerprint": hashlib.sha256("# 原稿\n".encode("utf-8")).hexdigest(),
            "operation_id": "race-1",
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "conflict_revision"
    assert (notes / "race.md").read_text(encoding="utf-8") == "# 原稿\n"
    assert chapter["id"]


def test_append_route_cannot_write_a_chapter_behind_its_revision(monkeypatch, tmp_path):
    """C-CH-02 was closed on the full-save route in T07; append was still open."""
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "append-chapter")
    (notes / "ch.md").write_text("# 第一章\n", encoding="utf-8")
    client.post(
        "/api/story/chapters", params={"project_id": project_id},
        json={"title": "第一章", "note_path": "ch.md", "content": "# 第一章\n"},
    )

    appended = client.patch(
        f"/api/notes/ch.md?project_id={project_id}", json={"content": "绕过章节版本"}
    )

    assert appended.status_code == 409, appended.text
    assert appended.json()["detail"]["code"] == "chapter_write_requires_revision"
    assert (notes / "ch.md").read_text(encoding="utf-8") == "# 第一章\n"


def test_template_create_makes_the_note_it_promises(monkeypatch, tmp_path):
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "template-new")
    (notes / "_templates").mkdir(parents=True, exist_ok=True)
    (notes / "_templates" / "人物.md").write_text("# {{title}}\n\n动机：\n", encoding="utf-8")

    created = client.post(
        "/api/templates/create-note?project_id=" + project_id,
        json={"templateName": "人物", "notePath": "人物/新人物.md"},
    )

    assert created.status_code == 200, created.text
    assert (notes / "人物/新人物.md").exists()
    assert created.json()["content"] == (notes / "人物/新人物.md").read_text(encoding="utf-8")


def test_template_create_does_not_replace_an_existing_note(monkeypatch, tmp_path):
    """The route saved the rendered template with no precondition at all.

    An Agent asking for `notePath` that already exists destroyed that text. Creating
    from a template is a create, so it now carries the same `if_absent` precondition
    the notes route uses (§5.1: no legacy route keeps an unconditional overwrite).
    """
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "template-clash")
    (notes / "_templates").mkdir(parents=True, exist_ok=True)
    (notes / "_templates" / "人物.md").write_text("# {{title}}\n", encoding="utf-8")
    (notes / "人物").mkdir(parents=True, exist_ok=True)
    target = notes / "人物" / "已有.md"
    target.write_text("# 作者写了三万字\n", encoding="utf-8")

    created = client.post(
        "/api/templates/create-note?project_id=" + project_id,
        json={"templateName": "人物", "notePath": "人物/已有.md"},
    )

    assert created.status_code == 409, created.text
    assert created.json()["detail"]["code"] == "already_exists"
    assert target.read_text(encoding="utf-8") == "# 作者写了三万字\n"


def test_note_save_replay_does_not_rerun_create_or_save_hooks(monkeypatch, tmp_path):
    from backend.http.routers import workspace as workspace_routes

    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "note-hook-replay")

    class Hooks:
        def __init__(self):
            self.create_calls = 0
            self.save_calls = 0

        def dispatch(self, event, **payload):
            if event == "on_note_create":
                self.create_calls += 1
                return payload["initial_content"] + "\ncreated\n"
            if event == "on_note_save":
                self.save_calls += 1
                return payload["content"] + f"save-{self.save_calls}\n"
            return payload.get("content")

    hooks = Hooks()
    monkeypatch.setattr(workspace_routes, "get_plugin_manager", lambda: hooks)
    payload = {"content": "# A\n", "if_absent": True, "operation_id": "note-hook-replay-1"}

    first = client.post(f"/api/notes/a.md?project_id={project_id}", json=payload)
    replay = client.post(f"/api/notes/a.md?project_id={project_id}", json=payload)

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["replayed"] is True
    assert (notes / "a.md").read_text(encoding="utf-8") == "# A\n\ncreated\nsave-1\n"
    assert (hooks.create_calls, hooks.save_calls) == (1, 1)


def test_template_note_replay_does_not_rerun_save_hook(monkeypatch, tmp_path):
    from backend.http.routers import workspace as workspace_routes

    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "template-hook-replay")
    (notes / "_templates").mkdir(parents=True, exist_ok=True)
    (notes / "_templates" / "人物.md").write_text("# {{title}}\n", encoding="utf-8")

    class Hooks:
        def __init__(self):
            self.save_calls = 0

        def dispatch(self, event, **payload):
            if event == "on_note_save":
                self.save_calls += 1
                return payload["content"] + f"hook-{self.save_calls}\n"
            return payload.get("initial_content") or payload.get("content")

    hooks = Hooks()
    monkeypatch.setattr(workspace_routes, "get_plugin_manager", lambda: hooks)
    payload = {
        "templateName": "人物",
        "notePath": "人物/新人物.md",
        "operation_id": "template-hook-replay-1",
    }

    first = client.post(f"/api/templates/create-note?project_id={project_id}", json=payload)
    replay = client.post(f"/api/templates/create-note?project_id={project_id}", json=payload)

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["replayed"] is True
    assert (notes / "人物/新人物.md").read_text(encoding="utf-8") == "# 新人物\nhook-1\n"
    assert hooks.save_calls == 1


@pytest.mark.parametrize("kind", ["trash", "restore"])
def test_an_interrupted_move_stays_queryable_instead_of_claiming_a_result(tmp_path, monkeypatch, kind):
    """The filesystem and SQLite do not share a commit, so a torn operation must be *unknown*.

    Reporting `failed` here would be a guess that invites a blind retry, and the
    retry could then overwrite whatever the interrupted attempt had already moved.
    """
    service, root = _service_for(tmp_path, f"torn-{kind}")
    write(root, "a.md", "# A\n")
    service.register_existing()

    def explode(*args, **kwargs):
        raise OSError("disk went away mid-rename")

    if kind == "trash":
        monkeypatch.setattr("os.replace", explode)
        with pytest.raises(OSError):
            service.trash("a.md", operation_id="torn-1")
        operation_id = "torn-1"
    else:
        entry = service.trash("a.md", operation_id="torn-prep")
        monkeypatch.setattr("os.replace", explode)
        with pytest.raises(OSError):
            service.restore(entry["trash_id"], operation_id="torn-2")
        operation_id = "torn-2"

    operation = service.operation_status(operation_id)
    assert operation["status"] == "outcome_unknown", operation
    assert operation["error_code"] in {"trash_interrupted", "restore_interrupted"}
    # Nothing half-moved: the bytes are still where the last *confirmed* step left
    # them, which for a failed trash is the project and for a failed restore the trash.
    assert (root / "a.md").exists() is (kind == "trash")


def test_retrying_an_interrupted_operation_is_refused_not_retried(tmp_path, monkeypatch):
    """A `running` journal row means a process may still be holding the write."""
    service, root = _service_for(tmp_path, "running-guard")
    write(root, "a.md", "# A\n")
    service.register_existing()
    service.documents.begin_operation(
        "stuck-1", document_id=None, path="a.md", kind="trash", args_hash="x"
    )

    with pytest.raises(StoryStateError, match="outcome unknown"):
        service.trash("a.md", operation_id="stuck-1")
    assert (root / "a.md").read_text(encoding="utf-8") == "# A\n"



# ── T10: the tree reads through the legacy listing, so writes must refresh it ──
def test_a_document_written_by_the_service_shows_up_in_the_notes_listing(monkeypatch, tmp_path):
    """`GET /api/notes` is a cached directory scan; the service must not leave it stale.

    The tree loads from that listing, so an import that wrote the file but not the
    cache produced a document that exists on disk, has an identity, and is invisible to
    the author.
    """
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "listing-stale")
    # Prime the scan cache the way an open workspace does: list first, then write.
    assert client.get(f"/api/notes?project_id={project_id}").json()["notes"] == []

    imported = client.post(
        "/api/documents/import",
        params={"project_id": project_id},
        json={"batch_id": "ui-drop", "items": [{"path": "导入/一章.md", "content": "# 一\n"}]},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["items"][0]["status"] == "imported"
    assert (notes / "导入" / "一章.md").is_file()

    listed = client.get("/api/notes", params={"project_id": project_id}).json()
    assert [note["path"] for note in listed["notes"]] == ["导入/一章.md"]
    assert listed["folders"] == ["导入"]


def test_a_document_saved_by_the_service_shows_the_new_size_in_the_listing(monkeypatch, tmp_path):
    client, project_id, notes = _notes_client(monkeypatch, tmp_path, "listing-save")
    (notes / "稿.md").write_text("# 短\n", encoding="utf-8")
    client.post("/api/documents/scan", params={"project_id": project_id})
    assert client.get(f"/api/notes?project_id={project_id}").json()["notes"][0]["size"] > 0
    # 版本戳的域是"文档的那串文本"（`backend/story_documents.py#content_fingerprint` 收 str，
    # 服务侧用 `read_text` 喂它，换行已归一），不是文件的原始字节：
    # Windows 上 `write_text` 落的是 CRLF，按字节哈希就和产品声明的那一格对不上，
    # 于是导入被当成外部改动（conflict）。这里按同一个域算，断言本身不放宽。
    fingerprint = hashlib.sha256(
        (notes / "稿.md").read_text(encoding="utf-8").encode("utf-8")
    ).hexdigest()

    saved = client.post(
        "/api/documents/import",
        params={"project_id": project_id},
        json={
            "batch_id": "ui-save",
            "conflict": "overwrite",
            "items": [{"path": "稿.md", "content": "# 长得多的一行\n" * 40, "expected_fingerprint": fingerprint}],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["items"][0]["status"] == "imported"

    note = next(item for item in client.get("/api/notes", params={"project_id": project_id}).json()["notes"] if item["path"] == "稿.md")
    assert note["size"] == (notes / "稿.md").stat().st_size


# ── T12: a cheap "what version is on disk right now" read ──────────────────
#
# Autosave needs to notice an external edit *before* it overwrites it, and the
# document listing carries no content version (the `documents` table stores
# identity and path only). So the check must be one small read per open document,
# never a full-text fetch.
def test_version_probe_reports_the_disk_version(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "章节/第一章.md", "# 第一章\n")
    document_id = service.register_document("章节/第一章.md")["document_id"]

    probe = service.version_probe(document_id)

    assert probe["path"] == "章节/第一章.md"
    assert probe["exists"] is True
    assert probe["trashed"] is False
    assert probe["escaped"] is False
    assert probe["content_fingerprint"] == hashlib.sha256("# 第一章\n".encode("utf-8")).hexdigest()
    assert probe["size"] == len("# 第一章\n".encode("utf-8"))


def test_version_probe_changes_when_someone_else_writes(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "# 作者写的\n")
    document_id = service.register_document("a.md")["document_id"]
    before = service.version_probe(document_id)["content_fingerprint"]

    (root / "a.md").write_text("# 外部编辑器改的\n", encoding="utf-8")

    after = service.version_probe(document_id)
    assert after["content_fingerprint"] != before
    assert after["content_fingerprint"] == hashlib.sha256("# 外部编辑器改的\n".encode("utf-8")).hexdigest()


def test_version_probe_of_a_missing_file_is_a_state_not_an_error(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "# A\n")
    document_id = service.register_document("a.md")["document_id"]
    (root / "a.md").unlink()

    probe = service.version_probe(document_id)

    assert probe["exists"] is False
    assert probe["content_fingerprint"] is None


def test_version_probe_of_a_trashed_document_says_trashed(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    write(root, "a.md", "# A\n")
    document_id = service.register_document("a.md")["document_id"]
    service.trash("a.md", operation_id="op-probe-trash")

    probe = service.version_probe(document_id)

    assert probe["trashed"] is True
    assert probe["exists"] is False


def test_version_probe_refuses_a_symlink_escape(tmp_path):
    service, root = make_service(tmp_path, "alpha")
    outside = tmp_path / "outside" / "outside.md"
    outside.parent.mkdir()
    outside.write_text("# 项目外\n", encoding="utf-8")
    # Only replace the parent after registration, as an external filesystem change.
    document_id = service.register_document("linked/outside.md")["document_id"]
    directory_link(root / "linked", outside.parent)

    probe = service.version_probe(document_id)

    assert probe["exists"] is False
    assert probe["content_fingerprint"] is None
    assert probe["escaped"] is True


def test_version_probe_of_an_unknown_document_is_none(tmp_path):
    service, _root = make_service(tmp_path, "alpha")
    assert service.version_probe("doc_missing") is None


def test_fingerprint_route_answers_with_the_disk_version(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = _create_project(client, "probe-route")
    notes = _notes_dir(tmp_path, project_id)
    (notes / "a.md").write_text("# 作者\n", encoding="utf-8")
    scan = client.post(f"/api/documents/scan?project_id={project_id}")
    document_id = client.get(f"/api/documents?project_id={project_id}").json()["documents"][0]["document_id"]
    assert scan.status_code == 200

    response = client.get(f"/api/documents/{document_id}/fingerprint?project_id={project_id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["exists"] is True
    assert body["content_fingerprint"] == hashlib.sha256("# 作者\n".encode("utf-8")).hexdigest()

    # An outside write is visible without transferring the text.
    (notes / "a.md").write_text("# 外部\n", encoding="utf-8")
    assert client.get(f"/api/documents/{document_id}/fingerprint?project_id={project_id}").json()[
        "content_fingerprint"
    ] != body["content_fingerprint"]


def test_fingerprint_route_is_scoped_to_one_project(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    alpha = _create_project(client, "probe-alpha")
    beta = _create_project(client, "probe-beta")
    notes = _notes_dir(tmp_path, alpha)
    (notes / "a.md").write_text("# A\n", encoding="utf-8")
    client.post(f"/api/documents/scan?project_id={alpha}")
    document_id = client.get(f"/api/documents?project_id={alpha}").json()["documents"][0]["document_id"]

    assert client.get(f"/api/documents/{document_id}/fingerprint?project_id={alpha}").status_code == 200
    assert client.get(f"/api/documents/{document_id}/fingerprint?project_id={beta}").status_code == 404
    assert client.get("/api/documents/doc_none/fingerprint?project_id={alpha}".format(alpha=alpha)).status_code == 404


def test_a_retried_save_answers_with_the_same_identity_fields(monkeypatch, tmp_path):
    """同一个 operation_id 重放必须回同一份答案，而不是 500。

    T07 的契约原话是"同一请求号重放不二次写盘、并回同一答案"，而服务层确实做到了；
    路由层却在重放分支上崩：`save_path` 的重放载荷只有
    {status, replayed, operation_id, path, content_fingerprint, error_code}，
    没有 `document_id`，而 `create_or_update_note` 无条件索引 `result["document_id"]`
    → KeyError → 500。命中者是自动保存的"答复没收到就用同一请求号再发一次"
    （`useAutosave.ts:102`：`pending.operationId ?? newOperationId()`）——
    作者那一次保存其实已经落地，却永远拿不到确认。
    发现路径：T20 §10.1 运行时链路 `agent-runtime.spec.ts` 的第二次播种撞到了同一条。
    """
    client = _client_for_vault(monkeypatch, tmp_path)
    project_id = _create_project(client, "retry-alpha")
    body = {"content": "# 第一章\n\n重放也要回身份。\n", "operation_id": "op-retry-1", "if_absent": True}

    first = client.post("/api/notes/第一章.md", params={"project_id": project_id}, json=body)
    assert first.status_code == 200, first.text
    created = first.json()
    assert created["document_id"]

    second = client.post("/api/notes/第一章.md", params={"project_id": project_id}, json=body)
    assert second.status_code == 200, second.text
    replayed = second.json()
    assert replayed["replayed"] is True
    assert replayed["document_id"] == created["document_id"]
    assert replayed["content_fingerprint"] == created["content_fingerprint"]
    # 重放不多写一版：磁盘上仍是那一份。
    listed = client.get("/api/documents", params={"project_id": project_id}).json()["documents"]
    assert len(listed) == 1
