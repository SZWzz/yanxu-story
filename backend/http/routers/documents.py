"""Project-scoped document identity and conditional-write HTTP routes."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from ...bootstrap.runtime import current_runtime
from ...document_service import DocumentService
from ...manuscript_import import MAX_UPLOAD_BYTES, parse_manuscript_upload, sanitize_filename_stem
from ...project_context import notes_dir_for_runtime, story_store_for_runtime
from ...plugin_host import get_plugin_manager
from ...story_documents import ChapterDocumentAdapter, StoryDocumentError
from ...story_knowledge import story_rule_module_for_path, sync_story_rule_documents
from ...story_save_receipts import (
    PROMOTION_LEGACY_RECEIPT_UNAVAILABLE,
    RECEIPT_ID_KEY,
    RECEIPT_PROTOCOL_VERSION,
    RECEIPT_VERSION_KEY,
    coordinate_saved_rule_document,
    project_public_receipt,
    read_rule_save_receipt,
    story_rule_receipt_id,
)
from ...story_state import StoryStateError
from ..rate_limits import rate_limit
from ...story_write_coordinator import (
    coordinate_rule_document_write,
    preflight_rule_document_write,
)

logger = logging.getLogger("uvicorn.error")
api_router = APIRouter()


def get_story_store(project_id: str | None = None):
    """Compatibility-sized accessor bound to the request's app runtime."""

    return story_store_for_runtime(current_runtime(), project_id)


def _runtime_project_id() -> str:
    return current_runtime().project_id


def sync_saved_story_rule_document(
    notes_dir: str, note_path: str, project_id: str | None
) -> dict | None:
    """Reconcile a saved root rule document without failing the file save.

    This lives beside the two write routes rather than inside a route because every
    path that can change `人物.md` / `关系.md` / `故事线.md` / `世界观.md` has to run it:
    the markdown is the author's source of truth, the Story index is what 故事资料
    reads, and a save that only lands on disk leaves the two permanently apart.
    Everything that is not one of the four project-root documents returns `None`, so
    an ordinary chapter or note write carries no receipt and pays no parse cost.
    """

    module = story_rule_module_for_path(note_path)
    if module is None:
        return None
    resolved_project_id = project_id or _runtime_project_id()
    result = sync_story_rule_documents(notes_dir, get_story_store(project_id))
    result["trigger_module"] = module
    return result


def _public_story_receipt(service, result, content: str, story_sync) -> dict | None:
    """Run the marker promotion for one author save and project its receipt (§1.2).

    The receipt is an addition to the save, never a precondition for it: the author's
    bytes are already durable when this runs, so a coordinator or projection failure
    means "no receipt this time" and nothing else. Callers must not turn it into an
    error response.
    """

    try:
        receipt = coordinate_saved_rule_document(
            service,
            {**result, "applied_entries": (story_sync or {}).get("applied_entries") or {}},
            content,
            response_mode="editor",
        )
        if receipt is None:
            return None
        return project_public_receipt(receipt)
    except Exception:  # 补写是保存的附加值：它炸了，作者刚写的字也必须留下
        logger.exception("Story rule receipt failed for document %s", result.get("document_id"))
        return None


def _receipt_is_legacy(public: dict) -> bool:
    """Did this receipt come from the "old operation has no receipt" boundary?

    That boundary gets its own 404 code rather than a synthesized promotion, so a client
    re-reads the disk version and takes the existing difference path.
    """

    promotion = public.get("promotion")
    documents = promotion.get("documents") if isinstance(promotion, dict) else None
    return any(
        isinstance(document, dict)
        and str(document.get("status") or "") == PROMOTION_LEGACY_RECEIPT_UNAVAILABLE
        for document in (documents or {}).values()
    )


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


DOCUMENT_CONTENT_LIMIT_BYTES = 2_000_000


def _document_service(project_id: str | None = None) -> DocumentService:
    return DocumentService(
        store=get_story_store(project_id),
        notes_root=get_project_notes_dir(project_id, create=False),
    )


