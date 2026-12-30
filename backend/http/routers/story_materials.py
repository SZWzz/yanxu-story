"""Author-material HTTP routes (AM05/AM06/AM14).

Transport only: DTO 形状、错误映射与项目解析。SQL 在仓储模块，规则在服务模块。
**静态路径全部先于参数路由注册**（`/types`、`/fields`、`/highlights` 不能被 `{entity_id}` 抢走）。

错误映射复用既有形状：`MaterialError` 继承 `StoryRevisionError`，带 `code` 与 `status`，
所以 400/404/409/413 都由 `story_http_error` 原样映射，503 归 `outcome_unknown`。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ...bootstrap.runtime import current_runtime
from ...http.errors import story_http_error
from ...http.story_json_budget import StoryRecordBudgetRoute
from ...project_context import notes_dir_for_runtime, story_store_for_runtime
from ...story_material_candidates import (
    apply_selection,
    list_pending_candidates,
    preview_candidate,
)
from ...story_material_field_service import MaterialFieldService
from ...story_material_library import MaterialLibraryService
from ...story_material_preferences import MaterialPreferencesService
from ...story_material_copy import MaterialCopyService
from ...story_material_operations import get_operation, reconcile_operation
from ...story_material_template_service import MaterialTemplateService
from ...story_material_type_service import MaterialTypeService
from ...story_state import StoryStateError

# 写接口沿用现有更严格的整份 JSON 预算。
api_router = APIRouter(route_class=StoryRecordBudgetRoute)


def get_story_store(project_id: str | None = None):
    """按当前 app runtime 与项目解析 store；body 不能覆盖服务端的 project。"""

    return story_store_for_runtime(current_runtime(), project_id)


def material_notes_root(project_id: str | None = None) -> str:
    """作者资料文档的根：与项目文档树同一个 owner。"""

    return notes_dir_for_runtime(current_runtime(), project_id)


def _type_service(project_id: str | None = None) -> MaterialTypeService:
    store = get_story_store(project_id)
    return MaterialTypeService(store, material_notes_root(project_id))


def _copy_service(project_id: str | None = None) -> MaterialCopyService:
    store = get_story_store(project_id)
    return MaterialCopyService(store, material_notes_root(project_id))


def _template_service(project_id: str | None = None) -> MaterialTemplateService:
    store = get_story_store(project_id)
    return MaterialTemplateService(store, material_notes_root(project_id))


def _field_service(project_id: str | None = None) -> MaterialFieldService:
    store = get_story_store(project_id)
    return MaterialFieldService(store, material_notes_root(project_id))


# --------------------------------------------------------------------------- 静态路径


@api_router.get("/story/materials/highlights", tags=["Story Materials"])
async def list_material_highlights(
    project_id: str | None = None,
    q: str = "",
    type_key: str | None = None,
    status: str = "unarchived",
    limit: int = 4,
    offset: int = 0,
):
    try:
        service = MaterialLibraryService(get_story_store(project_id))
        return service.highlights(
            q=q, type_key=type_key, status=status, limit=limit, offset=offset
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


def _sync_plugin_material_types(project_id: str | None = None) -> None:
    """Lazily register enabled plugins' declared material type templates into this project Vault."""
    try:
        from ...plugin_host import get_plugin_manager
        from ...plugin_story_materials import register_plugin_material_types

        manager = get_plugin_manager()
        store = get_story_store(project_id)
        for plugin in sorted(manager._plugins.values(), key=lambda row: row.manifest.id):
            if not plugin.enabled or plugin.integrity_broken or plugin.error:
                continue
            specs = plugin.manifest.material_types
            if not specs:
                continue
            try:
                register_plugin_material_types(
                    store, plugin.manifest.id, specs, notes_root=material_notes_root(project_id)
                )
            except Exception:  # noqa: BLE001 - catalog listing stays available if one plugin fails
                import logging

                logging.getLogger("uvicorn.error").exception(
                    "plugin material types could not register: %s", plugin.manifest.id
                )
    except Exception:  # noqa: BLE001 - host manager may be absent in focused store tests
        return


