from __future__ import annotations

import ast
from pathlib import Path


def test_review_backup_and_durable_job_routes_live_in_main_independent_router():
    from backend.http.routers.story_workflows import api_router

    assert [(route.path, sorted(route.methods or [])) for route in api_router.routes] == [
        ("/story/material-maintenance-workflows", ['GET']),
        ("/story/material-maintenance-workflows", ['POST']),
        ("/story/material-maintenance-workflows/{run_id}", ['GET']),
        ("/story/material-maintenance-workflows/{run_id}/batches/{batch_id}", ['GET']),
        ("/story/material-maintenance-workflows/{run_id}/batches/{batch_id}", ['PATCH']),
        ("/story/audits", ['POST']),
        ("/story/audits", ['GET']),
        ("/story/audits/{audit_id}", ['GET']),
        ("/story/audits/{audit_id}/findings", ['POST']),
        ("/story/findings/{finding_id}/waive", ['POST']),
        ("/story/workflows/observation-digest", ['GET']),
        ("/story/workflows/observation-digest/run-settlements", ['POST']),
        ("/story/review/commit", ['POST']),
        ("/story/backups", ['GET']),
        ("/story/backups", ['POST']),
        ("/story/backups/restore", ['POST']),
        ("/story/jobs", ['POST']),
        ("/story/jobs", ['GET']),
        ("/story/jobs/{job_id}/run", ['POST']),
        ("/story/jobs/{job_id}", ['GET']),
        ("/story/jobs/{job_id}/events", ['GET']),
        ("/story/jobs/{job_id}/claim", ['POST']),
        ("/story/jobs/{job_id}/heartbeat", ['POST']),
        ("/story/jobs/{job_id}/finish", ['POST']),
        ("/story/jobs/{job_id}/cancel", ['POST']),
        ("/story/jobs/{job_id}/retry", ['POST']),
    ]

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/story_workflows.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_review_backup_and_job_handlers_from_the_router():
    from backend import main
    from backend.http.routers import story_workflows

    for name in (
        "create_story_audit",
        "list_story_audits",
        "get_story_audit",
        "add_story_finding",
        "waive_story_finding",
        "create_reviewed_story_commit",
        "create_story_backup_route",
        "restore_story_backup_route",
        "enqueue_story_job",
        "list_story_jobs",
        "run_story_job_once",
        "get_story_job",
        "list_story_job_events",
        "claim_story_job",
        "heartbeat_story_job",
        "finish_story_job",
        "cancel_story_job",
        "retry_story_job",
    ):
        assert getattr(main, name) is getattr(story_workflows, name)