async def _optional_json_body(request: Request) -> dict:
    """Read a DELETE body if the client sent one, and nothing if it did not.

    The legacy delete routes took no body at all, so trashing has to stay callable
    that way; the new fields (`operation_id`, `confirm_children`) are optional.
    """
    raw = await request.body()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _document_error(exc: StoryStateError) -> HTTPException:
    message = str(exc)
    if 'project not found' in message:
        return HTTPException(status_code=404, detail={'code': 'project_not_found', 'message': message})
    if 'invalid document path' in message:
        return HTTPException(status_code=400, detail={'code': 'invalid_path', 'message': message})
    if 'already registered' in message:
        return HTTPException(status_code=409, detail={'code': 'already_registered', 'message': message})
    return HTTPException(status_code=400, detail={'code': 'document_error', 'message': message})


@api_router.get("/documents", tags=["Documents"])
async def list_documents(project_id: str | None = None, limit: int = 500):
    """Registered documents for one project, with their current paths."""
    try:
        service = _document_service(project_id)
        documents = service.list_documents()
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    page = documents[: max(1, min(limit, 2000))]
    return {
        "project_id": service.store.project_id,
        "documents": page,
        "total": len(documents),
        "has_more": len(documents) > len(page),
    }


@api_router.get("/documents/trash", tags=["Documents"])
async def list_document_trash(project_id: str | None = None):
    """What the project has deleted, oldest first, and whether it is still there.

    Declared before `/documents/{document_id}` on purpose: that route's parameter
    also matches the literal segment `trash`, and FastAPI answers with the first
    route that matches.
    """
    try:
        service = _document_service(project_id)
        entries = service.list_trash()
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    return {"project_id": service.store.project_id, "entries": entries, "total": len(entries)}


@api_router.get("/documents/{document_id}", tags=["Documents"])
async def get_document(document_id: str, project_id: str | None = None, include: str = ""):
    """Read one document by stable id; `?include=content` adds the bounded text."""
    try:
        service = _document_service(project_id)
        document = service.get(document_id)
        if document is None:
            raise HTTPException(
                status_code=404,
                detail={'code': 'not_found', 'message': 'document not found'},
            )
        document["content_fingerprint"] = service.current_fingerprint(document_id)
        if "content" in include:
            target = service.notes_root / document["path"]
            if document["content_fingerprint"] is None:
                document["content"] = None
            else:
                raw = target.read_bytes()[:DOCUMENT_CONTENT_LIMIT_BYTES]
                # 与 `document_service` 用同一个读法：`read_text` 把 CRLF/CR 归一成 LF，
                # 而 `content_fingerprint` 算的正是归一后的那串文本。原来这里直接解字节，
                # 于是同一份回包里的正文与它自己的版本戳对不上 —— 前端没法核对"盘上没变"。
                text = raw.decode("utf-8", errors="replace")
                normalized = text.replace("\r\n", "\n").replace("\r", "\n")
                # 插件的读取变换（如解密）：只改作者看到的内容，内容指纹仍是盘上那串字节。
                transformed = get_plugin_manager().dispatch(
                    'on_note_load',
                    note_path=str(document.get("path") or ""),
                    content=normalized,
                )
                document["content"] = transformed if isinstance(transformed, str) else normalized
                document["content_truncated"] = target.stat().st_size > len(raw)
        return {"project_id": service.store.project_id, "document": document}
    except StoryStateError as exc:
        raise _document_error(exc) from exc


