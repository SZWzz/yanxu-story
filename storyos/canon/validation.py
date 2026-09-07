"""Deterministic Story Settings validation and stale analysis records."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Iterable

from .catalog import RELATION_TYPE_DEFINITIONS, relation_definition
from ..storage.db import ProjectSession, json_dumps


def _fingerprint(value: object) -> str:
    return hashlib.sha256(json_dumps(value).encode("utf-8")).hexdigest()


def _finding(code: str, severity: str, message: str, *, relation_id: str, source: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": f"finding-{uuid.uuid4()}", "code": code, "severity": severity, "message": message, "relation_id": relation_id, "source": source or {}}


def _relation_rows(session: ProjectSession, relation_ids: Iterable[str] | None = None) -> list[Any]:
    ids = [str(value) for value in (relation_ids or ()) if str(value)]
    clauses = ["r.project_id = ?"]
    params: list[Any] = [session.project_id]
    if ids:
        clauses.append("r.id IN (%s)" % ",".join("?" for _ in ids))
        params.extend(ids)
    connection = session.connect()
    try:
        return connection.execute(
            """SELECT r.id, r.from_entity_id, r.to_entity_id, r.relation_type,
                      r.valid_from, r.valid_to, r.status, r.direction, r.source_json,
                      e1.entity_type, e1.name, e2.entity_type, e2.name
               FROM relations r
               LEFT JOIN entities e1 ON e1.id = r.from_entity_id AND e1.project_id = r.project_id
               LEFT JOIN entities e2 ON e2.id = r.to_entity_id AND e2.project_id = r.project_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY r.id",
            params,
        ).fetchall()
    finally:
        connection.close()


def validate_story_settings(session: ProjectSession, *, relation_ids: Iterable[str] | None = None) -> dict[str, Any]:
    rows = _relation_rows(session, relation_ids)
    findings: list[dict[str, Any]] = []
    snapshot = []
    for row in rows:
        relation_id, from_id, to_id, relation_type, valid_from, valid_to, status, direction, raw_source, from_type, from_name, to_type, to_name = row
        snapshot.append({"id": relation_id, "from": from_id, "to": to_id, "type": relation_type, "from_type": from_type, "to_type": to_type, "valid_from": valid_from, "valid_to": valid_to, "status": status, "direction": direction, "source": raw_source})
        if not from_id or not to_id or not from_type or not to_type:
            findings.append(_finding("relation_endpoint_missing", "error", f"关系 {relation_id} 的端点不存在或不属于当前项目。", relation_id=relation_id))
            continue
        definition = relation_definition(relation_type)
        if definition is None or relation_type not in RELATION_TYPE_DEFINITIONS:
            findings.append(_finding("relation_type_unregistered", "error", f"关系类型 {relation_type} 未注册。", relation_id=relation_id))
        else:
            if from_type not in definition["from_types"] or to_type not in definition["to_types"]:
                findings.append(_finding("relation_endpoint_type_mismatch", "error", f"{from_name}（{from_type}）不能以 {relation_type} 连接到 {to_name}（{to_type}）。", relation_id=relation_id, source={"from_entity_id": from_id, "to_entity_id": to_id}))
            if direction and direction != definition.get("direction"):
                findings.append(_finding("relation_direction_mismatch", "error", f"关系 {relation_id} 的方向语义与词表不一致。", relation_id=relation_id))
        try:
            from_value = int(valid_from) if valid_from not in (None, "") else None
            to_value = int(valid_to) if valid_to not in (None, "") else None
        except (TypeError, ValueError):
            from_value = to_value = None
            findings.append(_finding("relation_time_invalid", "error", f"关系 {relation_id} 的时间点不是有效章节号。", relation_id=relation_id))
        if from_value is not None and to_value is not None and from_value > to_value:
            findings.append(_finding("relation_time_range_invalid", "error", f"关系 {relation_id} 的结束时间早于生效时间。", relation_id=relation_id))
        try:
            source = json.loads(raw_source or "{}")
        except json.JSONDecodeError:
            source = {}
        if not source.get("ref"):
            findings.append(_finding("relation_evidence_missing", "warning", f"关系 {relation_id} 尚未绑定正文证据。", relation_id=relation_id))

    workspace_revision = session.refresh().workspace_revision
    analysis_id = f"analysis-{uuid.uuid4()}"
    analysis = {
        "id": analysis_id,
        "kind": "story-settings-deterministic",
        "status": "completed",
        "workspace_revision": workspace_revision,
        "input_fingerprint": _fingerprint(snapshot),
        "relation_count": len(rows),
        "finding_count": len(findings),
    }
    with session.transaction() as connection:
        connection.execute(
            "INSERT INTO story_analysis_runs (id, project_id, kind, status, workspace_revision, input_fingerprint, scope_json) VALUES (?, ?, ?, 'completed', ?, ?, ?)",
            (analysis_id, session.project_id, analysis["kind"], workspace_revision, analysis["input_fingerprint"], json_dumps({"relation_ids": [row[0] for row in rows]})),
        )
        for item in findings:
            connection.execute(
                "INSERT INTO story_analysis_findings (id, analysis_id, code, severity, message, source_json) VALUES (?, ?, ?, ?, ?, ?)",
                (item["id"], analysis_id, item["code"], item["severity"], item["message"], json_dumps({"relation_id": item["relation_id"], **item["source"]})),
            )
    return {"analysis": analysis, "findings": findings}


