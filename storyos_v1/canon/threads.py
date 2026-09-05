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
    thread = {"id": f"thread-{uuid.uuid4()}", "payload": payload, "status": "open"}
    with session.transaction() as connection:
        connection.execute("INSERT INTO plot_threads (id, project_id, payload_json, status) VALUES (?, ?, ?, 'open')", (thread["id"], session.project_id, json_dumps(payload)))
    return thread