@api_router.put("/documents/{document_id}/content", tags=["Documents"])
@rate_limit("300/minute")
async def save_document_content(
    request: Request,
    document_id: str,
    payload: dict,
    project_id: str | None = None,
):
    """Conditional save by stable id: requires the fingerprint the author last saw.

    A registered chapter is written here too — refusing it used to be the guard, but the
    editor's only write path is this route, so the refusal meant the author could not edit
    their own chapter. The version chain is now kept by the write service itself
    (`DocumentService` looks the chapter up by path and records a `chapter_revisions` row
    inside the same journaled operation), which is the stronger property.
    """
    content = payload.get("content")
    expected_fingerprint = payload.get("expected_fingerprint")
    operation_id = payload.get("operation_id")
    if not isinstance(content, str):
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_content', 'message': 'content must be a string'}
        )
    if not expected_fingerprint or not isinstance(operation_id, str) or not operation_id.strip():
        raise HTTPException(
            status_code=400,
            detail={
                'code': 'precondition_required',
                'message': 'expected_fingerprint and operation_id are required',
            },
        )

    try:
        service = _document_service(project_id)
        document = service.get(document_id)
        if document is None:
            raise HTTPException(
                status_code=404, detail={'code': 'not_found', 'message': 'document not found'}
            )
        # 插件的写入变换（如加密）：在版本预检之前改正文，写进盘、版本链与 story
        # 同步的都是插件交回来的那串内容。放在这里而不是 `DocumentService` 里，
        # 是因为插件是 HTTP 边界的扩展点，服务层要保持可单测、无全局状态。
        transformed = get_plugin_manager().dispatch(
            'on_note_save',
            note_path=str(document.get("path") or ""),
            content=content,
        )
        if isinstance(transformed, str):
            content = transformed
        # No chapter refusal here: `DocumentService.save` keeps the revision chain for a
        # chapter-bound path and refuses a stale one atomically, which is stronger than
        # sending the author's own editor to a route they cannot use.
        #
        # §1.3 step 1: a root rule document's save declares the receipt protocol **inside
        # its own operation result**. It has to be the save's own journal row, because that
        # is what lets the read route tell "new protocol, receipt not written yet" from
        # "this operation predates receipts". Ordinary documents declare nothing.
        module = story_rule_module_for_path(str(document.get("path") or ""))
        rule_source = preflight_rule_document_write(
            service.store, str(document.get("path") or ""), content
        )
        operation_result_extra = None
        if module is not None:
            operation_result_extra = {
                RECEIPT_VERSION_KEY: RECEIPT_PROTOCOL_VERSION,
                RECEIPT_ID_KEY: story_rule_receipt_id(
                    service.store.project_id, document_id, operation_id
                ),
            }
        coordinated_story_sync: dict[str, Any] = {}

        def coordinate_rule_source(operation_result: dict) -> None:
            story_sync = coordinate_rule_document_write(
                service, operation_result, sync_fn=sync_story_rule_documents
            )
            if story_sync is not None:
                coordinated_story_sync["result"] = story_sync

        result = service.save(
            document_id, content,
            expected_fingerprint=expected_fingerprint,
            operation_id=operation_id,
            operation_result_extra=operation_result_extra,
            before_finalize=coordinate_rule_source if rule_source is not None else None,
        )
        response = {"project_id": service.store.project_id, **result}
        story_sync = coordinated_story_sync.get("result", result.get("story_sync"))
        if story_sync is not None:
            response["story_sync"] = story_sync
        if module is not None:
            # §1.3 step 4: the marker write is a coordinated *second* write carrying its
            # own journal row. It never fails the author's save (see the helper).
            receipt = _public_story_receipt(service, result, content, story_sync)
            if receipt is not None:
                response["story_receipt"] = receipt
        return response
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


def _document_write_error(exc: StoryStateError) -> HTTPException:
    message = str(exc)
    impact = getattr(exc, "impact", None)
    if impact is not None:
        return HTTPException(
            status_code=409,
            detail={'code': 'confirmation_required', 'message': message, 'impact': impact},
        )
    if 'fingerprint conflict' in message:
        return HTTPException(status_code=409, detail={'code': 'conflict_fingerprint', 'message': message})
    if 'revision conflict' in message:
        # The chapter chain moved underneath this write: same 409 shape as a stale
        # fingerprint, so a client treats it as "re-read before trying again".
        return HTTPException(status_code=409, detail={'code': 'conflict_revision', 'message': message})
    if 'outcome unknown' in message:
        return HTTPException(status_code=503, detail={'code': 'outcome_unknown', 'message': message})
    if 'operation id already used' in message or 'failed outcome' in message:
        return HTTPException(status_code=400, detail={'code': 'operation_id_reused', 'message': message})
    if 'restore target exists' in message:
        return HTTPException(status_code=409, detail={'code': 'restore_target_exists', 'message': message})
    if 'trash entry not found' in message:
        return HTTPException(status_code=404, detail={'code': 'not_found', 'message': message})
    if 'already exists' in message:
        return HTTPException(status_code=409, detail={'code': 'already_exists', 'message': message})
    if 'not found on disk' in message or 'document not found' in message:
        return HTTPException(status_code=404, detail={'code': 'not_found', 'message': message})
    if 'invalid document path' in message:
        return HTTPException(status_code=400, detail={'code': 'invalid_path', 'message': message})
    if 'too many documents' in message:
        return HTTPException(status_code=413, detail={'code': 'too_many_documents', 'message': message})
    return HTTPException(status_code=400, detail={'code': 'document_error', 'message': message})


