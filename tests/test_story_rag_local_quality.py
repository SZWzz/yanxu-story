"""本地哈希向量与本地重排序的质量判据（2026-12-11）。

这两件东西是"零配置默认"：没有 `llama-server` 的安装也靠它们检索。它们不是语义
模型，但至少不该把任意两段文字都算成相似。
"""

from __future__ import annotations

import hashlib

from backend.story_rag import (
    _rerank_candidates,
    builtin_local_embedding,
    embedding_spec,
)
from backend.story_state import StoryStateStore


def _cosine(left, right) -> float:
    return sum(a * b for a, b in zip(left, right))


def _store(tmp_path) -> StoryStateStore:
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    return store


# ── 符号：两个索引都要取符号 ─────────────────────────────────────────────


def _long_text(offset: int) -> str:
    """约 900 个互不相同的汉字。

    token 数量是关键：v1 的偏置随 token 数累积，短句上几乎看不出来（两段无关短句
    余弦只有 0.02），长文上才显形（真实语料 72 个 chunk 的中位是 0.548）。
    """

    return "".join(chr(0x4E00 + offset + index) for index in range(900))


def test_unrelated_long_texts_do_not_look_similar():
    """v1 只给第二个索引取符号，所有向量共享一个同向分量：任意两段余弦中位 0.548。"""

    texts = [_long_text(index * 900) for index in range(8)]
    vectors = [builtin_local_embedding(text) for text in texts]
    similarities = [
        _cosine(left, right)
        for left, right in __import__("itertools").combinations(vectors, 2)
    ]

    assert max(similarities) < 0.2


def test_the_first_hash_index_takes_a_sign_from_the_digest():
    """v1 的 `vector[first_index] += weight` 恒为正；v2 按 digest[0] 取符号。"""

    token = "灯塔"
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=16).digest()
    assert digest[0] & 1 == 0, "这个 token 的符号位是 0，正好用来钉住'第一个索引也要取符号'"
    index = int.from_bytes(digest[:8], "big") % 384

    assert builtin_local_embedding(token)[index] < 0


def test_a_vector_has_both_positive_and_negative_mass():
    """只给一个索引取符号时，向量几乎全是正数——那是"所有文档都像"的根。"""

    vector = builtin_local_embedding("灯塔熄了一刻，甲板上只剩风声。")

    assert any(value < 0 for value in vector)
    assert any(value > 0 for value in vector)


def test_a_text_is_closest_to_itself():
    text = "灯塔熄了一刻，甲板上只剩风声。"
    other = "他把玉佩收进袖中，转身走进雨里。"

    assert _cosine(builtin_local_embedding(text), builtin_local_embedding(text)) > 0.999
    assert _cosine(builtin_local_embedding(text), builtin_local_embedding(other)) < 0.2


# ── IDF：高频 token 不该主导方向 ─────────────────────────────────────────


def test_idf_prefers_the_document_with_the_rare_query_token():
    idf = {"的": 0.2, "灯": 2.5, "塔": 2.5, "灯塔": 2.5, "风": 2.5, "声": 2.5}
    query = builtin_local_embedding("灯塔", idf=idf)
    with_rare = builtin_local_embedding("灯塔 的 的 的", idf=idf)
    with_common = builtin_local_embedding("的 的 的 风 声", idf=idf)

    assert _cosine(query, with_rare) > _cosine(query, with_common)


def test_idf_does_not_change_the_direction_of_a_single_token():
    """IDF 只缩放权重，不改变 token 落在哪两维、取什么符号。"""

    plain = builtin_local_embedding("灯塔")
    weighted = builtin_local_embedding("灯塔", idf={"灯塔": 0.01, "灯": 0.01, "塔": 0.01})

    assert _cosine(plain, weighted) > 0.999


# ── 重排序：要真的改变顺序 ───────────────────────────────────────────────


def test_the_local_reranker_prefers_the_document_that_covers_the_query(tmp_path):
    """旧版 `0.62*fused + 0.23*词重叠` 与 fused 高度相关，实测不改变任何排序。"""

    store = _store(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("灯塔。", encoding="utf-8")
    (notes / "b.md").write_text(
        "灯塔 守灯台 灯座 钥匙 玉佩 全部都在这里。", encoding="utf-8"
    )
    candidates = [
        {"path": "a.md", "title": "a", "snippet": "灯塔。", "fused_score": 0.9},
        {
            "path": "b.md",
            "title": "b",
            "snippet": "灯塔 守灯台 灯座 钥匙 玉佩",
            "fused_score": 0.8,
        },
    ]

    ranked, trace = _rerank_candidates(store, "灯塔 钥匙", candidates, notes_root=notes)

    assert trace["status"] == "succeeded"
    assert ranked[0]["path"] == "b.md"


def test_the_local_reranker_saturates_long_documents(tmp_path):
    """旧版按查询长度归一：13 字和 686 字的段落重叠率都是 0.583。"""

    store = _store(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "short.md").write_text("灯塔 钥匙。", encoding="utf-8")
    (notes / "long.md").write_text(
        "灯塔 钥匙。" + "这一段讲的是别的事情，和主线无关。" * 40, encoding="utf-8"
    )
    candidates = [
        {"path": "short.md", "title": "short", "snippet": "灯塔 钥匙。", "fused_score": 0.8},
        {
            "path": "long.md",
            "title": "long",
            "snippet": "灯塔 钥匙。",
            "fused_score": 0.8,
        },
    ]

    ranked, _ = _rerank_candidates(store, "灯塔 钥匙", candidates, notes_root=notes)

    assert ranked[0]["path"] == "short.md"


# ── 旧模型名映射到新空间 ─────────────────────────────────────────────────


def test_the_legacy_local_model_name_maps_to_the_new_space(tmp_path):
    store = _store(tmp_path)
    embedding_spec(store)  # 建表
    with store._connect() as connection:
        connection.execute(
            "INSERT INTO story_embedding_settings"
            " (scope_id, provider, base_url, model, timeout_seconds, updated_at)"
            " VALUES ('__global__', 'builtin-local', '', 'storyide-local-hash-384', 30.0, '2026-01-01')"
        )

    assert embedding_spec(store).model == "storyide-local-hash-384-v2"


def test_the_new_space_has_a_different_config_id(tmp_path):
    """名字变了 `config_id` 才会变，旧索引才会按新空间重建。"""

    from backend.story_rag_index_contracts import config_id
    from backend.story_rag import EmbeddingSpec

    def spec(model: str) -> EmbeddingSpec:
        return EmbeddingSpec(
            provider="builtin-local",
            endpoint="",
            model=model,
            requested_dimensions=None,
            preprocessing_version="v1",
            chunk_size=1200,
            chunk_overlap=120,
        )

    assert config_id(spec("storyide-local-hash-384")) != config_id(
        spec("storyide-local-hash-384-v2")
    )
