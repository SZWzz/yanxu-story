#!/usr/bin/env python3
"""Collect real StoryIDE Agent history / pending-interaction / operation rows for P01.

Why this exists
---------------
Plan §5.3 (history migration) and P09 need *real* rows produced by the current
PydanticAI engine — not hand-written fixtures — so a migration codec can be proved
equivalent by re-reading these bytes.  This script drives the production
``AgentService`` (submit → claim → run → persist → approve/reject/answer → resume)
against a throwaway vault and dumps the raw ``agent_v2_*`` rows.

Hard rules this script honors
-----------------------------
* The vault is a ``tempfile.mkdtemp()`` directory.  It never reads or writes
  ``<repo>/data/.storyide``.
* Provider authority is redirected into the temp dir via
  ``STORYIDE_PROVIDER_CONFIG_FILE`` / ``STORYIDE_OPENAI_API_KEY`` so the author's
  real credential registry is untouched.  The env key value is a unique sentinel;
  every exported file is checked for it, which is how "secrets never enter project
  data" gets measured instead of asserted.
* The model is injected through ``AgentService(model_factory=...)`` — the same
  channel ``tests/test_agent_durability.py`` and ``tests/test_agent_authorization.py``
  use.  ``backend/agent_harness.py`` still refuses ``fake``/``test`` providers in the
  production model factory; that boundary is exercised, not removed.

Regenerate
----------
    cd <repo root>
    .venv/bin/python docs/implementation/fixtures/p01-history/collect_p01_history.py

    # optional: keep the throwaway vault for poking at it
    .venv/bin/python docs/implementation/fixtures/p01-history/collect_p01_history.py --keep-vault
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SENTINEL = "sentinel-p01w3-" + uuid4().hex

TABLES = (
    "agent_v2_sessions",
    "agent_v2_turns",
    "agent_v2_events",
    "agent_v2_attempts",
    "agent_v2_interactions",
    "agent_v2_operations",
    "agent_v2_artifacts",
)

_JSON_COLUMNS = {
    "context_json",
    "message_history_json",
    "pending_json",
    "usage_json",
    "base_history_json",
    "result_history_json",
    "deferred_results_json",
    "config_json",
    "args_json",
    "preview_json",
    "decision_json",
    "result_json",
    "error_json",
    "payload_json",
    "source_manifest_json",
}


def _isolate_environment(vault: Path) -> None:
    """Point every ambient config source at the throwaway vault before imports."""

    os.environ["STORYIDE_PROVIDER_CONFIG_FILE"] = str(vault / "isolated-providers.json")
    os.environ["OPENCODE_AUTH_FILE"] = str(vault / "isolated-opencode-auth.json")
    os.environ.pop("STORYIDE_PROVIDER_CONFIG_KEY", None)
    os.environ.pop("STORYIDE_API_KEY", None)
    # A sentinel credential for the *configured* provider: the service records only a
    # reference ("environment") in the durable run snapshot, and the leak check below
    # proves the value itself never reaches any project table.
    os.environ["STORYIDE_PROVIDER"] = "openai"
    os.environ["STORYIDE_MODEL"] = "gpt-5-mini"
    os.environ["STORYIDE_OPENAI_API_KEY"] = SENTINEL
    os.environ["STORYIDE_MODELS_DEV_CACHE_FILE"] = str(vault / "isolated-models-dev.json")


def _registry():
    """A tiny tool catalog built from the production handlers/previews.

    Only three tools: one plain read, one author-approved workspace write (so the
    operation journal carries a real before/after hash pair), one deferred question.
    """

    from pydantic import BaseModel, Field
    from pydantic_ai.models.test import TestModel  # noqa: F401  (import is a version probe)

    from backend.agent_tools import (
        AgentToolRegistry,
        AskUserQuestionArgs,
        ToolDefinition,
        WriteFileArgs,
        _ask_user_question,
        _preview_write_file,
        _write_file,
    )

    class _NoArgs(BaseModel):
        pass

    async def _peek(_ctx, _args):
        return {"ok": True, "note": "P01 fixture read"}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="peek_workspace",
                description="Read one bounded fixture value.",
                args_model=_NoArgs,
                category="workspace.read",
                access="read",
                handler=_peek,
            ),
            ToolDefinition(
                name="write_file",
                description="Write one workspace file after author approval.",
                args_model=WriteFileArgs,
                category="workspace.write",
                access="mutate",
                requires_approval=True,
                sequential=True,
                risk_level="medium",
                handler=_write_file,
                preview=_preview_write_file,
            ),
            ToolDefinition(
                name="ask_user_question",
                description="Ask the author one question and pause.",
                args_model=AskUserQuestionArgs,
                category="conversation.question",
                access="read",
                handler=_ask_user_question,
            ),
        ]
    )
    return registry, TestModel


def _rows(db_path: Path, *, turn_id: str | None = None) -> dict[str, Any]:
    """Dump raw rows (and parsed JSON columns) straight from SQLite, read-only."""

    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    collected: dict[str, Any] = {}
    for table in TABLES:
        if turn_id and table in {"agent_v2_sessions"}:
            query = f"SELECT * FROM {table} WHERE id = (SELECT session_id FROM agent_v2_turns WHERE id = ?)"
            params: tuple[Any, ...] = (turn_id,)
        elif turn_id and table in {
            "agent_v2_turns",
            "agent_v2_events",
            "agent_v2_attempts",
            "agent_v2_interactions",
            "agent_v2_operations",
            "agent_v2_artifacts",
        }:
            key = "id" if table == "agent_v2_turns" else "turn_id"
            query = f"SELECT * FROM {table} WHERE {key} = ? ORDER BY rowid"
            params = (turn_id,)
        else:
            query = f"SELECT * FROM {table} ORDER BY rowid"
            params = ()
        rows = []
        for row in connection.execute(query, params).fetchall():
            item = dict(row)
            parsed = {}
            for column, value in list(item.items()):
                if column in _JSON_COLUMNS and isinstance(value, str) and value:
                    try:
                        parsed[column + "__parsed"] = json.loads(value)
                    except json.JSONDecodeError:
                        parsed[column + "__parsed"] = {"__unparsed__": value[:400]}
            item.update(parsed)
            rows.append(item)
        collected[table] = rows
    connection.close()
    return collected


def _tool_args_note(tmp_path: Path) -> dict[str, Any]:
    return {
        "workspace_root": str(tmp_path),
        "note": "write_file lands inside this throwaway workspace only; nothing outside it is touched",
    }


async def _wait_for(service, project_id, session_id, statuses, *, attempts=400):
    for _ in range(attempts):
        turn = service.timeline(project_id, session_id)["turns"][0]
        if turn["status"] in statuses:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError(f"turn never reached {sorted(statuses)}")


async def _scenario_plain(TestModel, registry_factory, vault, project_root):
    from backend.agent_service import AgentService
    from backend.story_state import StoryStateStore

    store = StoryStateStore(vault, project_id="p01-plain")
    service = AgentService(
        lambda _pid: store,
        lambda _pid: project_root,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="P01 样本：一次普通回答。"),
        registry_factory=registry_factory,
        heartbeat_interval=0.02,
    )
    session = service.create_session("p01-plain")
    submission = await service.submit_message(
        "p01-plain", session["id"], request_id="p01-plain-1", content="给我一句样本回答"
    )
    final = await _wait_for(service, "p01-plain", session["id"], {"succeeded", "failed"})
    return {
        "purpose": "completed session history: what a migrated transcript looks like with no pending work",
        "project_id": "p01-plain",
        "turn_id": submission.turn["id"],
        "final_status": final["status"],
        "snapshots": {
            "final": {
                "turn_status": final["status"],
                "rows": _rows(store.db_path, turn_id=submission.turn["id"]),
            }
        },
    }


async def _scenario_approval(TestModel, registry_factory, vault, project_root, *, approve: bool):
    from backend.agent_service import AgentService
    from backend.story_state import StoryStateStore

    project_id = "p01-approved" if approve else "p01-rejected"
    store = StoryStateStore(vault, project_id=project_id)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: project_root,
        model_factory=lambda _request: TestModel(
            call_tools=["write_file"],
            custom_output_text="P01 样本：审批后的收尾回答。" if approve else "P01 样本：作者拒绝后的回答。",
        ),
        registry_factory=registry_factory,
        heartbeat_interval=0.02,
    )
    session = service.create_session(project_id, authorization_mode="ask")
    submission = await service.submit_message(
        project_id, session["id"], request_id=f"p01-{project_id}-1", content="写入一个文件"
    )
    waiting = await _wait_for(service, project_id, session["id"], {"waiting_user", "failed", "succeeded"})
    snapshot = {
        "waiting": {
            "turn_status": waiting["status"],
            "rows": _rows(store.db_path, turn_id=submission.turn["id"]),
        }
    }
    if waiting["status"] != "waiting_user":
        return {
            "purpose": "approval pause (turn did not pause; recorded verbatim)",
            "project_id": project_id,
            "turn_id": submission.turn["id"],
            "final_status": waiting["status"],
            "snapshots": snapshot,
        }
    item = waiting["pending_interaction"]["items"][0]
    resolved = await service.resolve_interaction(
        project_id,
        session["id"],
        submission.turn["id"],
        approved=approve,
        reason="" if approve else "P01 样本：作者拒绝",
        interaction_id=item["interaction_id"],
        version=item["version"],
    )
    snapshot["after_decision"] = {
        "turn_status_after_resolve": resolved["status"],
        "rows": _rows(store.db_path, turn_id=submission.turn["id"]),
    }
    final = await _wait_for(service, project_id, session["id"], {"succeeded", "failed", "outcome_unknown", "canceled"})
    snapshot["final"] = {
        "turn_status": final["status"],
        "rows": _rows(store.db_path, turn_id=submission.turn["id"]),
    }
    # A second, identical decision must not create a second resume attempt.
    again = await service.resolve_interaction(
        project_id,
        session["id"],
        submission.turn["id"],
        approved=approve,
        reason="" if approve else "P01 样本：作者拒绝",
        interaction_id=item["interaction_id"],
        version=item["version"],
    )
    snapshot["repeated_decision"] = {
        "public_turn_status": again["status"],
        "interaction_statuses": [
            row.get("status")
            for row in _rows(store.db_path, turn_id=submission.turn["id"])["agent_v2_interactions"]
        ],
        "attempt_triggers": [
            row.get("trigger")
            for row in _rows(store.db_path, turn_id=submission.turn["id"])["agent_v2_attempts"]
        ],
    }
    return {
        "purpose": f"deferred approval batch persisted, resolved ({'approve' if approve else 'reject'}), resumed; includes the raw PydanticAI history that P09 must decode",
        "project_id": project_id,
        "turn_id": submission.turn["id"],
        "final_status": final["status"],
        "pending_item_tool_call_id": item["tool_call_id"],
        "snapshots": snapshot,
    }


async def _scenario_question(TestModel, registry_factory, vault, project_root):
    from backend.agent_service import AgentService
    from backend.story_state import StoryStateStore

    project_id = "p01-question"
    store = StoryStateStore(vault, project_id=project_id)
    service = AgentService(
        lambda _pid: store,
        lambda _pid: project_root,
        model_factory=lambda _request: TestModel(
            call_tools=["ask_user_question"], custom_output_text="P01 样本：拿到回答后的继续。"
        ),
        registry_factory=registry_factory,
        heartbeat_interval=0.02,
    )
    session = service.create_session(project_id)
    submission = await service.submit_message(
        project_id, session["id"], request_id="p01-question-1", content="先问我一个问题"
    )
    waiting = await _wait_for(service, project_id, session["id"], {"waiting_user", "failed", "succeeded"})
    snapshot = {"waiting": {"turn_status": waiting["status"], "rows": _rows(store.db_path, turn_id=submission.turn["id"])}}
    if waiting["status"] != "waiting_user":
        return {
            "purpose": "deferred question pause (did not pause; recorded verbatim)",
            "project_id": project_id,
            "turn_id": submission.turn["id"],
            "final_status": waiting["status"],
            "snapshots": snapshot,
        }
    item = waiting["pending_interaction"]["items"][0]
    await service.resolve_interaction(
        project_id,
        session["id"],
        submission.turn["id"],
        answer="让主角在灯塔下停下",
        interaction_id=item["interaction_id"],
        version=item["version"],
    )
    final = await _wait_for(service, project_id, session["id"], {"succeeded", "failed", "outcome_unknown"})
    snapshot["final"] = {"turn_status": final["status"], "rows": _rows(store.db_path, turn_id=submission.turn["id"])}
    return {
        "purpose": "CallDeferred question: what a pending 'question' interaction row looks like and how its resume attempt is stored",
        "project_id": project_id,
        "turn_id": submission.turn["id"],
        "final_status": final["status"],
        "pending_item_tool_call_id": item["tool_call_id"],
        "snapshots": snapshot,
    }


async def _scenario_provider_wire(registry_factory, vault: Path, project_root: Path, sentinel: str) -> dict[str, Any]:
    """The production model path against a local OpenAI-shaped endpoint.

    This is the only scenario that does **not** inject a ``model_factory``: it goes
    through ``agent_harness._default_model_factory`` (provider settings + ``httpx2``
    client + ``OpenAIChatModel``) and ``tests/stub_openai_server.py``, exactly like
    ``tests/test_agent_stub_provider.py`` does.  That is what makes it the migration
    sample P09 should trust: the stored history carries real ``provider_name`` /
    ``provider_response_id`` / ``finish_reason`` fields and the ``tool_call_id`` is the
    one the wire supplied, not one a test model invented.

    The API key is the run's sentinel value, so the export-time assertion below is a real
    leak check on headers/credentials rather than a formality.
    """

    from backend.agent_service import AgentService
    from backend.ai import update_model_settings
    from backend.story_state import StoryStateStore

    sys.path.insert(0, str(REPO_ROOT / "tests"))
    from stub_openai_server import StubProvider, requests_seen  # noqa: E402

    project_id = "p01-provider-wire"
    store = StoryStateStore(vault, project_id=project_id)
    with StubProvider(
        text="P01 样本：来自真实 wire 的收尾回答。",
        model_id="stub-writer",
        tool_plan=[
            [
                {
                    "id": "wire-call-00Kz9",
                    "function": {
                        "name": "write_file",
                        "arguments": {"path": "provider-note.md", "content": "灯塔的光每六秒扫过一次。"},
                    },
                }
            ]
        ],
    ) as stub:
        update_model_settings(
            store,
            provider="openai",
            base_url=stub.base_url,
            model="stub-writer",
            api_key=sentinel,
        )
        service = AgentService(
            lambda _pid: store,
            lambda _pid: project_root,
            registry_factory=registry_factory,
            heartbeat_interval=0.02,
        )
        session = service.create_session(project_id, authorization_mode="ask")
        submission = await service.submit_message(
            project_id, session["id"], request_id="p01-wire-1", content="用真实 wire 写一个文件"
        )
        waiting = await _wait_for(service, project_id, session["id"], {"waiting_user", "failed", "succeeded"})
        snapshots = {
            "waiting": {"turn_status": waiting["status"], "rows": _rows(store.db_path, turn_id=submission.turn["id"])}
        }
        wire_requests = [
            {"path": item["path"], "model": (item["body"] or {}).get("model"), "tools": len((item["body"] or {}).get("tools") or [])}
            for item in requests_seen()
        ]
        if waiting["status"] == "waiting_user":
            item = waiting["pending_interaction"]["items"][0]
            await service.resolve_interaction(
                project_id,
                session["id"],
                submission.turn["id"],
                approved=True,
                interaction_id=item["interaction_id"],
                version=item["version"],
            )
            final = await _wait_for(
                service, project_id, session["id"], {"succeeded", "failed", "outcome_unknown"}
            )
            snapshots["final"] = {
                "turn_status": final["status"],
                "rows": _rows(store.db_path, turn_id=submission.turn["id"]),
            }
            tool_call_id = item["tool_call_id"]
        else:
            final = waiting
            tool_call_id = None
    return {
        "purpose": "production model path (no injected factory) against a local OpenAI-shaped stub: provider-shaped history + a wire-supplied tool_call_id",
        "project_id": project_id,
        "turn_id": submission.turn["id"],
        "final_status": final["status"],
        "wire_tool_call_id": tool_call_id,
        "wire_requests": wire_requests,
        "snapshots": snapshots,
    }


def _scenario_expiry(vault: Path, project_root: Path) -> dict[str, Any]:
    """Store-level expiry: a pending row that a migration must not silently drop.

    ``AgentStore._lease_expiry`` clamps every deadline to at least 1 second
    (``max(1.0, seconds)``), so an already-expired row cannot be created through the
    public API at all.  This mirrors ``tests/test_agent_interaction_expiry.py`` and
    waits past the floor instead of writing the column by hand.
    """

    import time

    from backend.agent_store import AgentStore
    from backend.story_state import StoryStateStore

    project_id = "p01-expired"
    store = AgentStore(StoryStateStore(vault, project_id=project_id))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="p01-expired-1", prompt="过期样本")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="p01-collector")
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "tool_call_id": "p01-call-expired",
                    "tool_name": "write_file",
                    "args": {"path": "expired.md", "content": "x"},
                    "preview": {"operation": "write_file", "target": "expired.md"},
                }
            ],
        },
        result_history=[],
        expires_in_seconds=1.0,
    )
    before = _rows(store.story_store.db_path, turn_id=turn["id"])
    deadline = waiting["pending_interaction"]["expires_at"]
    time.sleep(1.3)
    expired = store.expire_due_interactions()
    after = _rows(store.story_store.db_path, turn_id=turn["id"])
    attempts = [row["trigger"] for row in after["agent_v2_attempts"]]
    return {
        "purpose": "expired pending interaction + closed turn, the state §5.3 must keep readable and blocked",
        "project_id": project_id,
        "turn_id": turn["id"],
        "expires_at_deadline": deadline,
        "expire_due_interactions_returned": len(expired),
        "resume_attempt_created_by_expiry": "approval_resume" in attempts,
        "attempt_triggers_after_expiry": attempts,
        "snapshots": {
            "before_sweep": {"rows": before},
            "after_sweep": {"rows": after},
        },
    }


def _write(path: Path, payload: dict[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str)
    if SENTINEL in text:
        raise AssertionError("provider secret leaked into an exported fixture")
    path.write_text(text + "\n", encoding="utf-8")
    return hashlib.sha256((text + "\n").encode("utf-8")).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(HERE),
        help="where the JSON samples are written (defaults to this directory)",
    )
    parser.add_argument("--keep-vault", action="store_true", help="print the throwaway vault path")
    args = parser.parse_args()

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    vault = Path(tempfile.mkdtemp(prefix="storyide-p01-w3-"))
    workspace = vault / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    _isolate_environment(vault)

    from pydantic import VERSION as PYDANTIC_VERSION

    import backend.agent_harness as harness_module
    import backend.agent_service as service_module
    import backend.agent_store as store_module
    import backend.agent_tools as tools_module

    registry, TestModel = _registry()
    registry_factory = lambda: registry  # noqa: E731 - the service calls it per attempt

    async def run_all():
        return {
            "scenario-plain-answer.json": await _scenario_plain(TestModel, registry_factory, vault, workspace),
            "scenario-approval-pending.json": await _scenario_approval(
                TestModel, registry_factory, vault, workspace, approve=True
            ),
            "scenario-rejected-interaction.json": await _scenario_approval(
                TestModel, registry_factory, vault, workspace, approve=False
            ),
            "scenario-question-pending.json": await _scenario_question(TestModel, registry_factory, vault, workspace),
            "scenario-provider-wire-approval.json": await _scenario_provider_wire(
                registry_factory, vault, workspace, SENTINEL
            ),
        }

    results = asyncio.run(run_all())
    results["scenario-interaction-expired.json"] = _scenario_expiry(vault, workspace)

    import importlib.metadata as md

    git_head = ""
    try:
        git_head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:  # noqa: BLE001 - fixture metadata must not fail the run
        git_head = "unknown"

    digests: dict[str, str] = {}
    for filename, payload in results.items():
        payload.setdefault(
            "regenerate",
            ".venv/bin/python docs/implementation/fixtures/p01-history/collect_p01_history.py",
        )
        payload["collected_at_vault"] = str(vault)
        digests[filename] = _write(out / filename, payload)

    manifest = {
        "regenerate": ".venv/bin/python docs/implementation/fixtures/p01-history/collect_p01_history.py",
        "git_head": git_head,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "pydantic": PYDANTIC_VERSION,
        "pydantic_ai": md.version("pydantic-ai-slim"),
        "openai_sdk": md.version("openai"),
        "httpx2": md.version("httpx2"),
        "line_counts": {
            "backend/agent_harness.py": len(Path(f"{REPO_ROOT}/backend/agent_harness.py").read_text().splitlines()),
            "backend/agent_service.py": len(Path(f"{REPO_ROOT}/backend/agent_service.py").read_text().splitlines()),
            "backend/agent_store.py": len(Path(f"{REPO_ROOT}/backend/agent_store.py").read_text().splitlines()),
            "backend/agent_tools.py": len(Path(f"{REPO_ROOT}/backend/agent_tools.py").read_text().splitlines()),
        },
        "modules_exercised": [
            harness_module.__name__,
            service_module.__name__,
            store_module.__name__,
            tools_module.__name__,
        ],
        "model_injection": "5 of 6 scenarios: AgentService(model_factory=lambda _request: pydantic_ai.models.test.TestModel(...))",
        "production_provider_boundary": "backend/agent_harness.py:_default_model_factory still raises ProviderUnavailable for provider fake/test; it is bypassed by injection, not removed",
        "production_path_scenario": "scenario-provider-wire-approval.json injects nothing: provider=openai + base_url -> tests/stub_openai_server.py (the C-CAN-01 protocol-stub canary channel used by tests/test_agent_stub_provider.py)",
        "secret_sentinel": {
            "env": "STORYIDE_OPENAI_API_KEY",
            "note": "unique per run; every exported file is asserted not to contain it",
        },
        "files": digests,
        "throwaway_vault": str(vault),
    }
    (out / "_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({"manifest": manifest["files"], "vault": str(vault)}, indent=2))
    if not args.keep_vault:
        import shutil

        shutil.rmtree(vault, ignore_errors=True)
        print("vault removed:", str(vault))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