@api_router.get("/documents/{document_id}/fingerprint", tags=["Documents"])
async def get_document_fingerprint(document_id: str, project_id: str | None = None):
    """Read-only version check for one document: identity, existence and fingerprint.

    Declared after `/documents/{document_id}` so the plain read keeps matching its
    own shape. Nothing here leaks content: the client compares a hash.
    """
    try:
        service = _document_service(project_id)
        probe = service.version_probe(document_id)
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    if probe is None:
        raise HTTPException(
            status_code=404, detail={'code': 'not_found', 'message': 'document not found'}
        )
    return probe


@api_router.get("/documents/operations/{operation_id}", tags=["Documents"])
async def get_document_operation(operation_id: str, project_id: str | None = None):
    """Reconcile an interrupted write: applied, failed, or genuinely unknown."""
    try:
        service = _document_service(project_id)
        operation = service.operation_status(operation_id)
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    if operation is None:
        raise HTTPException(
            status_code=404, detail={'code': 'not_found', 'message': 'operation not found'}
        )
    return {"project_id": service.store.project_id, "operation": operation}


@api_router.get(
    "/documents/{document_id}/story-sync-receipts/{author_operation_id}", tags=["Documents"]
)
async def get_document_story_sync_receipt(
    document_id: str, author_operation_id: str, project_id: str | None = None
):
    """Replay the receipt persisted for one author operation (§1.3 steps 6/7).

    Read-only: no sync, no promotion, no file write. Every miss answers the same 404
    shape, so "foreign or unknown identity" and "this operation never wrote a receipt"
    are one answer to a client; an operation that predates receipts instead names
    itself with `legacy_receipt_unavailable`, so the client re-reads the disk version
    rather than being handed a synthesized promotion.
    """
    try:
        service = _document_service(project_id)
        document = service.get(document_id)
        if document is None:
            raise HTTPException(
                status_code=404, detail={'code': 'not_found', 'message': 'document not found'}
            )
        receipt = read_rule_save_receipt(service, document_id, author_operation_id)
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    if receipt is None:
        raise HTTPException(
            status_code=404,
            detail={'code': 'not_found', 'message': 'no receipt for this author operation'},
        )
    public = project_public_receipt(receipt)
    if _receipt_is_legacy(public):
        raise HTTPException(
            status_code=404,
            detail={
                'code': PROMOTION_LEGACY_RECEIPT_UNAVAILABLE,
                'message': 'this operation predates story sync receipts',
            },
        )
    return {"project_id": service.store.project_id, **public}


@api_router.post("/documents/scan", tags=["Documents"])
async def scan_documents(request: Request, project_id: str | None = None):
    """Register markdown files that have no identity yet.

    Additive and idempotent: it never moves, renames or rewrites a file, and a
    second scan registers nothing new.
    """
    try:
        service = _document_service(project_id)
        summary = service.register_existing()
        return {"project_id": service.store.project_id, **summary}
    except StoryStateError as exc:
        raise _document_error(exc) from exc


@api_router.post("/documents/trash", tags=["Documents"])
@rate_limit("60/minute")
async def trash_document(request: Request, payload: dict, project_id: str | None = None):
    """Soft-delete one document or folder into the project trash.

    A non-empty folder is refused with 409 and its impact in the body, which is the
    answer the confirmation dialog renders; the retry carries `confirm_children`.
    """
    path = payload.get("path")
    operation_id = payload.get("operation_id") or f"trash-{uuid.uuid4().hex}"
    if not isinstance(path, str) or not path.strip():
        raise HTTPException(status_code=400, detail={'code': 'invalid_path', 'message': 'path is required'})
    try:
        service = _document_service(project_id)
        result = service.trash(
            path,
            operation_id=operation_id,
            confirm_children=bool(payload.get("confirm_children")),
        )
        return {"project_id": service.store.project_id, **result}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/restore", tags=["Documents"])
