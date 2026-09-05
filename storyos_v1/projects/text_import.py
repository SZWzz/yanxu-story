"""Loss-aware TXT/Markdown import preview helpers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import re
import sqlite3
from typing import Any
import uuid

from ..storage.db import ProjectSession, json_dumps


class TextImportError(ValueError):
    pass


@dataclass(frozen=True)
class ImportChunk:
    ordinal: int
    title: str
    body: str
    source_sha256: str


@dataclass(frozen=True)
class ImportPreview:
    encoding: str
    source_sha256: str
    chunks: tuple[ImportChunk, ...]
    issues: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "encoding": self.encoding,
            "source_sha256": self.source_sha256,
            "chunks": [asdict(item) for item in self.chunks],
            "issues": list(self.issues),
        }


def _decode(raw: bytes, encoding: str | None) -> tuple[str, str]:
    choices = [encoding] if encoding else (
        ["utf-8-sig", "utf-8", "gb18030"]
        if raw.startswith(b"\xef\xbb\xbf")
        else ["utf-8", "gb18030"]
    )
    for candidate in choices:
        if not candidate:
            continue
        try:
            return raw.decode(candidate), candidate
        except UnicodeDecodeError:
            continue
    raise TextImportError("unable to decode input; choose UTF-8 or GB18030")


_HEADING = re.compile(
    r"(?m)^(?:#{1,3}\s+(.+?)|\u7b2c\s*[0-9\u4e00-\u9fff]+\s*[\u7ae0\u8282\u56de\u5377].*)\s*$"
)


def preview_text(
    raw: bytes,
    *,
    encoding: str | None = None,
    split_pattern: str | None = None,
) -> ImportPreview:
    text, used_encoding = _decode(raw, encoding)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    source_hash = hashlib.sha256(raw).hexdigest()
    pattern = re.compile(split_pattern, re.MULTILINE) if split_pattern else _HEADING
    matches = list(pattern.finditer(text))
    chunks: list[ImportChunk] = []
    issues: list[str] = []
    if not matches:
        body = text.strip("\n")
        chunks.append(
            ImportChunk(
                1,
                "Untitled Chapter",
                body,
                hashlib.sha256(body.encode("utf-8")).hexdigest(),
            )
        )
        issues.append("no chapter heading detected; imported as one chapter")
    else:
        prefix = text[: matches[0].start()].strip("\n")
        if prefix:
            issues.append("text before the first heading was retained as an import issue")
        for ordinal, match in enumerate(matches, 1):
            title = (match.group(1) or match.group(0)).strip().lstrip("#").strip()
            end = matches[ordinal].start() if ordinal < len(matches) else len(text)
            body = text[match.end() : end].strip("\n")
            chunks.append(
                ImportChunk(
                    ordinal,
                    title or f"Chapter {ordinal}",
                    body,
                    hashlib.sha256(body.encode("utf-8")).hexdigest(),
                )
            )
    if not text.strip():
        issues.append("input is empty")
    return ImportPreview(used_encoding, source_hash, tuple(chunks), tuple(issues))


def record_preview(session: ProjectSession, preview: ImportPreview) -> str:
    """Persist a preview so the author can review it before applying chapters."""

    connection = session.connect()
    try:
        existing = connection.execute(
            "SELECT import_id, report_json FROM legacy_imports WHERE project_id = ? AND source_sha256 = ?",
            (session.project_id, preview.source_sha256),
        ).fetchone()
    finally:
        connection.close()
    if existing is not None:
        try:
            report = json.loads(existing[1])
        except json.JSONDecodeError:
            report = {}
        if report.get("kind") == "text_preview":
            return str(existing[0])

    import_id = f"import-{uuid.uuid4()}"
    report = {"kind": "text_preview", "status": "preview", "preview": preview.as_dict()}
    try:
        with session.transaction() as connection:
            connection.execute(
                "INSERT INTO legacy_imports (import_id, project_id, source_sha256, report_json) VALUES (?, ?, ?, ?)",
                (import_id, session.project_id, preview.source_sha256, json_dumps(report)),
            )
    except sqlite3.IntegrityError:
        connection = session.connect()
        try:
            existing = connection.execute(
                "SELECT import_id FROM legacy_imports WHERE project_id = ? AND source_sha256 = ?",
                (session.project_id, preview.source_sha256),
            ).fetchone()
        finally:
            connection.close()
        if existing is not None:
            return str(existing[0])
        raise
    return import_id


def apply_preview(
    session: ProjectSession,
    import_id: str,
    *,
    selected_ordinals: list[int] | None,
    idempotency_key: str,
) -> dict[str, Any]:
    """Apply reviewed preview chunks as immutable chapter revisions."""

    if not idempotency_key.strip():
        raise ValueError("idempotency_key is required")
    connection = session.connect()
    try:
        row = connection.execute(
            "SELECT source_sha256, report_json FROM legacy_imports WHERE import_id = ? AND project_id = ?",
            (import_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ValueError("import_not_found")
    report = json.loads(row[1])
    if report.get("kind") != "text_preview":
        raise ValueError("import_not_applicable")
    preview = report.get("preview") or {}
    chunks = preview.get("chunks") or []
    if selected_ordinals is not None and not isinstance(selected_ordinals, list):
        raise ValueError("invalid_selected_ordinals")
    try:
        ordinals = [int(item) for item in (selected_ordinals if selected_ordinals is not None else [chunk.get("ordinal") for chunk in chunks])]
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid_selected_ordinals") from exc
    if len(set(ordinals)) != len(ordinals) or any(item < 1 or item > len(chunks) for item in ordinals):
        raise ValueError("invalid_selected_ordinals")
    ordinals.sort()
    payload_hash = hashlib.sha256(json_dumps({"import_id": import_id, "selected_ordinals": ordinals}).encode("utf-8")).hexdigest()
    with session.transaction() as connection:
        existing = connection.execute(
            "SELECT payload_sha256, result_id FROM idempotency_records WHERE project_id = ? AND idempotency_key = ?",
            (session.project_id, idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing[0] != payload_hash:
                raise ValueError("idempotency_conflict")
            saved = json.loads(report.get("result_json") or "{}")
            return saved
        if report.get("status") == "applied":
            if report.get("payload_sha256") != payload_hash:
                raise ValueError("idempotency_conflict")
            saved = json.loads(report.get("result_json") or "{}")
            if saved:
                connection.execute(
                    "INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)",
                    (session.project_id, idempotency_key, payload_hash, import_id),
                )
                return saved
        order = int(connection.execute("SELECT COALESCE(MAX(display_order), 0) + 1 FROM chapters WHERE project_id = ?", (session.project_id,)).fetchone()[0])
        chapter_ids: list[str] = []
        for ordinal in ordinals:
            chunk = chunks[ordinal - 1]
            chapter_id = f"chapter-{uuid.uuid4()}"
            revision_id = f"revision-{uuid.uuid4()}"
            connection.execute(
                "INSERT INTO chapters (id, project_id, display_order, title, pov, status, current_revision_id) VALUES (?, ?, ?, ?, '', 'draft', ?)",
                (chapter_id, session.project_id, order, str(chunk.get("title") or f"Chapter {ordinal}"), revision_id),
            )
            connection.execute(
                "INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256, source_sha256) VALUES (?, ?, ?, ?, ?, ?)",
                (revision_id, session.project_id, chapter_id, str(chunk.get("body") or ""), str(chunk.get("source_sha256") or ""), row[0]),
            )
            chapter_ids.append(chapter_id)
            order += 1
        issues = list(preview.get("issues") or [])
        result = {
            "import_id": import_id,
            "chapter_ids": chapter_ids,
            "imported_chapters": len(chapter_ids),
            "issues": issues,
            "migration_report": {"source_sha256": row[0], "imported_chapters": len(chapter_ids), "issues": issues},
        }
        report["status"] = "applied"
        report["payload_sha256"] = payload_hash
        report["result_json"] = json_dumps(result)
        connection.execute("UPDATE legacy_imports SET report_json = ? WHERE import_id = ? AND project_id = ?", (json_dumps(report), import_id, session.project_id))
        session.bump_revision(connection)
        connection.execute(
            "INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)",
            (session.project_id, idempotency_key, payload_hash, import_id),
        )
        return result
