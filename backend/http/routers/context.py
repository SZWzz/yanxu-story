"""Project-scoped story context and retrieval HTTP routes."""

from __future__ import annotations

import asyncio
import subprocess

from fastapi import APIRouter, File, HTTPException, UploadFile

from ...bootstrap.runtime import current_runtime
from ...context_builder import build_context
from ...ai import ProviderError
from ...http.errors import workflow_http_error
from ...http.story_json_budget import StoryRecordBudgetRoute
from ...project_context import (
    context_for_runtime,
    existing_context_for_runtime,
    notes_dir_for_runtime,
    story_store_for_runtime,
)
from ...local_rag_models import MODEL_KINDS, manager_for_runtime
from ...story_jobs import JobError
from ...story_rag import (
    embedding_spec,
    get_agentic_rag_settings,
    get_embedding_settings,
    get_rag_settings,
    get_reranker_settings,
    list_agentic_rag_models,
    retrieve_story_context,
    update_agentic_rag_settings,
    update_embedding_settings,
    update_rag_settings,
    update_reranker_settings,
)
from ...semantic_routing_settings import (
    get_semantic_routing_settings,
    update_semantic_routing_settings,
)
from ...story_rag_index_contracts import config_id, notes_root_key
from ...story_rag_index_jobs import (
    MAX_REFRESH_REQUEST_BYTES,
    active_refresh_job,
    enqueue_index_refresh,
)
from ...story_rag_index_repository import RagIndexRepository
from ...story_rag_index_service import walk_notes
from ...story_rag_native import native_status
from ...story_state import StoryStateError

api_router = APIRouter()


def get_story_store(project_id: str | None = None):
    """Resolve the requested project through the active app's vault registry."""

    return story_store_for_runtime(current_runtime(), project_id)


def get_global_story_store():
    """Return app-level story settings from the active vault's shared database."""

    return context_for_runtime(current_runtime()).story_store


def get_project_context(project_id: str | None = None):
    """Resolve one project context from the active app runtime."""

    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def _runtime_project_id() -> str:
    return current_runtime().project_id