@rate_limit("60/minute")
async def restore_document(request: Request, payload: dict, project_id: str | None = None):
    """Put a trashed document or folder back where it came from."""
    trash_id = payload.get("trash_id")
    operation_id = payload.get("operation_id")
    if not trash_id or not isinstance(operation_id, str) or not operation_id.strip():
        raise HTTPException(
            status_code=400,
            detail={'code': 'precondition_required', 'message': 'trash_id and operation_id are required'},
        )
    try:
        service = _document_service(project_id)
        result = service.restore(trash_id, operation_id=operation_id)
        return {"project_id": service.store.project_id, **result}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/notes/import/preview", tags=["Documents"])
@rate_limit("20/minute")
async def preview_manuscript_import(
    request: Request,
    file: UploadFile = File(...),
    split_mode: str = Form("auto"),
    project_id: str | None = None,
):
    """Parse an uploaded .txt / .md / .docx manuscript into preview sections."""
    # Validate project scope before parsing
    try:
        resolved_notes_dir = get_project_notes_dir(project_id, create=False)
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    _ = resolved_notes_dir
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail={"code": "too_large", "message": "文件超过 20 MB 上限。"},
        )
    try:
        parsed = parse_manuscript_upload(
            str(file.filename or "manuscript.txt"),
            raw,
            split_mode=split_mode,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_manuscript", "message": str(exc)},
        ) from exc
    return {"project_id": get_story_store(project_id).project_id, **parsed}


@api_router.post("/notes/import/commit", tags=["Documents"])
@rate_limit("20/minute")
async def commit_manuscript_import(
    request: Request,
    payload: dict,
    project_id: str | None = None,
):
    """Write previewed manuscript sections into the project notes_root and optionally register chapters."""
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_batch", "message": "items must be a non-empty list"},
        )
    raw_target_dir = str(payload.get("target_dir") or "").strip().strip("/\\")
    conflict = str(payload.get("conflict") or "rename").strip().lower()
    if conflict not in {"error", "skip", "rename"}:
        conflict = "rename"
    register_chapters = bool(payload.get("register_chapters", False))
    try:
        service = _document_service(project_id)
        if raw_target_dir:
            norm_parts = [
                sanitize_filename_stem(part, fallback="import")
                for part in raw_target_dir.replace("\\", "/").split("/")
                if part and part not in {".", ".."}
            ]
            target_dir = "/".join(norm_parts)
        else:
            target_dir = None

        batch_items: list[dict[str, Any]] = []
        title_by_index: list[str] = []
        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or f"第{idx}部分").strip()
            content = str(item.get("content") or "")
            raw_filename = str(item.get("filename") or f"{idx:02d}-{title}.md").strip()
            stem = sanitize_filename_stem(raw_filename[:-3] if raw_filename.lower().endswith(".md") else raw_filename, fallback=f"part-{idx:02d}")
            path = f"{stem}.md"
            batch_items.append({"path": path, "content": content})
            title_by_index.append(title)

        if not batch_items:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_batch", "message": "items contains no valid entries"},
            )

        batch_id = str(payload.get("batch_id") or f"manuscript-{uuid.uuid4().hex}")
        report = service.import_batch(
            batch_items,
            batch_id=batch_id,
            conflict=conflict,
            target_dir=target_dir,
        )

        registered_chapters = 0
        chapter_errors: list[dict[str, str]] = []
        created_count = 0
        results = report.get("items") or []
        adapter = ChapterDocumentAdapter(service.notes_root, service.store) if register_chapters else None
        for idx, entry in enumerate(results):
            status = str(entry.get("status") or "")
            if status in {"imported", "created", "overwritten", "applied"}:
                created_count += 1
            if register_chapters and adapter is not None and status in {"imported", "created", "overwritten", "applied"}:
                note_path = str(entry.get("path") or "")
                ch_title = title_by_index[idx] if idx < len(title_by_index) else ""
                if note_path:
                    try:
                        adapter.create(
                            note_path=note_path,
                            title=ch_title or None,
                            content=None,
                            status="drafting",
                        )
                        registered_chapters += 1
                    except (StoryDocumentError, StoryStateError, ValueError) as exc:
                        chapter_errors.append({"path": note_path, "message": str(exc)})

        return {
            "project_id": service.store.project_id,
            "created": created_count,
            "registered_chapters": registered_chapters,
            "chapter_errors": chapter_errors,
            **report,
        }
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/import", tags=["Documents"])
@rate_limit("20/minute")
async def import_documents(request: Request, payload: dict, project_id: str | None = None):
    """Import markdown documents in bulk, answering with one result per item.

    Partial failure is normal here (a bad path, a name already taken), so the
    request succeeds and each item reports its own outcome. Nothing overwrites
    existing text unless `conflict` says so, and `overwrite` still needs the
    fingerprint the caller read.
    """
    items = payload.get("items")
    batch_id = payload.get("batch_id") or f"import-{uuid.uuid4().hex}"
    if not isinstance(items, list) or not items:
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_batch', 'message': 'items must be a non-empty list'}
        )
    try:
        service = _document_service(project_id)
        report = service.import_batch(
            items,
            batch_id=batch_id,
            conflict=payload.get("conflict", "error"),
            target_dir=payload.get("target_dir"),
        )
        return {"project_id": service.store.project_id, **report}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/replace", tags=["Documents"])
