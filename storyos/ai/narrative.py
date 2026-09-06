"""Persistent narrative direction sessions and author decisions."""

from __future__ import annotations

import hashlib
import json
from typing import Any
import uuid

from ..context.builder import ContextBudgetExceeded
from ..canon.proposals import ProposalError, validate_proposal
from ..context.rag import retrieve_story_context
from ..storage.db import ProjectSession, json_dumps
from ..writing.cards import CardError, get_card_set


class NarrativeError(RuntimeError):
    """Raised when a narrative session is invalid or stale."""


def _fingerprint(value: object) -> str:
    return hashlib.sha256(json_dumps(value).encode("utf-8")).hexdigest()


def _snapshot(connection: Any, session: ProjectSession, chapter_id: str) -> dict[str, Any]:
    row = connection.execute(
        """SELECT c.current_revision_id, c.current_contract_revision_id, p.head_commit_id
           FROM chapters c JOIN project_meta p ON p.project_id = c.project_id
           WHERE c.id = ? AND c.project_id = ?""",
        (chapter_id, session.project_id),
    ).fetchone()
    if row is None:
        raise NarrativeError("chapter_not_found")
    return {"chapter_revision_id": row[0], "contract_revision_id": row[1], "head_commit_id": row[2]}


def _session_row(connection: Any, session: ProjectSession, generation_id: str) -> Any:
    return connection.execute(
        """SELECT id, chapter_id, card_set_id, mode, status, chapter_revision_id,
                  contract_revision_id, head_commit_id, workspace_revision,
                  card_set_fingerprint, context_json, context_fingerprint,
                  input_fingerprint, stale_reason, created_at, updated_at
           FROM generation_sessions WHERE id = ? AND project_id = ?""",
        (generation_id, session.project_id),
    ).fetchone()


