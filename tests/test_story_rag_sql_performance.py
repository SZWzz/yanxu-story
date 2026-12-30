"""Distance-call budgets on the actual native repository query and a real vault."""

from collections import Counter
import sqlite3

import pytest

from backend import story_rag_index_repository as repository
from backend.story_rag_index_contracts import SourceStamp, encode_vector
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_rag_native import BACKEND_NATIVE, prepare_native
from backend.story_state import StoryStateStore
from test_story_rag_native import _native_gate


DIMENSIONS = 4
GENERATION = "generation-alpha"
SPACE = "space-alpha"
CONFIG = "config-alpha"


def _blob(values):
    return encode_vector(values, DIMENSIONS)


def _publish(repo, documents):
    repo.ensure_schema()
    repo.begin_generation(
        generation_id=GENERATION, root_key="root-alpha", config_id=CONFIG,
        space_id=SPACE, dimensions=DIMENSIONS, expected_revision=0,
    )
    for path, chunks in documents.items():
        repo.replace_document(
            generation_id=GENERATION, expected_revision=0,
            source=SourceStamp(path=path, content_hash=f"hash-{path}", size=10, mtime_ns=1, ctime_ns=2),
            chunks=[{
                "chunk_index": index, "chunk_start": index * 100,
                "text": "fixture", "embedding_blob": _blob(values), "tokens": tokens,
            } for index, values, tokens in chunks],
        )
    repo.publish_generation(
        generation_id=GENERATION, expected_revision=0, expected_config_id=CONFIG,
        manifest_hash=repo.staged_manifest_hash(GENERATION),
    )


@pytest.fixture
def counted_repository(tmp_path, monkeypatch):
    _native_gate()
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "auto")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    repo = RagIndexRepository(store)
    documents = {
        # Unique BLOBs let the counter identify each chunk, including exact ties.
        "a.md": [(2, [2, 0, 0, 0], ["common", "extra"]),
                 (1, [1, 0, 0, 0], ["common", "extra"]),
                 (0, [0, 1, 0, 0], ["common"]),
                 (3, [11, 0, 0, 0], ["unrelated"])],
        "b.md": [(0, [3, 0, 0, 0], ["common"])],
        "c.md": [(0, [1, 1, 0, 0], ["common"])],
        "hidden.md": [(0, [4, 0, 0, 0], ["common"])],
        "nomatch.md": [(0, [5, 0, 0, 0], ["unrelated"])],
        "dirty.md": [(0, [6, 0, 0, 0], ["common"])],
        "hash.md": [(0, [7, 0, 0, 0], ["common"])],
        "space.md": [(0, [8, 0, 0, 0], ["common"])],
        "generation.md": [(0, [9, 0, 0, 0], ["common"])],
    }
    _publish(repo, documents)
    other = RagIndexRepository(StoryStateStore(tmp_path / "vault", project_id="beta"))
    _publish(other, {"a.md": [(3, [10, 0, 0, 0], ["common", "foreign"])]})
    with repo.store.transaction(immediate=True) as connection:
        connection.execute(
            "UPDATE story_rag_index_documents SET state = 'dirty' WHERE project_id = 'alpha' AND path = 'dirty.md'"
        )
        connection.execute(
            "UPDATE story_rag_index_vectors SET content_hash = 'forged' WHERE project_id = 'alpha' AND path = 'hash.md'"
        )
        connection.execute(
            "UPDATE story_rag_index_vectors SET space_id = 'other' WHERE project_id = 'alpha' AND path = 'space.md'"
        )
        for table in ("documents", "vectors", "tokens"):
            connection.execute(
                f"UPDATE story_rag_index_{table} SET generation_id = 'retired' "
                "WHERE project_id = 'alpha' AND path = 'generation.md'"
            )
        connection.executemany(
            "INSERT INTO story_rag_index_tokens (project_id, generation_id, path, chunk_index, token) "
            "VALUES ('alpha', 'retired', 'a.md', 3, ?)",
            [("common",), ("retired",)],
        )

    # Delegate counted calls to the real native function on a separate connection.
    # The repository still resolves/loads the real extension on its own connection.
    scorer = sqlite3.connect(":memory:")
    assert prepare_native(scorer, policy="auto")["backend"] == BACKEND_NATIVE
    calls = Counter()
    original_prepare = repository.prepare_native

    def counted_distance(blob, query_blob):
        calls[bytes(blob)] += 1
        return scorer.execute("SELECT vec_distance_cosine(?, ?)", (blob, query_blob)).fetchone()[0]

    def instrument(connection, *, policy):
        resolution = original_prepare(connection, policy=policy)
        if resolution["backend"] == BACKEND_NATIVE:
            connection.create_function("vec_distance_cosine", 2, counted_distance, deterministic=True)
        return resolution

    monkeypatch.setattr(repository, "prepare_native", instrument)
    allowed = [path for path in documents if path != "hidden.md"]
    try:
        yield repo, calls, allowed
    finally:
        scorer.close()