@rate_limit("10/minute")
async def replace_documents(request: Request, payload: dict, project_id: str | None = None):
    """跨全书替换（2026-11-24 创作者缺失功能 3）。

    `dry_run=true` 只报命中与上下文，不写盘。真写时逐篇走 CAS 保存，
    任一篇失败就停并如实报告 `status: "partial"`。
    """
    find = payload.get("find")
    replace = payload.get("replace")
    if not isinstance(find, str) or not isinstance(replace, str):
        raise HTTPException(
            status_code=400,
            detail={'code': 'invalid_request', 'message': 'find and replace must be strings'},
        )
    paths = payload.get("paths")
    if paths is not None and not isinstance(paths, list):
        raise HTTPException(
            status_code=400,
            detail={'code': 'invalid_request', 'message': 'paths must be a list'},
        )
    include_paths = payload.get("include_paths")
    if include_paths is not None and not isinstance(include_paths, list):
        raise HTTPException(
            status_code=400,
            detail={'code': 'invalid_request', 'message': 'include_paths must be a list'},
        )
    try:
        service = _document_service(project_id)
        return service.replace_all(
            find=find,
            replace=replace,
            dry_run=bool(payload.get("dry_run", True)),
            paths=[str(path) for path in paths] if paths is not None else None,
            case_sensitive=bool(payload.get("case_sensitive", False)),
            use_regex=bool(payload.get("use_regex", False)),
            include_paths=[str(path) for path in include_paths] if include_paths is not None else None,
        )
    except ValueError as exc:
        # 空 `find`、`find == replace` 这类是**请求问题**，不是服务端故障 —— 给 400。
        raise HTTPException(
            status_code=400,
            detail={'code': 'invalid_request', 'message': str(exc)},
        ) from exc
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/export", tags=["Documents"])
@rate_limit("20/minute")
async def export_documents(request: Request, payload: dict, project_id: str | None = None):
    """Read documents back out as markdown text, one result per requested item."""
    document_ids = payload.get("document_ids") or []
    paths = payload.get("paths") or []
    if not isinstance(document_ids, list) or not isinstance(paths, list):
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_request', 'message': 'document_ids and paths must be lists'}
        )
    if not document_ids and not paths:
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_request', 'message': 'nothing requested'}
        )
    limit = payload.get("total_limit_bytes")
    try:
        service = _document_service(project_id)
        report = service.export_batch(
            document_ids=document_ids,
            paths=paths,
            total_limit_bytes=limit if isinstance(limit, int) and limit > 0 else None,
        )
        return {"project_id": service.store.project_id, **report}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc
