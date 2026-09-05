"""Small project-scoped search projection for the first vertical slice."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re

from ..storage.db import ProjectSession


@dataclass(frozen=True)
class SearchHit:
    chapter_id: str
    revision_id: str
    title: str
    start: int
    end: int
    snippet: str


def search(session: ProjectSession, query: str, *, scope: str = "author", chapter_id: str | None = None, limit: int = 50) -> list[dict]:
    query = query.strip()
    if not query:
        return []
    limit = max(1, min(limit, 200))
    connection = session.connect()
    try:
        rows = connection.execute("""SELECT c.id, c.title, c.pov, c.display_order, r.id AS revision_id, r.body
          FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id
          WHERE c.project_id = ? ORDER BY c.display_order""", (session.project_id,)).fetchall()
    finally:
        connection.close()
    target = next((row for row in rows if row[0] == chapter_id), None)
    hits: list[SearchHit] = []
    for row in rows:
        if scope == "pov":
            if target is None or row[2] != target[2] or row[3] > target[3]:
                continue
        elif scope != "author":
            continue
        body = str(row[5])
        for match in re.finditer(re.escape(query), body, flags=re.IGNORECASE):
            start, end = match.span(); left, right = max(0, start - 36), min(len(body), end + 56)
            hits.append(SearchHit(row[0], row[4], row[1], start, end, body[left:right]))
            if len(hits) >= limit:
                return [asdict(hit) for hit in hits]
    return [asdict(hit) for hit in hits]