def _story_settings_snapshot(session: ProjectSession) -> dict[str, Any]:
    connection = session.connect()
    try:
        entities = [
            {"id": row[0], "type": row[1], "name": row[2], "definition": row[3], "aliases": json.loads(row[4] or "[]"), "profile": json.loads(row[5] or "{}"), "status": row[6]}
            for row in connection.execute("SELECT id, entity_type, name, definition, aliases_json, profile_json, status FROM entities WHERE project_id = ? ORDER BY id", (session.project_id,)).fetchall()
        ]
        relations = [
            {"id": row[0], "from_entity_id": row[1], "to_entity_id": row[2], "type": row[3], "valid_from": row[4], "valid_to": row[5], "status": row[6], "direction": row[7], "source": row[8]}
            for row in connection.execute("SELECT id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status, direction, source_json FROM relations WHERE project_id = ? ORDER BY id", (session.project_id,)).fetchall()
        ]
    finally:
        connection.close()
    return {"entities": entities, "relations": relations}


def enqueue_story_analysis(session: ProjectSession, *, idempotency_key: str) -> dict[str, Any]:
    from ..jobs.service import JobError, create_job

    if not str(idempotency_key or "").strip():
        raise JobError("idempotency_key is required")
    workspace_revision = session.refresh().workspace_revision
    snapshot = _story_settings_snapshot(session)
    fingerprint = _fingerprint({"workspace_revision": workspace_revision, "snapshot": snapshot})
    analysis_id = f"analysis-{uuid.uuid4()}"
    with session.transaction() as connection:
        connection.execute(
            "INSERT INTO story_analysis_runs (id, project_id, kind, status, workspace_revision, input_fingerprint, scope_json) VALUES (?, ?, 'story-settings-ai', 'queued', ?, ?, ?)",
            (analysis_id, session.project_id, workspace_revision, fingerprint, json_dumps({"workspace_revision": workspace_revision, "snapshot": snapshot})),
        )
    prompt = (
        "你是 StoryIDE 的设定审阅器。只输出 JSON 对象 {findings:[...]}，每项包含 code、severity、message、source。"
        "只报告证据不足或设定之间可由输入直接支持的问题，不要修改正典；无法判断时使用 evidence_insufficient。\n"
        + json_dumps(snapshot)
    )
    try:
        job = create_job(
            session,
            task="story.settings.analyze",
            input={
                "analysis_id": analysis_id,
                "prompt": prompt,
                "output_mode": "json",
                "model": "story-settings",
                "max_tokens": 1600,
                "input_fingerprint": fingerprint,
                "workspace_revision": workspace_revision,
            },
            idempotency_key=idempotency_key,
        )
    except Exception:
        with session.transaction() as connection:
            connection.execute("UPDATE story_analysis_runs SET status = 'failed', error_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?", (json_dumps({"code": "job_enqueue_failed", "message": "分析任务未能入队"}), analysis_id, session.project_id))
        raise
    return {"id": analysis_id, "kind": "story-settings-ai", "status": "queued", "workspace_revision": workspace_revision, "input_fingerprint": fingerprint, "job_id": job.id}, {"id": job.id, "task": job.task, "status": job.status, "input": job.input, "attempt": job.attempt}


