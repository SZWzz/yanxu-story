"""MCP settings / discovery / project-binding HTTP routes (author surface).

This is the **settings** entry point, not the Agent message API: the author configures
which external servers exist (user-level) and which tools a project may use. The Agent
still only accepts natural language and bounded context — no MCP authority fields.

Contract notes that the tests pin:

* responses carry a bounded, secret-free whitelist; secret fields only report
  ``saved``/``missing``;
* writes use ``expected_revision`` CAS and answer 409 on a stale revision;
* project bindings are scoped by the project id **in the path**, and an unknown
  project is 404 instead of being created on demand;
* deleting a server revokes its grants in the same request (config first, then the
  grants it authorized).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ... import mcp_grants, mcp_secrets, mcp_settings
from ...agent_runtime import mcp_runtime as mcp_runtime_module
from ...agent_runtime.mcp_runtime import McpRuntimeError, runtime_mcp
from ...bootstrap.runtime import current_runtime
from ...project_context import context_for_runtime, story_store_for_runtime
from ...story_state import StoryStateError, StoryStateStore

api_router = APIRouter()

_INSTALL_HINT = "pip install 'yanxu-harness[mcp]'"


# -- servers -----------------------------------------------------------------


@api_router.get("/mcp/servers", tags=["MCP"])
async def list_mcp_servers():
    """Configuration summaries only: zero network, zero process."""

    return {
        "store_revision": mcp_settings.mcp_settings_revision(),
        "servers": [_server_dto(record) for record in mcp_settings.list_servers()],
    }


@api_router.get("/mcp/servers/{server_id}", tags=["MCP"])
async def get_mcp_server(server_id: str):
    record = mcp_settings.get_server(server_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown MCP server: {server_id}")
    return _server_dto(record)


@api_router.post("/mcp/servers", tags=["MCP"])
async def create_mcp_server(payload: dict):
    try:
        record = mcp_settings.create_server(payload)
    except mcp_settings.McpSettingsError as exc:
        raise _settings_http_error(exc) from exc
    return _server_dto(record)


@api_router.put("/mcp/servers/{server_id}", tags=["MCP"])
async def update_mcp_server(server_id: str, payload: dict):
    expected = _expected_revision(payload)
    try:
        record = mcp_settings.update_server(server_id, payload, expected_revision=expected)
    except mcp_settings.McpSettingsError as exc:
        raise _settings_http_error(exc) from exc
    return _server_dto(record)


@api_router.delete("/mcp/servers/{server_id}", tags=["MCP"])
async def delete_mcp_server(
    server_id: str, expected_revision: int | None = None, payload: dict | None = None
):
    if expected_revision is None:
        expected_revision = _expected_revision(payload or {})
    elif isinstance(expected_revision, bool):
        raise HTTPException(status_code=400, detail="expected_revision must be an integer")
    record = mcp_settings.get_server(server_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown MCP server: {server_id}")
    revoked = _revoke_everywhere(server_id)
    try:
        mcp_settings.delete_server(server_id, expected_revision=expected_revision)
    except mcp_settings.McpSettingsError as exc:
        raise _settings_http_error(exc) from exc
    return {"server_id": server_id, "deleted": True, "revoked_grants": revoked}


@api_router.get("/mcp/servers/{server_id}/status", tags=["MCP"])
async def mcp_server_status(server_id: str):
    """A zero-probe status: config + SDK presence + the runtime's live/failed fact."""

    record = mcp_settings.get_server(server_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown MCP server: {server_id}")
    status = dict(runtime_mcp(current_runtime()).status(server_id))
    # Single Source: the runtime module owns the SDK probe (tests switch it there).
    available = mcp_runtime_module.sdk_available()
    status.update(
        {
            "sdk_available": available,
            "store_revision": mcp_settings.mcp_settings_revision(),
            "secret_revision": mcp_secrets.mcp_secret_revision(server_id),
            "secret_present": _secret_presence(record),
            "install_hint": _INSTALL_HINT if status["state"] == "dependency_missing" else "",
        }
    )
    return status


@api_router.post("/mcp/servers/{server_id}/discover", tags=["MCP"])
async def discover_mcp_server(server_id: str):
    """The author's explicit, time-bounded directory read (list only, no business tool)."""

    if mcp_settings.get_server(server_id) is None:
        raise HTTPException(status_code=404, detail=f"unknown MCP server: {server_id}")
    runtime = current_runtime()
    try:
        discovery = await runtime_mcp(runtime).discover(
            server_id, authorization_scope=f"author:{runtime.project_id}"
        )
    except McpRuntimeError as exc:
        raise _runtime_http_error(exc) from exc
    return discovery.as_dict()


# -- project bindings --------------------------------------------------------


@api_router.get("/projects/{project_id}/mcp-bindings", tags=["MCP"])
async def get_project_bindings(project_id: str):
    store = _project_store(project_id)
    return {
        "project_id": store.project_id,
        "servers": [
            grant.public_summary() for grant in mcp_grants.list_project_grants(store, store.project_id)
        ],
    }


@api_router.put("/projects/{project_id}/mcp-bindings", tags=["MCP"])
async def put_project_binding(project_id: str, payload: dict):
    store = _project_store(project_id)
    server_id = str(payload.get("server_id") or "").strip()
    if not server_id:
        raise HTTPException(status_code=400, detail="server_id is required")
    if mcp_settings.get_server(server_id) is None:
        raise HTTPException(status_code=400, detail=f"unknown MCP server: {server_id}")
    try:
        mcp_grants.put_project_grant(
            store,
            store.project_id,
            server_id,
            expected_revision=_expected_revision(payload),
            enabled=bool(payload.get("enabled", False)),
            bindings=payload.get("bindings") or [],
            policy_revision=str(payload.get("policy_revision") or "1"),
        )
    except mcp_grants.McpGrantError as exc:
        raise _grant_http_error(exc) from exc
    return await get_project_bindings(store.project_id)


# -- internals ---------------------------------------------------------------


def _server_dto(record: mcp_settings.McpServerRecord) -> dict:
    return {
        **record.public_summary(),
        "store_revision": mcp_settings.mcp_settings_revision(),
        "secret_present": _secret_presence(record),
    }


def _secret_presence(record: mcp_settings.McpServerRecord) -> dict[str, bool]:
    names = (*record.secret_env, *record.secret_headers)
    available = set(mcp_secrets.mcp_secret_names(record.server_id))
    return {name: name in available for name in names}


def _expected_revision(payload: dict) -> int:
    value = payload.get("expected_revision")
    if isinstance(value, bool) or not isinstance(value, int):
        raise HTTPException(status_code=400, detail="expected_revision must be an integer")
    return value


def _project_store(project_id: str) -> StoryStateStore:
    try:
        return story_store_for_runtime(current_runtime(), project_id)
    except StoryStateError as exc:
        # An unknown project is a 404 here: the binding endpoint must never create one.
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _revoke_everywhere(server_id: str) -> int:
    """Disable this server's grants in every known project of the active vault."""

    catalog = context_for_runtime(current_runtime()).story_store
    revoked = 0
    for project in catalog.list_projects():
        project_id = str(project["id"])
        store = (
            catalog
            if project_id == catalog.project_id
            else StoryStateStore(
                catalog.vault_root,
                project_id=project_id,
                default_project_id=catalog.default_project_id,
            )
        )
        try:
            revoked += mcp_grants.revoke_project_grants_for_server(store, server_id)
        except Exception:  # noqa: BLE001 - one unreadable project must not block the delete
            continue
    return revoked


def _settings_http_error(exc: mcp_settings.McpSettingsError) -> HTTPException:
    message = str(exc)
    status_code = 409 if "revision_conflict" in message else 400
    return HTTPException(status_code=status_code, detail=message)


def _runtime_http_error(exc: McpRuntimeError) -> HTTPException:
    message = str(exc)
    code = message.split(":", 1)[0]
    status_code = {
        "not_configured": 404,
        "configuration_invalid": 400,
        "disabled": 409,
        "dependency_missing": 503,
        "loop_mismatch": 503,
        "connect_failed": 502,
        "catalog_rejected": 502,
        "call_failed": 502,
    }.get(code, 502)
    return HTTPException(status_code=status_code, detail=message)


def _grant_http_error(exc: mcp_grants.McpGrantError) -> HTTPException:
    message = str(exc)
    status_code = 409 if "revision_conflict" in message else 400
    return HTTPException(status_code=status_code, detail=message)
