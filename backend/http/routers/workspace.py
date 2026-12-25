"""Legacy folders, media, tags, templates and note HTTP routes."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ...bootstrap.runtime import current_runtime
from ...attachment_service import save_uploaded_image
from ...http.errors import safe_error_message, story_http_error, workflow_http_error
from ...http.rate_limits import rate_limit
from ...plugin_host import get_plugin_manager
from ...project_context import context_for_runtime, existing_context_for_runtime, notes_dir_for_runtime, story_store_for_runtime
from ...share import delete_token_for_note, update_token_path
from ...utils import _scan_cache_invalidate
from ...story_documents import ChapterDocumentAdapter, content_fingerprint, normalize_note_path
from ...story_save_receipts import (
    RECEIPT_ID_KEY,
    RECEIPT_PROTOCOL_VERSION,
    RECEIPT_VERSION_KEY,
    coordinate_saved_rule_document,
    project_public_receipt,
    story_rule_receipt_id,
)
from ...story_knowledge import (
    apply_tag_batch,
    get_note_backlink_view,
    preview_tag_batch,
    story_rule_module_for_path,
    update_note_tags,
)
from ...story_state import StoryStateError
from ...utils import (
    apply_template_placeholders,
    create_folder,
    create_note_metadata,
    get_all_tags,
    get_backlinks,
    get_note_content,
    get_notes_by_tag,
    get_template_content,
    get_templates,
    paginate,
    scan_notes_fast_walk,
    validate_path_security,
)
from .documents import (
    _document_error,
    _document_service,
    _document_write_error,
    _optional_json_body,
    sync_saved_story_rule_document,
)

logger = logging.getLogger("uvicorn.error")
api_router = APIRouter()


def get_story_store(project_id: str | None = None):
    return story_store_for_runtime(current_runtime(), project_id)


def get_project_context(project_id: str | None = None):
    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def _runtime_project_id() -> str:
    return current_runtime().project_id


def _runtime_option(name: str):
    return current_runtime().options.get(name)


def get_chapter_adapter(project_id: str | None = None) -> ChapterDocumentAdapter:
    context = get_project_context(project_id)
    notes_dir = get_project_notes_dir(project_id, create=True)
    return ChapterDocumentAdapter(notes_dir, context.story_store)


def defer_story_rule_document_sync(note_path: str, project_id: str | None) -> dict | None:
    """Describe a rule-document save that persisted Markdown but awaits author confirmation."""

    module = story_rule_module_for_path(note_path)
    if module is None:
        return None
    return {
        "project_id": project_id or _runtime_project_id(),
        "trigger_module": module,
        "status": "deferred",
        "changed": False,
        "reason": "author_draft",
    }


def _note_receipt_operation_extra(service, normalized_path: str, operation_id: str) -> dict | None:
    """§1.3 step 1 for the information path: declare the receipt protocol inside the
    note save's own operation result.

    Same rule as the editor path, and the same trap: the declaration is what lets the
    receipt read route tell "new protocol, receipt not written yet" apart from "this
    operation predates receipts". Without it a brand-new `/api/notes` save reads back as
    `legacy_receipt_unavailable`. Ordinary notes declare nothing — they have no receipt.
    """

    if story_rule_module_for_path(normalized_path) is None:
        return None
    document = service.documents.find_by_path(normalized_path)
    document_id = str((document or {}).get("document_id") or "")
    if not document_id:
        return None
    return {
        RECEIPT_VERSION_KEY: RECEIPT_PROTOCOL_VERSION,
        RECEIPT_ID_KEY: story_rule_receipt_id(service.store.project_id, document_id, operation_id),
    }


def _note_story_receipt(service, save_result, content: str, story_sync, normalized_path: str):
    """Run the marker promotion for an information-path save and project it (§1.2).

    `response_mode="information"` on purpose: on this route the plugin hook
    `on_note_save` has already rewritten the body, so the plan has to describe the
    **post-plugin on-disk** text — the only snapshot the marker CAS may authorize.

    The receipt is an addition to the save, never a precondition for it: the author's
    bytes are already durable here, so a coordinator or projection failure means "no
    receipt this time" and nothing else. The caller must not turn it into an error.
    """

    if story_rule_module_for_path(normalized_path) is None:
        return None
    try:
        receipt = coordinate_saved_rule_document(
            service,
            {**save_result, "applied_entries": (story_sync or {}).get("applied_entries") or {}},
            content,
            response_mode="information",
        )
        if receipt is None:
            return None
        return project_public_receipt(receipt)
    except Exception:  # 补写是保存的附加值：它炸了，作者刚写的字也必须留下
        logger.exception("Story rule receipt failed for note %s", normalized_path)
        return None


def _chapter_owning_note_path(notes_dir: str, note_path: str, project_id: str | None) -> dict | None:
    """Return the registered chapter for a note path, if any."""

    try:
        chapters = get_chapter_adapter(project_id).list()
    except StoryStateError:
        return None
    wanted = normalize_note_path(note_path)
    for chapter in chapters:
        candidate = chapter.get("note_path")
        if candidate and normalize_note_path(candidate) == wanted:
            return chapter
    return None


@api_router.post("/folders", tags=["Folders"])
@rate_limit("30/minute")
async def create_new_folder(request: Request, data: dict, project_id: str | None = None):
    """Create a new folder"""
    try:
        folder_path = data.get('path', '')
        if not folder_path:
            raise HTTPException(status_code=400, detail="Folder path required")

        notes_dir = get_project_notes_dir(project_id, create=True)
        success = create_folder(notes_dir, folder_path)

        if not success:
            raise HTTPException(status_code=500, detail="Failed to create folder")

        return {
            "success": True,
            "path": folder_path,
            "message": "Folder created successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to create folder"))


@api_router.get("/media/{media_path:path}", tags=["Media"])
async def get_media(media_path: str, project_id: str | None = None):
    """
    Serve a media file (image, audio, video, PDF) with authentication protection.
    """
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS

        notes_dir = get_project_notes_dir(project_id)
        full_path = Path(notes_dir) / media_path

        # Security: Validate path is within notes directory
        if not validate_path_security(notes_dir, full_path):
            raise HTTPException(status_code=403, detail="Access denied")

        # Check file exists
        if not full_path.exists() or not full_path.is_file():
            raise HTTPException(status_code=404, detail="File not found")

        # Validate it's an allowed media file
        if full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Not an allowed media file")

        # Return the file
        return FileResponse(full_path)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load media file"))


@api_router.put("/media/{media_path:path}", tags=["Media"])
@rate_limit("120/minute")
async def put_media(media_path: str, request: Request, project_id: str | None = None):
    """
    Overwrite an existing media file in place (used for saving drawing PNGs).
    Only files named drawing-*.png are accepted to avoid accidental overwrites.
    """
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS

        notes_dir = get_project_notes_dir(project_id)
        full_path = Path(notes_dir) / media_path

        if not validate_path_security(notes_dir, full_path):
            raise HTTPException(status_code=403, detail="Access denied")

        name_lower = full_path.name.lower()
        if not (name_lower.startswith('drawing-') and name_lower.endswith('.png')):
            raise HTTPException(
                status_code=400,
                detail="Only drawing PNG files (drawing-*.png) can be updated in place",
            )

        if full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Not an allowed media file")

        if not full_path.exists() or not full_path.is_file():
            raise HTTPException(status_code=404, detail="File not found")

        max_image_mb = int(_runtime_option('upload_max_image_mb'))
        max_size = max_image_mb * 1024 * 1024
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > max_size:
                raise HTTPException(
                    status_code=400,
                    detail=f"File too large. Maximum size: {max_image_mb}MB",
                )
        body = bytes(chunks)

        # Reject non-PNG payloads (defense in depth; path already restricts to .png)
        if len(body) < 8 or body[:8] != b"\x89PNG\r\n\x1a\n":
            raise HTTPException(status_code=400, detail="Body must be a valid PNG image")

        try:
            with open(full_path, 'wb') as f:
                f.write(body)
        except OSError as e:
            raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to save file"))

        return {"success": True, "path": media_path}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to update media file"))


@api_router.post("/upload-media", tags=["Media"])
@rate_limit("20/minute")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    note_path: str = Form(""),
    content_folder: str = Form(""),
    next_to_notes: str = Form(""),
    project_id: str | None = None,
):
    """
    Upload a media file (image, audio, video, PDF) and save it to the attachments directory,
    or (when next_to_notes=1) save a new drawing PNG next to markdown notes in content_folder.
    Returns the relative path for markdown linking.
    """
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS, get_media_type

        # Allowed MIME types for each category
        allowed_types = {
            # Images
            'image/jpeg', 'image/jpg', 'image/png', 'image/gif', 'image/webp',
            # Audio
            'audio/mpeg', 'audio/mp3', 'audio/wav', 'audio/ogg', 'audio/m4a', 'audio/x-m4a',
            # Video
            'video/mp4', 'video/webm', 'video/quicktime', 'video/x-msvideo',
            # Documents
            'application/pdf',
        }

        # Get file extension
        file_ext = Path(file.filename).suffix.lower() if file.filename else ''

        if file_ext not in ALL_MEDIA_EXTENSIONS or (file.content_type and file.content_type not in allowed_types):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid file type. Allowed: images, audio (mp3), video (mp4), PDF. Got: {file.content_type}"
            )

        # Validate file size - different limits for different types
        media_type = get_media_type(file.filename) if file.filename else None

        # Size limits (configurable via UPLOAD_MAX_*_MB environment variables)
        size_limits_mb = {
            'image': int(_runtime_option('upload_max_image_mb')),
            'audio': int(_runtime_option('upload_max_audio_mb')),
            'video': int(_runtime_option('upload_max_video_mb')),
            'document': int(_runtime_option('upload_max_pdf_mb')),
        }
        max_size = size_limits_mb.get(media_type, size_limits_mb['image']) * 1024 * 1024

        # Stream-read with a hard cap so oversized uploads cannot exhaust memory.
        chunks: list[bytes] = []
        total_bytes = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_size:
                raise HTTPException(
                    status_code=400,
                    detail=f"File too large. Maximum size for {media_type or 'this type'}: {max_size // (1024*1024)}MB."
                )
            chunks.append(chunk)
        file_data = b"".join(chunks)

        if (next_to_notes or "").strip() == "1":
            is_png = file.content_type in ("image/png",) or (file.filename and file.filename.lower().endswith(".png"))
            if not is_png:
                raise HTTPException(
                    status_code=400,
                    detail="next_to_notes requires a PNG file",
                )
            notes_dir = get_project_notes_dir(project_id, create=True)
            file_path = save_uploaded_image(
                notes_dir,
                "",
                file.filename or "drawing.png",
                file_data,
                sibling_folder=content_folder or "",
            )
            if not file_path:
                raise HTTPException(status_code=500, detail="Failed to save drawing")
            out_name = Path(file_path).name
            media_type = get_media_type(out_name) or "drawing"
            return {
                "success": True,
                "path": file_path,
                "filename": out_name,
                "type": media_type,
                "message": "Drawing created",
            }

        # Save the file (reusing image save function - it works for any file)
        notes_dir = get_project_notes_dir(project_id, create=True)
        file_path = save_uploaded_image(
            notes_dir,
            note_path,
            file.filename,
            file_data
        )

        if not file_path:
            raise HTTPException(status_code=500, detail="Failed to save file")

        return {
            "success": True,
            "path": file_path,
            "filename": Path(file_path).name,
            "type": media_type,
            "message": f"{media_type.capitalize() if media_type else 'File'} uploaded successfully"
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to upload file"))


@api_router.post("/media/move", tags=["Media"])
@rate_limit("30/minute")
async def move_media_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a media file to a different folder"""
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS

        old_path = data.get('oldPath', '')
        new_path = data.get('newPath', '')

        if not old_path or not new_path:
            raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

        notes_dir = get_project_notes_dir(project_id)
        old_full_path = Path(notes_dir) / old_path
        new_full_path = Path(notes_dir) / new_path

        # Security: Validate paths are within notes directory
        if not validate_path_security(notes_dir, old_full_path):
            raise HTTPException(status_code=403, detail="Invalid source path")
        if not validate_path_security(notes_dir, new_full_path):
            raise HTTPException(status_code=403, detail="Invalid destination path")

        # Validate both source and destination are media files
        if old_full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Not a valid media file")
        if new_full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Destination must use a valid media extension")

        # Check source exists
        if not old_full_path.exists():
            raise HTTPException(status_code=404, detail=f"Media file not found: {old_path}")

        # Check target doesn't exist
        if new_full_path.exists():
            raise HTTPException(status_code=409, detail=f"A file already exists at: {new_path}")

        # Create parent directory if needed
        new_full_path.parent.mkdir(parents=True, exist_ok=True)

        # Move the file
        import shutil
        shutil.move(str(old_full_path), str(new_full_path))
        _scan_cache_invalidate()

        return {"success": True, "message": "Media moved successfully", "newPath": new_path}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to move media file"))