def create_generation_session(session: ProjectSession, *, chapter_id: str, card_set_id: str, mode: str = "direction") -> dict:
    if mode not in {"direction", "outline", "draft", "audit"}:
        raise NarrativeError("invalid_mode")
    card_set = get_card_set(session, card_set_id)
    if card_set is None or card_set["chapter_id"] != chapter_id:
        raise NarrativeError("card_set_not_found")
    card_input = card_set["input"]
    connection = session.connect()
    try:
        snapshot = _snapshot(connection, session, chapter_id)
    finally:
        connection.close()
    if snapshot["chapter_revision_id"] != card_input.get("chapter_revision_id"):
        raise NarrativeError("generation_stale")
    try:
        context = retrieve_story_context(
            session,
            chapter_id=chapter_id,
            intent={"query": " ".join(card["title"] for card in card_set["cards"]), "thread_ids": [], "entities": []},
            scope="author",
            max_chars=12000,
        )
    except ContextBudgetExceeded as exc:
        raise NarrativeError("context_budget_exceeded") from exc
    context_payload = {
        "manifest": context.manifest,
        "visible_sources": list(context.visible_sources),
        "model_input": context.model_input,
    }
    workspace_revision = session.refresh().workspace_revision
    input_fingerprint = _fingerprint(
        {
            "chapter_id": chapter_id,
            "chapter_revision_id": snapshot["chapter_revision_id"],
            "contract_revision_id": snapshot["contract_revision_id"],
            "head_commit_id": snapshot["head_commit_id"],
            "workspace_revision": workspace_revision,
            "card_set_fingerprint": card_set["input_fingerprint"],
            "context_fingerprint": context.fingerprint,
            "mode": mode,
        }
    )
    generation_id = f"generation-{uuid.uuid4()}"
    with session.transaction() as tx:
        tx.execute(
            """INSERT INTO generation_sessions
               (id, project_id, chapter_id, card_set_id, mode, status, chapter_revision_id,
                contract_revision_id, head_commit_id, workspace_revision, card_set_fingerprint,
                context_json, context_fingerprint, input_fingerprint)
               VALUES (?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                generation_id,
                session.project_id,
                chapter_id,
                card_set_id,
                mode,
                snapshot["chapter_revision_id"],
                snapshot["contract_revision_id"],
                snapshot["head_commit_id"],
                workspace_revision,
                card_set["input_fingerprint"],
                json_dumps(context_payload),
                context.fingerprint,
                input_fingerprint,
            ),
        )
    result = get_generation_session(session, generation_id)
    if result is None:
        raise NarrativeError("generation_not_found")
    return result


def get_generation_session(session: ProjectSession, generation_id: str) -> dict | None:
    connection = session.connect()
    try:
        row = _session_row(connection, session, generation_id)
        if row is None:
            return None
        options = connection.execute(
            "SELECT id, position, payload_json, model_call_id, status, created_at FROM direction_options WHERE generation_id = ? AND project_id = ? ORDER BY position",
            (generation_id, session.project_id),
        ).fetchall()
        decisions = connection.execute(
            "SELECT id, selected_ids_json, locked_beats_json, merged_payload_json, decision_fingerprint, created_at FROM direction_decisions WHERE generation_id = ? AND project_id = ? ORDER BY created_at DESC",
            (generation_id, session.project_id),
        ).fetchall()
        drafts = connection.execute(
            "SELECT id, kind, input_fingerprint, result_json, model_call_id, status, created_at FROM draft_runs WHERE generation_id = ? AND project_id = ? ORDER BY created_at",
            (generation_id, session.project_id),
        ).fetchall()
    finally:
        connection.close()
    return {
        "id": row[0],
        "chapter_id": row[1],
        "card_set_id": row[2],
        "mode": row[3],
        "status": row[4],
        "chapter_revision_id": row[5],
        "contract_revision_id": row[6],
        "head_commit_id": row[7],
        "workspace_revision": row[8],
        "card_set_fingerprint": row[9],
        "context": json.loads(row[10]),
        "context_fingerprint": row[11],
        "input_fingerprint": row[12],
        "stale_reason": row[13],
        "created_at": row[14],
        "updated_at": row[15],
        "directions": [
            {"id": option[0], "position": option[1], **json.loads(option[2]), "model_call_id": option[3], "status": option[4], "created_at": option[5]}
            for option in options
        ],
        "decision": (
            {
                "id": decisions[0][0],
                "selected_ids": json.loads(decisions[0][1]),
                "locked_beats": json.loads(decisions[0][2]),
                "merged_payload": json.loads(decisions[0][3]) if decisions[0][3] else None,
                "decision_fingerprint": decisions[0][4],
                "created_at": decisions[0][5],
            }
            if decisions
            else None
        ),
        "drafts": [
            {
                "id": draft[0],
                "kind": draft[1],
                "input_fingerprint": draft[2],
                "result": json.loads(draft[3]) if draft[3] else None,
                "model_call_id": draft[4],
                "status": draft[5],
                "created_at": draft[6],
            }
            for draft in drafts
        ],
    }


def mark_generation_stale(session: ProjectSession, generation_id: str, reason: str) -> dict:
    with session.transaction() as tx:
        row = _session_row(tx, session, generation_id)
        if row is None:
            raise NarrativeError("generation_not_found")
        tx.execute(
            "UPDATE generation_sessions SET status = 'stale', stale_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?",
            (reason, generation_id, session.project_id),
        )
    result = get_generation_session(session, generation_id)
    if result is None:
        raise NarrativeError("generation_not_found")
    return result


def save_direction_options(session: ProjectSession, generation_id: str, *, output: dict, model_call_id: str | None) -> list[dict]:
    if not isinstance(output, dict) or not isinstance(output.get("options"), list):
        raise NarrativeError("direction_options_required")
    options = output["options"]
    if not 1 <= len(options) <= 3:
        raise NarrativeError("direction_options_must_contain_one_to_three")
    normalized: list[dict[str, Any]] = []
    titles: set[str] = set()
    for option in options:
        if not isinstance(option, dict) or not str(option.get("title", "")).strip():
            raise NarrativeError("direction_title_required")
        title = str(option["title"]).strip()
        if title in titles:
            raise NarrativeError("direction_titles_must_be_distinct")
        titles.add(title)
        normalized.append(
            {
                "title": title,
                "logline": str(option.get("logline", "")),
                "beats": list(option.get("beats", [])),
                "character_impacts": list(option.get("character_impacts", [])),
                "thread_impacts": list(option.get("thread_impacts", [])),
                "risks": list(option.get("risks", [])),
                "canon_proposals": list(option.get("canon_proposals", [])),
                "next_hook": str(option.get("next_hook", "")),
            }
        )
    with session.transaction() as tx:
        row = _session_row(tx, session, generation_id)
        if row is None:
            raise NarrativeError("generation_not_found")
        _require_fresh_session(tx, session, row)
        existing = tx.execute("SELECT id, position, payload_json, model_call_id, status, created_at FROM direction_options WHERE generation_id = ? AND project_id = ? ORDER BY position", (generation_id, session.project_id)).fetchall()
        if not existing:
            for position, option in enumerate(normalized):
                tx.execute(
                    "INSERT INTO direction_options (id, generation_id, project_id, position, payload_json, model_call_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (f"direction-{uuid.uuid4()}", generation_id, session.project_id, position, json_dumps(option), model_call_id),
                )
    result = get_generation_session(session, generation_id)
    if result is None:
        raise NarrativeError("generation_not_found")
    return result["directions"]


def _require_fresh_session(connection: Any, session: ProjectSession, row: Any) -> Any:
    if row[4] == "stale":
        raise NarrativeError("generation_stale")
    current = _snapshot(connection, session, row[1])
    if tuple(current[key] for key in ("chapter_revision_id", "contract_revision_id", "head_commit_id")) != tuple(row[index] for index in (5, 6, 7)):
        connection.execute(
            "UPDATE generation_sessions SET status = 'stale', stale_reason = 'chapter or canon changed', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?",
            (row[0], session.project_id),
        )
        raise NarrativeError("generation_stale")
    return row


def save_draft_run(
    session: ProjectSession,
    generation_id: str,
    *,
    kind: str,
    input_fingerprint: str,
    result: dict | str,
    model_call_id: str | None,
) -> dict:
    if kind not in {"outline", "draft"}:
        raise NarrativeError("invalid_draft_kind")
    if not input_fingerprint.strip():
        raise NarrativeError("draft_input_fingerprint_required")
    with session.transaction() as tx:
        row = _session_row(tx, session, generation_id)
        if row is None:
            raise NarrativeError("generation_not_found")
        _require_fresh_session(tx, session, row)
        existing = tx.execute(
            "SELECT id, kind, input_fingerprint, result_json, model_call_id, status, created_at FROM draft_runs WHERE generation_id = ? AND project_id = ? AND kind = ? AND input_fingerprint = ? ORDER BY created_at LIMIT 1",
            (generation_id, session.project_id, kind, input_fingerprint),
        ).fetchone()
        if existing is None:
            draft_id = f"draft-{uuid.uuid4()}"
            tx.execute(
                "INSERT INTO draft_runs (id, generation_id, project_id, kind, input_fingerprint, result_json, model_call_id, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'ready')",
                (draft_id, generation_id, session.project_id, kind, input_fingerprint, json_dumps(result), model_call_id),
            )
            status = "ready"
            created_at = tx.execute("SELECT created_at FROM draft_runs WHERE id = ?", (draft_id,)).fetchone()[0]
        else:
            draft_id, _, _, stored_result, stored_call_id, status, created_at = existing
            result = json.loads(stored_result)
            model_call_id = stored_call_id
    return {
        "id": draft_id,
        "generation_id": generation_id,
        "kind": kind,
        "input_fingerprint": input_fingerprint,
        "result": result,
        "model_call_id": model_call_id,
        "status": status,
        "created_at": created_at,
    }


def save_audit_report(
    session: ProjectSession,
    generation_id: str,
    *,
    input_fingerprint: str,
    report: dict,
    model_call_id: str | None,
) -> dict:
    if not isinstance(report, dict) or not isinstance(report.get("findings"), list) or not isinstance(report.get("proposals"), list):
        raise NarrativeError("invalid_audit_report")
    for proposal in report["proposals"]:
        if not isinstance(proposal, dict) or not isinstance(proposal.get("payload"), dict):
            raise NarrativeError("invalid_audit_proposal")
        try:
            validate_proposal(str(proposal.get("proposal_type", "")), proposal["payload"])
        except ProposalError as exc:
            raise NarrativeError(str(exc)) from exc
    with session.transaction() as tx:
        row = _session_row(tx, session, generation_id)
        if row is None:
            raise NarrativeError("generation_not_found")
        _require_fresh_session(tx, session, row)
        existing = tx.execute(
            "SELECT id, report_json, status FROM audit_reports WHERE project_id = ? AND input_fingerprint = ? ORDER BY rowid LIMIT 1",
            (session.project_id, input_fingerprint),
        ).fetchone()
        if existing is not None:
            audit_id, stored_report, status = existing
            report = json.loads(stored_report)
        else:
            audit_id = f"audit-{uuid.uuid4()}"
            tx.execute(
                "INSERT INTO audit_reports (id, project_id, input_fingerprint, report_json, status) VALUES (?, ?, ?, ?, 'complete')",
                (audit_id, session.project_id, input_fingerprint, json_dumps(report)),
            )
            for finding in report["findings"]:
                finding_id = "finding-" + hashlib.sha256(
                    json_dumps(
                        {
                            "audit_id": audit_id,
                            "rule_id": finding["rule_id"],
                            "rule_version": finding.get("rule_version", "1"),
                            "severity": finding["severity"],
                            "message": finding["message"],
                            "source_refs": finding["source_refs"],
                        }
                    ).encode("utf-8")
                ).hexdigest()[:32]
                tx.execute(
                    "INSERT INTO findings (id, audit_id, rule_id, rule_version, severity, message, source_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (finding_id, audit_id, finding["rule_id"], finding.get("rule_version", "1"), finding["severity"], finding["message"], json_dumps({"source_refs": finding["source_refs"], "model_call_id": model_call_id})),
                )
            for proposal in report["proposals"]:
                proposal_id = "proposal-" + hashlib.sha256(
                    json_dumps({"audit_id": audit_id, "proposal": proposal}).encode("utf-8")
                ).hexdigest()[:32]
                tx.execute(
                    "INSERT INTO proposals (id, project_id, proposal_type, payload_json, input_revision, source_json, status) VALUES (?, ?, ?, ?, ?, ?, 'pending')",
                    (proposal_id, session.project_id, proposal["proposal_type"], json_dumps(proposal["payload"]), row[5], json_dumps({"source_refs": proposal["source_refs"], "audit_id": audit_id, "model_call_id": model_call_id})),
                )
            status = "complete"
    return {"id": audit_id, "generation_id": generation_id, "input_fingerprint": input_fingerprint, "report": report, "model_call_id": model_call_id, "status": status}


def record_direction_decision(session: ProjectSession, generation_id: str, *, selected_ids: list[str], locked_beats: list[dict], merged_payload: dict | None) -> dict:
    if not isinstance(selected_ids, list) or not selected_ids or len(set(selected_ids)) != len(selected_ids):
        raise NarrativeError("selected_ids_required")
    if not isinstance(locked_beats, list) or (merged_payload is not None and not isinstance(merged_payload, dict)):
        raise NarrativeError("invalid_decision_payload")
    decision_data = {"selected_ids": selected_ids, "locked_beats": locked_beats, "merged_payload": merged_payload}
    decision_fingerprint = _fingerprint(decision_data)
    with session.transaction() as tx:
        row = _session_row(tx, session, generation_id)
        if row is None:
            raise NarrativeError("generation_not_found")
        if row[4] == "stale":
            raise NarrativeError("generation_stale")
        current = _snapshot(tx, session, row[1])
        if tuple(current[key] for key in ("chapter_revision_id", "contract_revision_id", "head_commit_id")) != tuple(row[index] for index in (5, 6, 7)):
            tx.execute("UPDATE generation_sessions SET status = 'stale', stale_reason = 'chapter or canon changed', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?", (generation_id, session.project_id))
            raise NarrativeError("generation_stale")
        valid_ids = {item[0] for item in tx.execute("SELECT id FROM direction_options WHERE generation_id = ? AND project_id = ?", (generation_id, session.project_id)).fetchall()}
        if any(item_id not in valid_ids for item_id in selected_ids):
            raise NarrativeError("direction_not_found")
        existing = tx.execute("SELECT id, selected_ids_json, locked_beats_json, merged_payload_json, decision_fingerprint, created_at FROM direction_decisions WHERE generation_id = ? AND project_id = ? AND decision_fingerprint = ?", (generation_id, session.project_id, decision_fingerprint)).fetchone()
        if existing:
            decision_id, selected, locked, merged, fingerprint, created = existing
        else:
            decision_id = f"decision-{uuid.uuid4()}"
            tx.execute(
                "INSERT INTO direction_decisions (id, generation_id, project_id, selected_ids_json, locked_beats_json, merged_payload_json, decision_fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (decision_id, generation_id, session.project_id, json_dumps(selected_ids), json_dumps(locked_beats), json_dumps(merged_payload) if merged_payload is not None else None, decision_fingerprint),
            )
            tx.execute("UPDATE generation_sessions SET status = 'decided', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?", (generation_id, session.project_id))
            selected, locked, merged, fingerprint = json_dumps(selected_ids), json_dumps(locked_beats), json_dumps(merged_payload) if merged_payload is not None else None, decision_fingerprint
            created = tx.execute("SELECT created_at FROM direction_decisions WHERE id = ?", (decision_id,)).fetchone()[0]
    return {"id": decision_id, "selected_ids": json.loads(selected), "locked_beats": json.loads(locked), "merged_payload": json.loads(merged) if merged else None, "decision_fingerprint": fingerprint, "created_at": created}
