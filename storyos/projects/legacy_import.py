"""Safe, idempotent importer for the existing StoryOS Lite file format."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any
import uuid

from storyos_legacy import project_store as legacy_store
from storyos_legacy import story_index as legacy_index

from ..storage.db import ProjectSession, json_dumps, open_project


class MigrationError(RuntimeError):
    """Raised when a legacy project cannot be imported safely."""


@dataclass(frozen=True)
class MigrationReport:
    schema_version: int
    status: str
    import_id: str
    source_project_sha256: str
    imported_chapters: int
    created_objects: dict[str, int]
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _file_digest(root: Path) -> str:
    digest = hashlib.sha256()
    allowed_dirs = {"canon", "chapters", "contracts", "candidates", "audits", "snapshots", "summaries"}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        if relative.parts and relative.parts[0] not in allowed_dirs and relative.name != "project.json":
            continue
        digest.update(str(relative).replace("\\", "/").encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _assert_source(root: Path) -> None:
    if not (root / "project.json").is_file():
        raise MigrationError(f"legacy project.json not found: {root}")
    if root.is_symlink():
        raise MigrationError("legacy project root cannot be a symlink")


def _legacy_source(kind: str, chapter_id: str, source_ref: str = "") -> str:
    return json_dumps({"kind": kind, "chapter_id": chapter_id, "source_ref": source_ref})


def _write_report(target: Path, report: MigrationReport) -> None:
    (target / "migration-report.json").write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _existing_import(session: ProjectSession, source_hash: str) -> MigrationReport | None:
    connection = session.connect()
    try:
        row = connection.execute(
            "SELECT report_json FROM legacy_imports WHERE project_id = ? AND source_sha256 = ?",
            (session.project_id, source_hash),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    return MigrationReport(**json.loads(row[0]))


def import_legacy(source: str | Path, destination: str | Path) -> MigrationReport:
    """Import one Lite project into a fresh V1 directory.

    The source is read-only.  The destination is populated transactionally in
    SQLite; a report is written only after the transaction succeeds.
    """

    source_root = Path(source).expanduser().resolve()
    destination_root = Path(destination).expanduser().resolve()
    _assert_source(source_root)
    source_hash = _file_digest(source_root)
    if destination_root.exists() and destination_root.is_symlink():
        raise MigrationError("destination cannot be a symlink")

    destination_root.mkdir(parents=True, exist_ok=True)
    session = open_project(destination_root, title=legacy_store.open_project(source_root).get("title", "未命名小说"))
    existing = _existing_import(session, source_hash)
    if existing is not None:
        _write_report(destination_root, existing)
        return existing

    created = {"chapters": 0, "revisions": 0, "contracts": 0, "entities": 0, "facts": 0, "relations": 0, "knowledge": 0}
    issues: list[str] = []
    import_id = f"import-{uuid.uuid4()}"
    project = legacy_store.open_project(source_root)

    try:
        with session.transaction() as connection:
            chapters = legacy_store.list_chapters(source_root)
            for order, chapter_meta in enumerate(chapters, start=1):
                chapter_id = f"chapter-{uuid.uuid4()}"
                legacy_id = chapter_meta["id"]
                chapter = legacy_store.read_chapter(source_root, legacy_id)
                connection.execute(
                    "INSERT INTO chapters (id, project_id, legacy_id, display_order, title, pov, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (chapter_id, session.project_id, legacy_id, order, chapter["title"], chapter["pov"], chapter["status"]),
                )
                created["chapters"] += 1
                body = chapter["body"].replace("\r\n", "\n").replace("\r", "\n")
                body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
                revision_id = f"revision-{uuid.uuid4()}"
                connection.execute(
                    "INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256, source_sha256) VALUES (?, ?, ?, ?, ?, ?)",
                    (revision_id, session.project_id, chapter_id, body, body_hash, hashlib.sha256(chapter["body"].encode("utf-8")).hexdigest()),
                )
                connection.execute("UPDATE chapters SET current_revision_id = ? WHERE id = ?", (revision_id, chapter_id))
                created["revisions"] += 1
                contract_path = source_root / "contracts" / f"ct-{legacy_id}.json"
                if contract_path.is_file() and not contract_path.is_symlink():
                    contract = json.loads(contract_path.read_text(encoding="utf-8"))
                    contract_hash = hashlib.sha256(json_dumps(contract).encode("utf-8")).hexdigest()
                    connection.execute(
                        "INSERT INTO contract_revisions (id, project_id, chapter_id, contract_json, contract_sha256) VALUES (?, ?, ?, ?, ?)",
                        (f"contract-{uuid.uuid4()}", session.project_id, chapter_id, json_dumps(contract), contract_hash),
                    )
                    created["contracts"] += 1

            legacy_entities = legacy_index.list_entities(source_root)
            entity_ids: dict[str, str] = {}
            for entity in legacy_entities:
                entity_id = f"entity-{uuid.uuid4()}"
                entity_ids[entity["name"]] = entity_id
                connection.execute(
                    "INSERT INTO entities (id, project_id, legacy_id, entity_type, name, definition, aliases_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (entity_id, session.project_id, entity.get("id"), entity.get("type", "unknown"), entity["name"], entity.get("definition", ""), json_dumps(entity.get("aliases", []))),
                )
                created["entities"] += 1

            for fact in legacy_index.list_facts(source_root):
                connection.execute(
                    "INSERT INTO facts (id, project_id, subject, predicate, object, valid_from, valid_to, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"fact-{uuid.uuid4()}", session.project_id, fact.get("subject", ""), fact.get("predicate", ""), fact.get("object", ""), str(fact.get("valid_from", "")), str(fact.get("valid_to", "")) if fact.get("valid_to") is not None else None, fact.get("status", "pending"), _legacy_source("legacy_fact", "", fact.get("source_ref", ""))),
                )
                created["facts"] += 1

            for relation in legacy_index.list_relations(source_root):
                from_id = entity_ids.get(relation.get("from"))
                to_id = entity_ids.get(relation.get("to"))
                if not from_id or not to_id:
                    issues.append(f"relation endpoint missing: {relation.get('from')} -> {relation.get('to')}")
                connection.execute(
                    "INSERT INTO relations (id, project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"relation-{uuid.uuid4()}", session.project_id, from_id, to_id, relation.get("type", "unknown"), str(relation.get("valid_from", "")), str(relation.get("valid_to", "")) if relation.get("valid_to") is not None else None, relation.get("status", "pending"), _legacy_source("legacy_relation", "", relation.get("source_ref", ""))),
                )
                created["relations"] += 1

            for knowledge in legacy_index.list_knowledge(source_root):
                for character in knowledge.get("known_by", []):
                    connection.execute(
                        "INSERT INTO knowledge_assertions (id, project_id, character_id, fact_id, state, learned_at, source_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (f"knowledge-{uuid.uuid4()}", session.project_id, character, knowledge.get("fact_id", ""), "known", str(knowledge.get("learned_at", "")), _legacy_source("legacy_knowledge", "", "")),
                    )
                    created["knowledge"] += 1

            session.bump_revision(connection)
            report = MigrationReport(1, "ready" if not issues else "incomplete", import_id, source_hash, created["chapters"], created, issues)
            connection.execute(
                "INSERT INTO legacy_imports (import_id, project_id, source_sha256, report_json) VALUES (?, ?, ?, ?)",
                (import_id, session.project_id, source_hash, json_dumps(report.to_dict())),
            )
    except Exception as exc:
        issues.append(str(exc))
        report = MigrationReport(1, "incomplete", import_id, source_hash, created["chapters"], created, issues)
        _write_report(destination_root, report)
        raise

    _write_report(destination_root, report)
    return report
