"""普通派生表仓储的行为合同（SV02）。

要钉住的是「可重建的普通表」这一层自己该保证的事，而不是检索编排：

* 四张表是带 `project_id` 的普通表，没有 vec0/UDF，未加载扩展的连接也能 `PRAGMA table_info`/`SELECT`/`backup`；
* `read_status` 真正只读（不建表），而 legacy `story_rag_chunks` 的 provider-only 行永远不会被当成 ready；
* staging 用 revision CAS，坏 BLOB 与陈旧批次不留任何行；vectors/tokens 同事务替换；
* 发布要同时满足 project/root/config/revision 与 stage 完整性，未发布的 generation 不能查询；
* 查询只做前置资格（项目/space/state/content_hash 一致/允许路径/共同词元），不把整表 BLOB 拉进 Python，
  也不在远端语义向量上强加字面重合条件；
* 仓储自己会开事务，但被外层事务包住时绝不 commit。
"""

from __future__ import annotations

import math
import sqlite3
import struct

import pytest

from backend.story_rag_index_contracts import SourceStamp, decode_vector, encode_vector
from backend.story_rag_index_repository import (
    DENSE_CANDIDATE_SQL,
    RagIndexConflict,
    RagIndexRepository,
)
from backend.story_rag_index_schema import INDEX_TABLES, LEGACY_TABLE
from backend.story_state import StoryStateStore

REPO = __import__("pathlib").Path(__file__).resolve().parents[1]
DIMENSIONS = 4
ROOT_KEY = "root-alpha"
CONFIG_ID = "config-alpha"
SPACE_ID = "space-alpha"


def _store(tmp_path, project_id="alpha"):
    return StoryStateStore(tmp_path / "vault", project_id=project_id)


def _repo(tmp_path, project_id="alpha"):
    store = _store(tmp_path, project_id)
    repo = RagIndexRepository(store)
    repo.ensure_schema()
    return store, repo


def _stamp(path, content_hash="hash-a"):
    return SourceStamp(path=path, content_hash=content_hash, size=10, mtime_ns=1, ctime_ns=2)


def _chunk(index, values, *, text="chunk body", tokens=("共同",)):
    return {
        "chunk_index": index,
        "chunk_start": index * 100,
        "text": text,
        "embedding_blob": encode_vector(values, DIMENSIONS),
        "tokens": sorted(set(tokens)),
    }


def _begin(repo, *, generation_id="gen-1", revision=0, **over):
    payload = {
        "generation_id": generation_id,
        "root_key": ROOT_KEY,
        "config_id": CONFIG_ID,
        "space_id": SPACE_ID,
        "dimensions": DIMENSIONS,
        "expected_revision": revision,
    }
    payload.update(over)
    return repo.begin_generation(**payload)


def _rows(store, sql, params=()):
    connection = sqlite3.connect(store.knowledge_db_path)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute(sql, params)]
    finally:
        connection.close()


def _count(store, table, path):
    return _rows(
        store, f'SELECT count(*) AS n FROM "{table}" WHERE project_id = ? AND path = ?',
        (store.project_id, path),
    )[0]["n"]


def _tables(db_path):
    connection = sqlite3.connect(db_path)
    try:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        connection.close()


def _query(repo, *, generation_id="gen-1", allowed, query_tokens=("共同",), limit=10, values=(1, 0, 0, 0)):
    return repo.query_dense(
        generation_id=generation_id,
        space_id=SPACE_ID,
        query_blob=encode_vector(list(values), DIMENSIONS),
        allowed_paths=list(allowed),
        query_tokens=None if query_tokens is None else list(query_tokens),
        limit=limit,
        backend="python",
    )


def test_the_index_tables_are_plain_project_scoped_tables_readable_without_the_extension(tmp_path):
    store, repo = _repo(tmp_path)
    connection = sqlite3.connect(store.knowledge_db_path)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert set(INDEX_TABLES) <= tables
        assert [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE sql LIKE '%vec0%'")] == []
        for table in INDEX_TABLES:
            columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
            assert "project_id" in columns
            assert connection.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] == 0
        target = tmp_path / "plain-copy.sqlite3"
        copy = sqlite3.connect(target)
        connection.backup(copy)
        copy.close()
    finally:
        connection.close()
    assert target.stat().st_size > 0


def test_read_status_is_read_only_and_reports_missing(tmp_path):
    store = _store(tmp_path)
    repo = RagIndexRepository(store)
    status = repo.read_status(ROOT_KEY, CONFIG_ID)
    assert status["phase"] == "missing"
    assert status["tables_present"] is False
    assert status["active_generation"] is None and status["building_generation"] is None
    assert not (set(INDEX_TABLES) & _tables(store.knowledge_db_path)), "读状态不许建表"