@api_router.get("/story/materials/types", tags=["Story Materials"])
async def list_material_types(project_id: str | None = None, include_inactive: bool = False):
    try:
        _sync_plugin_material_types(project_id)
        return {"types": _type_service(project_id).list_types(include_inactive=include_inactive)}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/types", tags=["Story Materials"])
async def create_material_type(data: dict, project_id: str | None = None):
    try:
        return _type_service(project_id).create_type(
            str(data.get("label") or ""), str(data.get("base_kind") or "generic")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/fields", tags=["Story Materials"])
async def list_material_fields(
    project_id: str | None = None,
    type_key: str | None = None,
    owner_entity_id: str | None = None,
    include_inactive: bool = False,
):
    try:
        return {
            "fields": _field_service(project_id).list_fields(
                type_key, owner_entity_id=owner_entity_id, include_inactive=include_inactive
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/fields", tags=["Story Materials"])
async def create_material_field(data: dict, project_id: str | None = None):
    try:
        return _field_service(project_id).create_field(
            str(data.get("type_key") or ""),
            str(data.get("label") or ""),
            str(data.get("value_type") or "text"),
            data.get("owner_entity_id"),
            data.get("config"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get(
    "/story/materials/fields/{field_id}/promotion-preview", tags=["Story Materials"]
)
async def preview_material_field_promotion(field_id: str, project_id: str | None = None):
    """私有字段提升为共享前的影响预览（只读）。"""

    try:
        return _field_service(project_id).preview_promotion(field_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/fields/{field_id}/promote", tags=["Story Materials"])
async def promote_material_field(field_id: str, data: dict, project_id: str | None = None):
    """作者确认提升：带字段 revision 与预览指纹做配对。"""

    try:
        return _field_service(project_id).promote_field(
            field_id,
            str(data.get("expected_revision_id") or ""),
            preview_hash=str(data.get("preview_hash") or ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/materials/fields/{field_id}", tags=["Story Materials"])
async def patch_material_field(field_id: str, data: dict, project_id: str | None = None):
    try:
        patch = {key: value for key, value in data.items() if key != "expected_revision_id"}
        return _field_service(project_id).patch_field(
            field_id, patch, str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/fields/{field_id}/options", tags=["Story Materials"])
async def create_material_option(field_id: str, data: dict, project_id: str | None = None):
    try:
        return _field_service(project_id).create_option(
            field_id, str(data.get("label") or ""), str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/materials/fields/{field_id}/options/{option_id}", tags=["Story Materials"])
async def patch_material_option(
    field_id: str, option_id: str, data: dict, project_id: str | None = None
):
    try:
        patch = {key: value for key, value in data.items() if key != "expected_revision_id"}
        return _field_service(project_id).patch_option(
            field_id, option_id, patch, str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/templates", tags=["Story Materials"])
async def list_material_templates(
    project_id: str | None = None,
    type_key: str | None = None,
    include_inactive: bool = False,
):
    try:
        return {"templates": _template_service(project_id).list_templates(
            type_key, include_inactive=include_inactive
        )}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/templates", tags=["Story Materials"])
async def create_material_template(data: dict, project_id: str | None = None):
    try:
        return _template_service(project_id).create_template(
            str(data.get("type_key") or ""),
            str(data.get("label") or ""),
            data.get("field_ids") or [],
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/operations/{operation_id}", tags=["Story Materials"])
async def read_material_operation(operation_id: str, project_id: str | None = None):
    """失去响应时先读回执核对：只回本项目这一条。"""

    try:
        receipt = get_operation(get_story_store(project_id), operation_id)
        if receipt is None:
            raise HTTPException(status_code=404, detail="unknown material operation")
        return receipt
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/candidates", tags=["Story Materials"])
async def list_material_candidates(
    project_id: str | None = None, entity_id: str | None = None, limit: int = 20
):
    """作者侧：本项目待采用的资料候选（可按条目过滤）。"""

    try:
        return {
            "candidates": list_pending_candidates(
                get_story_store(project_id), entity_id=entity_id, limit=limit
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/candidates/{proposal_id}/preview", tags=["Story Materials"])
async def preview_material_candidate(
    proposal_id: str, project_id: str | None = None, selected_paths: str | None = None
):
    """作者预览：before/after 只在这条作者接口里读。"""

    store = get_story_store(project_id)
    if store.get_proposal(proposal_id) is None:
        raise HTTPException(status_code=404, detail="unknown material candidate")
    try:
        return preview_candidate(
            store,
            proposal_id,
            selected_paths.split(",") if selected_paths else None,
            notes_root=material_notes_root(project_id),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/candidates/{proposal_id}/apply", tags=["Story Materials"])
async def apply_material_candidate(proposal_id: str, data: dict, project_id: str | None = None):
    """作者逐项采用：只对勾选的字段提交一个 Story Commit。"""

    store = get_story_store(project_id)
    if store.get_proposal(proposal_id) is None:
        raise HTTPException(status_code=404, detail="unknown material candidate")
    try:
        return apply_selection(
            store,
            proposal_id,
            data.get("selected_paths"),
            data.get("entity_revision"),
            data.get("preview_hash"),
            data.get("operation_id"),
            notes_root=material_notes_root(project_id),
            author=str(data.get("author") or "author"),
            message=str(data.get("message") or ""),
        )
    except StoryStateError as exc:
        message = str(exc)
        # 版本/指纹/状态过期是冲突，不是格式错：客户端据此走“重新预览再采用”。
        if message.startswith(("material_candidate_revision_moved", "material_candidate_preview_stale")) or message.startswith("proposal_stale"):
            raise HTTPException(
                status_code=409, detail={"code": "candidate_stale", "message": message}
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get(
    "/story/materials/operations/{operation_id}/reconcile", tags=["Story Materials"]
)
async def reconcile_material_operation(operation_id: str, project_id: str | None = None):
    """核对一条回执成没成：只看已有事实，不重跑。"""

    try:
        store = get_story_store(project_id)
        return {
            "receipt": get_operation(store, operation_id),
            "reconcile": reconcile_operation(
                store,
                operation_id=operation_id,
                entity_exists=lambda entity_id: store.get_entity(entity_id) is not None,
            ),
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/", tags=["Story Materials"])
async def list_material_library(
    project_id: str | None = None,
    q: str = "",
    type_key: str | None = None,
    status: str = "unarchived",
    sort: str = "name",
    limit: int = 50,
    offset: int = 0,
):
    try:
        service = MaterialLibraryService(get_story_store(project_id))
        return service.query(
            q=q, type_key=type_key, status=status, sort=sort, limit=limit, offset=offset
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/", tags=["Story Materials"])
async def create_material(data: dict, project_id: str | None = None):
    """按作者类型创建条目：实体与绑定在服务端一个事务里。"""

    try:
        return _type_service(project_id).create_material(
            str(data.get("type_id") or ""),
            str(data.get("name") or ""),
            str(data.get("summary") or ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


# --------------------------------------------------------------------------- 参数路径


@api_router.patch("/story/materials/types/{type_id}", tags=["Story Materials"])
async def patch_material_type(type_id: str, data: dict, project_id: str | None = None):
    try:
        patch = {key: value for key, value in data.items() if key != "expected_revision_id"}
        return _type_service(project_id).patch_type(
            type_id, patch, str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/materials/types/{type_id}", tags=["Story Materials"])
async def delete_material_type(
    type_id: str, project_id: str | None = None, expected_revision_id: str = ""
):
    try:
        _type_service(project_id).delete_type(type_id, expected_revision_id)
        return {"deleted": type_id}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/{entity_id}/preferences", tags=["Story Materials"])
async def read_material_preferences(entity_id: str, project_id: str | None = None):
    try:
        service = MaterialPreferencesService(get_story_store(project_id))
        return service.read(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/materials/{entity_id}/preferences", tags=["Story Materials"])
async def patch_material_preferences(entity_id: str, data: dict, project_id: str | None = None):
    """重点/标签/显示字段：偏好自带 revision，服务端生成；改重点还要带集合 revision。"""

    try:
        service = MaterialPreferencesService(get_story_store(project_id))
        # 只摘掉 transport 自己的两个字段；其余原样交给服务——未知 key 必须被拒，
        # 不能在这里被静默丢掉（那就是“保住任意客户端 key”）。
        patch = {
            key: value for key, value in data.items()
            if key not in ("expected_revision_id", "expected_collection_revision")
        }
        expected_collection = data.get("expected_collection_revision")
        return service.patch(
            entity_id,
            patch,
            str(data.get("expected_revision_id") or ""),
            expected_collection_revision=None if expected_collection is None else str(expected_collection),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/materials/templates/{template_id}", tags=["Story Materials"])
async def patch_material_template(template_id: str, data: dict, project_id: str | None = None):
    try:
        patch = {key: value for key, value in data.items() if key != "expected_revision_id"}
        return _template_service(project_id).patch_template(
            template_id, patch, str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/{entity_id}/template-preview", tags=["Story Materials"])
async def preview_material_template(entity_id: str, data: dict, project_id: str | None = None):
    try:
        return _template_service(project_id).preview(
            entity_id,
            str(data.get("template_id") or ""),
            str(data.get("entity_revision_id") or data.get("expected_revision_id") or ""),
            str(data.get("template_revision_id") or ""),
            data.get("selected_field_ids"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/{entity_id}/template-apply", tags=["Story Materials"])
async def apply_material_template(entity_id: str, data: dict, project_id: str | None = None):
    """只补字段绑定、不写值；`preview_hash` 在执行时重新校验。"""

    try:
        return _template_service(project_id).apply(
            entity_id,
            str(data.get("template_id") or ""),
            str(data.get("entity_revision_id") or data.get("expected_revision_id") or ""),
            str(data.get("template_revision_id") or ""),
            str(data.get("preview_hash") or ""),
            data.get("selected_field_ids"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/{entity_id}/copy-preview", tags=["Story Materials"])
async def preview_material_copy(entity_id: str, data: dict, project_id: str | None = None):
    try:
        return _copy_service(project_id).preview(
            entity_id,
            str(data.get("new_name") or ""),
            data.get("selected_paths") or [],
            str(data.get("source_revision") or data.get("expected_revision_id") or ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/{entity_id}/copy", tags=["Story Materials"])
async def execute_material_copy(entity_id: str, data: dict, project_id: str | None = None):
    """一次操作一个 `operation_id`：重放回原结果，参数变了拒绝，未终态先核对。"""

    try:
        return _copy_service(project_id).execute(
            entity_id,
            str(data.get("new_name") or ""),
            data.get("selected_paths") or [],
            str(data.get("source_revision") or data.get("expected_revision_id") or ""),
            str(data.get("preview_hash") or ""),
            str(data.get("operation_id") or ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/materials/{entity_id}/values", tags=["Story Materials"])
async def read_material_values(entity_id: str, project_id: str | None = None):
    try:
        return _field_service(project_id).read_values(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/materials/{entity_id}/values", tags=["Story Materials"])
async def write_material_values(entity_id: str, data: dict, project_id: str | None = None):
    """缺键保留、`null` 清除值；整份先过 256KiB 预算；实体 revision 只推进一次。"""

    try:
        values = data.get("values")
        if values is None:
            raise HTTPException(status_code=400, detail="values is required")
        return _field_service(project_id).write_values(
            entity_id, values, str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/materials/{entity_id}/fields", tags=["Story Materials"])
async def attach_material_fields(entity_id: str, data: dict, project_id: str | None = None):
    try:
        field_ids = data.get("field_ids")
        if field_ids is None:
            raise HTTPException(status_code=400, detail="field_ids is required")
        return _field_service(project_id).attach_fields(
            entity_id, field_ids, str(data.get("expected_revision_id") or "")
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
