"""Version-bound context construction with a hard character budget."""

from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import json

from ..storage.db import ProjectSession, json_dumps


class ContextBudgetExceeded(ValueError):
    pass


@dataclass(frozen=True)
class ContextRequest:
    chapter_id: str
    scope: str = "pov"
    max_chars: int = 12000


@dataclass(frozen=True)
class ContextBundle:
    manifest: dict
    visible_sources: tuple[dict, ...]
    model_input: str
    fingerprint: str


def build_context(session: ProjectSession, request: ContextRequest) -> ContextBundle:
    if request.scope not in {"author", "pov"} or request.max_chars < 1:
        raise ValueError("invalid context request")
    connection = session.connect()
    try:
        target = connection.execute("SELECT id, title, pov, display_order, current_revision_id, current_contract_revision_id FROM chapters WHERE id = ? AND project_id = ?", (request.chapter_id, session.project_id)).fetchone()
        if target is None:
            raise ValueError("chapter_not_found")
        rows = connection.execute("SELECT c.id, c.title, c.pov, c.display_order, c.current_revision_id, r.body FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id WHERE c.project_id = ? ORDER BY c.display_order", (session.project_id,)).fetchall()
    finally:
        connection.close()
    visible = []
    for row in rows:
        if request.scope == "pov" and (row[2] != target[2] or row[3] > target[3]):
            continue
        visible.append({"chapter_id": row[0], "revision_id": row[4], "title": row[1], "body": row[5]})
    manifest = {"project_id": session.project_id, "chapter_id": request.chapter_id, "scope": request.scope, "workspace_revision": session.refresh().workspace_revision, "sources": [{"chapter_id": item["chapter_id"], "revision_id": item["revision_id"]} for item in visible]}
    model_input = "\n\n".join(f"## {item['title']}\n{item['body']}" for item in visible)
    if len(model_input) > request.max_chars:
        raise ContextBudgetExceeded(f"context budget exceeded: {len(model_input)} > {request.max_chars}")
    fingerprint = hashlib.sha256(json_dumps({"manifest": manifest, "model_input": model_input}).encode()).hexdigest()
    return ContextBundle(manifest, tuple(visible), model_input, fingerprint)
