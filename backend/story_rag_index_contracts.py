"""The RAG index vector contract: validated float32 encoding and identity fingerprints.

Two identity layers, deliberately separate:

* ``config_id`` binds provider, canonicalised actual endpoint, model, requested
  dimensions, preprocessing/chunking version and chunk size/overlap.  It never
  binds API keys, timeouts or timestamps — rotating a key must not invalidate a
  whole library.
* ``vector_space_id`` additionally binds the actual response dimensions and the
  ``float32-le-v1`` encoding.  An unknown requested dimension must be settled by
  the first valid batch; it is never silently read as 384.
"""

from __future__ import annotations

import math
import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence
from urllib.parse import urlsplit

from .story_canonical import canonical_hash

PREPROCESSING_VERSION = "notes-chunk-v1"
CONFIG_ID_VERSION = 1
SPACE_ID_VERSION = 1
VECTOR_ENCODING = "float32-le-v1"


@dataclass(frozen=True)
class EmbeddingSpec:
    provider: str
    endpoint: str
    model: str
    requested_dimensions: int | None
    preprocessing_version: str
    chunk_size: int
    chunk_overlap: int


@dataclass(frozen=True)
class SourceStamp:
    path: str
    content_hash: str
    size: int
    mtime_ns: int
    ctime_ns: int


@dataclass(frozen=True)
class DenseHit:
    path: str
    chunk_index: int
    chunk_start: int
    content_hash: str
    generation_id: str
    similarity: float


def normalize_endpoint(value: str) -> str:
    """Canonical form of the actual embedding endpoint: no credentials, no case/trailing-slash drift."""

    text = str(value or "").strip()
    if not text:
        return ""
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("endpoint must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("endpoint must not contain credentials")
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}{query}"


def _validate_dimensions(dimensions: int) -> int:
    if isinstance(dimensions, bool) or not isinstance(dimensions, int) or dimensions < 1:
        raise ValueError("dimensions must be a positive integer")
    return dimensions


def encode_vector(values: Sequence[float], dimensions: int) -> bytes:
    """Return the validated little-endian float32 representation, or refuse it."""

    size = _validate_dimensions(dimensions)
    items = list(values)
    if len(items) != size:
        raise ValueError(f"dimension mismatch: expected {size} values, got {len(items)}")
    numbers: list[float] = []
    for value in items:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("vector values must be finite numbers")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("vector values must be finite numbers")
        numbers.append(number)
    try:
        packed = struct.pack(f"<{size}f", *numbers)
    except (OverflowError, struct.error) as exc:
        raise ValueError("vector value does not fit in float32") from exc
    restored = struct.unpack(f"<{size}f", packed)
    if not all(math.isfinite(value) for value in restored):
        raise ValueError("vector value does not fit in float32")
    if not any(value != 0.0 for value in restored):
        raise ValueError("vector must not be all zeros")
    return packed


def decode_vector(blob: bytes, dimensions: int) -> tuple[float, ...]:
    size = _validate_dimensions(dimensions)
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise ValueError("encoded vector must be bytes")
    raw = bytes(blob)
    if len(raw) != 4 * size:
        raise ValueError(f"dimension mismatch: expected {4 * size} bytes for {size} dimensions")
    return struct.unpack(f"<{size}f", raw)


def _validated_spec(spec: EmbeddingSpec) -> dict[str, object]:
    if not isinstance(spec, EmbeddingSpec):
        raise ValueError("spec must be an EmbeddingSpec")
    provider = str(spec.provider or "").strip()
    if not provider:
        raise ValueError("provider must not be empty")
    model = str(spec.model or "").strip()
    if not model:
        raise ValueError("model must not be empty")
    preprocessing = str(spec.preprocessing_version or "").strip()
    if not preprocessing:
        raise ValueError("preprocessing_version must not be empty")
    if isinstance(spec.chunk_size, bool) or not isinstance(spec.chunk_size, int) or spec.chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    if isinstance(spec.chunk_overlap, bool) or not isinstance(spec.chunk_overlap, int) or spec.chunk_overlap < 0:
        raise ValueError("chunk_overlap must be a non-negative integer")
    if spec.chunk_overlap >= spec.chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")
    requested = spec.requested_dimensions
    if requested is not None:
        _validate_dimensions(requested)
    return {
        "provider": provider,
        "model": model,
        "requested_dimensions": requested,
        "preprocessing_version": preprocessing,
        "chunk_size": spec.chunk_size,
        "chunk_overlap": spec.chunk_overlap,
        "endpoint": normalize_endpoint(spec.endpoint),
    }


def config_id(spec: EmbeddingSpec) -> str:
    """Fingerprint the embedding configuration; secrets, timeouts and time are excluded."""

    values = _validated_spec(spec)
    return canonical_hash({"kind": "rag-index-config", "v": CONFIG_ID_VERSION, **values})


def vector_space_id(spec: EmbeddingSpec, actual_dimensions: int) -> str:
    """Fingerprint the vector space: the configuration plus actual dimensions and encoding."""

    size = _validate_dimensions(actual_dimensions)
    return canonical_hash({
        "kind": "rag-index-space",
        "v": SPACE_ID_VERSION,
        "config_id": config_id(spec),
        "actual_dimensions": size,
        "encoding": VECTOR_ENCODING,
    })


def notes_root_key(notes_root: str | Path) -> str:
    """Non-sensitive identity of a normalized notes root; no machine path leaks to reports."""

    resolved = Path(notes_root).expanduser().resolve()
    normalized = os.path.normcase(str(resolved)).replace(os.sep, "/")
    return canonical_hash({"kind": "rag-notes-root", "path": normalized})
