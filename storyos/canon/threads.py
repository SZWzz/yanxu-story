from __future__ import annotations

import json
import uuid

from ..storage.db import ProjectSession, json_dumps


def list_threads(session: ProjectSession) -> list[dict]:
    connection = session.connect()
    try:
        rows = connection.execute("SELECT id, payload_json, status FROM plot_threads WHERE project_id = ? ORDER BY rowid", (session.project_id,)).fetchall()
    finally:
        connection.close()
    return [{"id": row[0], "payload": json.loads(row[1]), "status": row[2]} for row in rows]


def create_thread(session: ProjectSession, payload: dict) -> dict:
    payload = dict(payload or {})
    raw_entity_ids = payload.get("entity_ids", [])
    if raw_entity_ids is not None and not isinstance(raw_entity_ids, list):
        raise ValueError("thread_entity_ids_must_be_array")
    entity_ids = [str(value).strip() for value in (raw_entity_ids or []) if str(value).strip()]
    if entity_ids:
        connection = session.connect()
        try:
            rows = connection.execute(
                "SELECT id FROM entities WHERE project_id = ? AND id IN (%s)" % ",".join("?" for _ in entity_ids),
                (session.project_id, *entity_ids),
            ).fetchall()
        finally:
            connection.close()
        if len(rows) != len(set(entity_ids)):
            raise ValueError("thread_entity_not_found")
        payload["entity_ids"] = list(dict.fromkeys(entity_ids))
    thread = {"id": f"thread-{uuid.uuid4()}", "payload": payload, "status": "open"}
    with session.transaction() as connection:
        connection.execute("INSERT INTO plot_threads (id, project_id, payload_json, status) VALUES (?, ?, ?, 'open')", (thread["id"], session.project_id, json_dumps(payload)))
    return thread
