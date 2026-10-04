"""Canonical JSON, byte budget and content hashing — one implementation.

Every计划/来源 fingerprint in StoryIDE has to be computed the same way on both
sides of a comparison, or a hash that "should" match does not. Before this module
there were four near-copies of the same ``json.dumps(..., sort_keys=True,
separators=(",", ":"))`` call (``story_narrative``, ``story_documents``,
``story_semantics``, ``context_builder``), each with its own options, and any
divergence between two of them shows up as a false "the content changed".

**This module owns canonical serialization for fingerprints.** New planning
fingerprints (blueprint content, workflow sources) must call these functions
instead of re-declaring the options, so the byte string — and therefore the
SHA-256 — is identical everywhere.

Rules that are deliberately part of the contract:

* ``ensure_ascii=False`` — a Chinese character is one UTF-8 sequence here, not
  six escaped ASCII bytes, so the size budget measures what the author wrote.
* ``sort_keys=True`` + ``separators=(",", ":")`` — key order and whitespace can
  never change a hash.
* ``allow_nan=False`` — NaN/Infinity are not JSON; refusing them keeps a bad
  value from silently hashing as the string ``NaN``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

__all__ = ["canonical_json", "canonical_bytes", "canonical_hash", "canonical_size"]


def canonical_json(value: Any) -> str:
    """The single canonical JSON projection used for fingerprints and budgets."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def canonical_hash(value: Any) -> str:
    """Lowercase hex SHA-256 of the canonical UTF-8 bytes."""

    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def canonical_size(value: Any) -> int:
    """UTF-8 byte count of the canonical projection, for budget checks."""

    return len(canonical_bytes(value))
