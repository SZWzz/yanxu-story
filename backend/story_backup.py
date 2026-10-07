"""Checksum-verified StoryIDE ZIP backup and controlled new-directory restore."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zipfile
from typing import Any

from .agent_store import AGENT_SCHEMA_VERSION, AgentStore
from .agent_memory import AgentMemoryStore
from .document_store import DocumentStore
from .provider_credentials import secret_file_paths
from .story_state import SCHEMA_NAME, SCHEMA_VERSION, StoryStateError, StoryStateStore


class BackupError(ValueError):
    pass


# Installation-wide rows are stored under this scope id instead of a project id by
# ``ai._GLOBAL_SCOPE_ID`` (model settings) and ``story_rag.RAG_GLOBAL_SCOPE_ID``. They
# carry provider names and retrieval tuning, never a key or manuscript text, and a
# restored project that forgot them comes back configured differently than it was.
_GLOBAL_SCOPE_ID = "__global__"


def _scoped_query(table: str, column: str = "project_id") -> tuple[str, str]:
    quoted = '"' + table.replace('"', '""') + '"'
    return quoted, f"DELETE FROM {quoted} WHERE {column} IS NOT NULL AND {column} NOT IN (?, ?)"


def _scope_snapshot(database: Path, project_id: str) -> None:
    """Cut every other project out of the SQLite snapshot.

    One vault directory holds one database shared by all of its projects, so a byte
    copy of it is a copy of every manuscript in the installation. A project backup is
    handed around as *that project's* data, so anything else it carries is a leak, and
    restoring it into a new directory would republish those rows.

    What is proven is that no other project's *rows* survive
    (``tests/test_backup_restore_gates.py``), and since the VACUUM below, that no
    other project's *bytes* survive either: the archive is handed around as this one
    project's data, so a deleted row that can still be read out of the file is a leak.
    """

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        ]
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            columns = {str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}
            if "project_id" in columns:
                quoted, statement = _scoped_query(table)
                connection.execute(statement, (project_id, _GLOBAL_SCOPE_ID))
            elif table == "projects":
                connection.execute("DELETE FROM \"projects\" WHERE id NOT IN (?, ?)", (project_id, _GLOBAL_SCOPE_ID))
        connection.commit()
        # DELETE 只把页标成 free page，字节还在文件里：实测一条别的项目的事实
        # （"乙的秘密"）能从打包出来的 story.sqlite3 里原样读到 —— 而这个项目包是被
        # 当成"这一个项目的数据"递来递去的，删掉的行还能被读出来就等于没删。
        # VACUUM 重建文件，free page 随之消失；它不许在事务里跑，所以放在 commit 之后。
        connection.execute("VACUUM")
    finally:
        connection.close()


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _delivery_archive_member(artifact_id: str, suffix: str) -> str:
    key = hashlib.sha256(str(artifact_id).encode("utf-8")).hexdigest()
    return f"delivery-artifacts/{key}{suffix}"


def _safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    return not (
        path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or "\\" in name
    )


def _safe_filename_component(name: str) -> bool:
    """A single filename that can be joined safely on both POSIX and Windows."""

    if (
        not name
        or any(ord(character) < 32 for character in name)
        or any(character in name for character in '<>:"/\\|?*')
        or name.endswith((" ", "."))
    ):
        return False
    if not _safe_member(name) or PurePosixPath(name).name != name:
        return False
    device_stem = name.split(".", 1)[0].upper()
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"COM{index}" for index in range(1, 10))
    reserved.update(f"LPT{index}" for index in range(1, 10))
    return device_stem not in reserved


_CORE_COUNTED_TABLES = (
    "chapters",
    "chapter_revisions",
    "entities",
    "facts",
    "relationships",
    "threads",
    "proposals",
)

# 懒建表也一律要对账：清单缺一条，恢复时就等于"这张表丢了也没人看"。
_OPTIONAL_COUNTED_TABLES = (
    "project_relation_types",
    "story_entity_profiles",
    "story_world_profiles",
    "story_world_rule_profiles",
    "story_world_rule_owners",
    "story_organization_profiles",
    "story_faction_profiles",
    "story_place_profiles",
    "story_term_profiles",
    "story_object_profiles",
    "story_audits",
    "story_findings",
    "story_waivers",
    "story_proposal_meta",
    "story_jobs",
    "story_job_events",
    "card_sets",
    "story_cards",
    "narrative_runs",
    "draft_candidates",
    "setting_candidates",
    "delivery_artifacts",
    "agent_v2_sessions",
    "agent_v2_turns",
    "agent_v2_events",
    "agent_v2_event_state",
    "agent_v2_event_snapshots",
    "agent_v2_context_compressions",
    "agent_v2_context_checkpoints",
    "agent_v2_attempts",
    "agent_v2_interactions",
    "agent_v2_operations",
    "agent_v2_checkpoints",
    "agent_v2_history_envelopes",
    "agent_v2_task_batch_controls",
    "agent_v2_task_batch_items",
    "agent_v2_task_batches",
    "agent_v2_task_decisions",
    "agent_v2_task_summaries",
    "agent_v2_task_sessions",
    "agent_v2_task_items",
    "agent_v2_tasks",
    "agent_profiles",
    "agent_memory_items",
    "agent_memory_chunks",
    "agent_memory_events",
    "agent_v2_artifacts",
    "story_model_settings",
    # Document identity and its operation journal: without these two a restore
    # would verify every table except the ones that decide which file is which
    # document, so a lost identity row would pass as a healthy backup.
    "documents",
    "document_operations",
    # K01 数出来的漏账：提交历史整份在 story.sqlite3 里，却从没进过对账清单，
    # 于是"一次恢复少了若干 commit"读起来像健康备份。
    "story_commits",
    # K02 §4.1 的导航层级：投影也是项目数据，丢了目录与引用同样是数据丢失。
    "story_catalogs",
    "story_catalog_members",
    # AM04 的作者偏好：重点、标签与列表显示字段。作者亲手排的重点和写的标签
    # 不在正典里，也没有任何别的路径替它们对账 —— 不登记就等于“作者的重点静默清空”。
    "story_material_preferences",
    "story_material_preference_order",
    "story_material_tags",
    # AM10 的作者类型目录与绑定：类型名与“哪条属于哪个自定义类型”都是作者数据。
    "story_material_types",
    "story_material_bindings",
    # AM11 的扩展字段：定义、选项、条目绑定与值 —— 作者亲手填的东西也在清单里。
    "story_material_fields",
    "story_material_options",
    "story_material_field_bindings",
    "story_material_values",
    # AM18 的作者模板：只引用字段定义，不复制值，但它同样是作者数据。
    "story_material_templates",
    # AM20 的操作回执：恢复时“未终态先核对”也要看得见账本，所以进对账清单。
    "story_material_operations",
    # K03 §4.2 的故事位置与关系阶段：丢了它们，多阶段关系会退回"一条当前值"，
    # 也就是把作者写下的结盟→决裂→再结盟压平。
    "story_positions",
    "story_position_edges",
    "relationship_episodes",
    "story_events",
    "story_thread_nodes",
    # K04 §4.3 的认知与披露：丢了它们，恢复完"人物知道什么"会整体退回"没人知道"，
    # 而这正是 POV 生成最要命的一类静默失真。
    "story_cognitions",
    "story_disclosures",
    # DEC-007 的 POV 名单：丢了它，恢复完"这条只给谁看"会整体退回"没人被点过名"，
    # 而那一格在 POV 生成里读起来就是"作者还没写许可"，不是"许可被丢了"。
    "story_visibility_grants",
    # V08 形象图：挂靠关系本身就是作者写的正典（哪个槽挂着哪张图）。
    "story_assets",
    # 规则条目的可恢复删除（作者 2026-10-03 裁定"保留跨保存剪切恢复"）：这张表就是
    # "被剪下的条目还能不能粘回来"的全部依据 —— 恢复少了一行，就等于把作者的可恢复性
    # 静默降级成"永久删除"，而清单上看不出来。
    "story_entry_tombstones",
    # 蓝图四表是作者的长期规划：草稿、提案、不可变采用历史与幂等账本。它们不是缓存、
    # 不是派生投影，也不在正典里，所以恢复时没有任何别的路径替它们对账 —— 不登记就等于
    # "作者整本规划丢了也没人知道"。（B03 登记；B05 负责往返/删除/恢复判据。）
    "story_blueprint_heads",
    "story_blueprint_revisions",
    "story_blueprint_drafts",
    "story_blueprint_operations",
)


def counted_table_names() -> tuple[str, ...]:
    """One source of truth for what a manifest claims to have counted.

    ``_counts`` reads this list, and `tests/test_story_navigation.py` checks every
    project-scoped table against it, so a new table cannot be added on one side only.
    """

    return _CORE_COUNTED_TABLES + _OPTIONAL_COUNTED_TABLES


# 不进对账清单的 project-scoped 表必须写明理由（作者 2026-09-25 第 7 条）。
# 空理由或没登记过的缺口都会让那条守卫红。
BACKUP_EXCLUSIONS = {
    # 派生缓存：内容随时可以从 Markdown 正文与嵌入服务重建，按行数对账会把
    # "缓存尚未重建"误判成正文丢失；正文与文档身份另有对账条目。
    "story_rag_chunks": "派生的检索分块与嵌入缓存，可从正文重建；行数对账量的是缓存而非正典",
    # SV02 的四张普通派生表：heads 是重建指针与身份，documents/vectors/tokens 是按
    # generation 重建的切片与向量。恢复时索引一律先 missing/dirty，由作者显式刷新重建，
    # 索引正文也不参与正典行数对账（SV08 补往返/删除/恢复判据）。
    "story_rag_index_heads": "派生索引指针与向量空间身份，可经作者显式刷新重建",
    "story_rag_index_documents": "派生索引的单文件版本台账，可从 Markdown 正文重建",
    "story_rag_index_vectors": "派生索引的切片与 float32 向量，可由模型重建",
    "story_rag_index_tokens": "派生索引的本地共同词元投影，可由同一 cjk_tokens 回调重建",
    # 以 __global__ 作用域共享的配置行：同一份全局行会被每个项目各数一次，
    # 别的项目改了配置就会让本项目的恢复对账凭空多出/少掉差异。
    "story_rag_settings": "按 __global__ 共享的检索配置，逐项目行数不对应本项目正典",
    "story_embedding_settings": "按 __global__ 共享的嵌入配置，同上",
    "story_reranker_settings": "按 __global__ 共享的重排配置，同上",
    "story_agentic_rag_settings": "按 __global__ 受控检索编排配置，同上",
    # 幂等账本记的是"这笔请求别重放"，恢复路径会按 job lease/attempt 状态重建；
    # 把它当正典对账，等于允许一次恢复去为一个已结束请求的重放结果负责。
    "story_review_idempotency": "评审侧重放防护账本，恢复后由 lease/attempt 状态重新建立",
    "story_job_idempotency": "作业侧重放防护账本，恢复时租约本就按 story_jobs 一起重置",
}


def _counts(store: StoryStateStore) -> dict[str, int]:
    names = _CORE_COUNTED_TABLES
    optional_names = _OPTIONAL_COUNTED_TABLES
    with store._connect() as connection:
        def count_project_rows(table: str) -> int:
            quoted_table = '"' + table.replace('"', '""') + '"'
            columns = {
                row[1]
                for row in connection.execute(
                    f"PRAGMA table_info({quoted_table})"
                ).fetchall()
            }
            if "project_id" in columns:
                # The same predicate ``_scope_snapshot`` cuts with, so the numbers in
                # the manifest describe the archive rather than the live vault.
                query = f"SELECT COUNT(*) FROM {quoted_table} WHERE project_id IN (?, ?)"
                return int(connection.execute(query, (store.project_id, _GLOBAL_SCOPE_ID)).fetchone()[0])
            return 0

        counts = {
            name: count_project_rows(name)
            for name in names
        }
        for name in optional_names:
            if StoryStateStore._table_exists(connection, name):
                counts[name] = count_project_rows(name)
        return counts


def create_story_backup(
    store: StoryStateStore,
    notes_root: str | Path,
    destination: str | Path,
) -> Path:
    destination = Path(destination).expanduser().resolve()
    notes_root = Path(notes_root).expanduser().resolve()
    # Everything the notes tree holds is archived as writing, which is the right guess
    # for a chapter and the wrong one for a key file. Refusing is the only answer that
    # cannot quietly lose author data.
    leaked = [path for path in secret_file_paths() if path.is_file() and notes_root in path.resolve().parents]
    if leaked:
        raise BackupError(
            "provider credentials must live outside the vault: "
            + ", ".join(str(path) for path in leaked)
            + " would be archived as writing; move it out or point"
            " STORYIDE_PROVIDER_CONFIG_FILE / OPENCODE_AUTH_FILE outside it"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination == store.db_path.resolve():
        raise BackupError("backup destination must differ from the source database")
    with tempfile.TemporaryDirectory(prefix="storyide-backup-") as temporary:
        temporary_path = Path(temporary)
        database = temporary_path / "story.sqlite3"
        try:
            # Task rows are durable Agent project state. Initialize the additive
            # Agent schema before taking a snapshot so its tables and schema
            # version are represented by the same database image.
            AgentStore(store)
            # Initialize the project Agent memory schema before taking the
            # SQLite snapshot so counts, rows, and the working Markdown file
            # describe the same point in time.
            memory = AgentMemoryStore(store)
            # Same for document identity: a backup should always say how many
            # documents it covers, including when that answer is zero.
            DocumentStore(store)
            store.backup_to(database)
            _scope_snapshot(database, store.project_id)
        except StoryStateError as exc:
            raise BackupError(str(exc)) from exc
        files: dict[str, dict[str, Any]] = {
            "story.sqlite3": {"sha256": _digest(database), "size": database.stat().st_size}
        }
        delivery_files: dict[str, dict[str, str]] = {}
        delivery_payloads: dict[str, bytes] = {}
        connection = sqlite3.connect(database)
        try:
            if StoryStateStore._table_exists(connection, "delivery_artifacts"):
                delivery_rows = connection.execute(
                    "SELECT id, format, artifact_path FROM delivery_artifacts WHERE project_id = ? ORDER BY id",
                    (store.project_id,),
                ).fetchall()
            else:
                delivery_rows = []
        finally:
            connection.close()
        delivery_root = (store.vault_root / ".storyide" / "deliveries" / store.project_id).resolve()
        delivery_filenames: set[str] = set()
        for artifact_id, artifact_format, artifact_path in delivery_rows:
            path = Path(str(artifact_path or "")).expanduser()
            resolved = path.resolve()
            if not resolved.is_file():
                raise BackupError(f"delivery artifact file is missing: {artifact_id}")
            if resolved == destination:
                raise BackupError("backup destination must differ from a delivery artifact")
            if resolved.parent != delivery_root:
                raise BackupError(
                    f"delivery artifact path is not a direct child of this project's delivery directory: {artifact_id}"
                )
            expected_suffix = {"markdown": ".md", "html": ".html"}.get(str(artifact_format))
            suffix = resolved.suffix.lower()
            if expected_suffix is None or suffix != expected_suffix:
                raise BackupError(f"delivery artifact format does not match its file: {artifact_id}")
            filename = resolved.name
            if not _safe_filename_component(filename):
                raise BackupError(f"delivery artifact has an unsafe filename: {artifact_id}")
            if filename in delivery_filenames:
                raise BackupError(f"delivery artifact filenames are not unique: {artifact_id}")
            delivery_filenames.add(filename)
            member = _delivery_archive_member(str(artifact_id), suffix)
            payload = resolved.read_bytes()
            delivery_files[str(artifact_id)] = {"member": member, "filename": filename}
            delivery_payloads[member] = payload
            files[member] = {
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size": len(payload),
            }
        document_paths: list[tuple[Path, str]] = []
        if notes_root.exists():
            for path in sorted(notes_root.rglob("*")):
                if not path.is_file() or any(part.startswith(".") for part in path.relative_to(notes_root).parts):
                    continue
                if path.resolve() == destination:
                    continue
                relative = path.relative_to(notes_root).as_posix()
                member = f"documents/{relative}"
                document_paths.append((path, member))
                files[member] = {"sha256": _digest(path), "size": path.stat().st_size}
        memory_path = memory.working_path
        memory_member = "agent-memory/working.md"
        if memory_path.exists() and memory_path.is_file():
            files[memory_member] = {
                "sha256": _digest(memory_path),
                "size": memory_path.stat().st_size,
            }
        counts = _counts(store)
        manifest = {
            "format": "storyide-backup",
            "schema_name": SCHEMA_NAME,
            "schema_version": SCHEMA_VERSION,
            "agent_schema_version": AgentStore.get_agent_schema_version(store),
            "project_id": store.project_id,
            "files": files,
            # Only database-referenced, project-local exports are included; the rest of
            # the engine directory remains private runtime state and is not archived.
            "delivery_files": delivery_files,
            "counts": counts,
            # Which tables this backup claims to have counted. Without it, "the manifest
            # says nothing about that table" means either "an older program could not
            # have known it" or "someone deleted the line", and the restore gate has to
            # refuse both to be safe — which refuses every good T15-era backup too.
            "counted_tables": sorted(counts),
        }
        temporary_zip = temporary_path / "backup.zip"
        with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True))
            archive.write(database, "story.sqlite3")
            for path, member in document_paths:
                archive.write(path, member)
            for member, payload in delivery_payloads.items():
                archive.writestr(member, payload)
            if memory_member in files:
                archive.write(memory_path, memory_member)
        shutil.copyfile(temporary_zip, destination)
    return destination


def _counts_match(expected: Any, actual: dict[str, int], counted: Any = None) -> bool:
    """Compare a restore against the manifest it came from.

    Every table the manifest reports has to match exactly; that is the loss check.
    A table it does not report was filled in by newer code than the backup ran, and a
    manifest cannot be blamed for not knowing about it — refusing instead would make
    every backup taken between two schema additions unrestorable, which is worse than
    the blind spot. What the blind spot is *not* allowed to become is a torn manifest:
    ``counted_tables`` records which tables a backup claims to have counted, so deleting
    a line out of ``counts`` without also deleting the claim is refused. That claim is
    absent from pre-T19 manifests, which is exactly what identifies them as older.
    """
    if not isinstance(expected, dict):
        return False
    if isinstance(counted, list) and (set(counted) != set(expected) or any(name not in actual for name in counted)):
        return False
    return all(actual.get(name) == value for name, value in expected.items())




def restore_story_backup(
    artifact: str | Path,
    new_directory: str | Path,
    *,
    project_id: str,
) -> dict[str, Any]:
    source = Path(artifact).expanduser().resolve()
    target = Path(new_directory).expanduser().resolve()
    if not source.is_file():
        raise BackupError("backup file not found")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError("restore target must be new or empty")
    staging_parent = target.parent
    staging_parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.restore-", dir=staging_parent))
    published = False
    try:
        try:
            with zipfile.ZipFile(source, "r") as archive:
                names = set(archive.namelist())
                if "manifest.json" not in names or "story.sqlite3" not in names:
                    raise BackupError("backup is missing required members")
                if any(not _safe_member(name) for name in names):
                    raise BackupError("backup contains unsafe member")
                manifest = json.loads(archive.read("manifest.json"))
                backup_schema_version = int(manifest.get("schema_version", -1))
                try:
                    backup_agent_schema_version = int(manifest.get("agent_schema_version", 1))
                except (TypeError, ValueError) as exc:
                    raise BackupError("unsupported backup Agent schema") from exc
                if (
                    manifest.get("format") != "storyide-backup"
                    or manifest.get("schema_name") != SCHEMA_NAME
                    or backup_schema_version < 1
                    or backup_schema_version > SCHEMA_VERSION
                    or backup_agent_schema_version < 1
                    or backup_agent_schema_version > AGENT_SCHEMA_VERSION
                    or str(manifest.get("project_id")) != str(project_id)
                ):
                    raise BackupError("unsupported backup identity or schema")
                expected_files = manifest.get("files")
                if not isinstance(expected_files, dict) or set(expected_files) != names - {"manifest.json"}:
                    raise BackupError("backup manifest does not match members")
                has_delivery_file_map = "delivery_files" in manifest
                delivery_files = manifest.get("delivery_files", {})
                if not isinstance(delivery_files, dict):
                    raise BackupError("backup delivery file map is invalid")
                validated_delivery_files: dict[str, dict[str, str]] = {}
                delivery_filenames: set[str] = set()
                delivery_file_members: set[str] = set()
                for artifact_id, entry in delivery_files.items():
                    if not isinstance(entry, dict):
                        raise BackupError("backup delivery file entry is invalid")
                    member = str(entry.get("member") or "")
                    filename = str(entry.get("filename") or "")
                    if (
                        member not in expected_files
                        or not member.startswith("delivery-artifacts/")
                        or not _safe_member(member)
                        or not _safe_filename_component(filename)
                        or not str(artifact_id).strip()
                        or filename in delivery_filenames
                        or member in delivery_file_members
                    ):
                        raise BackupError("backup delivery file map does not match members")
                    validated_delivery_files[str(artifact_id)] = {"member": member, "filename": filename}
                    delivery_filenames.add(filename)
                    delivery_file_members.add(member)
                if has_delivery_file_map:
                    delivery_members = {name for name in names if name.startswith("delivery-artifacts/")}
                    if delivery_members != {entry["member"] for entry in validated_delivery_files.values()}:
                        raise BackupError("backup delivery file map does not match members")
                elif any(name.startswith("delivery-artifacts/") for name in names):
                    raise BackupError("backup delivery file map is missing")
                for member in sorted(names - {"manifest.json"}):
                    info = expected_files.get(member) or {}
                    output = staging / member
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as input_stream, output.open("wb") as output_stream:
                        shutil.copyfileobj(input_stream, output_stream)
                    if int(info.get("size", -1)) != output.stat().st_size or info.get("sha256") != _digest(output):
                        raise BackupError(f"backup checksum mismatch: {member}")
        except BackupError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
            raise BackupError(f"restore failed: {exc}") from exc

        restored_root = staging / "published"
        restored_root.mkdir()
        (restored_root / ".storyide").mkdir()
        shutil.copy2(staging / "story.sqlite3", restored_root / ".storyide" / "story.sqlite3")
        for document in sorted((staging / "documents").rglob("*")) if (staging / "documents").exists() else []:
            if document.is_file():
                relative = document.relative_to(staging / "documents")
                output = restored_root / relative
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(document, output)
        if has_delivery_file_map:
            restored_database = restored_root / ".storyide" / "story.sqlite3"
            connection = sqlite3.connect(restored_database)
            try:
                has_delivery_table = StoryStateStore._table_exists(connection, "delivery_artifacts")
                if not has_delivery_table and validated_delivery_files:
                    raise BackupError("restored database is missing delivery artifact records")
                restored_formats: dict[str, str] = {}
                if has_delivery_table:
                    rows = connection.execute(
                        "SELECT id, format FROM delivery_artifacts WHERE project_id = ?",
                        (project_id,),
                    ).fetchall()
                    restored_formats = {str(row[0]): str(row[1]) for row in rows}
                    if set(restored_formats) != set(validated_delivery_files):
                        raise BackupError("backup delivery file map does not match restored records")
                if validated_delivery_files:
                    delivery_directory = restored_root / ".storyide" / "deliveries" / project_id
                    delivery_directory.mkdir(parents=True, exist_ok=True)
                for artifact_id, entry in validated_delivery_files.items():
                    expected_suffix = {"markdown": ".md", "html": ".html"}.get(restored_formats[artifact_id])
                    if expected_suffix is None or Path(entry["filename"]).suffix.lower() != expected_suffix:
                        raise BackupError("backup delivery filename does not match restored format")
                    source = staging / entry["member"]
                    delivery_directory = restored_root / ".storyide" / "deliveries" / project_id
                    output = delivery_directory / entry["filename"]
                    shutil.copy2(source, output)
                    updated = connection.execute(
                        "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ? AND project_id = ?",
                        (str(target / ".storyide" / "deliveries" / project_id / entry["filename"]), artifact_id, project_id),
                    )
                    if int(updated.rowcount or 0) != 1:
                        raise BackupError(f"restored delivery artifact record is missing: {artifact_id}")
                connection.commit()
            finally:
                connection.close()
        restored_store = StoryStateStore(restored_root, project_id=project_id)
        # The restored project is opened by the current code, which owns the
        # document tables; creating them here is what makes an older backup (whose
        # manifest predates them) restore into a usable project instead of a
        # half-migrated one.
        DocumentStore(restored_store)
        if restored_store.get_project()["id"] != project_id:
            raise BackupError("restored project identity mismatch")
        stored_agent_schema_version = AgentStore.get_agent_schema_version(restored_store)
        if stored_agent_schema_version != backup_agent_schema_version:
            raise BackupError("backup Agent schema metadata does not match its database")
        AgentStore(restored_store)
        if (staging / "agent-memory" / "working.md").exists():
            restored_memory = AgentMemoryStore(restored_store)
            restored_memory.working_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / "agent-memory" / "working.md", restored_memory.working_path)
        actual_counts = _counts(restored_store)
        if not _counts_match(manifest.get("counts"), actual_counts, manifest.get("counted_tables")):
            raise BackupError("restored state counts do not match manifest")
        # A copied worker lease cannot be trusted after restore. Keep the job
        # record but require explicit recovery rather than resending a model
        # request automatically.
        with restored_store._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'story_jobs'"
            ).fetchone():
                connection.execute(
                    """
                    UPDATE story_jobs SET status = 'outcome_unknown', lease_token = NULL,
                        lease_expires_at = NULL, worker_id = NULL,
                        error_json = ?, updated_at = datetime('now')
                    WHERE status IN ('queued', 'running') AND project_id = ?
                    """,
                    (json.dumps({"code": "recovery_required"}, ensure_ascii=False), project_id),
                )
            # Same reasoning for an Agent run, and the same hole if it is skipped:
            # ``recover_incomplete_turns`` only converges runs whose lease already
            # expired, so a backup taken mid-run would restore as a turn that reads as
            # live forever, and a session with a live turn cannot be archived.
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_attempts'"
            ).fetchone():
                running = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT id FROM agent_v2_attempts WHERE project_id = ? AND status = 'running'",
                        (project_id,),
                    ).fetchall()
                ]
                for attempt_id in running:
                    connection.execute(
                        """
                        UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = ?, updated_at = datetime('now')
                        WHERE attempt_id = ? AND status IN ('planned', 'running')
                        """,
                        (
                            json.dumps(
                                {"code": "recovery_required", "message": "副作用结果未知，请先核对工作区。"},
                                ensure_ascii=False,
                            ),
                            attempt_id,
                        ),
                    )
                    connection.execute(
                        """
                        UPDATE agent_v2_attempts SET status = 'outcome_unknown', error_code = 'recovery_required',
                            error_message = ?, completed_at = datetime('now'), lease_token = NULL,
                            lease_expires_at = NULL, version = version + 1
                        WHERE id = ? AND status = 'running'
                        """,
                        ("备份恢复不信任复制来的运行租约，请重新发起。", attempt_id),
                    )
                # Every attempt that looked live is now ``outcome_unknown``, so a turn
                # still reading ``running`` has no owner left by definition.
                connection.execute(
                    """
                    UPDATE agent_v2_turns SET status = 'outcome_unknown', error_code = 'recovery_required',
                        error_message = ?, pending_json = '', version = version + 1, updated_at = datetime('now')
                    WHERE project_id = ? AND status = 'running'
                    """,
                    ("备份恢复不信任复制来的运行租约，请重新发起。", project_id),
                )
        if target.exists():
            target.rmdir()
        restored_root.replace(target)
        published = True
        # `published` is the commit point. Clean up the extracted archive afterwards;
        # a cleanup failure must not report a failed restore after the target is live.
        shutil.rmtree(staging, ignore_errors=True)
        return {
            "project_id": project_id,
            "schema_version": SCHEMA_VERSION,
            "target_path": str(target),
            "counts": actual_counts,
        }
    finally:
        if not published:
            shutil.rmtree(staging, ignore_errors=True)