def mark_story_analysis_failed(session: ProjectSession, analysis_id: str, *, code: str, message: str, status: str = "failed") -> None:
    if not analysis_id:
        return
    with session.transaction() as connection:
        connection.execute(
            "UPDATE story_analysis_runs SET status = ?, error_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ? AND status IN ('queued', 'running')",
            (status, json_dumps({"code": code, "message": message}), analysis_id, session.project_id),
        )


def persist_story_analysis_result(session: ProjectSession, analysis_id: str, output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or not isinstance(output.get("findings"), list):
        raise ValueError("analysis output must contain a findings array")
    normalized: list[dict[str, Any]] = []
    for item in output["findings"]:
        if not isinstance(item, dict) or not str(item.get("code", "")).strip() or not str(item.get("message", "")).strip():
            raise ValueError("analysis finding requires code and message")
        severity = str(item.get("severity", "warning")).strip()
        if severity not in {"info", "warning", "error"}:
            raise ValueError("analysis finding has invalid severity")
        source = item.get("source", {})
        if not isinstance(source, dict):
            raise ValueError("analysis finding source must be an object")
        normalized.append({"id": f"finding-{uuid.uuid4()}", "code": str(item["code"]).strip(), "severity": severity, "message": str(item["message"]).strip(), "source": source})
    current_revision = session.refresh().workspace_revision
    with session.transaction() as connection:
        row = connection.execute("SELECT workspace_revision FROM story_analysis_runs WHERE id = ? AND project_id = ?", (analysis_id, session.project_id)).fetchone()
        if row is None:
            raise ValueError("analysis_not_found")
        if int(row[0]) != current_revision:
            connection.execute("UPDATE story_analysis_runs SET status = 'stale', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?", (analysis_id, session.project_id))
            return {"id": analysis_id, "status": "stale", "findings": []}
        connection.execute("DELETE FROM story_analysis_findings WHERE analysis_id = ?", (analysis_id,))
        for item in normalized:
            connection.execute("INSERT INTO story_analysis_findings (id, analysis_id, code, severity, message, source_json) VALUES (?, ?, ?, ?, ?, ?)", (item["id"], analysis_id, item["code"], item["severity"], item["message"], json_dumps(item["source"])))
        connection.execute("UPDATE story_analysis_runs SET status = 'completed', error_json = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?", (analysis_id, session.project_id))
    return {"id": analysis_id, "status": "completed", "findings": normalized}


def list_story_analyses(session: ProjectSession) -> list[dict[str, Any]]:
    current_revision = session.refresh().workspace_revision
    connection = session.connect()
    try:
        rows = connection.execute(
            "SELECT id, kind, status, workspace_revision, input_fingerprint, scope_json, error_json, created_at, updated_at FROM story_analysis_runs WHERE project_id = ? ORDER BY created_at DESC, rowid DESC",
            (session.project_id,),
        ).fetchall()
    finally:
        connection.close()
    stale_ids = [row[0] for row in rows if row[2] == "completed" and int(row[3]) != current_revision]
    if stale_ids:
        with session.transaction() as transaction:
            transaction.execute("UPDATE story_analysis_runs SET status = 'stale', updated_at = CURRENT_TIMESTAMP WHERE project_id = ? AND id IN (%s)" % ",".join("?" for _ in stale_ids), (session.project_id, *stale_ids))
        rows = [tuple(list(row[:2]) + ["stale"] + list(row[3:])) for row in rows]
    result = []
    for row in rows:
        connection = session.connect()
        try:
            findings = connection.execute("SELECT id, code, severity, message, source_json FROM story_analysis_findings WHERE analysis_id = ? ORDER BY rowid", (row[0],)).fetchall()
        finally:
            connection.close()
        result.append({"id": row[0], "kind": row[1], "status": row[2], "workspace_revision": row[3], "input_fingerprint": row[4], "scope": json.loads(row[5] or "{}"), "error": json.loads(row[6]) if row[6] else None, "finding_count": len(findings), "findings": [{"id": item[0], "code": item[1], "severity": item[2], "message": item[3], "source": json.loads(item[4] or "{}")} for item in findings], "created_at": row[7], "updated_at": row[8]})
    return result
