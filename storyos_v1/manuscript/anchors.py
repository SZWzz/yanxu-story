"""Version-bound evidence anchors."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib

from ..storage.db import ProjectSession


@dataclass(frozen=True)
class SourceRef:
    chapter_id: str
    revision_id: str
    start: int
    end: int
    quote: str | None = None
    quote_sha256: str | None = None


@dataclass(frozen=True)
class SourceResolution:
    status: str  # exact, stale, missing
    source: SourceRef
    body: str | None = None
    message: str | None = None


def resolve_source(session: ProjectSession, source: SourceRef) -> SourceResolution:
    connection = session.connect()
    try:
        row = connection.execute("SELECT body FROM chapter_revisions WHERE id = ? AND chapter_id = ? AND project_id = ?", (source.revision_id, source.chapter_id, session.project_id)).fetchone()
    finally:
        connection.close()
    if row is None:
        return SourceResolution("missing", source, message="revision not found")
    body = str(row[0])
    if source.start < 0 or source.end < source.start or source.end > len(body):
        return SourceResolution("stale", source, body=body, message="anchor range is outside revision")
    actual = body[source.start:source.end]
    if source.quote is not None and actual != source.quote:
        return SourceResolution("stale", source, body=body, message="quote changed")
    if source.quote_sha256 and hashlib.sha256(actual.encode("utf-8")).hexdigest() != source.quote_sha256:
        return SourceResolution("stale", source, body=body, message="quote hash changed")
    return SourceResolution("exact", source, body=body)
