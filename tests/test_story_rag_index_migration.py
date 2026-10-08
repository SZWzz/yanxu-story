"""旧 JSON 索引迁移到普通表 generation 的行为合同（SV02）。

legacy `story_rag_chunks` 的 `embedding_json` 是 **provider-only** 的历史行：它不知道自己属于哪个
向量空间。所以迁移不能把 JSON 直接转成 BLOB 就宣称「模型身份已知」——必须**通过模型回调重建**。
这些用例还钉住：

* 成功发布才清理**本项目**的 legacy 行，其他项目与作者权威数据不动；
* 迁移中断（事务回滚）时 legacy 表、作者行、Markdown 全部原样；
* 发布与被调用方的事务同进退。
"""

from __future__ import annotations

import hashlib
import sqlite3

import pytest

from backend.story_rag import cjk_tokens
from backend.story_rag_index_contracts import SourceStamp, decode_vector, encode_vector
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_rag_index_schema import INDEX_TABLES, LEGACY_TABLE, ensure_legacy_rag_table
from backend.story_state import StoryStateStore

DIMENSIONS = 4
ROOT_KEY = "root-legacy"
CONFIG_ID = "config-legacy"
SPACE_ID = "space-legacy"
EXCLUDED = {*INDEX_TABLES, LEGACY_TABLE}


def _seed_legacy_index(store, notes) -> None:
    """Write the *old* provider-only table shape, the way a pre-SV04 vault looked.

    The real migration target is an old vault on disk, so the fixture must be that old
    shape (JSON vectors with a provider label) rather than whatever the current code writes.
    """

    import json

    from backend.story_rag import _note_chunks

    chunks = _note_chunks(notes)
    with store.transaction(immediate=True) as connection:
        ensure_legacy_rag_table(connection)
        for item in chunks:
            connection.execute(
                f"INSERT INTO {LEGACY_TABLE} (id, project_id, path, chunk_index, content_hash, text, "
                "embedding_json, embedding_provider, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"{store.project_id}:{item['id']}", store.project_id, item["path"], item["chunk_index"],
                 item["content_hash"], item["text"], json.dumps([0.1, 0.2, 0.3, 0.4]),
                 "builtin-local", "2026-01-01T00:00:00Z"),
            )


def _legacy_store(tmp_path, project_id="alpha", texts=("山林与古树的故事", "城堡与星图", "秘密的线索")):
    store = StoryStateStore(tmp_path / "vault", project_id=project_id)
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    for index, text in enumerate(texts):
        (notes / f"doc-{index}.md").write_text(text, encoding="utf-8")
    _seed_legacy_index(store, notes)
    return store, notes


def _rows(store, sql, params=(), *, database="knowledge"):
    db_path = store.knowledge_db_path if database == "knowledge" else store.db_path
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute(sql, params).fetchall()]
    finally:
        connection.close()


def _legacy_count(store, *, database="knowledge"):
    db_path = store.knowledge_db_path if database == "knowledge" else store.db_path
    connection = sqlite3.connect(db_path)
    try:
        return connection.execute(
            f"SELECT count(*) FROM {LEGACY_TABLE} WHERE project_id = ?", (store.project_id,)
        ).fetchone()[0]
    finally:
        connection.close()


def _database_digest(db_path, excluded):
    """Hash every non-derived row, so "author data unchanged" is a measurement, not a claim."""

    connection = sqlite3.connect(db_path)
    digest = hashlib.sha256()
    try:
        tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        for table in tables:
            if table in excluded or table.startswith("sqlite_"):
                continue
            columns = [row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')]
            if not columns:
                continue
            projection = ", ".join(f'"{column}"' for column in columns)
            digest.update(table.encode("utf-8"))
            for row in connection.execute(f'SELECT {projection} FROM "{table}" ORDER BY {projection}'):
                digest.update(repr(tuple(row)).encode("utf-8"))
    finally:
        connection.close()
    return digest.hexdigest()


def _stage_all(repo, legacy, *, embed, dimensions=DIMENSIONS, generation_id="gen-1", expected_revision=0):
    repo.begin_generation(
        generation_id=generation_id, root_key=ROOT_KEY, config_id=CONFIG_ID, space_id=SPACE_ID,
        dimensions=dimensions, expected_revision=expected_revision,
    )
    grouped: dict[str, list[dict]] = {}
    for row in legacy:
        grouped.setdefault(row["path"], []).append(row)
    for path in sorted(grouped):
        rows = sorted(grouped[path], key=lambda item: item["chunk_index"])
        chunks = [
            {
                "chunk_index": row["chunk_index"],
                "chunk_start": row["chunk_index"] * 1080,
                "text": row["text"],
                "embedding_blob": encode_vector(embed(row["text"]), dimensions),
                "tokens": sorted(cjk_tokens(row["text"])),
            }
            for row in rows
        ]
        repo.replace_document(
            generation_id=generation_id, expected_revision=expected_revision,
            source=SourceStamp(path=path, content_hash=rows[0]["content_hash"], size=1, mtime_ns=1, ctime_ns=1),
            chunks=chunks,
        )


def _rebuild(repo, legacy, *, embed):
    _stage_all(repo, legacy, embed=embed)
    return repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID,
        manifest_hash=repo.staged_manifest_hash("gen-1"),
    )