@pytest.mark.parametrize("tokens,limit", [
    (["common", "extra"], 10), (["common", "common", "extra"], 10), (["common"], 2), (None, 10),
])
def test_native_scores_each_eligible_chunk_once_without_changing_winners(counted_repository, tokens, limit):
    repo, calls, allowed = counted_repository
    hits = repo.query_dense(
        generation_id=GENERATION, space_id=SPACE, query_blob=_blob([1, 0, 0, 0]),
        allowed_paths=allowed, query_tokens=tokens, limit=limit, backend="sqlite-vec",
    )
    expected = [("a.md", 1, 1.0), ("b.md", 0, 1.0), ("c.md", 0, 2 ** -0.5)]
    eligible = [[2, 0, 0, 0], [1, 0, 0, 0], [0, 1, 0, 0], [3, 0, 0, 0], [1, 1, 0, 0]]
    if tokens is None:
        expected.insert(2, ("nomatch.md", 0, 1.0))
        eligible.extend([[11, 0, 0, 0], [5, 0, 0, 0]])
    assert [(hit.path, hit.chunk_index) for hit in hits] == [(path, index) for path, index, _ in expected[:limit]]
    assert [hit.similarity for hit in hits] == pytest.approx([score for _, _, score in expected[:limit]], rel=1e-6)
    assert all(hit.content_hash == f"hash-{hit.path}" and hit.generation_id == GENERATION for hit in hits)
    assert [hit.chunk_start for hit in hits] == [hit.chunk_index * 100 for hit in hits]
    expected_calls = Counter({_blob(values): 1 for values in eligible})
    assert calls == expected_calls, f"distance calls must be one per eligible chunk: {list(calls.values())}"


@pytest.mark.parametrize("empty", ["paths", "tokens"])
def test_native_scores_no_chunks_for_an_empty_eligibility_set(counted_repository, empty):
    repo, calls, allowed = counted_repository
    hits = repo.query_dense(
        generation_id=GENERATION, space_id=SPACE, query_blob=_blob([1, 0, 0, 0]),
        allowed_paths=[] if empty == "paths" else allowed,
        query_tokens=[] if empty == "tokens" else ["common"], limit=10, backend="sqlite-vec",
    )
    assert hits == []
    assert calls == Counter()


@pytest.mark.parametrize("tokens", [["extra"], ["foreign"], ["retired"]])
def test_token_qualification_is_per_chunk_project_and_generation(counted_repository, tokens):
    repo, calls, allowed = counted_repository
    hits = repo.query_dense(
        generation_id=GENERATION, space_id=SPACE, query_blob=_blob([1, 0, 0, 0]),
        allowed_paths=allowed, query_tokens=tokens, limit=10, backend="sqlite-vec",
    )
    if tokens == ["extra"]:
        assert [(hit.path, hit.chunk_index) for hit in hits] == [("a.md", 1)]
        assert calls == Counter({_blob([1, 0, 0, 0]): 1, _blob([2, 0, 0, 0]): 1})
    else:
        assert hits == []
        assert calls == Counter()


def test_other_query_and_project_tokens_never_expand_eligibility(counted_repository):
    repo, calls, allowed = counted_repository
    params = {
        "query_token": "plan-query", "project_id": "alpha", "generation_id": GENERATION,
        "space_id": SPACE, "use_token_guard": 1, "query_blob": _blob([1, 0, 0, 0]), "limit": 10,
    }
    with repo.store._connect() as connection:
        repository.prepare_native(connection, policy="auto")
        connection.execute(repository._TEMP_PATHS_DDL)
        connection.execute(repository._TEMP_TOKENS_DDL)
        connection.executemany(
            "INSERT INTO temp.rag_query_paths (query_token, project_id, path) VALUES ('plan-query', 'alpha', ?)",
            [(path,) for path in allowed],
        )
        connection.executemany(
            "INSERT INTO temp.rag_query_tokens (query_token, project_id, token) VALUES (?, ?, ?)",
            [("plan-query", "alpha", "common"), ("plan-query", "alpha", "extra"),
             ("other-query", "alpha", "unrelated"), ("plan-query", "beta", "unrelated")],
        )
        rows = connection.execute(repository.DENSE_CANDIDATE_NATIVE_SQL, params).fetchall()
    assert [(row["path"], row["chunk_index"]) for row in rows] == [("a.md", 1), ("b.md", 0), ("c.md", 0)]
    assert sum(calls.values()) == 5