def _seed_legacy_index(store, notes) -> None:
    """Write the *old* provider-only table shape, the way a pre-SV04 vault looked."""

    import json

    from backend.story_rag import _note_chunks
    from backend.story_rag_index_schema import ensure_legacy_rag_table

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


def test_read_status_never_promotes_a_legacy_index_to_ready(tmp_path):
    store, repo = _repo(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("山林与古树的故事", encoding="utf-8")
    _seed_legacy_index(store, notes)
    connection = sqlite3.connect(store.db_path)
    try:
        assert connection.execute(
            f"SELECT count(*) FROM {LEGACY_TABLE} WHERE project_id = ?", ("alpha",)
        ).fetchone()[0] > 0
    finally:
        connection.close()

    status = repo.read_status(ROOT_KEY, CONFIG_ID)
    assert status["tables_present"] is True
    assert status["phase"] == "missing", "只有 legacy 行时索引仍是 missing，不许冒充 ready"


def test_replace_document_refuses_a_stale_revision(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0,
        source=_stamp("notes/a.md"), chunks=[_chunk(0, [1, 0, 0, 0])],
    )
    with pytest.raises(RagIndexConflict):
        repo.replace_document(
            generation_id="gen-1", expected_revision=5,
            source=_stamp("notes/a.md"), chunks=[_chunk(7, [0, 1, 0, 0])],
        )
    staged = _rows(store, "SELECT chunk_index FROM story_rag_index_vectors WHERE project_id = ?", ("alpha",))
    assert [row["chunk_index"] for row in staged] == [0], "被拒的批次不许留下半行"


@pytest.mark.parametrize("blob", [b"\x00\x00\x00", struct.pack("<4f", 0.0, 0.0, 0.0, 0.0)])
def test_replace_document_refuses_an_invalid_blob_and_stages_nothing(tmp_path, blob):
    store, repo = _repo(tmp_path)
    _begin(repo)
    chunks = [{"chunk_index": 0, "chunk_start": 0, "text": "x", "embedding_blob": blob, "tokens": ["x"]}]
    with pytest.raises(ValueError):
        repo.replace_document(
            generation_id="gen-1", expected_revision=0, source=_stamp("notes/a.md"), chunks=chunks
        )
    assert _rows(store, "SELECT path FROM story_rag_index_documents") == []
    assert _rows(store, "SELECT path FROM story_rag_index_vectors") == []


def test_replace_document_swaps_vectors_and_tokens_in_one_write(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0, source=_stamp("notes/a.md", "hash-a"),
        chunks=[
            _chunk(0, [1, 0, 0, 0], tokens=("共同", "山林")),
            _chunk(1, [0, 1, 0, 0], tokens=("共同", "古树")),
        ],
    )
    assert _count(store, "story_rag_index_vectors", "notes/a.md") == 2
    assert _count(store, "story_rag_index_tokens", "notes/a.md") == 4
    assert decode_vector(
        _rows(store, "SELECT embedding_blob FROM story_rag_index_vectors WHERE chunk_index = 0")[0]["embedding_blob"],
        DIMENSIONS,
    ) == pytest.approx((1.0, 0.0, 0.0, 0.0))

    repo.replace_document(
        generation_id="gen-1", expected_revision=0, source=_stamp("notes/a.md", "hash-b"),
        chunks=[_chunk(0, [0, 0, 1, 0], tokens=("新词",))],
    )
    assert _count(store, "story_rag_index_vectors", "notes/a.md") == 1
    assert [row["token"] for row in _rows(store, "SELECT token FROM story_rag_index_tokens")] == ["新词"]
    document = _rows(store, "SELECT content_hash, state FROM story_rag_index_documents")[0]
    assert document["content_hash"] == "hash-b" and document["state"] == "ready"


def test_replace_document_accepts_an_empty_document_as_a_ready_row(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0, source=_stamp("notes/empty.md", "hash-empty"), chunks=[]
    )
    document = _rows(store, "SELECT path, state FROM story_rag_index_documents")[0]
    assert document == {"path": "notes/empty.md", "state": "ready"}
    assert _count(store, "story_rag_index_vectors", "notes/empty.md") == 0


def test_publish_generation_requires_the_exact_revision_config_and_manifest(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0,
        source=_stamp("notes/a.md", "hash-a"), chunks=[_chunk(0, [1, 0, 0, 0])],
    )
    manifest = repo.staged_manifest_hash("gen-1")
    with pytest.raises(RagIndexConflict):
        repo.publish_generation(
            generation_id="gen-1", expected_revision=3, expected_config_id=CONFIG_ID, manifest_hash=manifest
        )
    with pytest.raises(RagIndexConflict):
        repo.publish_generation(
            generation_id="gen-1", expected_revision=0, expected_config_id="other", manifest_hash=manifest
        )
    with pytest.raises(RagIndexConflict, match="manifest"):
        repo.publish_generation(
            generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID, manifest_hash="0" * 64
        )
    assert repo.read_status(ROOT_KEY, CONFIG_ID)["active_generation"] is None

    summary = repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID, manifest_hash=manifest
    )
    assert summary["active_generation"] == "gen-1" and summary["revision"] == 1
    assert repo.read_status(ROOT_KEY, CONFIG_ID)["phase"] == "ready"


