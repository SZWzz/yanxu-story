#!/usr/bin/env python3
"""Collect the R01 backend contract and temporary-vault runtime baseline.

The same file must be copied byte-for-byte into the fixed-revision worktree before
collecting the comparison side. It uses only a temporary vault and never contacts a
Provider. Contract snapshots are deterministic; measurements are observations and are
not used as equality gates.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import copy
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import tracemalloc
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

_ID_RE = re.compile(r"\b(?:agentprep|agent_run|agent_turn|attempt|call|chapter|ch|cog|disc|doc|ent|event|fact|job|node|op|position|proposal|rel|rev|run|session|story|thread)_[A-Za-z0-9_-]+\b")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _normalized_sql(value: str | None) -> str:
    return " ".join(str(value or "").split())


def _schema_shape(model: Any) -> dict[str, Any]:
    try:
        return model.model_json_schema()
    except Exception as exc:  # the exception class is useful; exception text can carry paths
        return {"schema_error": type(exc).__name__}


def _route_shape(app: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    def expanded(route: Any):
        # FastAPI >=0.137 defers included-router flattening until match time;
        # FastAPI 0.168.5 also changed private effective_candidates() items to
        # _APIRouteCandidate wrappers without .path. Prefer the public helper.
        effective_contexts = getattr(route, "effective_route_contexts", None)
        if callable(effective_contexts):
            for candidate in effective_contexts():
                yield from expanded(candidate)
            return
        included = getattr(route, "original_router", None)
        if included is not None:
            for child in included.routes:
                yield from expanded(child)
            return
        yield route

    registrations: list[dict[str, Any]] = []
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:
        route_stream = (effective for route in app.routes for effective in expanded(route))
    else:
        route_stream = iter_route_contexts(app.routes)
    for index, route in enumerate(route_stream):
        methods = sorted(str(method) for method in (getattr(route, "methods", None) or []))
        dependencies = []
        for dependency in getattr(getattr(route, "dependant", None), "dependencies", ()):
            call = getattr(dependency, "call", None)
            if call is not None:
                dependencies.append(
                    f"{getattr(call, '__module__', '')}.{getattr(call, '__qualname__', type(call).__name__)}"
                )
        registrations.append(
            {
                "order": index,
                "path": str(getattr(route, "path", "")),
                "methods": methods,
                "name": str(getattr(route, "name", "")),
                "route_type": type(getattr(route, "original_route", route)).__name__,
                "include_in_schema": bool(getattr(route, "include_in_schema", False)),
                "dependencies": sorted(set(dependencies)),
            }
        )
    schema = app.openapi()
    operations: dict[str, Any] = {}
    for path, path_item in schema.get("paths", {}).items():
        for method, operation in path_item.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete", "options", "head", "trace"}:
                continue
            operations[f"{method.upper()} {path}"] = {
                "operationId": operation.get("operationId"),
                "tags": operation.get("tags", []),
                "parameters": operation.get("parameters", []),
                "requestBody": operation.get("requestBody", {}),
                "responses": operation.get("responses", {}),
                "security": operation.get("security", []),
            }
    openapi = {
        "openapi": schema.get("openapi"),
        "info": schema.get("info", {}),
        "servers": schema.get("servers", []),
        "paths": operations,
        "components": schema.get("components", {}),
    }
    return registrations, openapi


def _tool_shape(registry: Any) -> list[dict[str, Any]]:
    result = []
    for definition in sorted(registry.definitions(), key=lambda item: item.name):
        arguments = _schema_shape(definition.args_model)
        result.append(
            {
                "name": definition.name,
                "category": definition.category,
                "access": str(getattr(definition.access, "value", definition.access)),
                "risk_level": definition.risk_level,
                "requires_approval": bool(definition.requires_approval),
                "auto_commit_on_approval": bool(definition.auto_commit_on_approval),
                "model_visible": bool(definition.model_visible),
                "legacy": bool(definition.legacy),
                "sequential": bool(definition.sequential),
                "max_result_chars": int(definition.max_result_chars),
                "arguments": arguments,
                "arguments_sha256": _sha(arguments),
            }
        )
    return result


def _backend_import_graph() -> dict[str, list[str]]:
    graph: dict[str, list[str]] = {}
    for source in sorted((REPO / "backend").rglob("*.py")):
        relative = source.relative_to(REPO).with_suffix("")
        parts = list(relative.parts)
        if parts[-1] == "__init__":
            parts.pop()
        module = ".".join(parts)
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=source.as_posix())
        imports: set[str] = set()
        package = module if source.name == "__init__.py" else module.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names if alias.name == "backend" or alias.name.startswith("backend."))
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    package_parts = package.split(".") if package else []
                    keep = max(0, len(package_parts) - node.level + 1)
                    base = package_parts[:keep]
                    if node.module:
                        base.extend(node.module.split("."))
                    imported = ".".join(base)
                    if imported == "backend" or imported.startswith("backend."):
                        imports.add(imported)
                elif node.module and (node.module == "backend" or node.module.startswith("backend.")):
                    imports.add(node.module)
        graph[module] = sorted(imports)
    return graph


def _backend_symbol_inventory() -> dict[str, list[dict[str, Any]]]:
    """List every module-level function/class entrypoint used by the migration ledger."""
    inventory: dict[str, list[dict[str, Any]]] = {}
    for source in sorted((REPO / "backend").rglob("*.py")):
        relative = source.relative_to(REPO).with_suffix("")
        parts = list(relative.parts)
        if parts[-1] == "__init__":
            parts.pop()
        module = ".".join(parts)
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=source.as_posix())
        inventory[module] = [
            {
                "name": node.name,
                "kind": "class" if isinstance(node, ast.ClassDef) else "function",
            }
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ]
    return inventory


def _environment_names() -> dict[str, list[str]]:
    names: dict[str, set[str]] = {}
    for source in sorted((REPO / "backend").rglob("*.py")):
        if "__pycache__" in source.parts:
            continue
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=source.as_posix())
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "getenv":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    found.add(node.args[0].value)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    if isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "environ":
                        found.add(node.args[0].value)
                    elif isinstance(node.func.value, ast.Name) and node.func.value.id in {"env", "environ"}:
                        found.add(node.args[0].value)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "env_int":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    found.add(node.args[0].value)
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
                key = node.slice
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    found.add(key.value)
            if isinstance(node, ast.Compare) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
                if any(isinstance(item, ast.Attribute) and item.attr == "environ" for item in node.comparators):
                    found.add(node.left.value)
            if isinstance(node, ast.For) and any(
                isinstance(target, ast.Name) and target.id in {"env_key", "env_var"}
                for target in ast.walk(node.target)
            ):
                for item in ast.walk(node.iter):
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        candidate = item.value
                        if candidate and candidate.replace("_", "").isalnum() and candidate == candidate.upper():
                            found.add(candidate)
        if found:
            names[source.relative_to(REPO).as_posix()] = found
    return {path: sorted(values) for path, values in names.items()}


def _lifecycle_calls(source_path: Path) -> list[str]:
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=source_path.as_posix())
    function = next(
        (node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_runtime_lifespan"),
        None,
    )
    if function is None:
        return []
    calls: list[str] = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
            if name:
                calls.append(name)
    return calls


def _database_shape(store: Any) -> dict[str, Any]:
    with store._connect() as connection:  # noqa: SLF001 - temporary-vault contract inventory
        tables = []
        for row in connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ):
            name = str(row[0])
            columns = [
                {
                    "name": str(column[1]),
                    "type": str(column[2]),
                    "notnull": bool(column[3]),
                    "default": column[4],
                    "pk_order": int(column[5]),
                }
                for column in connection.execute(f'PRAGMA table_info("{name}")')
            ]
            tables.append({"name": name, "columns": columns, "sql": _normalized_sql(row[1])})
        indexes = [
            {"name": str(row[0]), "table": str(row[1]), "sql": _normalized_sql(row[2])}
            for row in connection.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
    return {"tables": tables, "indexes": indexes}


def _normalized_context_text(text: str) -> str:
    return _ID_RE.sub("<id>", text)


def _normalize_temp_paths(value: Any, temp_root: Path) -> Any:
    if isinstance(value, dict):
        return {key: _normalize_temp_paths(item, temp_root) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_temp_paths(item, temp_root) for item in value]
    if isinstance(value, str):
        normalized = value.replace(str(temp_root), "<temporary-root>")
        if str(temp_root) in value:
            normalized = normalized.replace("\\", "/")
        return normalized
    return value


def _collect() -> dict[str, Any]:
    if "backend.main" in sys.modules:
        raise RuntimeError(
            "R01 collection must run in a fresh Python process so an earlier app/config import cannot redirect it to a real vault"
        )
    with tempfile.TemporaryDirectory(prefix="storyide-r01-probe-") as temp_name:
        root = Path(temp_name).resolve()
        vault = root / "vault"
        vault.mkdir()
        os.environ["NOTES_DIR"] = str(vault)
        os.environ["PLUGINS_DIR"] = str(root / "plugins")
        os.environ["STORY_PROJECT_ID"] = "r01-default"

        import_started = time.perf_counter_ns()
        from backend import main
        from backend.agent_memory import AgentMemoryStore
        from backend.agent_service import AgentService
        from backend.agent_store import AgentStore
        from backend.agent_tools import build_story_tool_registry
        from backend.context_builder import build_context
        from backend.document_service import DocumentService
        from backend.project_context import ProjectContextRegistry
        from backend.story_backup import create_story_backup
        from backend.story_jobs import DurableJobService
        from backend.story_narrative import NarrativeStore
        from backend.story_review import ReviewService
        from backend.story_state import StoryStateStore

        import_ms = (time.perf_counter_ns() - import_started) / 1_000_000
        route_registrations, openapi = _route_shape(main.app)
        registry = build_story_tool_registry()
        tools = _tool_shape(registry)
        main_config = main.config
        safe_config = {
            "app": {key: main_config.get("app", {}).get(key) for key in ("name", "version")},
            "server": {
                key: main_config.get("server", {}).get(key)
                for key in ("host", "port", "reload", "allowed_origins")
                if key in main_config.get("server", {})
            },
            "authentication": {"enabled": bool(main_config.get("authentication", {}).get("enabled", False))},
            "storage_keys": sorted((main_config.get("storage") or {}).keys()),
            "story_keys": sorted((main_config.get("story") or {}).keys()),
            "notes_root_configured_by_probe": True,
        }

        # Two projects share one temporary vault database but keep separate story rows.
        alpha = StoryStateStore(vault, project_id="probe-alpha", default_project_id="r01-default")
        beta = StoryStateStore(vault, project_id="probe-beta", default_project_id="r01-default")
        alpha.create_project(project_id="probe-alpha", name="Probe Alpha")
        beta.create_project(project_id="probe-beta", name="Probe Beta")
        alpha_notes = vault / ".storyide" / "projects" / "probe-alpha" / "notes"
        beta_notes = vault / ".storyide" / "projects" / "probe-beta" / "notes"
        alpha_notes.mkdir(parents=True, exist_ok=True)
        beta_notes.mkdir(parents=True, exist_ok=True)
        alpha.create_entity(kind="character", name="ALPHA_SENTINEL", summary="probe")
        beta.create_entity(kind="character", name="BETA_SENTINEL", summary="probe")
        AgentStore(alpha)
        NarrativeStore(alpha, notes_root=alpha_notes)
        DurableJobService(alpha)
        ReviewService(alpha, notes_root=alpha_notes)
        AgentMemoryStore(alpha)
        document_service = DocumentService(alpha, alpha_notes)

        backup_path = root / "probe-alpha.zip"
        create_story_backup(alpha, alpha_notes, backup_path)
        with zipfile.ZipFile(backup_path) as archive:
            backup_manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            db_path = root / "backup-check.sqlite3"
            db_path.write_bytes(archive.read("story.sqlite3"))
        with sqlite3.connect(db_path) as connection:
            foreign_project_rows = int(
                connection.execute("SELECT COUNT(*) FROM entities WHERE project_id = 'probe-beta'").fetchone()[0]
            )

        deletion = StoryStateStore(vault, project_id="probe-delete", default_project_id="r01-default")
        deletion.create_project(project_id="probe-delete", name="Probe Delete")
        deletion.create_entity(kind="character", name="DELETE_SENTINEL")
        # Realize lazy tables before observing the delete manifest.
        AgentStore(deletion)
        NarrativeStore(deletion, notes_root=vault / ".storyide" / "projects" / "probe-delete" / "notes")
        DurableJobService(deletion)
        ReviewService(deletion)
        deletion_result = deletion.delete_project("probe-delete")

        registry_probe = ProjectContextRegistry(default_project_id="r01-default")
        same_vault_alpha = registry_probe.get(vault, "probe-alpha")
        same_vault_beta = registry_probe.get(vault, "probe-beta")
        other_vault_alpha = registry_probe.get(root / "other-vault", "probe-alpha")
        project_isolation = {
            "distinct_project_contexts": same_vault_alpha is not same_vault_beta,
            "vault_root_in_cache_key": same_vault_alpha is not other_vault_alpha,
            "alpha_entity_count": len(alpha.list_entities(status=None)),
            "beta_entity_count": len(beta.list_entities(status=None)),
        }

        # Contract-bound context sample, using only temporary project data.
        context_vault = root / "context-vault"
        context_notes = context_vault / "notes"
        context_notes.mkdir(parents=True)
        body = "# 第1章\n\n阿文在码头等船。\n"
        (context_notes / "chapter.md").write_text(body, encoding="utf-8")
        context_store = StoryStateStore(context_vault, project_id="context-alpha")
        viewer = context_store.create_entity(kind="character", name="阿文")
        chapter = context_store.create_chapter(
            note_path="chapter.md",
            title="第1章 等船",
            status="drafting",
            pov_entity_id=viewer["id"],
        )
        position = context_store.create_position(label="第1幕", ordinal=1)
        context_store.create_event(
            title="基准事件：船钟响起",
            summary="船队返港",
            position_id=position["id"],
        )
        context_args = {
            "scene": "chapter_generation",
            "chapter_id": chapter["id"],
            "scope": "author",
            "story_position_id": position["id"],
            "max_chars": 4_000,
        }
        context_started = time.perf_counter_ns()
        context_bundle = build_context(context_notes, context_store, **context_args)
        context_elapsed_ms = (time.perf_counter_ns() - context_started) / 1_000_000
        context_text = _normalized_context_text(str(context_bundle.get("model_input") or ""))
        context_behavior = {
            "input": context_text,
            "input_sha256": hashlib.sha256(context_text.encode("utf-8")).hexdigest(),
            "input_chars": len(context_text),
            "selected_types": sorted(
                str(row.get("type") or "") for row in context_bundle.get("included", [])
            ),
            "omitted_codes": sorted(
                str(row.get("omitted_code") or "") for row in context_bundle.get("manifest", []) if not row.get("selected")
            ),
        }

        # Concurrent conditional document writes: each operation is isolated to a
        # separate temporary path, and the result records only statuses/counts.
        write_started = time.perf_counter_ns()
        def save_one(index: int) -> dict[str, str]:
            try:
                result = document_service.save_path(
                    f"parallel/note-{index:02d}.md",
                    f"R01 write sample {index}\n",
                    expected_fingerprint=None,
                    if_absent=True,
                    operation_id=f"r01-write-{index:02d}",
                )
                return {"status": str(result.get("status") or "")}
            except Exception as exc:
                # A failed write is an observation, not a reason to lose the rest
                # of the baseline. Keep the exception class and stable SQLite code;
                # exception text may include a machine path and is intentionally
                # excluded from the report.
                return {
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "sqlite_errorname": str(getattr(exc, "sqlite_errorname", "") or ""),
                }

        with ThreadPoolExecutor(max_workers=4) as pool:
            write_statuses = list(pool.map(save_one, range(8)))
        concurrent_write_ms = (time.perf_counter_ns() - write_started) / 1_000_000

        # App import and lifecycle use the probe vault. Redirect archive sweeping to
        # this temporary directory so startup cannot inspect or remove user temp files.
        import tempfile as tempfile_module
        gettempdir = tempfile_module.gettempdir
        tempfile_module.gettempdir = lambda: str(root)
        try:
            startup_started = time.perf_counter_ns()
            from fastapi.testclient import TestClient
            with TestClient(main.app) as client:
                startup_ms = (time.perf_counter_ns() - startup_started) / 1_000_000
                request_started = time.perf_counter_ns()
                config_response = client.get("/api/config")
                first_request_ms = (time.perf_counter_ns() - request_started) / 1_000_000
                config_body = config_response.json() if config_response.headers.get("content-type", "").startswith("application/json") else {}

                # Record representative runtime error envelopes without depending
                # on provider credentials or leaving auth changes on the imported
                # module. These calls stay inside this temporary-vault client.
                authentication = main.config.setdefault("authentication", {})
                original_authentication = copy.deepcopy(authentication)
                try:
                    authentication["enabled"] = True
                    authentication["api_key"] = "r01-temporary-probe-key"
                    authentication["password_hash"] = ""
                    unauthorized_api = client.get("/api/config")
                    unauthorized_page = client.get("/", follow_redirects=False)
                finally:
                    authentication.clear()
                    authentication.update(original_authentication)

                invalid_query = client.get("/api/search")
                missing_entity = client.get("/api/story/entities/r01-missing-entity")
                http_error_behavior = {
                    "unauthenticated_api": {
                        "status_code": int(unauthorized_api.status_code),
                        "body": unauthorized_api.json(),
                        "content_type": str(unauthorized_api.headers.get("content-type") or ""),
                    },
                    "unauthenticated_page": {
                        "status_code": int(unauthorized_page.status_code),
                        "location": str(unauthorized_page.headers.get("location") or ""),
                    },
                    "missing_required_query": {
                        "status_code": int(invalid_query.status_code),
                        "body": invalid_query.json(),
                    },
                    "missing_entity": {
                        "status_code": int(missing_entity.status_code),
                        "body": missing_entity.json(),
                    },
                }

                # Capture the actual SSE handler contract with a synthetic durable
                # event. TestClient buffers unbounded streams, so invoke the same
                # route handler and consume exactly its first body frame.
                from starlette.requests import Request

                stream_session_response = client.post(
                    "/api/agent/sessions", json={"title": "R01 SSE contract probe"}
                )
                stream_session_id = str(stream_session_response.json()["id"])
                stream_store = main.get_story_store()
                stream_service = main.get_story_agent_service()
                stream_journal = AgentStore(stream_store)
                stream_turn = stream_journal.create_turn(
                    stream_session_id, request_id="r01-http-sse", prompt="probe"
                )
                stream_attempt = stream_journal.get_attempt(str(stream_turn["current_attempt_id"]))
                prior_stream_events = stream_journal.list_events(stream_session_id, limit=500)
                stream_cursor = max(
                    (int(row["sequence"]) for row in prior_stream_events), default=0
                )
                stream_service._append(
                    main._story_project_id,
                    stream_session_id,
                    turn_id=str(stream_turn["id"]),
                    run_id=str(stream_attempt.get("run_id") or "r01-run"),
                    attempt_id=str(stream_attempt["id"]),
                    event_type="assistant_message_delta",
                    status="running",
                    payload={"text_delta": "R01 SSE sample"},
                )

                async def unused_receive():
                    await asyncio.sleep(3600)
                    return {"type": "http.request", "body": b"", "more_body": False}

                stream_request = Request(
                    {
                        "type": "http",
                        "asgi": {"version": "3.0", "spec_version": "2.3"},
                        "http_version": "1.1",
                        "method": "GET",
                        "scheme": "http",
                        "path": f"/api/agent/sessions/{stream_session_id}/events/stream",
                        "raw_path": f"/api/agent/sessions/{stream_session_id}/events/stream".encode(),
                        "query_string": f"project_id={main._story_project_id}&after={stream_cursor}".encode(),
                        "headers": [(b"accept", b"text/event-stream")],
                        "client": ("r01-probe", 0),
                        "server": ("r01-probe", 80),
                        "root_path": "",
                    },
                    receive=unused_receive,
                )

                async def read_first_sse_frame() -> tuple[int, dict[str, str], str]:
                    response = await main.stream_agent_events(
                        stream_session_id,
                        stream_request,
                        project_id=main._story_project_id,
                        after=stream_cursor,
                    )
                    try:
                        frame = await anext(response.body_iterator)
                    finally:
                        await response.body_iterator.aclose()
                    names = ("content-type", "cache-control", "x-accel-buffering")
                    return response.status_code, {
                        name: str(response.headers.get(name) or "") for name in names
                    }, str(frame)

                sse_status, sse_headers, sse_frame = asyncio.run(read_first_sse_frame())
                sse_lines = [line for line in sse_frame.splitlines() if line]
                sse_data = next(
                    (json.loads(line[5:].strip()) for line in sse_lines if line.startswith("data:")),
                    {},
                )
                raw_frame_id = next(
                    (line[3:].strip() for line in sse_lines if line.startswith("id:")), "0"
                )
                try:
                    decoded_frame_id = AgentStore._decode_event_cursor(raw_frame_id)
                except ValueError:
                    frame_id_sequence = int(raw_frame_id)
                else:
                    if (
                        decoded_frame_id.get("project_id") != main._story_project_id
                        or decoded_frame_id.get("session_id") != stream_session_id
                    ):
                        raise AssertionError("SSE cursor was not scoped to its project and session")
                    frame_id_sequence = int(decoded_frame_id["sequence"])
                http_sse_contract = {"status_code": sse_status, "headers": sse_headers}
                http_sse_behavior = {
                    "after_cursor": stream_cursor,
                    # The public SSE id is an opaque recovery cursor; the sanitized
                    # report records its sequence only after checking its binding.
                    "frame_id": frame_id_sequence,
                    "event_name": next((line[7:].strip() for line in sse_lines if line.startswith("event:")), ""),
                    "payload_sequence": int(sse_data.get("sequence") or 0),
                    "payload_type": str(sse_data.get("type") or ""),
                    "payload_text": str((sse_data.get("payload") or {}).get("text_delta") or ""),
                }
                for thread in tuple(threading.enumerate()):
                    if thread.name == "note-index-warmup":
                        thread.join(timeout=10)
        finally:
            tempfile_module.gettempdir = gettempdir

        # Measure durable event -> async stream delivery without starting a model or
        # Provider. This is an in-process SSE generator measure, not socket P95.
        sse_vault = root / "sse-vault"
        sse_store = StoryStateStore(sse_vault, project_id="sse-alpha")
        service = AgentService(lambda _project_id: sse_store, lambda _project_id: sse_vault)
        session = service.create_session("sse-alpha")
        journal = AgentStore(sse_store)
        turn = journal.create_turn(session["id"], request_id="r01-sse", prompt="probe")
        attempt = journal.get_attempt(str(turn["current_attempt_id"]))
        previous = journal.list_events(session["id"], limit=500)
        last_sequence = max((int(row["sequence"]) for row in previous), default=0)

        async def measure_sse() -> dict[str, Any]:
            generator = service.events_stream("sse-alpha", session["id"], after=last_sequence)
            first = await asyncio.wait_for(anext(generator), timeout=2)
            waiting = asyncio.create_task(anext(generator))
            await asyncio.sleep(0)
            started = time.perf_counter_ns()
            service._append(
                "sse-alpha",
                session["id"],
                turn_id=str(turn["id"]),
                run_id=str(attempt.get("run_id") or "r01-run"),
                attempt_id=str(attempt["id"]),
                event_type="assistant_message_delta",
                status="running",
                payload={"text_delta": "R01 SSE sample"},
            )
            delivered = await asyncio.wait_for(waiting, timeout=2)
            elapsed = (time.perf_counter_ns() - started) / 1_000_000
            await generator.aclose()
            return {
                "initial_frame_type": str(first.get("type") or ""),
                "delivered_type": str(delivered.get("type") or ""),
                "delivered_sequence_delta": int(delivered.get("sequence") or 0) - last_sequence,
                "delivered_payload_text": str((delivered.get("payload") or {}).get("text_delta") or ""),
                "delivery_ms": elapsed,
            }

        tracemalloc.start()
        sse_behavior = asyncio.run(measure_sse())
        _current_bytes, sse_peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        default_store = main.get_story_store()
        snapshot_keys = sorted(default_store._story_snapshot().keys())  # noqa: SLF001
        schema_info = _normalize_temp_paths(default_store.schema_info(), root)
        database = _database_shape(default_store)
        with default_store._connect() as connection:  # noqa: SLF001
            deletion_tables = default_store._project_scoped_tables(connection)  # noqa: SLF001

        toml_loader = None
        for name in ("tomllib", "tomli"):
            try:
                toml_loader = __import__(name)
                break
            except ImportError:
                continue
        try:
            if toml_loader is not None:
                project_metadata = toml_loader.loads(
                    (REPO / "pyproject.toml").read_text(encoding="utf-8")
                )
                console_scripts = dict(project_metadata.get("project", {}).get("scripts", {}))
            else:
                console_scripts = {}
        except (OSError, ValueError):
            console_scripts = {}

        contracts = {
            "config": safe_config,
            "environment_names_by_module": _environment_names(),
            "console_scripts": console_scripts,
            "app_routes_in_registration_order": route_registrations,
            "openapi": openapi,
            "openapi_sha256": _sha(openapi),
            "agent_tools": tools,
            "agent_tools_sha256": _sha(tools),
            "backend_import_graph": _backend_import_graph(),
            "backend_symbols": _backend_symbol_inventory(),
            "runtime_lifespan_call_names": _lifecycle_calls(REPO / "backend" / "main.py"),
            "http_sse_response_contract": http_sse_contract,
            "schema_info": schema_info,
            "database": database,
            "story_snapshot_sections": snapshot_keys,
            "project_deletion_scoped_table_inventory": sorted(deletion_tables),
            "backup_manifest_contract": {
                "format": backup_manifest.get("format"),
                "schema_name": backup_manifest.get("schema_name"),
                "schema_version": backup_manifest.get("schema_version"),
                "project_id": "<project>",
                "members": sorted(backup_manifest.get("files", {})),
                "counted_tables": backup_manifest.get("counted_tables", []),
                "count_keys": sorted((backup_manifest.get("counts") or {}).keys()),
            },
            "project_deletion_behavior": {
                "table_order": list((deletion_result.get("deleted_rows") or {}).keys()),
                "deleted_rows_by_table": deletion_result.get("deleted_rows") or {},
            },
        }
        behavior = {
            "project_isolation": project_isolation,
            "backup_cross_project_row_count": foreign_project_rows,
            "context_preparation": context_behavior,
            "http_first_request": {
                "status_code": int(config_response.status_code),
                "response_key_types": {
                    key: type(value).__name__ for key, value in sorted(config_body.items())
                } if isinstance(config_body, dict) else {},
            },
            "http_error_samples": http_error_behavior,
            "http_sse_first_frame": http_sse_behavior,
            "concurrent_document_writes": {
                "requested": len(write_statuses),
                "outcomes": sorted(
                    write_statuses,
                    key=lambda row: (
                        row.get("status", ""),
                        row.get("error_type", ""),
                        row.get("sqlite_errorname", ""),
                    ),
                ),
                "registered_documents": len(document_service.list_documents()),
            },
            "sse_delivery": {key: value for key, value in sse_behavior.items() if key != "delivery_ms"},
        }
        measurements = {
            "python_import_ms": import_ms,
            "app_lifespan_startup_ms": startup_ms,
            "first_config_request_ms": first_request_ms,
            "context_prepare_ms": context_elapsed_ms,
            "eight_concurrent_document_writes_ms": concurrent_write_ms,
            "sse_generator_delivery_ms": sse_behavior["delivery_ms"],
            "sse_probe_peak_tracemalloc_bytes": int(sse_peak_bytes),
            "timing_note": "single local observation; no pass threshold inferred",
        }
        return {
            "probe_version": "r01-contract-v1",
            "contract_snapshot": contracts,
            "behavior": behavior,
            "measurements": measurements,
        }


def _diff(left: Any, right: Any, path: str = "$") -> list[dict[str, Any]]:
    if type(left) is not type(right):
        return [{"path": path, "left": left, "right": right}]
    if isinstance(left, dict):
        output = []
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                output.append({"path": f"{path}.{key}", "left": left.get(key, "<missing>"), "right": right.get(key, "<missing>")})
            else:
                output.extend(_diff(left[key], right[key], f"{path}.{key}"))
            if len(output) >= 100:
                return output[:100]
        return output
    if isinstance(left, list):
        output = []
        if len(left) != len(right):
            output.append({"path": f"{path}.length", "left": len(left), "right": len(right)})
        for index, (left_item, right_item) in enumerate(zip(left, right)):
            output.extend(_diff(left_item, right_item, f"{path}[{index}]"))
            if len(output) >= 100:
                return output[:100]
        return output
    return [] if left == right else [{"path": path, "left": left, "right": right}]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the collection report to this path")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("FIXED", "CURRENT"), help="compare stable contract and behavior snapshots")
    args = parser.parse_args()
    if args.compare:
        left = json.loads(args.compare[0].read_text(encoding="utf-8"))
        right = json.loads(args.compare[1].read_text(encoding="utf-8"))
        differences = _diff(
            {key: left.get(key) for key in ("probe_version", "contract_snapshot", "behavior")},
            {key: right.get(key) for key in ("probe_version", "contract_snapshot", "behavior")},
        )
        print(json.dumps({"equal": not differences, "difference_count_at_least": len(differences), "differences": differences}, ensure_ascii=False, indent=2))
        return 0 if not differences else 1
    report = _collect()
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(serialized)
    print(f"contract_sha256={_sha(report['contract_snapshot'])}", file=sys.stderr)
    print(f"behavior_sha256={_sha(report['behavior'])}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