@api_router.post("/notes/move", tags=["Notes"])
@rate_limit("30/minute")
async def move_note_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a note, keeping its document identity and any chapter mapping.

    This used to call `utils.move_note` directly, which renamed the file and
    nothing else: a registered chapter kept pointing at the old path and reported
    `content_available: false` for text that was intact (audit F04). It now goes
    through the same service the documents API uses.
    """
    old_path = data.get('oldPath', '')
    new_path = data.get('newPath', '')

    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

    operation_id = data.get('operation_id') or f"move-{uuid.uuid4().hex}"
    try:
        notes_dir = get_project_notes_dir(project_id)
        service = _document_service(project_id)
        result = service.move(old_path, new_path, operation_id=operation_id)
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    if not result.get("replayed"):
        # External hooks follow the durable relocation once, never once per retry.
        update_token_path(notes_dir, old_path, new_path)
        get_plugin_manager().dispatch('on_note_save', note_path=new_path, content='')

    return {
        "success": True,
        "oldPath": old_path,
        "newPath": new_path,
        "message": "Note moved successfully",
        "document_id": result.get("document_id"),
        "operation_id": operation_id,
        "moved_chapters": result.get("moved_chapters", 0),
        "replayed": result.get("replayed", False),
    }


@api_router.post("/folders/move", tags=["Folders"])
@rate_limit("20/minute")
async def move_folder_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a folder, rewriting every document path and chapter mapping beneath it."""
    old_path = data.get('oldPath', '')
    new_path = data.get('newPath', '')

    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

    operation_id = data.get('operation_id') or f"move-folder-{uuid.uuid4().hex}"
    try:
        result = _document_service(project_id).move_folder(
            old_path, new_path, operation_id=operation_id
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    return {
        "success": True,
        "oldPath": old_path,
        "newPath": new_path,
        "message": "Folder moved successfully",
        "moved_documents": result.get("moved_documents", 0),
        "moved_chapters": result.get("moved_chapters", 0),
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
    }


@api_router.post("/folders/rename", tags=["Folders"])
@rate_limit("30/minute")
async def rename_folder_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Rename a folder.

    Same service call as a move: a rename is a move, and the old path was the only
    thing `utils.rename_folder` changed, leaving documents and chapters behind.
    """
    old_path = data.get('oldPath', '')
    new_path = data.get('newPath', '')

    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

    operation_id = data.get('operation_id') or f"rename-folder-{uuid.uuid4().hex}"
    try:
        result = _document_service(project_id).move_folder(
            old_path, new_path, operation_id=operation_id
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    return {
        "success": True,
        "oldPath": old_path,
        "newPath": new_path,
        "message": "Folder renamed successfully",
        "moved_documents": result.get("moved_documents", 0),
        "moved_chapters": result.get("moved_chapters", 0),
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
    }


@api_router.delete("/folders/{folder_path:path}", tags=["Folders"])
@rate_limit("20/minute")
async def delete_folder_endpoint(request: Request, folder_path: str, project_id: str | None = None):
    """Move a folder and everything under it into the project trash.

    A folder that holds anything is refused until the caller confirms, because the
    old route `rmtree`'d the whole subtree in one unguarded click.
    """
    if not folder_path:
        raise HTTPException(status_code=400, detail="Folder path required")

    payload = await _optional_json_body(request)
    operation_id = payload.get("operation_id") or f"trash-folder-{uuid.uuid4().hex}"
    try:
        service = _document_service(project_id)
        result = service.trash(
            folder_path,
            operation_id=operation_id,
            confirm_children=bool(payload.get("confirm_children")),
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    return {
        "success": True,
        "path": folder_path,
        "message": "Folder moved to trash",
        "hard_deleted": False,
        "trash_id": result["trash_id"],
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
        "trashed_documents": result.get("trashed_documents", 0),
        "affected_chapters": result.get("affected_chapters", []),
    }


# --- Tags Endpoints ---

@api_router.get("/tags", tags=["Tags"])
async def list_tags(project_id: str | None = None):
    """
    Get all tags used across all notes with their counts.

    Returns:
        Dictionary mapping tag names to note counts
    """
    try:
        tags = get_all_tags(get_project_notes_dir(project_id))
        return {"tags": tags}
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load tags"))


@api_router.post("/tags/preview", tags=["Tags"])
async def preview_tag_batch_endpoint(data: dict, project_id: str | None = None):
    """Preview a tag rename/merge using current document fingerprints."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        result = preview_tag_batch(
            get_project_notes_dir(resolved_project_id),
            operation=data.get("operation", "rename"),
            source_tag=data.get("from_tag"),
            target_tag=data.get("to_tag"),
            paths=data.get("paths"),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to preview tag update"))


@api_router.post("/tags/apply", tags=["Tags"])
async def apply_tag_batch_endpoint(data: dict, project_id: str | None = None):
    """Apply a previously previewed tag batch only if it is still fresh."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        result = apply_tag_batch(
            get_project_notes_dir(resolved_project_id),
            operation=data.get("operation", "rename"),
            source_tag=data.get("from_tag"),
            target_tag=data.get("to_tag"),
            preview_id=data.get("preview_id", ""),
            paths=data.get("paths"),
            document_service=_document_service(resolved_project_id),
            operation_id=data.get("operation_id"),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to apply tag update"))


@api_router.get("/tags/{tag_name}", tags=["Tags"])
async def get_notes_by_tag_endpoint(
    tag_name: str,
    limit: Optional[int] = None,
    offset: int = 0,
    project_id: str | None = None,
):
    """
    Get all notes that have a specific tag with optional pagination.

    Args:
        tag_name: The tag to filter by (case-insensitive)
        limit: Maximum number of notes to return (optional, no default limit)
        offset: Number of notes to skip (default: 0)

    Returns:
        List of notes matching the tag

    Examples:
        GET /api/tags/docker              -> All notes with #docker tag
        GET /api/tags/docker?limit=10     -> First 10 notes with #docker tag
    """
    try:
        notes = get_notes_by_tag(get_project_notes_dir(project_id), tag_name)

        # Apply pagination with consistent sorting by path
        paginated = paginate(
            items=notes,
            limit=limit,
            offset=offset,
            sort_key=lambda x: x.get('path', '').lower()
        )

        response = {
            "tag": tag_name,
            "count": paginated.total,
            "notes": paginated.items
        }

        # Include pagination metadata only when limit is specified
        if limit is not None:
            response["pagination"] = paginated.to_dict()

        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get notes by tag"))


# --- Template Endpoints ---

@api_router.get("/templates", tags=["Templates"])
@rate_limit("120/minute")
async def list_templates(request: Request, project_id: str | None = None):
    """
    List all available templates from _templates folder.

    Returns:
        List of template metadata
    """
    try:
        templates = get_templates(get_project_notes_dir(project_id))
        return {"templates": templates}
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to list templates"))


@api_router.get("/templates/{template_name}", tags=["Templates"])
@rate_limit("120/minute")
async def get_template(request: Request, template_name: str, project_id: str | None = None):
    """
    Get content of a specific template.

    Args:
        template_name: Name of the template (without .md extension)

    Returns:
        Template name and content
    """
    try:
        content = get_template_content(get_project_notes_dir(project_id), template_name)

        if content is None:
            raise HTTPException(status_code=404, detail="Template not found")

        return {
            "name": template_name,
            "content": content
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get template"))


@api_router.post("/templates/create-note", tags=["Templates"])
@rate_limit("60/minute")
async def create_note_from_template(request: Request, data: dict, project_id: str | None = None):
    """
    Create a new note from a template with placeholder replacement.

    Args:
        data: Dictionary containing templateName and notePath

    Returns:
        Success status, path, and created content
    """
    try:
        template_name = data.get('templateName', '')
        note_path = data.get('notePath', '')

        if not template_name or not note_path:
            raise HTTPException(status_code=400, detail="Template name and note path required")

        service = _document_service(project_id)
        try:
            normalized_path = service.normalize_path(note_path)
        except StoryStateError as exc:
            raise _document_write_error(exc) from exc
        operation_id = data.get('operation_id') or f"template-{uuid.uuid4().hex}"
        operation_args_hash = service._operation_args_fingerprint(
            {
                "kind": "template_note_create",
                "template_name": template_name,
                "path": normalized_path,
            }
        )
        try:
            replay = service.replay_operation(
                operation_id,
                kind="save",
                path=normalized_path,
                args_hash=operation_args_hash,
            )
        except StoryStateError as exc:
            raise _document_write_error(exc) from exc
        if replay is not None:
            return {
                "success": True,
                "path": normalized_path,
                "message": "Note created from template successfully",
                "content": service.read_text(replay.get("document_id")) or "",
                "document_id": replay.get("document_id"),
                "content_fingerprint": replay.get("content_fingerprint"),
                "operation_id": operation_id,
                "replayed": True,
            }

        # Get template content
        notes_dir = str(service.notes_root)
        template_content = get_template_content(notes_dir, template_name)

        if template_content is None:
            raise HTTPException(status_code=404, detail="Template not found")

        # Apply placeholder replacements
        final_content = apply_template_placeholders(template_content, normalized_path)

        # Run on_note_create hook BEFORE saving (allows plugins to modify initial content)
        final_content = get_plugin_manager().dispatch(
            'on_note_create',
            note_path=normalized_path,
            initial_content=final_content
        )

        # Run on_note_save hook (can transform content, e.g., encrypt)
        transformed_content = get_plugin_manager().dispatch(
            'on_note_save', note_path=normalized_path, content=final_content
        )

        # Save through the document service with an explicit "must not exist"
        # precondition: this is a create, and an Agent that names a path which is
        # already someone's chapter has to be refused rather than handed an
        # unconditional overwrite (§5.1).
        chapter = _chapter_owning_note_path(str(service.notes_root), normalized_path, project_id)
        if chapter is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    'code': 'chapter_write_requires_revision',
                    'message': 'this file is a registered chapter; write it through the chapter API',
                    'chapter_id': chapter['id'],
                },
            )
        try:
            written = service.save_path(
                normalized_path,
                transformed_content,
                expected_fingerprint=None,
                if_absent=True,
                operation_id=operation_id,
                operation_args_hash=operation_args_hash,
                operation_result_extra={"created": True},
            )
        except StoryStateError as exc:
            raise _document_write_error(exc) from exc

        return {
            "success": True,
            "path": written["path"],
            "message": "Note created from template successfully",
            "content": final_content,
            "document_id": written.get("document_id"),
            "content_fingerprint": written.get("content_fingerprint"),
            "operation_id": operation_id,
            "replayed": written.get("replayed", False),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to create note from template"))


# --- Notes Endpoints ---

@api_router.get("/notes", tags=["Notes"])
async def list_notes(
    limit: Optional[int] = None,
    offset: int = 0,
    project_id: str | None = None,
):
    """
    List all notes with metadata.

    Supports optional pagination for API consumers (MCP, scripts):
    - No parameters: Returns all notes (frontend compatibility)
    - With limit: Returns paginated results with metadata

    Args:
        limit: Maximum number of notes to return (optional, no default limit)
        offset: Number of notes to skip (default: 0)

    Examples:
        GET /api/notes              -> All notes
        GET /api/notes?limit=20     -> First 20 notes
        GET /api/notes?limit=20&offset=20 -> Notes 21-40
    """
    try:
        resolved_project_id = project_id or _runtime_project_id()
        notes_dir = get_project_notes_dir(resolved_project_id)
        notes, folders = scan_notes_fast_walk(notes_dir, include_media=True)

        # Apply pagination with consistent sorting by path for stable results
        result = paginate(
            items=notes,
            limit=limit,
            offset=offset,
            sort_key=lambda x: x.get('path', '').lower()
        )

        response = {
            "project_id": resolved_project_id,
            # The API paths remain relative to the project document root. The
            # frontend presents this descriptor as the visible <project_id>/
            # folder, so users can work with a programming-project-shaped tree
            # without leaking the internal storage path.
            "project_root": {"id": resolved_project_id, "path": ""},
            "notes": result.items,
            "folders": folders
        }

        # Include pagination metadata only when limit is specified
        if limit is not None:
            response["pagination"] = result.to_dict()

        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to list notes"))


@api_router.patch("/notes/{note_path:path}/tags", tags=["Tags", "Notes"])
@rate_limit("60/minute")
async def update_note_tags_endpoint(
    request: Request,
    note_path: str,
    data: dict,
    project_id: str | None = None,
):
    """Add or remove frontmatter tags without replacing the note body."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        result = update_note_tags(
            get_project_notes_dir(resolved_project_id),
            note_path,
            add=data.get("add", []),
            remove=data.get("remove", []),
            expected_fingerprint=data.get("expected_fingerprint"),
            document_service=_document_service(resolved_project_id),
            operation_id=data.get("operation_id") or f"tag-update:{uuid.uuid4().hex}",
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to update note tags"))


@api_router.get("/notes/{note_path:path}/backlinks", tags=["Graph", "Notes"])
async def get_note_backlinks_endpoint(
    note_path: str,
    project_id: str | None = None,
):
    """Return reverse links as a first-class, project-scoped view."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        return get_note_backlink_view(
            get_project_notes_dir(resolved_project_id),
            note_path,
            resolved_project_id,
        )
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load backlinks"))


@api_router.get("/notes/{note_path:path}", tags=["Notes"])
async def get_note(
    note_path: str,
    include_backlinks: bool = True,
    project_id: str | None = None,
):
    """Get a specific note's content with optional backlinks"""
    try:
        notes_dir = get_project_notes_dir(project_id)
        content = get_note_content(notes_dir, note_path)
        if content is None:
            raise HTTPException(status_code=404, detail="Note not found")

        # Fingerprint of the bytes on disk, taken *before* any plugin transform:
        # a conditional write is compared against what is actually stored, and a
        # decrypting `on_note_load` hook would otherwise hand out a value that no
        # save could ever match.
        disk_fingerprint = content_fingerprint(content)

        # Run on_note_load hook (can transform content, e.g., decrypt)
        content = get_plugin_manager().dispatch('on_note_load', note_path=note_path, content=content)

        response = {
            "path": note_path,
            "content": content,
            "content_fingerprint": disk_fingerprint,
            "metadata": create_note_metadata(notes_dir, note_path)
        }

        if include_backlinks:
            response["backlinks"] = get_backlinks(notes_dir, note_path)

        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load note"))


def _chapter_owning_note_path(notes_dir: str, note_path: str, project_id: str | None) -> dict | None:
    """Return the chapter that owns this file, if any.

    Chapter text is versioned and committed through the chapter API. Letting the
    note routes write the same file would move the bytes while
    `chapters.current_revision_id` and `content_hash` quietly disagreed with them.
    """
    try:
        chapters = get_chapter_adapter(project_id).list()
    except StoryStateError:
        return None
    wanted = normalize_note_path(note_path)
    for chapter in chapters:
        candidate = chapter.get("note_path")
        if candidate and normalize_note_path(candidate) == wanted:
            return chapter
    return None


@api_router.post("/notes/{note_path:path}", tags=["Notes"])
# This is the autosave endpoint. With autosave_delay_ms at its 1000ms default a single
# editing session can approach one request per second on its own, so the limit has to
# sit well clear of that or active typing starts failing to save.
@rate_limit("300/minute")
async def create_or_update_note(
    request: Request,
    note_path: str,
    content: dict,
    project_id: str | None = None,
):
    """Create or update a note, but never overwrite existing bytes blindly.

    The old behaviour here was an unconditional overwrite, which is unsafe once
    the Agent and a human editor can touch the same file (main plan §2). Now:

    * overwriting an existing document requires `expected_fingerprint` — the value
      the writer last read from this endpoint;
    * creating one needs no fingerprint (there is nothing to destroy), and
      `if_absent: true` asserts the target must not already exist;
    * every write carries a stable `operation_id` so a retry cannot apply twice.

    Deviation from main plan §5.1's literal "新建使用明确的『目标不存在』前置条件":
    the not-exists precondition is inferred server-side for a plain create rather
    than declared by the client, because demanding a flag there buys no safety
    while it invalidates every existing caller. `if_absent` remains for clients
    that do want to assert it.
    """
    expected_fingerprint = content.get('expected_fingerprint')
    if_absent = content.get('if_absent') is True
    operation_id = content.get('operation_id')

    if not isinstance(operation_id, str) or not operation_id.strip():
        # A missing id costs idempotency, not safety: the fingerprint check above
        # is what stops a stale writer destroying content. The new
        # /api/documents/{id}/content endpoint requires a real operation_id, and
        # the frontend is expected to use that one.
        operation_id = f"auto-{uuid.uuid4().hex}"

    try:
        notes_dir = get_project_notes_dir(project_id, create=True)
        service = _document_service(project_id)
        normalized_path = service.normalize_path(note_path)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc

    requested_content = content.get('content', '')
    sync_story_rules = content.get("sync_story_rules", True)
    operation_args_hash = service._operation_args_fingerprint(
        {
            "kind": "legacy_note_save",
            "path": normalized_path,
            "content": requested_content,
            "expected_fingerprint": expected_fingerprint,
            "if_absent": if_absent,
            "sync_story_rules": sync_story_rules,
        }
    )
    try:
        result = service.replay_operation(
            operation_id,
            kind="save",
            path=normalized_path,
            args_hash=operation_args_hash,
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    # `content_for_receipt` is only ever the *information*-mode fallback: on a fresh save
    # the coordinator reads the post-plugin file itself, and on a replay the transformed
    # text was never built in this request.
    content_for_receipt: str | None = None
    if result is None:
        if not expected_fingerprint and not if_absent:
            # Only now is it worth asking whether the target already holds content:
            # a create against an absent path stays allowed.
            if get_note_content(notes_dir, normalized_path) is not None:
                raise HTTPException(
                    status_code=400,
                    detail={
                        'code': 'precondition_required',
                        'message': 'expected_fingerprint is required to overwrite an existing document',
                    },
                )

        chapter = _chapter_owning_note_path(notes_dir, normalized_path, project_id)
        if chapter is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    'code': 'chapter_write_requires_revision',
                    'message': 'this file is a registered chapter; write it through the chapter API',
                    'chapter_id': chapter['id'],
                },
            )

        # Check if this is a new note (doesn't exist yet)
        existing_content = get_note_content(notes_dir, normalized_path)
        is_new_note = existing_content is None
        note_content = requested_content

        # If creating a new note, run on_note_create hook to modify initial content.
        if is_new_note:
            note_content = get_plugin_manager().dispatch(
                'on_note_create',
                note_path=normalized_path,
                initial_content=note_content
            )

        # Run on_note_save hook only for a new operation; retries replay its result.
        transformed_content = get_plugin_manager().dispatch(
            'on_note_save', note_path=normalized_path, content=note_content
        )
        content_for_receipt = transformed_content

        try:
            result = service.save_path(
                normalized_path,
                transformed_content,
                expected_fingerprint=expected_fingerprint,
                if_absent=if_absent,
                operation_id=operation_id,
                operation_args_hash=operation_args_hash,
                operation_result_extra={
                    "created": is_new_note,
                    # §1.3 step 1: a root rule document's save declares the receipt protocol
                    # inside its own journal row, before the sync call below.
                    **(_note_receipt_operation_extra(service, normalized_path, operation_id) or {}),
                },
            )
        except StoryStateError as exc:
            message = str(exc)
            if 'fingerprint conflict' in message:
                raise HTTPException(
                    status_code=409,
                    detail={'code': 'conflict_fingerprint', 'message': message},
                ) from exc
            if 'already exists' in message:
                raise HTTPException(
                    status_code=409,
                    detail={'code': 'already_exists', 'message': message},
                ) from exc
            if 'invalid document path' in message:
                raise HTTPException(
                    status_code=400,
                    detail={'code': 'invalid_path', 'message': message},
                ) from exc
            if 'outcome unknown' in message:
                raise HTTPException(
                    status_code=409,
                    detail={'code': 'outcome_unknown', 'message': message},
                ) from exc
            if 'operation id already used' in message or 'failed outcome' in message:
                raise HTTPException(
                    status_code=400,
                    detail={'code': 'operation_id_reused', 'message': message},
                ) from exc
            raise HTTPException(
                status_code=400,
                detail={'code': 'document_error', 'message': message},
            ) from exc
    else:
        is_new_note = bool(result.get("created", False))
        note_content = requested_content

    response = {
        "success": True,
        "path": normalized_path,
        "message": "Note created successfully" if is_new_note else "Note saved successfully",
        "content": note_content,  # Return the (potentially modified) content
        "document_id": result["document_id"],
        "content_fingerprint": result["content_fingerprint"],
        "operation_id": result["operation_id"],
        "replayed": result["replayed"],
    }
    if sync_story_rules is False:
        story_sync = defer_story_rule_document_sync(note_path, project_id)
    else:
        story_sync = sync_saved_story_rule_document(notes_dir, note_path, project_id)
    if story_sync is not None:
        response["story_sync"] = story_sync
    # §1.3 step 4: the marker write is a coordinated *second* write carrying its own
    # journal row. `information` because the plugin may have rewritten the body after
    # this handler read it, so the plan must follow the post-plugin on-disk text.
    receipt = _note_story_receipt(
        service, result, content_for_receipt, story_sync, normalized_path
    )
    if receipt is not None:
        response["story_receipt"] = receipt
    return response


