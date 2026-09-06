"""L01 RED tests for the server-authoritative review and commit gate."""

from pathlib import Path

from storyos.api.http import api_request
from storyos.manuscript.service import create_chapter, save_chapter, save_contract
from storyos.storage.db import open_project


def _project(tmp_path: Path, *, contract: dict | None = None):
    session = open_project(tmp_path / "book")
    chapter = create_chapter(session, title="审查", pov="林昭", body="正文", contract=contract)
    return session, chapter


def _commit(session, chapter, audit_id: str, *, selected=(), key="commit"):
    project = api_request(session, "GET", "/api/v1/project").json
    return api_request(
        session,
        "POST",
        "/api/v1/commits",
        {
            "chapter_id": chapter["id"],
            "chapter_revision_id": chapter["current_revision_id"],
            "audit_id": audit_id,
            "selected_proposal_ids": list(selected),
            "expected_workspace_revision": project["workspace_revision"],
            "idempotency_key": key,
        },
    )


def _review(session, chapter, *, selected=()):
    return api_request(
        session,
        "POST",
        "/api/v1/audits",
        {
            "chapter_revision_id": chapter["current_revision_id"],
            "selected_proposal_ids": list(selected),
            "run_rules": True,
        },
    )


def test_manual_record_cannot_bypass_server_review(tmp_path: Path):
    session, chapter = _project(tmp_path)
    audit = api_request(
        session,
        "POST",
        "/api/v1/audits",
        {
            "chapter_revision_id": chapter["current_revision_id"],
            "report": {"findings": [], "mode": "manual_record"},
        },
    ).json["audit"]

    response = _commit(session, chapter, audit["id"], key="manual-bypass")

    assert response.status == 409
    assert response.json["error"]["code"] == "audit_unverified"


def test_unwaived_error_finding_blocks_commit_and_reason_is_required(tmp_path: Path):
    session, chapter = _project(tmp_path)
    audit_response = _review(session, chapter)
    assert audit_response.status == 201
    audit = audit_response.json["audit"]
    finding = api_request(
        session,
        "POST",
        f"/api/v1/audits/{audit['id']}/findings",
        {
            "rule_id": "contract.required",
            "rule_version": "v1",
            "severity": "error",
            "message": "必须先处理",
        },
    )
    assert finding.status == 201

    blocked = _commit(session, chapter, audit["id"], key="error-block")
    assert blocked.status == 409
    assert blocked.json["error"]["code"] == "audit_blocked"

    missing_reason = api_request(
        session,
        "POST",
        f"/api/v1/findings/{finding.json['finding']['id']}/waivers",
        {"scope": "chapter", "reason": ""},
    )
    assert missing_reason.status == 422

    waiver = api_request(
        session,
        "POST",
        f"/api/v1/findings/{finding.json['finding']['id']}/waivers",
        {"scope": "chapter", "reason": "作者确认该限制适用于本章"},
    )
    assert waiver.status == 201
    assert _commit(session, chapter, audit["id"], key="error-waived").status == 201


def test_waiver_for_old_revision_is_rejected(tmp_path: Path):
    session, chapter = _project(tmp_path)
    audit = _review(session, chapter).json["audit"]
    finding = api_request(
        session,
        "POST",
        f"/api/v1/audits/{audit['id']}/findings",
        {"rule_id": "manual", "rule_version": "v1", "severity": "error", "message": "旧版本问题"},
    ).json["finding"]
    changed = save_chapter(session, chapter["id"], chapter["current_revision_id"], "新正文")
    chapter["current_revision_id"] = changed["id"]

    response = api_request(
        session,
        "POST",
        f"/api/v1/findings/{finding['id']}/waivers",
        {"scope": "chapter", "reason": "不应套用旧版本豁免"},
    )

    assert response.status == 409
    assert response.json["error"]["code"] == "waiver_stale"


def test_review_is_stale_after_body_or_contract_changes(tmp_path: Path):
    session, chapter = _project(tmp_path, contract={"objective": "完成冲突", "forbidden": "逃避"})
    audit = _review(session, chapter).json["audit"]
    changed = save_chapter(session, chapter["id"], chapter["current_revision_id"], "改过的正文")
    chapter["current_revision_id"] = changed["id"]
    stale_body = _commit(session, chapter, audit["id"], key="stale-body")
    assert stale_body.status == 409
    assert stale_body.json["error"]["code"] == "audit_stale"

    fresh_audit = _review(session, chapter).json["audit"]
    current_contract = chapter["current_contract_revision_id"]
    save_contract(session, chapter["id"], current_contract, {"objective": "完成冲突", "forbidden": "投降"})
    stale_contract = _commit(session, chapter, fresh_audit["id"], key="stale-contract")
    assert stale_contract.status == 409
    assert stale_contract.json["error"]["code"] == "audit_stale"


def test_review_is_stale_after_proposal_payload_or_canon_head_changes(tmp_path: Path):
    session, chapter = _project(tmp_path)
    proposal = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {
            "proposal_type": "fact",
            "payload": {"subject": "林", "predicate": "看见", "object": "门"},
            "input_revision": chapter["current_revision_id"],
        },
    ).json["proposal"]
    audit = _review(session, chapter, selected=[proposal["id"]]).json["audit"]
    with session.transaction() as connection:
        connection.execute(
            "UPDATE proposals SET payload_json = ? WHERE id = ? AND project_id = ?",
            ('{"object":"窗"}', proposal["id"], session.project_id),
        )
    stale_proposal = _commit(session, chapter, audit["id"], selected=[proposal["id"]], key="stale-proposal")
    assert stale_proposal.status == 409
    assert stale_proposal.json["error"]["code"] == "audit_stale"

    current_audit = _review(session, chapter).json["audit"]
    assert _commit(session, chapter, current_audit["id"], key="head-change").status == 201
    stale_head = _commit(session, chapter, audit["id"], selected=[proposal["id"]], key="stale-head")
    assert stale_head.status == 409
    assert stale_head.json["error"]["code"] == "audit_stale"
