"""Read-only creative readiness and durable author-owned guidance controls.

The guide never creates/adopts a blueprint, material or chapter. Those domains'
existing operations and authorization remain the only write path.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Mapping

from .agent_blueprint_intent import without_blueprint_material
from .story_state_base import StoryRevisionError, StoryStateError, _now

GUIDE_SCHEMA = """
CREATE TABLE IF NOT EXISTS story_creation_guides (
    project_id TEXT NOT NULL,
    project_instance TEXT NOT NULL,
    session_id TEXT NOT NULL,
    schema_version INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'idle',
    skipped_json TEXT NOT NULL DEFAULT '[]',
    source_book_revision_id TEXT,
    target_chapter_id TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, project_instance, session_id)
);
CREATE TABLE IF NOT EXISTS story_creation_guide_operations (
    project_id TEXT NOT NULL,
    project_instance TEXT NOT NULL,
    session_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    PRIMARY KEY(project_id, project_instance, operation_id)
);
"""
GUIDE_TABLES = ("story_creation_guides", "story_creation_guide_operations")
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,160}$")
_ACTIONS = {"start", "pause", "resume", "dismiss", "skip_materials", "skip_blueprint", "use_current_blueprint", "select_chapter"}


def initialize_creation_guide_schema(connection: Any) -> None:
    connection.executescript(GUIDE_SCHEMA)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
    if "creation_guide_fresh" not in columns:
        connection.execute("ALTER TABLE projects ADD COLUMN creation_guide_fresh INTEGER NOT NULL DEFAULT 0")
    for table in ("chapters", "entities", "facts", "threads", "relationships", "proposals", "story_commits", "story_blueprint_drafts"):
        connection.execute(
            f'CREATE TRIGGER IF NOT EXISTS creation_used_{table} AFTER INSERT ON "{table}" '
            'BEGIN UPDATE projects SET creation_guide_fresh=0 WHERE id=NEW.project_id; END'
        )


def _conflict(code: str, message: str) -> StoryRevisionError:
    return StoryRevisionError(code, message, status=409)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _session(store: Any, session_id: str) -> dict[str, Any]:
    from .agent_database import read_agent_session_identity
    if not _ID.fullmatch(session_id) or not store.agent_db_path.is_file():
        raise StoryStateError("当前作品中没有此对话。")
    row = read_agent_session_identity(store.agent_db_path, store.project_id, session_id)
    if row is None:
        raise StoryStateError("当前作品中没有此对话。")
    return dict(row)


def _project(connection: Any, project_id: str) -> dict[str, Any]:
    row = connection.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise StoryStateError("请先创建或打开作品。")
    return dict(row)


def _control(connection: Any, project_id: str, instance: str, session_id: str) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM story_creation_guides WHERE project_id=? AND project_instance=? AND session_id=?",
        (project_id, instance, session_id),
    ).fetchone()
    if row is None:
        return {"version": 0, "status": "idle", "skipped": [], "source_book_revision_id": None, "target_chapter_id": None}
    if row["schema_version"] != 1:
        raise _conflict("guide_schema_unknown", "此引导记录版本暂不支持，原内容保持不变。")
    skipped = json.loads(row["skipped_json"])
    if row["status"] not in {"active", "paused", "dismissed"} or not isinstance(skipped, list):
        raise _conflict("guide_state_invalid", "引导记录无法确认，原内容保持不变。")
    return {key: row[key] for key in ("version", "status", "source_book_revision_id", "target_chapter_id")} | {"skipped": skipped}


def _manuscript(connection: Any, project_id: str, notes_root: Path) -> str:
    if connection.execute("SELECT 1 FROM chapters WHERE project_id=? AND status!='archived' LIMIT 1", (project_id,)).fetchone():
        return "present"
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'").fetchone():
        if connection.execute("SELECT 1 FROM documents WHERE project_id=? AND trashed_at IS NULL LIMIT 1", (project_id,)).fetchone():
            return "present"
    # A directory may contain unregistered old drafts. Never recursively scan a
    # novel just to show guidance, nor call a directory we haven't read "empty".
    try:
        for index, path in enumerate(notes_root.iterdir()):
            if index >= 64:
                return "unknown"
            if path.name.startswith(".") or path.name in {"plugins", "static"}:
                continue
            return "unknown"
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unknown"
    return "absent"


def read_creation_guide(store: Any, notes_root: Path, session_id: str | None = None) -> dict[str, Any]:
    session = _session(store, session_id) if session_id else None
    with store._connect() as connection:
        project = _project(connection, store.project_id)
        instance = str(project["onboarding_instance"])
        control = _control(connection, store.project_id, instance, session_id) if session_id else None
        manuscript = _manuscript(connection, store.project_id, notes_root)
        materials = any(connection.execute(f"SELECT 1 FROM {table} WHERE project_id=? LIMIT 1", (store.project_id,)).fetchone() is not None
                        for table in ("entities", "facts", "relationships", "threads"))
        draft = None
        if session_id:
            draft = connection.execute(
                "SELECT id, revision, base_adopted_revision_id FROM story_blueprint_drafts "
                "WHERE project_id=? AND scope_key='book' AND status='proposed' "
                "AND json_extract(source_json, '$.session_id')=? ORDER BY updated_at DESC, id DESC LIMIT 1",
                (store.project_id, session_id),
            ).fetchone()
    book = store.blueprint_service().current("book")
    skipped = control["skipped"] if control else []
    target_id = (control or {}).get("target_chapter_id") or (session or {}).get("chapter_id")
    target = store.get_chapter(target_id) if target_id else None
    chapter = None
    if target is not None and target.get("status") != "archived":
        current = store.blueprint_service().current(f"chapter:{target_id}")
        chapter_draft = None
        if session_id:
            with store._connect() as connection:
                chapter_draft = connection.execute(
                    "SELECT id FROM story_blueprint_drafts WHERE project_id=? AND scope_key=? AND status='proposed' "
                    "AND json_extract(source_json, '$.session_id')=? ORDER BY updated_at DESC,id DESC LIMIT 1",
                    (store.project_id, "chapter:" + target_id, session_id),
                ).fetchone()
        chapter = {"id": target_id, "adopted_revision_id": current["adopted_revision_id"],
                   "alignment": current["alignment"], "draft_id": chapter_draft["id"] if chapter_draft else None}
    elif target_id:
        target_id = None
    eligible = bool(project["creation_guide_fresh"]) and not project["is_implicit"] and manuscript == "absent" and not materials and book["alignment"] == "empty" and not draft
    source = (control or {}).get("source_book_revision_id")
    changed = bool(source and source != book["adopted_revision_id"])
    if book["alignment"] not in {"empty", "adopted"} or draft:
        phase = "blueprint_review"
    elif book["adopted_revision_id"] and book["alignment"] == "adopted":
        phase = "materials_discussion" if changed or (not materials and "materials" not in skipped) else (
            "ready_to_write" if chapter and chapter["alignment"] == "adopted" else "chapter_planning"
        )
    elif "blueprint" in skipped:
        phase = "ready_to_write"
    elif manuscript != "absent" or materials or (not project["creation_guide_fresh"] and (control or {}).get("status") != "active"):
        phase = "existing_work"
    else:
        phase = "exploring"
    facts = {"manuscript": manuscript, "materials": materials, "book_alignment": book["alignment"]}
    blueprint = {"scope_key": "book", "draft_id": draft["id"] if draft else None,
                 "draft_revision": draft["revision"] if draft else None,
                 "adopted_revision_id": book["adopted_revision_id"], "content_hash": book["content_hash"],
                 "source_changed": changed}
    return {"project_id": store.project_id, "instance": instance, "eligible": eligible, "phase": phase,
            "control": control, "facts": facts, "blueprint": blueprint, "chapter": chapter,
            "fingerprint": _digest([instance, facts, blueprint, chapter])}


def creation_guide_action(store: Any, notes_root: Path, data: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {"session_id", "action", "expected_version", "operation_id", "book_revision_id", "chapter_id"}
    if set(data) - allowed:
        raise StoryStateError("引导动作包含不支持的字段。")
    session_id = data.get("session_id")
    operation = data.get("operation_id")
    action = data.get("action")
    version = data.get("expected_version")
    if (not isinstance(session_id, str) or not isinstance(operation, str) or not _ID.fullmatch(operation)
            or not isinstance(action, str) or action not in _ACTIONS or type(version) is not int or version < 0):
        raise StoryStateError("引导动作或版本无效。")
    _session(store, session_id)
    fingerprint = _digest(dict(data))
    with store.transaction(immediate=True):
        with store._connect() as connection:
            project = _project(connection, store.project_id)
            instance = project["onboarding_instance"]
            control = _control(connection, store.project_id, instance, session_id)
            replay = connection.execute(
                "SELECT * FROM story_creation_guide_operations WHERE project_id=? AND project_instance=? AND operation_id=?",
                (store.project_id, instance, operation),
            ).fetchone()
            if replay:
                if replay["fingerprint"] != fingerprint or replay["session_id"] != session_id:
                    raise _conflict("guide_operation_conflict", "操作身份已用于另一请求。")
                return json.loads(replay["receipt_json"])
            if control["version"] != version:
                raise _conflict("guide_version_conflict", "引导已在其他窗口更新，请重新读取。")
            if control["status"] == "idle" and action not in {"start", "dismiss"}:
                raise _conflict("guide_not_started", "请先开始引导。")
            status = {"pause": "paused", "dismiss": "dismissed"}.get(action, "active")
            skipped = list(control["skipped"])
            source = control["source_book_revision_id"]
            target = control["target_chapter_id"]
            if action in {"skip_materials", "skip_blueprint"}:
                name = "materials" if action == "skip_materials" else "blueprint"
                skipped = sorted(set([*skipped, name]))
            if action in {"use_current_blueprint", "skip_materials"}:
                book = store.blueprint_service().current("book")
                if book["alignment"] != "adopted" or not data.get("book_revision_id") or data["book_revision_id"] != book["adopted_revision_id"]:
                    raise _conflict("guide_source_changed", "蓝图来源已变化，请核对当前采用版本。")
                source = book["adopted_revision_id"]
            if action == "select_chapter":
                target = data.get("chapter_id")
                if not isinstance(target, str) or not _ID.fullmatch(target):
                    raise StoryStateError("请选择本作品的目标章节。")
                chapter = store.get_chapter(target)
                if not chapter or chapter["status"] == "archived":
                    raise StoryStateError("请选择本作品的目标章节。")
            next_control = {"version": version + 1, "status": status, "skipped": skipped,
                            "source_book_revision_id": source, "target_chapter_id": target}
            connection.execute(
                "INSERT INTO story_creation_guides (project_id,project_instance,session_id,schema_version,version,status,skipped_json,source_book_revision_id,target_chapter_id,updated_at) "
                "VALUES (?,?,?,1,?,?,?,?,?,?) ON CONFLICT(project_id,project_instance,session_id) DO UPDATE SET "
                "version=excluded.version,status=excluded.status,skipped_json=excluded.skipped_json,"
                "source_book_revision_id=excluded.source_book_revision_id,target_chapter_id=excluded.target_chapter_id,updated_at=excluded.updated_at",
                (store.project_id, instance, session_id, version + 1, status, json.dumps(skipped), source, target, _now()),
            )
            receipt = {"project_id": store.project_id, "instance": instance, "operation_id": operation, "control": next_control}
            connection.execute(
                "INSERT INTO story_creation_guide_operations VALUES (?,?,?,?,?,?)",
                (store.project_id, instance, session_id, operation, fingerprint, json.dumps(receipt, ensure_ascii=False)),
            )
    return receipt

# These signals only offer read-only guidance. They never grant a mutation, an
# adoption, or a tool capability; the model still handles the author's meaning.
_START = re.compile(r"我(?:想|要|打算)写(?:一[本篇部个])?|想写一[本篇部个]|只有.{0,8}(?:想法|点子)|(?:故事|小说).{0,4}(?:想法|点子)|我有.{0,4}(?:想法|点子).{0,12}(?:主角|故事|小说)|新作品起步|梳理(?:新作品|全书蓝图)|带我.{0,8}开书|从零.{0,8}(?:小说|故事)")
_EXPLICIT = re.compile(r"新作品起步|梳理新作品|带我.{0,16}(?:梳理|起步|开书)|继续起步|恢复起步")
_DIRECT = re.compile(r"试写|直接写|先写(?:一段|正文)|不要.{0,12}(?:大纲|蓝图|引导|开书)|不.{0,5}开书|已有.{0,8}(?:正文|旧稿)")


def prepare_creation_snapshot(store: Any, notes_root: Path, session_id: str, *, prompt: str,
                              request_id: str, context: Mapping[str, Any]) -> dict[str, Any] | None:
    """Called once at submission; persisted with the turn for stable recovery."""
    if context.get("scope", "author") != "author" or context.get("workflow"):
        return None
    text = without_blueprint_material(prompt)[:8193]
    if _DIRECT.search(text):
        return None
    # Quoted statements are evidence, not the current author's start command.
    intent = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', "", text)
    explicit = bool(_EXPLICIT.search(intent))
    wants_start = explicit or bool(_START.search(intent))
    try:
        with store._connect() as connection:
            project = _project(connection, store.project_id)
            control = _control(connection, store.project_id, project["onboarding_instance"], session_id)
        if project["is_implicit"]:
            return None
        if control["status"] in {"paused", "dismissed"}:
            if not explicit:
                return None
            creation_guide_action(store, notes_root, {
                "session_id": session_id, "action": "resume", "expected_version": control["version"],
                "operation_id": "guide-resume:" + _digest([session_id, request_id]),
            })
            with store._connect() as connection:
                control = _control(connection, store.project_id, project["onboarding_instance"], session_id)
        if not wants_start and control["status"] != "active":
            return None
        facts = read_creation_guide(store, notes_root, session_id)
        if control["status"] == "idle":
            empty = (facts["facts"]["manuscript"] == "absent" and not facts["facts"]["materials"]
                     and facts["facts"]["book_alignment"] == "empty" and not facts["blueprint"]["draft_id"])
            if not facts["eligible"] and not explicit and not (wants_start and empty):
                return None
            try:
                creation_guide_action(store, notes_root, {
                    "session_id": session_id, "action": "start", "expected_version": 0,
                    "operation_id": "guide-start:" + _digest([session_id, request_id]),
                })
            except StoryRevisionError:
                # A concurrent explicit author control wins. Never override it.
                pass
            facts = read_creation_guide(store, notes_root, session_id)
        if facts["control"]["status"] != "active":
            return None
        if facts["blueprint"]["adopted_revision_id"] and facts["control"]["source_book_revision_id"] is None:
            creation_guide_action(store, notes_root, {
                "session_id": session_id, "action": "use_current_blueprint", "expected_version": facts["control"]["version"],
                "operation_id": "guide-source:" + _digest([session_id, request_id]),
                "book_revision_id": facts["blueprint"]["adopted_revision_id"],
            })
            facts = read_creation_guide(store, notes_root, session_id)
        chapter_id = str(context.get("chapter_id") or "")
        if chapter_id and chapter_id != facts["control"]["target_chapter_id"]:
            creation_guide_action(store, notes_root, {
                "session_id": session_id, "action": "select_chapter", "expected_version": facts["control"]["version"],
                "operation_id": "guide-target:" + _digest([session_id, request_id]), "chapter_id": chapter_id,
            })
            facts = read_creation_guide(store, notes_root, session_id)
        return facts
    except (StoryStateError, sqlite3.Error, OSError, ValueError):
        # Guidance availability must not turn an otherwise valid chat into an
        # engine failure, nor represent unreadable data as a fresh project.
        return None


def creation_guidance_instructions(snapshot: Mapping[str, Any]) -> str:
    guide = snapshot.get("_creation_guidance")
    if not isinstance(guide, Mapping) or guide.get("control", {}).get("status") != "active":
        return ""
    return (
        "\n新作品起步（宿主冻结的创作事实，只用于引导，不授予写入权限）："
        + json.dumps(dict(guide), ensure_ascii=False, separators=(",", ":"))
        + "\n默认顺序为聊清想法 → 全书蓝图草案 → 作者审阅采用 → 最小故事资料 → 首章蓝图 → 剧情图 → 作者确认 → 正文草稿。"
        "作者当前明确要求优先；只问会影响方向的关键问题，通常一个、最多两个，已有答案直接复用。"
        "先用 view_skill 加载 story-brainstorm，按情形读取 references/question-map.md 或 references/existing-story.md；"
        "作者要选项时读它的 references/option-bank.md，给 2–4 个带代价的具体方向并以“都不是，我自己说”收尾。"
        "聊清后可选原句「带到蓝图」。明确要生成时交 story-plan，只拟大纲就只改结构或章纲（长篇读 references/planning.md，短篇结构读 references/craft.md），"
        "新写、续写或整章重写交 story-plot 编排，作者点「确认走向并起草」后用 story-write。"
        "不强制全书细纲，日常闲聊不要运行起步流程。"
        "先给短蓝图骨架：前提、核心冲突、人物目标、粗结构与文风；姓名、结局和引用可待定。"
        "讨论不写入。作者明确拟定大纲或蓝图时才 read_blueprint 后 stage_blueprint_proposal。"
        "不能代替作者采用蓝图，auto/full也不例外；调用 stage_blueprint_proposal 后若返回 link，"
        "直接在正文用 Markdown 链接原样给出版本管理审阅入口，不把“方向可以/继续”冒认采用。"
        "采用后建议从选定版本列出开篇所需的最小资料清单，区分已有、待建、待定及来源。"
        "只列建议时零写入；只有作者明确选定建档范围才按既有授权创建/更新，复用已有ID，不凭同名合并。"
        "蓝图来源变化需先核对，已创建资料不随之自动改写；只报告真实成功项，失败/未知/部分成功分别说明。"
        "不自动建章、不自动写正文；作者发起首章规划后用实际章节ID，章纲采用不代表正文已完成。"
        "正文草稿仍供审阅，提交仍走既有预览与批准。作者要先试写、先建人物或跳过时立即尊重，不反复拦截。"
        "每轮交付说明必要的未定项和一个具体下一步，不重复教程；读取失败不能说成没有内容。"
        "需要等待作者回答时复用 ask_user_question；已回答的问题使用既有恢复协议继续，不重复询问。"
    )


def creation_guide_operation(store: Any, session_id: str, operation_id: str) -> dict[str, Any]:
    _session(store, session_id)
    if not _ID.fullmatch(operation_id):
        raise StoryStateError("操作身份无效。")
    with store._connect() as connection:
        project = _project(connection, store.project_id)
        _control(connection, store.project_id, project["onboarding_instance"], session_id)
        row = connection.execute(
            "SELECT receipt_json FROM story_creation_guide_operations "
            "WHERE project_id=? AND project_instance=? AND session_id=? AND operation_id=?",
            (store.project_id, project["onboarding_instance"], session_id, operation_id),
        ).fetchone()
    return {"status": "applied", "receipt": json.loads(row["receipt_json"])} if row else {"status": "absent"}