def test_publish_generation_refuses_a_dirty_document_in_the_stage(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0,
        source=_stamp("notes/a.md", "hash-a"), chunks=[_chunk(0, [1, 0, 0, 0])],
    )
    manifest = repo.staged_manifest_hash("gen-1")
    connection = sqlite3.connect(store.knowledge_db_path)
    try:
        connection.execute(
            "UPDATE story_rag_index_documents SET state = 'dirty' WHERE project_id = ? AND path = ?",
            ("alpha", "notes/a.md"),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(RagIndexConflict, match="state"):
        repo.publish_generation(
            generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID, manifest_hash=manifest
        )


def test_an_unpublished_generation_is_not_queryable(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0,
        source=_stamp("notes/a.md", "hash-a"), chunks=[_chunk(0, [1, 0, 0, 0])],
    )
    with pytest.raises(RagIndexConflict, match="active"):
        _query(repo, allowed=["notes/a.md"])


def test_query_dense_applies_scope_state_hash_path_and_token_eligibility(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    staged = {
        "notes/a.md": [("hash-a", [_chunk(0, [1, 0, 0, 0]), _chunk(1, [0, 1, 0, 0])])],
        "notes/b.md": [("hash-b", [_chunk(0, [1, 1, 0, 0])])],
        "notes/hidden.md": [("hash-h", [_chunk(0, [1, 0, 0, 0])])],
        "notes/nomatch.md": [("hash-n", [_chunk(0, [1, 0, 0, 0], tokens=("无关词",))])],
        "notes/stale.md": [("hash-s", [_chunk(0, [1, 0, 0, 0])])],
        "notes/forged.md": [("hash-f", [_chunk(0, [1, 0, 0, 0])])],
    }
    for path, [(content_hash, chunks)] in staged.items():
        repo.replace_document(
            generation_id="gen-1", expected_revision=0,
            source=_stamp(path, content_hash), chunks=chunks,
        )
    manifest = repo.staged_manifest_hash("gen-1")
    repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID, manifest_hash=manifest
    )

    # 发布之后外部把两份文档判成不可用：一份 dirty，一份向量来源哈希对不上。
    connection = sqlite3.connect(store.knowledge_db_path)
    try:
        connection.execute(
            "UPDATE story_rag_index_documents SET state = 'dirty' WHERE project_id = ? AND path = ?",
            ("alpha", "notes/stale.md"),
        )
        connection.execute(
            "UPDATE story_rag_index_vectors SET content_hash = 'forged' WHERE project_id = ? AND path = ?",
            ("alpha", "notes/forged.md"),
        )
        connection.commit()
    finally:
        connection.close()

    hits = _query(repo, allowed=["notes/a.md", "notes/b.md", "notes/nomatch.md",
                                 "notes/stale.md", "notes/forged.md"])
    assert [hit.path for hit in hits] == ["notes/a.md", "notes/b.md"]
    assert hits[0].chunk_index == 0 and hits[0].similarity == pytest.approx(1.0)
    assert hits[0].content_hash == "hash-a" and hits[0].generation_id == "gen-1"
    assert hits[1].similarity == pytest.approx(1 / math.sqrt(2), rel=1e-6)
    assert hits[1].chunk_index == 0


def test_a_limit_keeps_only_the_best_documents(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    for path, values in (("notes/a.md", [1, 0, 0, 0]), ("notes/b.md", [1, 1, 0, 0]), ("notes/c.md", [0, 1, 0, 0])):
        repo.replace_document(
            generation_id="gen-1", expected_revision=0,
            source=_stamp(path, f"hash-{path[-5]}"), chunks=[_chunk(0, values)],
        )
    manifest = repo.staged_manifest_hash("gen-1")
    repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID, manifest_hash=manifest
    )
    hits = _query(repo, allowed=["notes/a.md", "notes/b.md", "notes/c.md"], limit=2)
    assert [hit.path for hit in hits] == ["notes/a.md", "notes/b.md"]


def test_a_remote_query_does_not_demand_a_literal_token_overlap(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0, source=_stamp("notes/nomatch.md", "hash-n"),
        chunks=[_chunk(0, [1, 0, 0, 0], tokens=("无关词",))],
    )
    manifest = repo.staged_manifest_hash("gen-1")
    repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID, manifest_hash=manifest
    )
    assert _query(repo, allowed=["notes/nomatch.md"]) == [], "本地向量仍要字面重合"
    assert [hit.path for hit in _query(repo, allowed=["notes/nomatch.md"], query_tokens=None)] == ["notes/nomatch.md"]


