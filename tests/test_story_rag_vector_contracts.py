"""向量编码与完整向量空间身份的合同（SV01）。

这层要钉住两件事，因为后面所有 generation 与失效判断都建在它上面：

* 只有**已验证的有限 float32 小端表示**能进仓储 —— bool、NaN/Inf、float32 溢出、全零都拒，
  解码必须字节数精确；
* 身份分两层：`config_id` 绑配置（provider/规范化实际 endpoint/model/请求维度/预处理/切片），
  `vector_space_id` 再绑实际响应维度与编码版本。key、timeout、时间戳**不进**身份，否则轮换密钥
  会让整库失效。请求维度未知时不许把 `None` 当 384。
"""

from __future__ import annotations

import dataclasses
import math
import struct

import pytest

from backend.story_rag_index_contracts import (
    PREPROCESSING_VERSION,
    DenseHit,
    EmbeddingSpec,
    SourceStamp,
    config_id,
    decode_vector,
    encode_vector,
    normalize_endpoint,
    vector_space_id,
)


def spec(**over):
    base = {
        "provider": "openai-compatible",
        "endpoint": "https://embed.example.com/v1/embeddings",
        "model": "text-embedding-3",
        "requested_dimensions": None,
        "preprocessing_version": PREPROCESSING_VERSION,
        "chunk_size": 1200,
        "chunk_overlap": 120,
    }
    base.update(over)
    return EmbeddingSpec(**base)


def test_float32_round_trip_and_wrong_dimension():
    blob = encode_vector([0.25, -0.5, 0.75], 3)
    assert decode_vector(blob, 3) == pytest.approx((0.25, -0.5, 0.75))
    with pytest.raises(ValueError, match="dimension"):
        decode_vector(blob, 4)


def test_encoded_bytes_are_little_endian_float32():
    assert encode_vector([1.0, -2.5], 2) == struct.pack("<2f", 1.0, -2.5)
    assert len(encode_vector([0.5] * 8, 8)) == 32


@pytest.mark.parametrize(
    "vector",
    [
        [0.0, 0.0],
        [True, 1.0],
        [False, 0.0],
        [float("nan"), 1.0],
        [float("inf"), 1.0],
        [float("-inf"), 1.0],
    ],
)
def test_invalid_vector_is_not_encoded_as_success(vector):
    with pytest.raises(ValueError):
        encode_vector(vector, 2)


def test_float32_overflow_is_rejected_instead_of_packing_infinity():
    with pytest.raises(ValueError, match="float32"):
        encode_vector([1e39, 1.0], 2)


def test_decode_requires_exactly_the_declared_byte_length():
    with pytest.raises(ValueError, match="dimension"):
        decode_vector(b"\x00\x00\x00\x00\x00", 1)
    with pytest.raises(ValueError, match="dimension"):
        decode_vector(b"\x00\x00\x00", 1)


@pytest.mark.parametrize("dimensions", [0, -1, 1.5, True, False, "8"])
def test_dimensions_must_be_positive_integers_and_not_bools(dimensions):
    with pytest.raises(ValueError):
        encode_vector([1.0], dimensions)
    with pytest.raises(ValueError):
        decode_vector(b"\x00\x00\x00\x00", dimensions)


def test_a_vector_length_mismatch_is_rejected_before_packing():
    with pytest.raises(ValueError, match="dimension"):
        encode_vector([1.0, 2.0], 3)


def test_the_same_endpoint_normalizes_to_one_identity():
    assert normalize_endpoint("") == ""
    assert normalize_endpoint("HTTPS://Embed.Example.COM/v1/") == "https://embed.example.com/v1"
    assert config_id(spec(endpoint="HTTPS://Embed.Example.COM/v1/")) == config_id(
        spec(endpoint="https://embed.example.com/v1")
    )


@pytest.mark.parametrize(
    "mutation",
    [
        {"provider": "builtin-local"},
        {"endpoint": "https://other.example.com/v1/embeddings"},
        {"model": "text-embedding-3-large"},
        {"requested_dimensions": 768},
        {"preprocessing_version": "notes-chunk-v2"},
        {"chunk_size": 800},
        {"chunk_overlap": 60},
    ],
)
def test_each_configuration_change_reaches_the_identity(mutation):
    baseline = config_id(spec())
    assert config_id(spec(**mutation)) != baseline, mutation