@api_router.get("/story/rag/search", tags=["Search", "Story"])
async def search_story_rag(
    q: str = "",
    limit: int = 20,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=False)
        settings = get_rag_settings(get_global_story_store())
        if not settings["enabled"]:
            return {
                "project_id": context.project_id,
                "query": q,
                "provider_status": "disabled",
                "retrieval_mode": settings["retrieval_mode"],
                "input_fingerprint": "",
                "results": [],
                "story_results": [],
                "graph_results": [],
                "reranker": {"status": "skipped", "reason": "rag_disabled"},
                "index": {"status": "skipped", "chunk_count": 0},
                "trace": {"mode": settings["retrieval_mode"], "status": "disabled"},
            }
        return await asyncio.to_thread(
            retrieve_story_context,
            notes_dir,
            context.story_store,
            q,
            limit=min(limit, settings["max_results"]),
            include_story_data=settings["include_story_data"],
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/context/preview", tags=["Search", "Story"])
async def preview_story_context(data: dict, project_id: str | None = None):
    """Assemble a bounded, traceable context bundle without writing state."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        return build_context(
            get_project_notes_dir(resolved_project_id, create=False),
            get_story_store(resolved_project_id),
            scene=data.get("scene", ""),
            chapter_id=data.get("chapter_id"),
            query=data.get("query", ""),
            tag_filters=data.get("tag_filters", []),
            source_ids=data.get("source_ids", []),
            excluded_source_ids=data.get("excluded_source_ids", []),
            max_chars=data.get("max_chars", 12_000),
            scope=data.get("scope", "pov"),
            viewer_entity_id=data.get("viewer_entity_id"),
            story_position_id=data.get("story_position_id"),
            reader_position_id=data.get("reader_position_id"),
            editor_selection=data.get("editor_selection"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/rag-settings", tags=["Search", "Story"])
async def get_story_rag_settings(project_id: str | None = None):
    try:
        return get_rag_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/rag-settings", tags=["Search", "Story"])
async def update_story_rag_settings(data: dict, project_id: str | None = None):
    try:
        return update_rag_settings(
            get_global_story_store(),
            enabled=data.get("enabled"),
            max_results=data.get("max_results"),
            include_story_data=data.get("include_story_data"),
            retrieval_mode=data.get("retrieval_mode"),
            lexical_weight=data.get("lexical_weight"),
            dense_weight=data.get("dense_weight"),
            graph_weight=data.get("graph_weight"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/agentic-rag-settings", tags=["Search", "Story"])
async def get_story_agentic_rag_settings(project_id: str | None = None):
    try:
        return get_agentic_rag_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/agentic-rag-settings", tags=["Search", "Story"])
async def update_story_agentic_rag_settings(data: dict, project_id: str | None = None):
    try:
        return update_agentic_rag_settings(
            get_global_story_store(),
            enabled=data.get("enabled"),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
            reasoning_effort=data.get("reasoning_effort"),
            context_window=data.get("context_window"),
            max_output_tokens=data.get("max_output_tokens"),
            context_window_source=data.get("context_window_source"),
            context_window_override=data.get("context_window_override"),
            clear_context_window_override=bool(data.get("clear_context_window_override", False)),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/semantic-routing-settings", tags=["Agent", "Story"])
async def get_story_semantic_routing_settings(project_id: str | None = None):
    try:
        return get_semantic_routing_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/semantic-routing-settings", tags=["Agent", "Story"])
async def update_story_semantic_routing_settings(data: dict, project_id: str | None = None):
    try:
        return update_semantic_routing_settings(
            get_global_story_store(),
            strategy=data.get("strategy"),
            provider=data.get("provider"),
            model=data.get("model"),
            timeout_seconds=data.get("timeout_seconds"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/agentic-rag-settings/models", tags=["Search", "Story"])
async def list_story_agentic_rag_models(data: dict, project_id: str | None = None):
    try:
        return await asyncio.to_thread(
            list_agentic_rag_models,
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            timeout_seconds=data.get("timeout_seconds"),
            project_id=project_id or _runtime_project_id(),
        )
    except (StoryStateError, ProviderError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/embedding-settings", tags=["Search", "Story"])
async def get_story_embedding_settings(project_id: str | None = None):
    try:
        return get_embedding_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/embedding-settings", tags=["Search", "Story"])
async def update_story_embedding_settings(data: dict, project_id: str | None = None):
    try:
        return update_embedding_settings(
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
            pool_provider_id=data.get("pool_provider_id"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/local-rag-models", tags=["Search", "Story"])
async def get_local_rag_models(project_id: str | None = None):
    """Read the app-wide download and local inference runtime status."""

    return manager_for_runtime().status()


@api_router.patch("/story/local-rag-models/runtime", tags=["Search", "Story"])
async def update_local_rag_runtime(data: dict, project_id: str | None = None):
    """Persist non-secret local model runtime settings (mirror URL and idle unload timeout)."""

    manager = manager_for_runtime()
    try:
        return manager.configure_runtime(
            hf_endpoint=data.get("hf_endpoint") if "hf_endpoint" in data else None,
            idle_timeout_seconds=data.get("idle_timeout_seconds") if "idle_timeout_seconds" in data else None,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post("/story/local-rag-models/stop-all", tags=["Search", "Story"])
async def stop_all_local_rag_models(project_id: str | None = None):
    """Stop every running local retrieval model process to release memory immediately."""

    manager = manager_for_runtime()
    try:
        return await asyncio.to_thread(manager.stop_all)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post("/story/local-rag-models/{kind}/download", tags=["Search", "Story"])
async def download_local_rag_model(kind: str, project_id: str | None = None):
    """Queue one fixed, checksum-pinned GGUF model download."""

    if kind not in MODEL_KINDS:
        raise HTTPException(status_code=404, detail="未知的本地检索模型。")
    try:
        manager = manager_for_runtime()
        manager.start_download(kind)
        return manager.status()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post("/story/local-rag-models/{kind}/start", tags=["Search", "Story"])
async def start_local_rag_model(kind: str, project_id: str | None = None):
    """Start one downloaded local model and wait for its loopback API to be ready."""

    if kind not in MODEL_KINDS:
        raise HTTPException(status_code=404, detail="未知的本地检索模型。")
    manager = manager_for_runtime()
    try:
        await asyncio.to_thread(manager.ensure_server, kind)
        return manager.status()
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post("/story/local-rag-models/{kind}/stop", tags=["Search", "Story"])
async def stop_local_rag_model(kind: str, project_id: str | None = None):
    """Stop one local model without affecting the other local retrieval model."""

    if kind not in MODEL_KINDS:
        raise HTTPException(status_code=404, detail="未知的本地检索模型。")
    manager = manager_for_runtime()
    try:
        return await asyncio.to_thread(manager.stop_server, kind)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api_router.post("/story/local-rag-models/{kind}/import", tags=["Search", "Story"])
async def import_local_rag_model(
    kind: str,
    file: UploadFile = File(...),
    project_id: str | None = None,
):
    """Stream a local GGUF file into managed storage with strict SHA-256 verification."""

    if kind not in MODEL_KINDS:
        raise HTTPException(status_code=404, detail="未知的本地检索模型。")
    manager = manager_for_runtime()
    try:
        return await asyncio.to_thread(manager.import_local_file, kind, file.file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class RagIndexBudgetRoute(StoryRecordBudgetRoute):
    """索引状态/刷新是极小载荷：请求 4 KiB、响应 64 KiB（同一预算 owner，只换参数）。"""

    max_request_bytes = MAX_REFRESH_REQUEST_BYTES
    max_response_bytes = 64 * 1024


def _rag_index_identity(project_id: str | None):
    """Resolve project/store/notes plus the root and configuration identities."""

    context = get_project_context(project_id)
    notes_root = get_project_notes_dir(project_id, create=False)
    store = context.story_store
    spec = embedding_spec(store, create=False)
    return store, notes_root, config_id(spec), notes_root_key(notes_root)


@api_router.get("/story/rag/index/status", tags=["Search", "Story"])
async def get_rag_index_status(project_id: str | None = None):
    """真正只读：不建索引表/项目/任务，也不调用 Provider。"""

    try:
        store, notes_root, config, root_key = _rag_index_identity(project_id)
        repo = RagIndexRepository(store)
        status = repo.read_status(root_key, config)
        active = status["active_generation"]
        counts = repo.document_state_counts(active) if active else {}
        ready = int(counts.get("ready", 0))
        total = len(walk_notes(notes_root)) if notes_root else 0
        native = native_status()
        job = active_refresh_job(store)
        return {
            "project_id": store.project_id,
            "phase": status["phase"],
            "backend": "sqlite-vec" if native["status"] == "ready" else "python",
            "backend_reason": native["reason"],
            "generation_id": active,
            "index_revision": int(status["revision"]),
            "ready_documents": ready,
            "dirty_documents": int(counts.get("dirty", 0)),
            "chunk_count": repo.vector_count(active) if active else 0,
            "coverage": round(ready / total, 6) if total else 1.0,
            "refresh_job_id": str(job["id"]) if job else None,
        }
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


async def _post_rag_index_refresh(data: dict, project_id: str | None = None):
    """显式整库刷新：入队/复用任务，不在请求里做 embedding。"""

    try:
        store, notes_root, config, root_key = _rag_index_identity(project_id)
        payload = data if isinstance(data, dict) else {}
        result = enqueue_index_refresh(
            store,
            root_key=root_key,
            config=config,
            mode=str(payload.get("mode") or "changed"),
            request_id=str(payload.get("request_id") or ""),
        )
        # 2026-11-28 审计 A1：**入队之后必须真的跑**。
        # 以前这里只入队就返回 202，而项目里没有任何后台循环去 `claim` ——
        # 于是作者点「刷新索引」永远不生效（实测 10 章一直 dirty、coverage 41%）。
        # 当前规模（17 篇 / 72 段）跑一次不到 1 秒，同步执行最简单、最不容易卡住。
        # 库变大后再换成后台循环。
        from ...story_job_worker import StoryJobWorker

        job_id = str(result.get("job_id") or "")
        if job_id:
            try:
                StoryJobWorker(
                    store,
                    worker_id="rag-index-refresh",
                    lease_seconds=300,
                    notes_root=notes_root,
                ).run_once(job_id)
            except Exception:  # noqa: BLE001 - 执行失败要让调用方看到真实状态，不是 500
                pass
        # 回读**真实**状态：调用方看到的不能还是入队时的 `queued`。
        repo = RagIndexRepository(store)
        status = repo.read_status(root_key, config)
        active = status["active_generation"]
        counts = repo.document_state_counts(active) if active else {}
        ready = int(counts.get("ready", 0))
        total = len(walk_notes(notes_root)) if notes_root else 0
        return {
            **result,
            "status": "refreshing" if result["reused"] else "succeeded",
            "ready_documents": ready,
            "dirty_documents": int(counts.get("dirty", 0)),
            "coverage": round(ready / total, 6) if total else 1.0,
        }
    except JobError as exc:
        if str(exc) == "idempotency_conflict":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "idempotency_conflict",
                    "message": "the same request_id was already used for a different refresh request",
                },
            ) from exc
        raise workflow_http_error(exc) from exc
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


# 装饰器形式不支持 `route_class_override`，所以显式注册（同蓝图目录投影的做法）。
api_router.add_api_route(
    "/story/rag/index/refresh",
    _post_rag_index_refresh,
    methods=["POST"],
    status_code=202,
    route_class_override=RagIndexBudgetRoute,
    tags=["Search", "Story"],
    name="post_rag_index_refresh",
)


@api_router.get("/story/reranker-settings", tags=["Search", "Story"])
async def get_story_reranker_settings(project_id: str | None = None):
    try:
        return get_reranker_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/reranker-settings", tags=["Search", "Story"])
async def update_story_reranker_settings(data: dict, project_id: str | None = None):
    try:
        return update_reranker_settings(
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
            pool_provider_id=data.get("pool_provider_id"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc
