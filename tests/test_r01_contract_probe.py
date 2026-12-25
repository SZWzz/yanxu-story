"""Reproducible, temporary-vault runner for the R01 contract snapshot."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]
PROBE = REPO_ROOT / "scripts" / "r01_contract_probe.py"


def _absolute_temp_paths(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for item in value.values():
            found.extend(_absolute_temp_paths(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_absolute_temp_paths(item))
    elif isinstance(value, str) and any(
        marker in value for marker in ("/private/var/", "/tmp/", "/Users/")
    ):
        found.append(value)
    return found


def test_r01_contract_probe_records_a_sanitized_temp_vault_snapshot(tmp_path):
    output = Path(os.environ.get("R01_OUT") or (tmp_path / "r01-report.json"))
    result = run_python_child(
        [str(PROBE), "--output", str(output)],
        cwd=REPO_ROOT,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    contracts = report["contract_snapshot"]
    routes = contracts["app_routes_in_registration_order"]

    assert report["probe_version"] == "r01-contract-v1"
    assert len(routes) >= 200
    assert routes[8]["path"] == "/register"
    assert [route["path"] for route in routes[11:18]] == [
        "/api/themes/{theme_id}",
        "/api/locales",
        "/api/locales/{locale_code}",
        "/share/{token}",
        "/health",
        "/health/live",
        "/health/ready",
    ]
    assert routes[18]["path"] == "/api/config"
    assert routes[18]["dependencies"] == [
        "backend.http.dependencies.require_auth",
        "backend.licensing_gate.require_license_for_request",
    ]
    assert any(
        route["path"] == "/api/themes"
        and route["dependencies"] == [
            "backend.http.dependencies.require_auth",
            "backend.licensing_gate.require_license_for_request",
        ]
        for route in routes
    )
    assert len(contracts["openapi"]["paths"]) >= 200
    assert len(contracts["agent_tools"]) >= 70
    assert len(contracts["backend_symbols"]) == len(contracts["backend_import_graph"])
    bootstrap_environment = contracts["environment_names_by_module"].get("backend/bootstrap/config.py", [])
    assert {"AUTHENTICATION_ENABLED", "STORY_PROJECT_ID", "UPLOAD_MAX_NOTE_MB"} <= set(
        bootstrap_environment
    )
    assert any(
        symbol["name"] == "_runtime_lifespan"
        for symbol in contracts["backend_symbols"]["backend.main"]
    )
    assert contracts["schema_info"]["path"].startswith("<temporary-root>/")
    assert contracts["http_sse_response_contract"]["headers"]["content-type"].startswith(
        "text/event-stream"
    )
    errors = report["behavior"]["http_error_samples"]
    assert errors["unauthenticated_api"] == {
        "status_code": 401,
        "body": {"detail": "Not authenticated"},
        "content_type": "application/json",
    }
    assert errors["unauthenticated_page"] == {
        "status_code": 303,
        "location": "/login",
    }
    assert errors["missing_required_query"]["status_code"] == 422
    assert errors["missing_entity"] == {
        "status_code": 404,
        "body": {"detail": "entity not found"},
    }
    assert report["behavior"]["http_sse_first_frame"]["payload_type"] == "assistant_message_delta"
    assert _absolute_temp_paths(report) == []

    output = os.environ.get("R01_OUT", "").strip()
    if output:
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