def test_a_legacy_index_is_rebuilt_by_the_model_callback_not_by_the_stored_json(tmp_path):
    store, notes = _legacy_store(tmp_path)
    repo = RagIndexRepository(store)
    repo.ensure_schema()
    legacy = repo.legacy_chunks()
    assert legacy, "legacy fixture must contain chunks"
    assert all("embedding_json" not in row for row in legacy), "迁移读的合同里不许出现 provider-only JSON"

    seen: list[str] = []

    def embed(text):
        seen.append(text)
        return [1.0, 0.0, 0.0, 0.0]

    _rebuild(repo, legacy, embed=embed)
    assert sorted(seen) == sorted(row["text"] for row in legacy), "每一段 legacy 原文都要重新过模型回调"
    stored = _rows(store, "SELECT embedding_blob FROM story_rag_index_vectors WHERE project_id = ?", ("alpha",))
    assert len(stored) == len(legacy)
    for row in stored:
        assert decode_vector(row["embedding_blob"], DIMENSIONS) == pytest.approx((1.0, 0.0, 0.0, 0.0))


def test_publishing_cleans_only_this_projects_legacy_rows(tmp_path):
    store_a, notes = _legacy_store(tmp_path, "alpha")
    store_b = StoryStateStore(tmp_path / "vault", project_id="beta")
    _seed_legacy_index(store_b, notes)
    assert _legacy_count(store_a, database="story") > 0
    assert _legacy_count(store_b, database="story") > 0

    repo_a = RagIndexRepository(store_a)
    repo_a.ensure_schema()
    _rebuild(repo_a, repo_a.legacy_chunks(), embed=lambda text: [1.0, 0.0, 0.0, 0.0])

    assert _legacy_count(store_a) == 0, "本项目 legacy 行在成功发布后清理"
    assert _legacy_count(store_a, database="story") == 0, "迁移后旧副本已从 Story 清除"
    assert _legacy_count(store_b, database="story") > 0, "其他项目的 legacy 行必须保留"
    assert _rows(
        store_b, f"SELECT path FROM {LEGACY_TABLE} WHERE project_id = 'beta'", database="story"
    )


def test_an_interrupted_rebuild_leaves_legacy_author_rows_and_markdown_untouched(tmp_path):
    store, notes = _legacy_store(tmp_path)
    repo = RagIndexRepository(store)
    repo.ensure_schema()
    author_before = _database_digest(store.db_path, EXCLUDED)
    legacy_before = _legacy_count(store)
    markdown_before = {path.name: path.read_bytes() for path in notes.glob("*.md")}

    with pytest.raises(RuntimeError):
        with repo.store.transaction(immediate=True):
            _stage_all(repo, repo.legacy_chunks(), embed=lambda text: [1.0, 0.0, 0.0, 0.0])
            raise RuntimeError("rebuild interrupted")

    assert _legacy_count(store) == legacy_before, "回滚后 legacy 表原样保留"
    assert repo.read_status(ROOT_KEY, CONFIG_ID)["phase"] == "missing"
    assert _rows(store, "SELECT path FROM story_rag_index_documents") == []
    assert _database_digest(store.db_path, EXCLUDED) == author_before
    assert {path.name: path.read_bytes() for path in notes.glob("*.md")} == markdown_before


def _insert_author_row(store) -> None:
    """Write one row into an author-owned table, so 'not touched' can be measured."""

    connection = sqlite3.connect(store.db_path)
    try:
        connection.execute(
            "INSERT INTO projects (id, name, description, is_implicit, created_at, updated_at) "
            "VALUES (?, ?, ?, 0, '2026-10-05T00:00:00Z', '2026-10-05T00:00:00Z')",
            (store.project_id, "作者的书", "权威项目行"),
        )
        connection.commit()
    finally:
        connection.close()


def test_a_complete_rebuild_leaves_author_rows_and_markdown_unchanged(tmp_path):
    store, notes = _legacy_store(tmp_path)
    _insert_author_row(store)
    repo = RagIndexRepository(store)
    repo.ensure_schema()
    author_before = _database_digest(store.db_path, EXCLUDED)
    markdown_before = {path.name: path.read_bytes() for path in notes.glob("*.md")}

    summary = _rebuild(repo, repo.legacy_chunks(), embed=lambda text: [0.0, 1.0, 0.0, 0.0])

    assert summary["active_generation"] == "gen-1"
    assert _database_digest(store.db_path, EXCLUDED) == author_before, "重建不许改作者权威行"
    assert {path.name: path.read_bytes() for path in notes.glob("*.md")} == markdown_before
    assert repo.read_status(ROOT_KEY, CONFIG_ID)["phase"] == "ready"


def test_publication_rolls_back_with_the_callers_transaction(tmp_path):
    store, notes = _legacy_store(tmp_path)
    repo = RagIndexRepository(store)
    repo.ensure_schema()
    legacy = repo.legacy_chunks()
    _stage_all(repo, legacy, embed=lambda text: [1.0, 0.0, 0.0, 0.0])
    manifest = repo.staged_manifest_hash("gen-1")
    legacy_rows_before = _legacy_count(store)

    with pytest.raises(RuntimeError):
        with repo.store.transaction(immediate=True):
            repo.publish_generation(
                generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID,
                manifest_hash=manifest,
            )
            raise RuntimeError("the job finish failed")

    assert repo.read_status(ROOT_KEY, CONFIG_ID)["active_generation"] is None
    assert _legacy_count(store) == legacy_rows_before, "legacy 清理必须和 active 指针同进退"
