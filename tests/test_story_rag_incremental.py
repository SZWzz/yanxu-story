"""按文件增量刷新与暖查询成本（SV05）。

这里量的是「索引跟不跟正文走」以外的那半句：**跟得动不动全部正文**。

* 暖的 dense 查询只看变化文件的 metadata，不重读未改正文（第二次查询的正文读取只能来自
  返回结果的片段窗口）；
* 改一篇只重嵌那一篇的片段；同大小写回靠 ctime 识别；时间戳被抹平时只有**深度对账**能发现；
* 空文件记录为无 chunk 的 ready 文档，不向 Provider 发空字符串；
* inline 预算超了就报 `refresh_required` 并保持 dirty，不静默截断后标 ready（显式 full 才建齐）；
* 文件读失败进 coverage/errors，不存在根不冒充「空库成功」；
* 作者保存/垃圾箱动作只标 dirty，不调用 Provider；失败不改判作者保存。
"""

from __future__ import annotations

import pathlib
import sqlite3

import pytest

import backend.story_rag as story_rag
from backend.story_rag import _dense_search
from backend.story_rag_index_service import INLINE_MAX_FILES
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_state import StoryStateStore


def _project(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    notes = tmp_path / ".storyide" / "projects" / "alpha" / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return store, notes


def _write(notes, relative, content):
    target = notes / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _spy_embeddings(monkeypatch):
    seen: list[str] = []
    original = story_rag._embed_texts

    def spy(store, texts, idf=None):
        seen.extend(str(text) for text in texts)
        return original(store, texts, idf)

    monkeypatch.setattr(story_rag, "_embed_texts", spy)
    return seen


def _count_text_reads(monkeypatch):
    reads: list[str] = []
    original = pathlib.Path.read_text

    def counting(self, *args, **kwargs):
        reads.append(str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", counting)
    return reads


def _stored_state(store, path):
    with RagIndexRepository(store).store._connect() as connection:
        row = connection.execute(
            "SELECT state FROM story_rag_index_documents WHERE project_id = ? AND path = ?",
            (store.project_id, path),
        ).fetchone()
    return None if row is None else str(row["state"])


def test_a_warm_dense_query_does_not_read_unchanged_notes(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    for index in range(6):
        _write(notes, f"n{index}.md", f"灯塔材料 {index}。" * 60)
    first, _, _ = _dense_search(notes, store, "灯塔", limit=2)
    assert first, "冷查询应当建出索引"

    reads = _count_text_reads(monkeypatch)
    second, trace, index = _dense_search(notes, store, "灯塔", limit=2)

    note_reads = {pathlib.Path(path).name for path in reads if str(notes) in path}
    returned = {str(item["path"]) for item in second}
    assert note_reads <= returned, f"暖查询读了没有返回的正文：{sorted(note_reads)}"
    assert len(note_reads) <= 2, f"未改一篇却读了 {len(note_reads)} 篇正文"
    assert trace["deep_reconciled"] is False
    assert index["updated_chunks"] == 0


def test_only_the_changed_document_is_reembedded(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    for index in range(3):
        _write(notes, f"n{index}.md", f"灯塔材料 {index}。" * 60)
    story_rag.ensure_rag_index(notes, store)

    seen = _spy_embeddings(monkeypatch)
    _write(notes, "n1.md", "信标整夜没灭。" * 60)
    index = story_rag.ensure_rag_index(notes, store)

    assert seen, "改了正文却没有重新嵌入"
    assert all("信标" in text for text in seen), f"只该重嵌改过那一篇的片段：{seen[:3]}"
    assert index["updated_chunks"] == 1
    assert index["chunk_count"] == 3, "未改的两篇不该被重新嵌入"


def test_a_same_size_edit_is_caught_by_the_file_metadata(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "n.md", "灯塔是三月修的。")
    first, _, _ = _dense_search(notes, store, "灯塔", limit=5)
    assert first and "三月" in first[0]["snippet"], first

    _write(notes, "n.md", "灯塔是秋天修的。")  # 同字节数，只有 ctime 会变
    second, _, index = _dense_search(notes, store, "秋天", limit=5)
    assert index["updated_chunks"] == 1, index
    assert any("秋天" in item["snippet"] for item in second), second
    assert all("三月" not in item["snippet"] for item in second), second


def test_a_tampered_stamp_is_only_caught_by_the_deep_reconcile(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "n.md", "灯塔是三月修的。")
    _dense_search(notes, store, "灯塔", limit=5)

    _write(notes, "n.md", "信标是秋天修的。")
    info = (notes / "n.md").stat()
    with RagIndexRepository(store).store._connect() as connection:  # 伪造一份"看起来没变"的 stamp
        connection.execute(
            "UPDATE story_rag_index_documents SET size = ?, mtime_ns = ?, ctime_ns = ? "
            "WHERE project_id = ? AND path = ?",
            (int(info.st_size), int(info.st_mtime_ns), int(info.st_ctime_ns), store.project_id, "n.md"),
        )

    warm, _, index = _dense_search(notes, store, "信标", limit=5)
    assert warm == [], f"拿旧向量配了新原文：{warm}"
    assert index["deep_reconciled"] is False

    story_rag.ensure_rag_index(notes, store, full=True)
    fixed, _, _ = _dense_search(notes, store, "信标", limit=5)
    assert any("秋天" in item["snippet"] for item in fixed), fixed


def test_an_empty_file_is_ready_without_asking_the_provider(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    _write(notes, "empty.md", "")
    _write(notes, "full.md", "灯塔规则。")

    seen = _spy_embeddings(monkeypatch)
    index = story_rag.ensure_rag_index(notes, store, full=True)

    assert "" not in seen, "空文档不许把空字符串发给 Provider"
    assert all(text for text in seen)
    assert index["ready_documents"] == 2
    assert _stored_state(store, "empty.md") == "ready"


def test_the_inline_budget_reports_refresh_required_instead_of_truncating(tmp_path):
    store, notes = _project(tmp_path)
    for index in range(INLINE_MAX_FILES + 4):
        _write(notes, f"n{index:02d}.md", f"灯塔材料 {index}。" * 30)

    inline = story_rag.ensure_rag_index(notes, store)
    assert inline["refresh_required"] is True
    assert inline["ready_documents"] == INLINE_MAX_FILES
    assert inline["total_documents"] == INLINE_MAX_FILES + 4
    assert inline["phase"] == "dirty", inline

    done = story_rag.ensure_rag_index(notes, store, full=True)
    assert done["refresh_required"] is False
    assert done["ready_documents"] == INLINE_MAX_FILES + 4
    assert done["phase"] == "ready", done


def test_an_unreadable_file_is_recorded_as_coverage_not_as_an_empty_success(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    _write(notes, "bad.md", "灯塔")
    _write(notes, "good.md", "灯塔规则。")

    original = pathlib.Path.read_text

    def flaky(self, *args, **kwargs):
        if self.name == "bad.md":
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "not utf-8")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", flaky)
    index = story_rag.ensure_rag_index(notes, store)

    assert index["error_count"] == 1, index
    assert index["errors"][0]["reason"] == "read_failed"
    assert str(notes) not in str(index["errors"]), "错误里不许带机器路径"
    assert index["ready_documents"] == 1
    assert index["phase"] == "dirty"


def test_a_missing_root_is_not_reported_as_an_empty_success(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    index = story_rag.ensure_rag_index(tmp_path / "missing-notes", store)
    assert index["phase"] == "empty"
    assert index["generation_id"] is None
    assert index["chunk_count"] == 0


def test_external_rename_and_delete_reconcile_without_an_api_write(tmp_path):
    store, notes = _project(tmp_path)
    _write(notes, "a.md", "灯塔熄了一刻。")
    _write(notes, "b.md", "盐帮欠的是血债。")
    _dense_search(notes, store, "灯塔", limit=5)

    (notes / "a.md").rename(notes / "c.md")
    (notes / "b.md").unlink()
    after = story_rag.ensure_rag_index(notes, store)

    assert after["ready_documents"] == 1
    assert after["removed_documents"] == 1 or after["ready_documents"] == 1
    with RagIndexRepository(store).store._connect() as connection:
        paths = {
            str(row["path"])
            for row in connection.execute(
                "SELECT path FROM story_rag_index_documents WHERE project_id = ?", (store.project_id,)
            )
        }
    assert paths == {"c.md"}, paths


def test_embedding_batches_never_exceed_the_cap(tmp_path, monkeypatch):
    store, notes = _project(tmp_path)
    for index in range(3):
        _write(notes, f"n{index}.md", f"灯塔材料 {index}。" * 400)

    sizes: list[int] = []
    original = story_rag._embed_texts

    def spy(store_arg, texts, idf=None):
        sizes.append(len(texts))
        return original(store_arg, texts, idf)

    monkeypatch.setattr(story_rag, "_embed_texts", spy)
    story_rag.ensure_rag_index(notes, store, full=True)

    assert sizes and max(sizes) <= 16, sizes


def test_an_author_save_marks_dirty_and_never_calls_the_provider(tmp_path, monkeypatch):
    from backend.document_service import DocumentService

    store, notes = _project(tmp_path)
    _write(notes, "n.md", "灯塔规则。")
    story_rag.ensure_rag_index(notes, store)
    assert _stored_state(store, "n.md") == "ready"

    seen = _spy_embeddings(monkeypatch)
    service = DocumentService(store, notes)
    fingerprint = service.current_fingerprint_by_path("n.md")
    service.save_path(
        "n.md", "信标整夜没灭。", expected_fingerprint=fingerprint, operation_id="op-save-1"
    )

    assert seen == [], "作者保存不许调用 embedding"
    assert _stored_state(store, "n.md") == "dirty"


def test_the_dirty_mark_is_recorded_by_a_legacy_connection_scope(tmp_path):
    """`mark_dirty` 走 store 事务，被外层 connection_scope 包住时也要真的落库。"""

    store, notes = _project(tmp_path)
    _write(notes, "n.md", "灯塔规则。")
    story_rag.ensure_rag_index(notes, store)

    with store.connection_scope():
        story_rag.rag_index_service(store).invalidate_paths(notes, ["n.md"])
    assert _stored_state(store, "n.md") == "dirty"


def test_a_deep_reconcile_does_not_re_embed_unchanged_files(tmp_path, monkeypatch):
    """深度对账只重读正文，不该把未改文件重新嵌入（否则每次深对账都变成全量重算）。"""

    store, notes = _project(tmp_path)
    for index in range(3):
        _write(notes, f"n{index}.md", f"灯塔材料 {index}。" * 30)
    story_rag.ensure_rag_index(notes, store, full=True)

    seen = _spy_embeddings(monkeypatch)
    again = story_rag.ensure_rag_index(notes, store, full=True)

    assert seen == [], f"深度对账把未改文件也重嵌了：{seen[:3]}"
    assert again["updated_chunks"] == 0, again
    assert again["ready_documents"] == 3