@api_router.patch("/notes/{note_path:path}", tags=["Notes"])
@rate_limit("60/minute")
async def append_to_note(
    request: Request,
    note_path: str,
    data: dict,
    project_id: str | None = None,
):
    """
    Append content to an existing note without overwriting.

    Perfect for journals, logs, or collecting ideas incrementally.

    Args:
        note_path: Path to the note
        data: Dictionary with 'content' to append and optional 'add_timestamp' boolean
    """
    try:
        content_to_append = data.get('content', '')
        add_timestamp = data.get('add_timestamp', False)

        if not content_to_append:
            raise HTTPException(status_code=400, detail="Content to append is required")

        service = _document_service(project_id)
        notes_dir = str(service.notes_root)
        normalized_path = service.normalize_path(note_path)
        operation_id = data.get('operation_id') or f"append-{uuid.uuid4().hex}"
        operation_args_hash = service._operation_args_fingerprint(
            {
                "kind": "append_note",
                "path": normalized_path,
                "content": content_to_append,
                "add_timestamp": bool(add_timestamp),
                "sync_story_rules": data.get("sync_story_rules", True),
            }
        )
        try:
            written = service.replay_operation(
                operation_id,
                kind="save",
                path=normalized_path,
                args_hash=operation_args_hash,
            )
        except StoryStateError as exc:
            raise _document_write_error(exc) from exc

        # A stable retry must be answered before reading the now-appended file or
        # generating a new timestamp/plugin transformation.
        # `content_for_receipt` is only ever the *information*-mode fallback: on a fresh
        # append the coordinator reads the post-plugin file itself, and on a replay the
        # transformed text was never built in this request.
        content_for_receipt: str | None = None
        if written is None:
            existing_content = get_note_content(notes_dir, normalized_path)

            if existing_content is None:
                raise HTTPException(status_code=404, detail="Note not found")

            # Build the appended content
            if add_timestamp:
                from datetime import datetime
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
                content_to_append = f"\n\n---\n\n**{timestamp}**\n\n{content_to_append}"
            else:
                content_to_append = f"\n\n{content_to_append}"

            new_content = existing_content + content_to_append

            # Run on_note_save hook
            transformed_content = get_plugin_manager().dispatch(
                'on_note_save', note_path=normalized_path, content=new_content
            )
            content_for_receipt = transformed_content

            # Commit through the same compare-and-swap every other write uses, with the
            # fingerprint of the text this request actually read (§5.1).
            chapter = _chapter_owning_note_path(notes_dir, normalized_path, project_id)
            if chapter is not None:
                raise HTTPException(
                    status_code=409,
                    detail={
                        'code': 'chapter_write_requires_revision',
                        'message': 'this file is a registered chapter; write it through the chapter API',
                        'chapter_id': chapter['id'],
                    },
                )
            try:
                written = service.save_path(
                    normalized_path,
                    transformed_content,
                    expected_fingerprint=content_fingerprint(existing_content),
                    operation_id=operation_id,
                    operation_args_hash=operation_args_hash,
                    operation_result_extra=(
                        _note_receipt_operation_extra(service, normalized_path, operation_id) or {}
                    ),
                )
            except StoryStateError as exc:
                raise _document_write_error(exc) from exc

        response = {
            "success": True,
            "path": normalized_path,
            "message": "Content appended successfully",
            "content_fingerprint": written.get("content_fingerprint"),
            "operation_id": operation_id,
            "replayed": written.get("replayed", False),
        }
        if data.get("sync_story_rules", True) is False:
            story_sync = defer_story_rule_document_sync(note_path, project_id)
        else:
            story_sync = sync_saved_story_rule_document(notes_dir, note_path, project_id)
        if story_sync is not None:
            response["story_sync"] = story_sync
        # Same §1.3 step 4 as `create_or_update_note`: an append to a root rule document
        # is still a save of that document, and `information` is the mode that reads the
        # body back after the append/plugin rewrite.
        receipt = _note_story_receipt(
            service, written, content_for_receipt, story_sync, normalized_path
        )
        if receipt is not None:
            response["story_receipt"] = receipt
        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to append to note"))