def test_identity_functions_are_deterministic_sha256_hex():
    for value in (config_id(spec()), vector_space_id(spec(), 768)):
        assert len(value) == 64 and value == value.lower()
        assert all(character in "0123456789abcdef" for character in value)


def test_the_spec_carries_no_secret_or_timeout_field():
    assert {field.name for field in dataclasses.fields(EmbeddingSpec)} == {
        "provider",
        "endpoint",
        "model",
        "requested_dimensions",
        "preprocessing_version",
        "chunk_size",
        "chunk_overlap",
    }


def test_an_unknown_requested_dimension_is_never_read_as_384():
    unknown = spec(requested_dimensions=None)
    assert vector_space_id(unknown, 768) != vector_space_id(unknown, 384)
    assert vector_space_id(unknown, 768) != vector_space_id(spec(requested_dimensions=384), 768)


def test_the_space_identity_binds_the_encoding_and_actual_dimensions():
    assert config_id(spec()) == config_id(spec())
    assert vector_space_id(spec(), 768) != vector_space_id(spec(), 384)
    assert vector_space_id(spec(), 768) == vector_space_id(spec(), 768)
    for bad in (0, -3, 1.5, True):
        with pytest.raises(ValueError):
            vector_space_id(spec(), bad)


@pytest.mark.parametrize(
    "spec_over",
    [
        {"provider": ""},
        {"chunk_size": 0},
        {"chunk_size": True},
        {"chunk_overlap": -1},
        {"chunk_overlap": 1200},
        {"preprocessing_version": ""},
        {"requested_dimensions": 0},
        {"requested_dimensions": True},
        {"endpoint": "ftp://embed.example.com/v1"},
        {"endpoint": "https://user:secret@embed.example.com/v1"},
    ],
)
def test_an_invalid_spec_is_refused_instead_of_fingerprinted(spec_over):
    with pytest.raises(ValueError):
        config_id(spec(**spec_over))


def test_stamps_and_hits_are_frozen_value_objects():
    stamp = SourceStamp(path="notes/a.md", content_hash="a" * 64, size=120, mtime_ns=1, ctime_ns=2)
    assert stamp == SourceStamp(path="notes/a.md", content_hash="a" * 64, size=120, mtime_ns=1, ctime_ns=2)
    with pytest.raises(dataclasses.FrozenInstanceError):
        stamp.size = 121
    hit = DenseHit(
        path="notes/a.md", chunk_index=2, chunk_start=2160, content_hash="b" * 64,
        generation_id="gen-1", similarity=0.75,
    )
    assert hit.chunk_start == 2160 and math.isclose(hit.similarity, 0.75)
    with pytest.raises(dataclasses.FrozenInstanceError):
        hit.similarity = 0.5


def test_embedding_spec_reads_the_existing_settings_owner(tmp_path):
    from backend.story_rag import embedding_spec, update_embedding_settings
    from backend.story_state import StoryStateStore

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    default = embedding_spec(store)
    assert default.provider == "builtin-local"
    assert default.endpoint == ""
    assert default.model == "storyide-local-hash-384-v2"
    assert default.requested_dimensions is None
    assert (default.chunk_size, default.chunk_overlap) == (1200, 120)
    assert default.preprocessing_version == PREPROCESSING_VERSION
    local_config = config_id(default)

    update_embedding_settings(
        store,
        provider="openai-compatible",
        base_url="https://embed.example.com/v1/",
        model="text-embedding-3",
        api_key="sk-test-not-a-real-key",
        timeout_seconds=45.0,
    )
    configured = embedding_spec(store)
    assert configured.provider == "openai-compatible"
    assert configured.endpoint == "https://embed.example.com/v1/embeddings", "身份绑的是实际接线端点"
    assert config_id(configured) != local_config

    # 换 key / timeout 不改变向量空间身份：否则轮换密钥会让整库失效。
    first = config_id(configured)
    update_embedding_settings(store, api_key="sk-another-key", timeout_seconds=60.0)
    assert config_id(embedding_spec(store)) == first

    # endpoint 大小写与尾斜杠的等价写法得到同一身份。
    update_embedding_settings(store, base_url="HTTPS://Embed.Example.COM/v1")
    assert config_id(embedding_spec(store)) == first