def test_query_dense_is_project_scoped(tmp_path):
    store_a, repo_a = _repo(tmp_path, "alpha")
    store_b, repo_b = _repo(tmp_path, "beta")
    for repo, content_hash in ((repo_a, "hash-a"), (repo_b, "hash-b")):
        _begin(repo)
        repo.replace_document(
            generation_id="gen-1", expected_revision=0,
            source=_stamp("notes/a.md", content_hash), chunks=[_chunk(0, [1, 0, 0, 0])],
        )
        repo.publish_generation(
            generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID,
            manifest_hash=repo.staged_manifest_hash("gen-1"),
        )
    assert [hit.content_hash for hit in _query(repo_a, allowed=["notes/a.md"])] == ["hash-a"]
    assert [hit.content_hash for hit in _query(repo_b, allowed=["notes/a.md"])] == ["hash-b"]


def test_an_empty_allowlist_returns_nothing(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0,
        source=_stamp("notes/a.md", "hash-a"), chunks=[_chunk(0, [1, 0, 0, 0])],
    )
    repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID,
        manifest_hash=repo.staged_manifest_hash("gen-1"),
    )
    assert _query(repo, allowed=[]) == []


def test_exact_ties_keep_a_stable_path_order(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    for path in ("notes/b.md", "notes/a.md"):
        repo.replace_document(
            generation_id="gen-1", expected_revision=0,
            source=_stamp(path, f"hash-{path[-5]}"), chunks=[_chunk(0, [1, 0, 0, 0])],
        )
    repo.publish_generation(
        generation_id="gen-1", expected_revision=0, expected_config_id=CONFIG_ID,
        manifest_hash=repo.staged_manifest_hash("gen-1"),
    )
    hits = _query(repo, allowed=["notes/b.md", "notes/a.md"])
    assert [hit.path for hit in hits] == ["notes/a.md", "notes/b.md"], (
        "分数并列时必须按 path 稳定排序，不能把浮点差异伪装成语义差别"
    )


def test_the_dense_candidate_query_never_pulls_the_whole_vector_row():
    assert "SELECT *" not in DENSE_CANDIDATE_SQL
    assert "embedding_blob" in DENSE_CANDIDATE_SQL
    assert "v.text" not in DENSE_CANDIDATE_SQL
    source = (REPO / "backend" / "story_rag_index_repository.py").read_text(encoding="utf-8")
    assert "SELECT *" not in source


def test_the_repository_never_vacuums_or_deletes_across_projects():
    """清理只能按项目行做：没有全库 DELETE，也没有定时 VACUUM。

    `temp.` 上的 DELETE 是本次查询自己的资格行清理，不属于项目数据。
    """

    source = (REPO / "backend" / "story_rag_index_repository.py").read_text(encoding="utf-8")
    assert "VACUUM" not in source
    deletes = [statement for statement in source.split("DELETE FROM ")[1:] if not statement.startswith("temp.")]
    assert deletes, "expected project-scoped deletes"
    for statement in deletes:
        assert "project_id" in statement[:240], statement[:120]


def test_the_derived_schema_never_claims_the_authoritative_schema_version():
    source = (REPO / "backend" / "story_rag_index_schema.py").read_text(encoding="utf-8")
    assert "PRAGMA user_version" not in source, "派生版本只记在 heads.schema_version"


def test_a_helper_never_commits_an_outer_transaction(tmp_path):
    store, repo = _repo(tmp_path)
    with pytest.raises(RuntimeError):
        with repo.store.transaction(immediate=True):
            _begin(repo)
            repo.replace_document(
                generation_id="gen-1", expected_revision=0,
                source=_stamp("notes/a.md", "hash-a"), chunks=[_chunk(0, [1, 0, 0, 0])],
            )
            raise RuntimeError("abort the outer transaction")
    assert repo.read_status(ROOT_KEY, CONFIG_ID)["phase"] == "missing"
    assert _rows(store, "SELECT path FROM story_rag_index_documents") == []

    _begin(repo)
    repo.replace_document(
        generation_id="gen-1", expected_revision=0,
        source=_stamp("notes/a.md", "hash-a"), chunks=[_chunk(0, [1, 0, 0, 0])],
    )
    assert repo.read_status(ROOT_KEY, CONFIG_ID)["building_generation"] == "gen-1"


def test_begin_generation_refuses_a_second_builder_but_is_idempotent_for_itself(tmp_path):
    store, repo = _repo(tmp_path)
    _begin(repo)
    _begin(repo)
    with pytest.raises(RagIndexConflict, match="building"):
        _begin(repo, generation_id="gen-2")
