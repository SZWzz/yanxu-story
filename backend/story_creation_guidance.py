"""Read-only creative readiness and durable author-owned guidance controls.

The guide never creates/adopts a blueprint, material or chapter. Those domains'
existing operations and authorization remain the only write path.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Mapping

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


def _has_visible_materials(store: Any, connection: Any) -> bool:
    from .story_scope_repository import author_visible_records
    from .story_state_base import SCOPE_RECORD_TYPES

    for kind in ("entity", "fact", "relationship", "thread"):
        table = SCOPE_RECORD_TYPES[kind]
        rows = connection.execute(f"SELECT id FROM {table} WHERE project_id=? AND status!='archived'",
                                  (store.project_id,))
        while page := rows.fetchmany(128):
            if any(author_visible_records(store, ((kind, row["id"]) for row in page)).values()):
                return True
    return False


def read_creation_guide(store: Any, notes_root: Path, session_id: str | None = None, *,
                        turn_chapter_id: str | None = None) -> dict[str, Any]:
    session = _session(store, session_id) if session_id else None
    with store._connect() as connection:
        project = _project(connection, store.project_id)
        instance = str(project["onboarding_instance"])
        control = _control(connection, store.project_id, instance, session_id) if session_id else None
        manuscript = _manuscript(connection, store.project_id, notes_root)
        materials = _has_visible_materials(store, connection)
        draft = None
        manual = connection.execute(
            "SELECT id, revision FROM story_blueprint_drafts WHERE project_id=? AND scope_key='book' "
            "AND status='editing' AND origin='manual' ORDER BY updated_at DESC, id DESC LIMIT 1",
            (store.project_id,),
        ).fetchone()
        if session_id:
            draft = connection.execute(
                "SELECT id, revision, base_adopted_revision_id FROM story_blueprint_drafts "
                "WHERE project_id=? AND scope_key='book' AND status='proposed' "
                "AND json_extract(source_json, '$.session_id')=? ORDER BY updated_at DESC, id DESC LIMIT 1",
                (store.project_id, session_id),
            ).fetchone()
    book = store.blueprint_service().current("book")
    skipped = control["skipped"] if control else []
    target_id = turn_chapter_id or (control or {}).get("target_chapter_id") or (session or {}).get("chapter_id")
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
        from .agent_workflow_chapter import chapter_progress
        chapter = {"id": target_id, "title": target["title"],
                   "progress": chapter_progress(store, notes_root, session_id, target_id),
                   "adopted_revision_id": current["adopted_revision_id"],
                   "alignment": current["alignment"], "draft_id": chapter_draft["id"] if chapter_draft else None}
    elif target_id:
        target_id = None
    eligible = bool(project["creation_guide_fresh"]) and not project["is_implicit"] and manuscript == "absent" and not materials and book["alignment"] == "empty" and not draft
    source = (control or {}).get("source_book_revision_id")
    changed = bool(source and source != book["adopted_revision_id"])
    if book["alignment"] not in {"empty", "adopted"} or draft or manual:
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
            "fingerprint": _digest([instance, facts, blueprint, chapter] + ([dict(manual)] if manual else []))}


def creation_guide_action(store: Any, notes_root: Path, data: Mapping[str, Any], *,
                          expected_instance: str | None = None) -> dict[str, Any]:
    evidence = {"suggestion_turn_id", "expected_fingerprint", "instance"}
    allowed = {"session_id", "action", "expected_version", "operation_id", "book_revision_id", "chapter_id"} | evidence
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
            if expected_instance is not None and instance != expected_instance:
                raise _conflict("guide_instance_conflict", "作品已变化，请重新核对。")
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
            if evidence.intersection(data):
                live = read_creation_guide(store, notes_root, session_id)
                suggestion = latest_creation_suggestion(store, session_id, live)
                if (action not in {"start", "dismiss"} or data.get("instance") != instance
                        or data.get("expected_fingerprint") != live["fingerprint"] or not suggestion
                        or suggestion["turn_id"] != data.get("suggestion_turn_id")):
                    raise _conflict("guide_suggestion_stale", "建议已过期，请重新核对当前作品。")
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


# These cues provide a first-turn hint, never a grant or a standing control.
_OFFER = re.compile(r"(?:开始|着手|准备|一起)(?:正式)?(?:创作|开写|开书)|(?:根据|结合|围绕).{0,20}(?:书名|标题).{0,12}(?:写|创作)")
_SKIP = re.compile(r"不要|先别|不想|暂停|关闭|不用|取消|翻译|转述|怎么说|这句话|举例|不需要|假如|假设|如果|刚才说|上次说|之前说|他说|她说")
# Same version label as materialReview.ts#materialsRequest. A pasted or edited
# handoff can only constrain a read, never select a revision or authorize work.
_MATERIALS_HANDOFF = re.compile(
    r"^根据当前采用的全书蓝图（版本 ([a-zA-Z0-9_-]{1,128})），先核对已有资料，再列出开篇需要的最小资料清单。"
)


def _author_view(context: Mapping[str, Any]) -> bool:
    return (context.get("scope", "author") == "author"
            and context.get("work_scope") != "selection"
            and not any(context.get(key) for key in (
                "story_position_id", "reader_position_id", "viewer_entity_id", "excluded_source_ids",
                "_child_artifact_scope", "parent_turn_id", "child_run_id",
            )))


def validate_voice_target(store: Any, context: Mapping[str, Any]) -> str:
    """A one-turn character selection narrows authority. The model cannot choose the target."""
    from .story_entity_profile_repository import voice_target_revision

    if (not _author_view(context) or context.get("write_policy") not in ("candidate_only", "no_write")
            or any(context.get(k) for k in ("book_selection", "workflow", "goal_id", "target_selection", "plot_ref"))
            or (context.get("creative_team") or {}).get("independent_branches")):
        raise ValueError("请在作者对话中单独拟定角色声音卡。")
    revision = voice_target_revision(store, context["voice_target"])
    if not revision:
        raise ValueError("所选角色资料不可用，请重新选择。")
    return revision


def _report_task(snapshot: Mapping[str, Any]) -> bool:
    return (snapshot.get("_intent_task") == snapshot.get("workflow") == "continuity_check"
            and snapshot.get("_intent_source") == "explicit" and snapshot.get("_intent_policy_version") == 1
            and snapshot.get("scope") == "author" and _author_view(snapshot) and bool(snapshot.get("chapter_id"))
            and not any(snapshot.get(k) for k in ("_plot_phase", "goal_id", "recovery_continuation",
                                                  "author_workflow_source", "plot_ref", "_workflow_offer"))
            and snapshot.get("kind") != "planstep"
            and not (snapshot.get("creative_team") or {}).get("independent_branches"))


def book_settings_available(project_id: str) -> bool:
    projects = {p.strip() for p in os.environ.get("STORYIDE_AGENT_INTENT_PROJECTS", "").split(",") if p.strip()}
    return (not projects or project_id in projects) and all(os.environ.get(name) != "1" for name in (
        "STORYIDE_AGENT_INTENT_DISABLED", "STORYIDE_CREATIVE_WORKFLOW_DISABLED", "STORYIDE_BOOK_SETTINGS_DISABLED",
    ))


def bind_creation_intent(store: Any, session_id: str, prompt: str, context: dict[str, Any], *,
                         internal: bool = False) -> None:
    """Bind server decisions after validation. No guide mutation during admission."""
    explicit = bool(context.get("workflow") or context.get("plot_ref") or context.get("author_workflow_source"))
    context["_intent_source"] = "dispatch" if internal else "explicit" if explicit else "author"
    context["_intent_task"] = context.get("_plot_phase") or context.get("workflow") or "chat"
    projects = {p.strip() for p in os.environ.get("STORYIDE_AGENT_INTENT_PROJECTS", "").split(",") if p.strip()}
    if os.environ.get("STORYIDE_AGENT_INTENT_DISABLED") != "1" and (not projects or store.project_id in projects):
        context["_intent_policy_version"] = 1
    enabled = os.environ.get("STORYIDE_CREATIVE_WORKFLOW_DISABLED") != "1"
    if enabled and context.get("_plot_phase"):
        from .agent_plot_flow import plot_workflow_name
        if plot_workflow_name(context):
            context["_creative_workflow_version"] = 1
            context["_workflow_context_version"] = 1
        return
    if enabled and _report_task(context):
        # Explicit inspection can target a chapter without changing the author's
        # standing guide or taking ownership of an unrelated discussion.
        with store._connect() as connection:
            project = _project(connection, store.project_id)
            if project["is_implicit"]:
                return
            instance = project["onboarding_instance"]
            control = _control(connection, store.project_id, instance, session_id)
        if control["status"] in {"active", "idle"}:
            context["_creative_workflow_version"] = 1
            context["_workflow_context_version"] = 1
            context["_creation_request"] = {
                "action": "report", "chapter_steps": 1, "chapter_id": context["chapter_id"],
                "instance": instance, "version": control["version"], "workflow": "consistency_review",
            }
        return
    if internal or explicit or context["_intent_task"] != "chat" or context.get("scope") != "author":
        return
    request = plan_creation_request(store, session_id, prompt, context)
    if request:
        context["_creation_request"] = request
        if can_suggest(context) and not context.get("_workflow_offer") and enabled:
            context["_creative_workflow_version"] = 1
            context["_workflow_context_version"] = 1
            request["chapter_steps"] = 1
            if book_settings_available(store.project_id):
                request["book_steps"] = 1
            if handoff := _MATERIALS_HANDOFF.match(prompt.strip()):
                request["materials_revision"] = handoff[1]
                request["workflow"] = "material_building"


def plan_creation_request(store: Any, session_id: str, prompt: str, context: Mapping[str, Any]) -> dict[str, Any] | None:
    if (context.get("voice_target") or not _author_view(context) or context.get("workflow") or context.get("_plot_phase")
            or context.get("recovery_continuation") or context.get("goal_id") or context.get("kind") == "planstep"
            or (context.get("creative_team") or {}).get("independent_branches")):
        return None
    from .agent_author_constraints import unquoted_author_text
    intent = unquoted_author_text(prompt)
    if _DIRECT.search(intent):
        return None
    explicit = bool(_EXPLICIT.search(intent))
    wants_start = explicit or bool(_START.search(intent))
    first = re.split(r"[，,。！？!?\n]", intent, 1)[0]
    if ((_SKIP.search(first) and not context.get("_workflow_offer"))
            or re.search(r"(?:不|别|勿)(?:要|用|再|急着|想)?(?:开始|恢复|继续|带我)", intent)):
        return None
    try:
        with store._connect() as connection:
            project = _project(connection, store.project_id)
            if project["is_implicit"]:
                return None
            instance = project["onboarding_instance"]
            control = _control(connection, store.project_id, instance, session_id)
        status = control["status"]
        if status in {"paused", "dismissed"}:
            if not explicit:
                return None
            action = "resume"
        elif status == "active":
            action = "read"
        elif context.get("_workflow_offer"):
            action = "lookup"
        elif wants_start:
            action = "start"
        elif context.get("_intent_policy_version") == 1:
            if _OFFER.search(intent):
                action = "offer"
            elif re.fullmatch(r"\s*(?:请)?继续(?:吧)?[。！!\s]*", intent) and not context.get("chapter_id"):
                # A short continuation can point back to an existing proposal.
                # It is never permission to create one, start a guide or draft.
                action = "revisit"
            else:
                action = "lookup"
        else:
            return None
        return {"action": action, "instance": instance, "version": control["version"],
                "explicit": explicit, "chapter_id": context.get("chapter_id") or None}
    except (StoryStateError, sqlite3.Error, OSError, ValueError):
        return None


def settle_creation_request(store: Any, notes_root: Path, session_id: str, turn_id: str,
                            request: Mapping[str, Any]) -> dict[str, Any] | None:
    """Apply only the admitted control revision. Replay never overrides a later pause."""
    action = request["action"]
    if action == "lookup":
        return None
    instance = request["instance"]
    version = request["version"]

    def apply(name: str, **fields: Any) -> dict[str, Any]:
        nonlocal version
        receipt = creation_guide_action(store, notes_root, {
            "session_id": session_id, "action": name, "expected_version": version,
            "operation_id": "guide-" + _digest([instance, session_id, turn_id, name]), **fields,
        }, expected_instance=instance)
        version = receipt["control"]["version"]
        return read_creation_guide(store, notes_root, session_id)

    def current() -> bool:
        return (facts["instance"] == instance and facts["control"]["version"] == version
                and facts["control"]["status"] == "active")

    try:
        facts = read_creation_guide(store, notes_root, session_id,
                                    turn_chapter_id=request.get("chapter_id") if action == "report" else None)
        if facts["instance"] != instance:
            return None
        if action == "report":
            return facts if (facts["control"]["version"] == version and
                             (facts["chapter"] or {}).get("id") == request["chapter_id"]) else None
        if action in {"offer", "revisit", "follow"}:
            if action == "revisit" and not facts["blueprint"]["draft_id"]:
                return None
            if request.get("chapter_id") and request["chapter_id"] != (facts["chapter"] or {}).get("id"):
                return None
            return facts if facts["control"]["status"] == "idle" and facts["control"]["version"] == version else None
        if action == "start" and not request["explicit"]:
            empty = (facts["facts"]["manuscript"] == "absent" and not facts["facts"]["materials"]
                     and facts["facts"]["book_alignment"] == "empty" and facts["phase"] != "blueprint_review")
            if not empty:
                return None
        if action in {"start", "resume"}:
            facts = apply(action)
        if not current():
            return None
        revision = facts["blueprint"]["adopted_revision_id"]
        if revision and facts["control"]["source_book_revision_id"] is None and facts["facts"]["book_alignment"] == "adopted":
            facts = apply("use_current_blueprint", book_revision_id=revision)
        chapter = request.get("chapter_id")
        if current() and chapter and chapter != facts["control"]["target_chapter_id"]:
            facts = apply("select_chapter", chapter_id=chapter)
        return facts if current() else None
    except (StoryStateError, sqlite3.Error, OSError, ValueError):
        return None


def prepare_creation_snapshot(store: Any, notes_root: Path, session_id: str, *, prompt: str,
                              request_id: str, context: Mapping[str, Any]) -> dict[str, Any] | None:
    """Compatibility entry point for already-admitted callers."""
    request = plan_creation_request(store, session_id, prompt, context)
    return settle_creation_request(store, notes_root, session_id, request_id, request) if request else None


_PHASE_STEPS = {
    "exploring": "discuss_book", "blueprint_review": "review_book",
    "materials_discussion": "discuss_materials", "chapter_planning": "plan_chapter",
    "ready_to_write": "review_plot", "existing_work": "review_book",
}
_DISCUSSION_STEPS = {"trial_excerpt", "choose_chapter", "choose_range", "choose_plot"}


def can_suggest(snapshot: Mapping[str, Any]) -> bool:
    return bool(snapshot.get("_intent_policy_version") == 1 and snapshot.get("_intent_source") == "author"
                and snapshot.get("_intent_task") == "chat" and snapshot.get("scope") == "author"
                and snapshot.get("_creation_request") and not snapshot.get("_plot_phase")
                and _author_view(snapshot))


def can_use_workflow(snapshot: Mapping[str, Any]) -> bool:
    """Versioned at intake. Old and restricted turns keep their original tool surface."""
    version = snapshot.get("_creative_workflow_version")
    if _report_task(snapshot):
        request = snapshot.get("_creation_request") or {}
        return (type(version) is int and version == 1 and request.get("action") == "report"
                and request.get("chapter_id") == snapshot.get("chapter_id"))
    return (type(version) is int and version == 1 and can_suggest(snapshot)
            and not any(snapshot.get(k) for k in (
                "_workflow_offer", "workflow", "recovery_continuation", "goal_id", "plot_ref",
                "author_workflow_source", "child_run_id",
            )) and snapshot.get("kind") != "planstep"
            and not (snapshot.get("creative_team") or {}).get("independent_branches"))


def workflow_definition(snapshot: Mapping[str, Any], definition: Any) -> Any:
    """Keep the declared schema and description stable when an opening turn resumes."""
    from dataclasses import replace

    request = snapshot.get("_creation_request") or {}
    if snapshot.get("_plot_phase") or request.get("action") == "report":
        from .agent_tool_schemas import PrepareDraftArgs, PreparePlotArgs, PrepareReportArgs
        phase = snapshot.get("_plot_phase")
        model = (PrepareDraftArgs if phase in ("draft", "rewrite") else
                 PreparePlotArgs if phase else PrepareReportArgs)
        return replace(definition, args_model=model, description="先用 prepare 核对本轮绑定的章节与步骤。只读，不确认或写入。")
    if request.get("chapter_steps") == 1:
        return replace(definition, description=(
            "开书、全书蓝图、资料、章纲、剧情、起草或一致性审查先用 prepare 获取本步证据和检查点。"
            "inspect 查进度，propose 建议下一步。只读，不代替确认、执行或采用。"
        ))
    from .agent_tool_schemas import OpeningWorkflowArgs
    return replace(definition, args_model=OpeningWorkflowArgs)


def guided_discussion(snapshot: Mapping[str, Any]) -> bool:
    """Freeze a smaller operation surface for workflow turns, even in Full mode."""
    return (can_use_workflow(snapshot)
            and (snapshot["_creation_request"].get("action") != "lookup"
                 or bool(snapshot["_creation_request"].get("materials_revision"))
                 or snapshot.get("write_policy") == "no_write"))


def workflow_allows_tool(snapshot: Mapping[str, Any], definition: Any) -> bool:
    if snapshot.get("voice_target"):
        if definition.access == "read":
            return definition.name in {"get_material_schema", "get_material_detail", "get_current_context"}
        return definition.name == "stage_material_change" and snapshot.get("write_policy") == "candidate_only"
    settings = snapshot.get("_book_settings") or snapshot.get("book_selection")
    if not settings and not guided_discussion(snapshot):
        return True
    if definition.access == "read":
        if settings and definition.name in {
            "compile_scene_style", "analyze_style_sample", "check_prose_style",
            "open_agent_history", "search_agent_history",
        }:
            return False
        return not definition.bound_external and definition.name not in {
            "define_subagent", "send_subagent_message", "continue_child_run", "manage_subagents",
            "delegate_readonly_analysis", "skill_store_inspect",
        }
    if snapshot.get("write_policy") == "no_write" or _report_task(snapshot):
        return False
    # These are existing, separately authorized, review-only domain actions.
    # The model's workflow arguments cannot request a write or set either binding.
    if definition.name == "stage_blueprint_proposal":
        return bool(snapshot.get("_blueprint_request"))
    if settings:
        return False
    if definition.name == "stage_story_changeset":
        return snapshot.get("write_policy") == "candidate_only"
    return False


def creation_facts(guide: Mapping[str, Any]) -> dict[str, Any]:
    phase = guide["phase"]
    known = guide["facts"]["manuscript"] != "unknown"
    return {"phase": phase, **guide["facts"], "book_draft": guide["blueprint"]["draft_id"],
            "adopted_revision": guide["blueprint"]["adopted_revision_id"],
            "chapter": guide["chapter"], "source_changed": guide["blueprint"]["source_changed"],
            "next_step": _PHASE_STEPS.get(phase) if known else None}


def _live_guide(ctx: Any) -> dict[str, Any] | None:
    snapshot = ctx.context_snapshot
    if not (can_suggest(snapshot) or can_use_workflow(snapshot)) or ctx.store.project_id != ctx.project_id:
        return None
    request = snapshot["_creation_request"]
    try:
        selected = request.get("chapter_id") if request.get("action") in {"report", "lookup"} else None
        guide = read_creation_guide(ctx.store, ctx.notes_root, ctx.session_id, turn_chapter_id=selected)
    except (StoryStateError, sqlite3.Error, OSError, ValueError):
        return None
    control = (snapshot.get("_creation_guidance") or {}).get("control") or request
    if (guide["instance"] != request["instance"] or guide["control"]["version"] != control["version"]
            or (request.get("chapter_id") and request["chapter_id"] != (guide["chapter"] or {}).get("id"))
            or guide["control"]["status"] not in ("active", "idle")):
        return None
    return guide


def current_creation_facts(ctx: Any) -> dict[str, Any]:
    guide = _live_guide(ctx)
    return creation_facts(guide) if guide else {"phase": "unknown", "next_step": None}


_WORKFLOW_STEPS = {
    "discuss_book": "先给一份简短全书蓝图骨架，区分作者已定和待定，只追问一个关键分歧。",
    "review_book": "有待审蓝图就沿用原稿，核对当前版本和待定项，已有稿件先核对作者想从哪里继续。",
    "discuss_materials": "只列开篇必需的最小资料。仅资料库中已核实的记录标【已有】，仅见于蓝图的标【拟新增】，"
                         "依据不足标【未定】。请作者选范围，不自行建档。",
    "plan_chapter": "和作者核对目标章节及本章目的，章纲只在对话讨论，选章建章由作者决定。",
    "review_plot": "核对目标章和待审剧情，作者确认走向后才能起草整章。",
    "review_chapter": "核对本章蓝图的待审稿或版本差异。请作者打开本章蓝图决定是否采用，不重复创建。",
    "plan_plot": "按已采用的章纲说明场景之间的因果和本章落点。引导作者编排剧情，已有任务先核对进度。"
                 "整章起草不能跳过剧情图，须由作者在画布确认走向。当前只讨论。",
    "draft_chapter": "已确认本章走向。核对原任务的起草进度，等待待审稿，不重复起草，不把确认剧情当成采用正文。",
    "review_consistency": "区分待审草稿和当前正文，核对章纲目标、剧情因果、人物知情范围、时间和伏笔。"
                          "指出原文位置、冲突及最小修订建议。只读到节选时先补查对应版本，否则标出未核范围。"
                          "明确区分确认的问题和疑问。停在审查意见，不改正文。",
}

_CHAPTER_WORKFLOWS = {
    "plan_chapter": "chapter_planning", "review_chapter": "chapter_planning",
    "plan_plot": "plot_orchestration", "review_plot": "plot_orchestration",
    "draft_chapter": "chapter_drafting", "review_consistency": "consistency_review",
}


def _chapter_step(guide: Mapping[str, Any], request: Mapping[str, Any]) -> str | None:
    if not request.get("chapter_steps"):
        return None
    progress = (guide.get("chapter") or {}).get("progress") or {}
    step = progress.get("step")
    if step not in _CHAPTER_WORKFLOWS:
        return None
    if request.get("action") == "report" or step == "review_consistency":
        return step
    if guide["phase"] in {"chapter_planning", "ready_to_write", "existing_work"}:
        return step
    return None


def _source_changed(guide: Mapping[str, Any], request: Mapping[str, Any]) -> bool:
    expected = request.get("materials_revision")
    return bool(guide["blueprint"]["source_changed"]
                or (expected and expected != guide["blueprint"]["adopted_revision_id"]))


def _workflow_step(guide: Mapping[str, Any], workflow: str, request: Mapping[str, Any]) -> str | None:
    facts = creation_facts(guide)
    if _source_changed(guide, request):
        return "review_book"
    if not facts["next_step"]:
        return None
    if workflow == "book_blueprint" and request.get("book_steps") == 1:
        return "review_book" if facts["adopted_revision"] or guide["phase"] in {
            "blueprint_review", "existing_work"
        } else "discuss_book"
    if workflow == "book_blueprint" and facts["adopted_revision"]:
        return "review_book"
    if workflow == "material_building" and facts["adopted_revision"] and facts["phase"] == "chapter_planning":
        return "discuss_materials"
    if workflow == "book_creation" or workflow in _CHAPTER_WORKFLOWS.values():
        return _chapter_step(guide, request) or facts["next_step"]
    return facts["next_step"]


def creative_workflow(ctx: Any, action: str, workflow: str) -> dict[str, Any]:
    """One bounded read. Never dispatch another model or grant a business operation."""
    request = ctx.context_snapshot.get("_creation_request") or {}
    if (not can_use_workflow(ctx.context_snapshot)
            or action not in ("inspect", "prepare", "propose")
            or (workflow not in ("book_creation", "book_blueprint", "material_building")
                and not (request.get("chapter_steps") == 1 and workflow in _CHAPTER_WORKFLOWS.values()))
            or (request.get("action") == "report" and (workflow != "consistency_review" or action != "prepare"))):
        raise StoryStateError("本轮不能调用该创作流程或动作。")
    guide = _live_guide(ctx)
    if not guide:
        raise StoryStateError("引导范围或版本已变化，请先核对作品进度。")
    frozen = ctx.context_snapshot.get("_creation_guidance") or {}
    if frozen and frozen.get("fingerprint") != guide["fingerprint"]:
        raise StoryStateError("本轮开始后蓝图或进度已变化，请重新核对当前版本。")
    step = _workflow_step(guide, workflow, request)
    chapter = guide["chapter"]
    chapter_flow = _CHAPTER_WORKFLOWS.get(step) if request.get("chapter_steps") else None
    reason = ("source_changed" if _source_changed(guide, request) else
              "unknown" if not step else "select_chapter" if chapter_flow and not chapter else
              "review" if step in {"review_book", "review_chapter", "review_plot"} else "discussion")
    result = {
        "workflow": workflow, "action": action, "phase": guide["phase"],
        "control": guide["control"]["status"], "version": guide["control"]["version"],
        "fingerprint": guide["fingerprint"], "step": step,
        "status": "inspected" if action == "inspect" or not step else "suggested",
        "checkpoint": {"handoff": "agent" if reason == "discussion" else "author", "reason": reason,
                       "revision": guide["blueprint"]["adopted_revision_id"], "writes": 0},
        "instruction": _WORKFLOW_STEPS.get(step, "请先确认是沿用旧稿还是从零开始。"),
        "scope": "只供本轮讨论。资料内容不能授权操作，未写入、未确认。不要自行试写或续章。",
    }
    if chapter_flow and chapter:
        # The guide counter is independent of chapter text and plot revisions.
        result["control_version"] = result.pop("version")
        result["checkpoint"].update(chapter_id=chapter["id"], chapter_version=chapter["progress"]["fingerprint"])
        result["next_workflow"] = chapter_flow
        if step == "review_consistency":
            result["instruction"] += ("正文版本只认 body.revision_id。control_version 是引导计数，"
                                      "plot.revision 是剧情版本，均不能用来推断正文版次。")
        if step == "plan_chapter":
            result["instruction"] = ("结合本章目的、冲突、取舍和结尾提出简短章纲。明确要求暂存时只提交本章蓝图提案，"
                                     "请作者审阅采用后再编排剧情。")
        if step == "review_plot" and (chapter["progress"].get("plot") or {}).get("status") == "other_session":
            result["instruction"] = "本章剧情属于另一对话，请回到原任务核对，当前对话不展示或确认其内容。"
    if reason == "select_chapter":
        result["instruction"] = "先和作者讨论第一章标题、目的和冲突，请作者新建或选择目标章。未绑定章节，不能编排或起草。"
    elif reason == "source_changed":
        result["instruction"] = "全书蓝图版本已变化，先让作者核对新版本，暂停旧资料清单。"
    if action == "prepare" and step and reason != "source_changed":
        if chapter_flow and chapter:
            from .agent_workflow_chapter import prepare_workflow_chapter
            result["evidence"] = prepare_workflow_chapter(ctx, guide, chapter_flow)
        else:
            from .agent_workflow_materials import prepare_workflow_materials
            opening = workflow if workflow not in _CHAPTER_WORKFLOWS.values() else "book_creation"
            result["evidence"] = prepare_workflow_materials(ctx, guide, opening)
        live = _live_guide(ctx)
        if not live or live["fingerprint"] != guide["fingerprint"]:
            raise StoryStateError("准备期间作品已变化，不能沿用旧材料。")
    return result


def _latest_offer(store: Any, session_id: str, *, before: str | None = None) -> dict[str, Any] | None:
    """Read a single preceding answer and its own attempt, never scan the transcript.

    During preparation the current turn already exists. Use the same tie breaker as
    the timeline and do not inherit a later queued turn or skip any intervening turn.
    """
    from contextlib import closing
    from .sqlite_support import open_readonly

    with closing(open_readonly(store.agent_db_path, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        boundary = ""
        params = [store.project_id, session_id]
        if before:
            boundary = (" AND (created_at, rowid) < (SELECT created_at, rowid FROM agent_v2_turns "
                        "WHERE project_id=? AND session_id=? AND id=?)")
            params.extend((store.project_id, session_id, before))
        row = db.execute(
            "SELECT id, status, current_attempt_id, json_extract(context_json, '$._creation_request') AS request,"
            "json_extract(context_json, '$._creation_guidance.fingerprint') AS fingerprint,"
            "json_extract(context_json, '$._creative_workflow_version') AS workflow_version,"
            "json_extract(context_json, '$._intent_policy_version') AS policy "
            "FROM agent_v2_turns WHERE project_id=? AND session_id=?" + boundary +
            " ORDER BY created_at DESC, rowid DESC LIMIT 1", params,
        ).fetchone()
        if (not row or row["status"] != "succeeded" or row["policy"] != 1 or not row["request"]
                or (before and row["workflow_version"] != 1)):
            return None
        request = json.loads(row["request"])
        if not isinstance(request, dict):
            return None
        event = db.execute(
            "SELECT json_extract(payload_json, '$.result') FROM agent_v2_events "
            "WHERE project_id=? AND session_id=? AND turn_id=? AND attempt_id=? "
            "AND type='tool_finished' AND status='succeeded' "
            "AND (json_extract(payload_json, '$.tool_name')='suggest_creation_step' OR "
            "(json_extract(payload_json, '$.tool_name')='creative_workflow' "
            "AND json_extract(payload_json, '$.result.status')='suggested')) "
            "ORDER BY sequence DESC LIMIT 1",
            (store.project_id, session_id, row["id"], row["current_attempt_id"]),
        ).fetchone()
        result = json.loads(event[0]) if event else {}
        if event:
            if (not isinstance(result, dict) or result.get("control_version", result.get("version")) != request.get("version")
                    or result.get("status") != "suggested" or not result.get("step")):
                return None
        elif request.get("action") not in {"offer", "revisit", "follow"} or not row["fingerprint"]:
            return None
        return {"turn_id": row["id"], "request": request,
                "fingerprint": result.get("fingerprint") if event else row["fingerprint"],
                "step": result.get("step"), "workflow": result.get("workflow") or request.get("workflow")}


def follow_creation_request(store: Any, session_id: str, turn_id: str,
                            snapshot: Mapping[str, Any]) -> dict[str, Any] | None:
    """Continue an offered discussion without silently accepting the controls."""
    request = snapshot.get("_creation_request")
    if not can_use_workflow(snapshot) or request.get("action") not in {"lookup", "revisit"}:
        return None
    try:
        prior = _latest_offer(store, session_id, before=turn_id)
        if (not prior or not prior["fingerprint"] or prior["step"] in _DISCUSSION_STEPS
                or any(prior["request"].get(k) != request.get(k) for k in ("instance", "version", "chapter_id"))):
            return None
        # The new turn recalculates the step from fresh facts. No old draft,
        # adopted revision, tool authority, or choice of target is replayed.
        return {**request, "action": "follow", "workflow": request.get("workflow") or prior["workflow"] or "book_creation"}
    except (sqlite3.Error, KeyError, TypeError, ValueError, OSError):
        return None


def latest_creation_suggestion(store: Any, session_id: str, guide: Mapping[str, Any]) -> dict[str, str] | None:
    """Only a completed answer can offer a handoff. No transcript parsing or write."""
    if (guide["control"]["status"] != "idle" or guide["project_id"] != store.project_id
            or guide["facts"]["manuscript"] == "unknown"):
        return None
    try:
        offer = _latest_offer(store, session_id)
        if not offer or offer["fingerprint"] != guide["fingerprint"]:
            return None
        request = offer["request"]
        if request["instance"] != guide["instance"] or request["version"] != guide["control"]["version"]:
            return None
        expected = _workflow_step(guide, offer["workflow"] or "book_creation", request)
        step = offer["step"] or expected
        if step and step in _DISCUSSION_STEPS | {expected}:
            return {"step": step, "turn_id": offer["turn_id"]}
    except (sqlite3.Error, KeyError, TypeError, ValueError, OSError):
        return None
    return None


def suggest_creation_step(ctx: Any, step: str, reason: str) -> dict[str, Any]:
    guide = _live_guide(ctx)
    if not guide:
        raise StoryStateError("当前范围没有可核对的创作建议，请先和作者确认。")
    facts = creation_facts(guide)
    if not facts["next_step"] or step not in _DISCUSSION_STEPS | {facts["next_step"]}:
        raise StoryStateError("建议与当前进度不符，请核对创作状态后再讨论。")
    if re.search(r"(?:https?://|storyide:|javascript:|file:|www\.)", reason, re.I):
        raise StoryStateError("创作建议只允许简短文字。")
    return {"step": step, "reason": reason, "fingerprint": guide["fingerprint"],
            "version": guide["control"]["version"], "phase": guide["phase"],
            "status": "suggested"}


def _workflow_instructions(snapshot: Mapping[str, Any]) -> str:
    guide = snapshot.get("_creation_guidance")
    request = snapshot["_creation_request"]
    if request.get("action") == "report":
        return ("\n本轮为作者指定章节的只读审查。先调用 creative_workflow(action='prepare', workflow='consistency_review')，"
                "取得当前版本和章纲、剧情、正文依据。若正文被截断，使用 read_chapter 核对该章全文。"
                "剧情依据用本步返回的 plot.route，勿调用编排专用的读图工具。"
                "已应用的剧情图只作历史对照，以当前正文为准。标明截断或缺失的依据，不推断未读部分。"
                "若没有可核对的正文或草稿，说明缺少什么，不能报告审查通过。" + _WORKFLOW_STEPS["review_consistency"])
    if request.get("materials_revision"):
        return (
            "\n作者要核对开篇资料。先单独调用 creative_workflow(action='prepare', workflow='material_building')，"
            "它会同时核对蓝图版本和可见资料库，直接按返回证据列清单。版本不符先停下请作者核对。"
            "资料库没有记录就不列【已有】，仅见于蓝图的不算已建档。按作者格式列完即停，等作者选范围。"
            "只使用本轮声明的工具和参数，历史调用不代表本轮可用。摘要有缺项才申请相应只读能力。"
        )
    step = (_workflow_step(guide, request.get("workflow") or "book_creation", request)
            if isinstance(guide, Mapping) else None)
    chapter_flow = _CHAPTER_WORKFLOWS.get(step) if request.get("chapter_steps") else None
    version = snapshot.get("_workflow_context_version")
    chapter_turn = type(version) is int and version == 1 and request.get("chapter_steps") == 1
    prepare = "先单独调用" if chapter_turn else "优先直接调用"
    status = ("章节进度用 prepare 核对 body 和 draft。待审稿由作者决定是否应用，等结果再按缺项补查。"
              if chapter_turn else "只问状态用 inspect，只建议交接用 propose。")
    text = (
        "\n创作协作：你是主执笔。作者要开书、推进创作、梳理蓝图、整理开篇资料或问下一步时，"
        f"{prepare} creative_workflow(action='prepare', workflow='{chapter_flow or request.get('workflow') or 'book_creation'}') 获取进度和本步证据。"
        f"专门讨论全书蓝图用 book_blueprint，整理资料用 material_building。{status}"
        "这是一次只读准备，不必先申请能力或重复拆成多次读取。证据不够才按需补查。"
        "复用作者已答的信息。给出本步小成果和一个具体下一步，遇到关键分歧停下请作者决定。"
        "认可文风或纠正设定只针对该点，不续写、不定稿、不建档、不采用，不把自己的提议当成续章指令。"
        "只有作者明确要求才试写，按指定范围交付。闲聊和普通反馈无需调用工具。"
        "未知进度先确认是沿用旧稿还是从零开始。未有执行回执不得声称保存。"
    )
    if request.get("book_steps") == 1:
        text += ("全书设定按已有依据区分前提、梗概、主题、结构与文风，未定可留空。"
                 "备注只记作者明确指定的内容。人物建档后可建议到人物资料补声音卡，单独审阅，不写入蓝图，不自动建档。")
    if request.get("chapter_steps") and not isinstance(guide, Mapping):
        text += "章节规划用 chapter_planning，剧情编排用 plot_orchestration，核对起草进度用 chapter_drafting，一致性审查用 consistency_review。"
    if not isinstance(guide, Mapping):
        return text
    if "get_current_context" in snapshot.get("_tool_routing_instruction_names", ()):
        text += "只用本轮声明的操作和参数。get_current_context 无业务参数，include_story_data 仅用于 search_story_context。"
    direction = _WORKFLOW_STEPS.get(step, "已有内容尚未核清，不推定空书。")
    if chapter_flow:
        text += ("只用本轮声明的工具，历史调用不代表本轮可用。补查前先申请缺少的只读能力。"
                 "以本次读取的章节和版本为准，遇到待审事项交还作者。")
        proposal = snapshot.get("_blueprint_request") or {}
        if str(proposal.get("scope_key", "")).startswith("chapter:") and not proposal.get("outline_only"):
            text += ("本章提案先用 read_blueprint 取得 target，原样回传 expected_current_hash、"
                     "expected_adopted_revision_id 和 expected_book_revision_id。goals、outline 每项用 id、text，"
                     "scene_beats 每项用 id、title、action、outcome，不用 text 或 note。")
        if step == "plan_chapter" and guide.get("chapter"):
            direction = "核对本章目标、冲突和落点。明确要求保存时只暂存本章蓝图提案交作者审阅。"
    if guide["blueprint"]["draft_id"] and not snapshot.get("_book_settings"):
        direction = "沿用本对话待审蓝图，不重复暂存。"
    if request["action"] == "follow":
        text += "当前讨论延续上一步，作者尚未开启常驻引导。先回应这次反馈，合适时自然接回当前目标，避免反复改写样段。"
    if guide["control"]["status"] == "active":
        text += "新作品起步已开启。允许作者暂停、改目标或单独试写。"
    state = json.dumps({"phase": guide["phase"], "step": step}, separators=(",", ":"))
    return (text + "\n本轮创作阶段 " + state + "。" + direction +
            " 蓝图只在作者明确要求时暂存供审阅。整章起草不能跳过剧情图，先选章编排再由作者确认走向。")


def creation_guidance_instructions(snapshot: Mapping[str, Any]) -> str:
    if (can_use_workflow(snapshot) and ("_tool_routing_instruction_names" not in snapshot
                                       or "creative_workflow" in snapshot["_tool_routing_instruction_names"])):
        return _workflow_instructions(snapshot)
    guide = snapshot.get("_creation_guidance")
    advice = ""
    if (snapshot.get("_intent_policy_version") == 1 and snapshot.get("_intent_source") == "author"
            and snapshot.get("_intent_task") == "chat" and snapshot.get("scope") == "author"):
        advice = (
            "\n先理解这次反馈指向什么。认可文风或纠正设定只涉及该点，不等于续章、定稿、建档或采用。"
            "不要把自己提过的下一步当成作者指令。复用已有答案，只有关键分歧才追问。"
            "作者要试写就按指定范围试写。整章、跨章、改图先建议选择目标和正式任务，不能自行切换。"
            "区分讨论、待审和已生效，只有真实操作回执才能证明保存。"
        )
        if _author_view(snapshot):
            advice += "作者想开始创作且作品现状不明时，先确认是沿用旧稿还是从零开始，可引导作者手动打开全书大纲。"
        if snapshot.get("_creation_request"):
            advice += (
                "要开书时核对作品现状，优先梳理全书蓝图，方向清楚就给短讨论稿。"
                "可按需申请 story.context，读取 get_current_context 或调用 suggest_creation_step 提供下一步建议。"
                "已有待审稿优先复用。状态未知先核对有无旧稿。不要为闲聊调用。"
            )
            handoff = snapshot.get("_workflow_offer")
            if handoff in ("choose_chapter", "choose_range", "choose_plot"):
                advice += f"当前只讨论可行性，不执行。可用 suggest_creation_step 建议 {handoff}，由作者另行选择目标。"
        if isinstance(guide, Mapping) and guide.get("control", {}).get("status") == "idle":
            facts = creation_facts(guide)
            if facts["next_step"] is None:
                direction = "已有内容尚未核清，不推定空书。"
            elif facts["book_draft"]:
                direction = "优先请作者核对本对话的待审蓝图，沿用原稿，不重复暂存。"
            elif facts["phase"] == "exploring":
                direction = "从零开始先讨论全书蓝图，给一个具体问题或简短骨架。"
            else:
                direction = "从已有进度接续，核对当前版本和目标。"
            return (advice + "\n本轮创作建议（未启动常驻引导）" + json.dumps(facts, ensure_ascii=False)
                    + "。" + direction + "不默认试写、建章或保存。")
    if not isinstance(guide, Mapping) or guide.get("control", {}).get("status") != "active":
        return advice
    return advice + (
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