@api_router.delete("/notes/{note_path:path}", tags=["Notes"])
@rate_limit("30/minute")
async def remove_note(request: Request, note_path: str, project_id: str | None = None):
    """Move a note into the project trash.

    This used to `unlink()` the file outright, so a mis-click — or an Agent calling
    the same route — destroyed text with no way back. Deleting now goes through the
    document service: the identity and the chapter mapping survive, and
    `POST /api/documents/restore` puts the file back.
    """
    payload = await _optional_json_body(request)
    operation_id = payload.get("operation_id") or f"trash-note-{uuid.uuid4().hex}"
    try:
        service = _document_service(project_id)
        result = service.trash(
            note_path,
            operation_id=operation_id,
            confirm_children=bool(payload.get("confirm_children")),
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    if not result.get("replayed"):
        notes_dir = str(service.notes_root)
        # A trashed note is unreachable for readers, so its public share must go even
        # though the file itself is kept for the author.
        delete_token_for_note(notes_dir, note_path)
        get_plugin_manager().dispatch('on_note_delete', note_path=note_path)

    return {
        "success": True,
        "path": note_path,
        "message": "Note moved to trash",
        "hard_deleted": False,
        "trash_id": result["trash_id"],
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
        "affected_chapters": result.get("affected_chapters", []),
        "trashed_documents": result.get("trashed_documents", 0),
    }


# ============================================================================
# Document identity facade (T06)
#
# Reads and an additive scan only. Conditional writes are T07, and deliberately
# do not exist here yet so no caller can mistake this route set for a protected
# save path. New-style error codes are explicit because the legacy notes routes
# disagree with each other (chapter conflicts answer 400, narrative 409).
# ============================================================================
