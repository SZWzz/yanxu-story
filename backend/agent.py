"""Project-scoped Agent sessions and typed StoryIDE tool orchestration.

The Agent is deliberately a thin application layer. Story state, narrative
runs, jobs, retrieval and delivery remain owned by their existing services;
this module persists the conversation envelope and turns a small set of
explicit intents into those existing operations.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .ai import ModelRequest, ProviderError, provider_for
from .context_builder import build_context
from .story_narrative import NarrativeError, NarrativeStore
from .story_documents import ChapterDocumentAdapter
from .story_state import StoryStateError, StoryStateStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


class AgentError(ValueError):
    """A safe, author-facing Agent boundary error."""

    def __init__(self, message: str, code: str = "agent_error") -> None:
        self.code = code
        super().__init__(message)


class AgentStore:
    """Durable conversation storage on the vault's existing SQLite file."""

    def __init__(self, store: StoryStateStore) -> None:
        self.store = store
        self._initialize()

    def _initialize(self) -> None:
        with self.store._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_sessions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_messages (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content_json TEXT NOT NULL,
                    context_snapshot_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_tool_calls (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL,
                    result_json TEXT,
                    error_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_sessions_project_updated
                    ON agent_sessions(project_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_agent_messages_session_created
                    ON agent_messages(project_id, session_id, created_at, id);
                CREATE INDEX IF NOT EXISTS idx_agent_tool_calls_session_created
                    ON agent_tool_calls(project_id, session_id, created_at, id);
                """
            )

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

    @staticmethod
    def _session(row: Any) -> dict[str, Any]:
        return dict(row)

    @staticmethod
    def _message(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["content"] = _decode(item.pop("content_json", ""), {})
        item["context_snapshot"] = _decode(item.pop("context_snapshot_json", "{}"), {})
        return item

    @staticmethod
    def _tool_call(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["arguments"] = _decode(item.pop("arguments_json", "{}"), {})
        item["result"] = _decode(item.pop("result_json", None), None)
        item["error"] = _decode(item.pop("error_json", None), None)
        return item

    def create_session(self, project_id: str, title: str = "") -> dict[str, Any]:
        normalized_project = str(project_id or "").strip()
        now = _now()
        session_id = self._id("agent")
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_sessions (id, project_id, title, status, created_at, updated_at)
                VALUES (?, ?, ?, 'active', ?, ?)
                """,
                (session_id, normalized_project, str(title or "").strip(), now, now),
            )
        return self.get_session(session_id, normalized_project, include_children=False)

    def list_sessions(self, project_id: str, limit: int = 30) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100))
        with self.store._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM agent_sessions
                WHERE project_id = ? AND status = 'active'
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (str(project_id or "").strip(), limit),
            ).fetchall()
        return [self._session(row) for row in rows]

    def update_session_status(self, session_id: str, project_id: str, status: str) -> dict[str, Any]:
        normalized_status = str(status or "").strip().lower()
        if normalized_status not in {"active", "archived"}:
            raise AgentError("agent session status must be active or archived")
        self._require_session(session_id, project_id)
        with self.store._connect() as connection:
            connection.execute(
                """
                UPDATE agent_sessions
                SET status = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (normalized_status, _now(), str(session_id), str(project_id or "").strip()),
            )
        return self.get_session(session_id, project_id, include_children=False)

    def _require_session(self, session_id: str, project_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_sessions WHERE id = ? AND project_id = ?",
                (str(session_id), str(project_id or "").strip()),
            ).fetchone()
        if row is None:
            raise AgentError("agent session not found", code="agent_session_not_found")
        return self._session(row)

    def get_session(self, session_id: str, project_id: str, *, include_children: bool = True) -> dict[str, Any]:
        session = self._require_session(session_id, project_id)
        if not include_children:
            return session
        with self.store._connect() as connection:
            messages = connection.execute(
                """
                SELECT * FROM agent_messages
                WHERE session_id = ? AND project_id = ?
                ORDER BY created_at, id
                """,
                (session_id, str(project_id or "").strip()),
            ).fetchall()
            tool_calls = connection.execute(
                """
                SELECT * FROM agent_tool_calls
                WHERE session_id = ? AND project_id = ?
                ORDER BY created_at, id
                """,
                (session_id, str(project_id or "").strip()),
            ).fetchall()
        session["messages"] = [self._message(row) for row in messages]
        session["tool_calls"] = [self._tool_call(row) for row in tool_calls]
        return session

    def add_message(
        self,
        *,
        project_id: str,
        session_id: str,
        role: str,
        content: Mapping[str, Any] | str,
        context_snapshot: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._require_session(session_id, project_id)
        if role not in {"user", "assistant", "system"}:
            raise AgentError("unsupported agent message role")
        message_id = self._id("agent_msg")
        now = _now()
        encoded = content if isinstance(content, str) else dict(content)
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_messages
                (id, project_id, session_id, role, content_json, context_snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    str(project_id or "").strip(),
                    session_id,
                    role,
                    _json(encoded),
                    _json(dict(context_snapshot or {})),
                    now,
                ),
            )
            connection.execute(
                "UPDATE agent_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, str(project_id or "").strip()),
            )
            row = connection.execute(
                "SELECT * FROM agent_messages WHERE id = ?", (message_id,)
            ).fetchone()
        return self._message(row)

    def add_tool_call(
        self,
        *,
        project_id: str,
        session_id: str,
        message_id: str,
        tool_name: str,
        arguments: Mapping[str, Any],
        status: str,
        result: Any = None,
        error: Any = None,
    ) -> dict[str, Any]:
        self._require_session(session_id, project_id)
        tool_id = self._id("agent_tool")
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_tool_calls
                (id, project_id, session_id, message_id, tool_name, arguments_json,
                 status, result_json, error_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tool_id,
                    str(project_id or "").strip(),
                    session_id,
                    message_id,
                    tool_name,
                    _json(dict(arguments or {})),
                    status,
                    _json(result) if result is not None else None,
                    _json(error) if error is not None else None,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_tool_calls WHERE id = ?", (tool_id,)
            ).fetchone()
        return self._tool_call(row)


class AgentService:
    """Context-aware façade over the existing StoryIDE capabilities."""

    TOOLS = {
        "plan_workflow",
        "get_current_context",
        "search_project",
        "ask_agent",
        "draw_cards",
        "select_card",
        "lock_card",
        "replace_card",
        "generate_direction",
        "generate_outline",
        "generate_draft",
        "review_continuity",
        "get_task_status",
        "check_delivery",
        "promote_draft_to_chapter",
        "apply_draft",
    }

    def __init__(self, store: AgentStore, *, project_store: StoryStateStore | None = None, notes_root: str | Path | None = None) -> None:
        self.store = store
        self.project_store = project_store
        self.notes_root = Path(notes_root).expanduser().resolve() if notes_root else None

    def context_snapshot(self, payload: Mapping[str, Any] | None = None, *, content: str = "") -> dict[str, Any]:
        raw = dict(payload or {})
        chapter_id = str(raw.get("chapter_id") or "").strip()
        note_path = str(raw.get("note_path") or "").strip().replace("\\", "/")
        page = str(raw.get("page") or "workspace").strip()
        selection = str(raw.get("selection") or "")[:4000]
        scope = str(raw.get("scope") or ("chapter" if chapter_id else "project")).strip()
        snapshot: dict[str, Any] = {
            "project_id": self.project_store.project_id if self.project_store else "",
            "page": page,
            "note_path": note_path,
            "chapter_id": chapter_id,
            "revision_id": "",
            "selection": selection,
            "scope": scope,
            "sources": [],
            "fingerprint": "",
        }
        if self.project_store is None:
            snapshot["scope"] = "product"
            snapshot["fingerprint"] = "product-help"
            return snapshot

        chapter = self.project_store.get_chapter(chapter_id) if chapter_id else None
        if chapter is None and note_path:
            chapter = next(
                (item for item in self.project_store.list_chapters() if item.get("note_path") == note_path),
                None,
            )
            if chapter:
                snapshot["chapter_id"] = chapter["id"]
        snapshot["revision_id"] = (chapter or {}).get("current_revision_id", "")
        try:
            bundle = build_context(
                self.notes_root or self.project_store.vault_root,
                self.project_store,
                scene="chapter_generation" if chapter else "relationship_analysis",
                chapter_id=(chapter or {}).get("id"),
                query=str(raw.get("query") or "")[:500],
                max_chars=8000,
                scope="pov" if chapter else "project",
            )
            snapshot["sources"] = bundle.get("visible_sources", [])[:30]
            snapshot["model_input"] = bundle.get("model_input", "")[:12000]
            snapshot["fingerprint"] = bundle.get("fingerprint", "")
            snapshot["retrieval_mode"] = bundle.get("retrieval_mode", "lexical")
            snapshot["budget"] = bundle.get("budget", {})
        except (StoryStateError, OSError, ValueError):
            snapshot["fingerprint"] = f"project:{self.project_store.project_id}:{snapshot['chapter_id']}"
        return snapshot

    @staticmethod
    def infer_intent(content: str, explicit: str = "") -> str:
        if explicit and explicit in AgentService.TOOLS:
            return explicit
        text = str(content or "").strip().lower()
        if any(token in text for token in ("开始本章", "开始创作", "继续创作", "创作流程", "工作流", "start writing", "workflow")):
            return "plan_workflow"
        if any(token in text for token in ("抽卡", "卡片", "draw card", "cards")) or ("抽" in text and "卡" in text):
            return "draw_cards"
        if any(token in text for token in ("交付", "导出", "全书检查", "delivery")):
            return "check_delivery"
        if any(token in text for token in ("上下文", "context", "依据", "来源")):
            return "get_current_context"
        return "search_project" if any(token in text for token in ("查", "搜", "谁", "哪一", "search")) else "ask_agent"

    def _require_project(self) -> StoryStateStore:
        if self.project_store is None:
            raise AgentError("请先打开一个故事项目")
        return self.project_store

    def _chapter_adapter(self) -> ChapterDocumentAdapter:
        store = self._require_project()
        return ChapterDocumentAdapter(self.notes_root or store.vault_root, store)

    def _recent_history(self, project_id: str, session_id: str, limit: int = 12) -> list[dict[str, str]]:
        session = self.store.get_session(session_id, project_id, include_children=True)
        history: list[dict[str, str]] = []
        for message in session.get("messages", [])[-max(1, min(int(limit), 20)):]:
            content = message.get("content") or {}
            if isinstance(content, str):
                text = content
            elif content.get("type") == "text":
                text = str(content.get("text") or "")
            elif content.get("type") == "tool_result":
                result = content.get("result")
                text = f"工具 {content.get('tool_name', '')}（{content.get('status', '')}）：{_json(result)[:1200]}"
            else:
                text = _json(content)[:1200]
            if text.strip():
                history.append({"role": str(message.get("role") or "assistant"), "content": text[:2000]})
        return history

    @staticmethod
    def _workflow(
        workflow_id: str,
        *,
        stage: str,
        status: str,
        next_actions: list[str],
        tool_trace: list[str] | None = None,
        run_id: str = "",
    ) -> dict[str, Any]:
        return {
            "id": workflow_id,
            "stage": stage,
            "status": status,
            "next_actions": list(next_actions),
            "tool_trace": list(tool_trace or []),
            "run_id": run_id,
        }

    def run_tool(self, tool_name: str, arguments: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
        if tool_name not in self.TOOLS:
            raise AgentError(f"unsupported agent tool: {tool_name}")
        if tool_name == "get_current_context":
            return {
                "project_id": context.get("project_id", ""),
                "page": context.get("page", "workspace"),
                "chapter_id": context.get("chapter_id", ""),
                "revision_id": context.get("revision_id", ""),
                "scope": context.get("scope", "project"),
                "sources": context.get("sources", []),
                "budget": context.get("budget", {}),
                "fingerprint": context.get("fingerprint", ""),
            }
        if tool_name == "ask_agent" and self.project_store is None:
            return {
                "text": "请先打开一个故事项目，我才能读取项目上下文。你也可以先从左侧创建项目。",
                "provider": "local-help",
                "model": "",
                "status": "succeeded",
                "next_actions": ["open_project"],
                "author_confirmation_required": False,
            }
        store = self._require_project()
        if tool_name == "plan_workflow":
            chapter_id = str(arguments.get("chapter_id") or context.get("chapter_id") or "").strip()
            if not chapter_id:
                raise AgentError("本章创作计划需要先打开一个章节")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            workflow_id = str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}").strip()
            card_sets = narrative.list_card_sets(chapter_id=chapter_id, limit=1)
            tool_trace = ["plan_workflow"]
            card_result = card_sets[0] if card_sets else None
            if card_result is None:
                card_result = self.run_tool(
                    "draw_cards",
                    {
                        "chapter_id": chapter_id,
                        "count": int(arguments.get("count") or 3),
                        "instruction": str(arguments.get("instruction") or "").strip(),
                    },
                    context,
                )
                tool_trace.append("draw_cards")
            card_set = card_result.get("card_set") or {}
            selected_card_id = str(card_set.get("selected_card_id") or "").strip()
            if selected_card_id:
                stage = "direction"
                next_actions = ["generate_direction", "review_continuity"]
                workflow_status = "awaiting_author"
            else:
                stage = "await_card_selection"
                # Expose the next generation step in the workflow contract even
                # while selection is pending. The UI keeps it disabled until a
                # card is selected, but clients can render the complete path.
                next_actions = ["select_card", "lock_card", "replace_card", "generate_direction"]
                workflow_status = "awaiting_author"
            return {
                "plan": [
                    {"stage": "draw_cards", "label": "抽取本章卡片"},
                    {"stage": "select_card", "label": "作者选择方向"},
                    {"stage": "generate_direction", "label": "生成叙事方向"},
                    {"stage": "generate_outline", "label": "生成章节大纲"},
                    {"stage": "generate_draft", "label": "生成候选正文"},
                    {"stage": "review_continuity", "label": "检查连续性"},
                ],
                "chapter_id": chapter_id,
                "card_set": card_set,
                "cards": card_result.get("cards", []),
                "workflow": self._workflow(
                    workflow_id,
                    stage=stage,
                    status=workflow_status,
                    next_actions=next_actions,
                    tool_trace=tool_trace,
                ),
                "next_actions": next_actions,
                "author_confirmation_required": False,
            }
        if tool_name == "search_project":
            query = str(arguments.get("query") or "").strip()
            return {
                "query": query,
                "results": store.search_story(query, limit=20) if query else [],
                "next_actions": ["open_result"],
            }
        if tool_name == "ask_agent":
            question = str(arguments.get("message") or "").strip()
            if not question:
                raise AgentError("message content is required")
            prompt = "你是 StoryIDE 的项目 Agent。只基于给定上下文回答；不要声称已经修改正文或正典。\n"
            prompt += f"当前页面：{context.get('page', 'workspace')}\n"
            prompt += f"当前章节：{context.get('chapter_id') or '无'}\n"
            prompt += f"可用故事来源：\n{context.get('model_input') or '暂无可用来源'}\n\n"
            history = context.get("history") or []
            if history:
                prompt += "最近会话：\n"
                prompt += "\n".join(f"{item.get('role', 'assistant')}: {item.get('content', '')}" for item in history)
                prompt += "\n\n"
            prompt += f"作者问题：{question}"
            model_result = provider_for(store).generate(ModelRequest(
                task="agent",
                prompt=prompt,
                output_mode="text",
                project_id=store.project_id,
                input_fingerprint=str(context.get("fingerprint") or ""),
                chapter_id=str(context.get("chapter_id") or "") or None,
                chapter_revision_id=str(context.get("revision_id") or "") or None,
                metadata={"agent": True, "page": context.get("page", "workspace")},
            ))
            return {
                "text": model_result.text,
                "provider": model_result.provider,
                "model": model_result.model,
                "status": model_result.status,
                "next_actions": [],
                "author_confirmation_required": False,
            }
        if tool_name == "draw_cards":
            chapter_id = str(arguments.get("chapter_id") or context.get("chapter_id") or "").strip()
            if not chapter_id:
                raise AgentError("抽卡需要先打开一个章节")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            result = narrative.create_card_set(
                chapter_id=chapter_id,
                expected_revision_id=context.get("revision_id") or None,
                count=int(arguments.get("count") or 3),
                seed=arguments.get("seed"),
                context_manifest={"fingerprint": context.get("fingerprint", ""), "manifest": context.get("sources", [])},
            )
            return {
                **result,
                "instruction": str(arguments.get("instruction") or "").strip(),
                "next_actions": ["select_card", "lock_card", "replace_card", "generate_direction"],
                "author_confirmation_required": False,
            }
        if tool_name in {"select_card", "lock_card", "replace_card"}:
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            card_set_id = str(arguments.get("card_set_id") or "").strip()
            card_id = str(arguments.get("card_id") or "").strip()
            if not card_set_id or not card_id:
                raise AgentError("卡片操作需要 card_set_id 和 card_id")
            if tool_name == "select_card":
                return {
                    "card_set": narrative.select_card(card_set_id, card_id),
                    "next_actions": ["lock_card", "replace_card", "generate_direction"],
                    "workflow": self._workflow(
                        str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}"),
                        stage="direction",
                        status="awaiting_author",
                        next_actions=["generate_direction", "review_continuity"],
                        tool_trace=["select_card"],
                    ),
                    "author_confirmation_required": False,
                }
            if tool_name == "lock_card":
                return {
                    **narrative.update_card(card_set_id, card_id, locked=bool(arguments.get("locked", True))),
                    "next_actions": ["select_card", "replace_card", "generate_direction"],
                    "workflow": self._workflow(
                        str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}"),
                        stage="await_card_selection",
                        status="awaiting_author",
                        next_actions=["select_card", "replace_card", "generate_direction"],
                        tool_trace=["lock_card"],
                    ),
                    "author_confirmation_required": False,
                }
            return {
                "card": narrative.replace_card(card_set_id, card_id, seed=arguments.get("seed")),
                "next_actions": ["select_card", "lock_card", "generate_direction"],
                "workflow": self._workflow(
                    str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}"),
                    stage="await_card_selection",
                    status="awaiting_author",
                    next_actions=["select_card", "lock_card", "generate_direction"],
                    tool_trace=["replace_card"],
                ),
                "author_confirmation_required": False,
            }
        if tool_name in {"generate_direction", "generate_outline", "generate_draft", "review_continuity"}:
            chapter_id = str(arguments.get("chapter_id") or context.get("chapter_id") or "").strip()
            if not chapter_id:
                raise AgentError("生成任务需要先打开一个章节")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            card_set_id = str(arguments.get("card_set_id") or "").strip() or None
            selected_card_id = str(arguments.get("selected_card_id") or "").strip() or None
            if card_set_id is None and tool_name in {"generate_direction", "generate_outline", "generate_draft"}:
                latest = narrative.list_card_sets(chapter_id=chapter_id, limit=1)
                if latest:
                    card_set_id = latest[0].get("card_set", {}).get("id") if isinstance(latest[0], dict) else None
                    selected_card_id = selected_card_id or (latest[0].get("card_set", {}).get("selected_card_id") if isinstance(latest[0], dict) else None)
            kind = tool_name.removeprefix("generate_")
            if tool_name == "review_continuity":
                kind = "review"
            run = narrative.create_run(
                chapter_id=chapter_id,
                kind=kind,
                card_set_id=card_set_id,
                selected_card_id=selected_card_id,
                author_instruction=str(arguments.get("instruction") or "").strip(),
                context_manifest={"fingerprint": context.get("fingerprint", ""), "manifest": context.get("sources", [])},
                idempotency_key=str(arguments.get("idempotency_key") or "").strip() or None,
            )
            next_actions = {
                "direction": ["generate_outline", "review_continuity"],
                "outline": ["generate_draft", "review_continuity"],
                "draft": ["review_continuity", "apply_draft"],
                "review": ["open_findings"],
            }.get(kind, [])
            return {
                "run": run,
                "kind": kind,
                "status": run.get("status", "queued"),
                "next_actions": next_actions,
                "workflow": self._workflow(
                    str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}"),
                    stage=kind,
                    status="awaiting_task" if run.get("status") in {"queued", "running"} else "awaiting_author",
                    next_actions=next_actions,
                    tool_trace=[tool_name],
                    run_id=run.get("id", ""),
                ),
                "author_confirmation_required": False,
            }
        if tool_name == "get_task_status":
            run_id = str(arguments.get("run_id") or "").strip()
            if not run_id:
                raise AgentError("任务状态查询需要 run_id")
            run = NarrativeStore(store, notes_root=self.notes_root or store.vault_root).get_run(run_id)
            run_status = str(run.get("status") or "unknown")
            next_actions = ["cancel"] if run_status in {"queued", "running"} else (["retry"] if run_status in {"failed", "canceled", "stale", "unknown"} else [])
            return {
                "run": run,
                "next_actions": next_actions,
                "workflow": self._workflow(
                    str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}"),
                    stage="task",
                    status="awaiting_task" if run_status in {"queued", "running"} else "awaiting_author",
                    next_actions=next_actions,
                    tool_trace=["get_task_status"],
                    run_id=run_id,
                ),
                "author_confirmation_required": False,
            }
        if tool_name == "check_delivery":
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            return {
                **narrative.preview_delivery(format=str(arguments.get("format") or "markdown")),
                "next_actions": ["open_delivery"],
                "author_confirmation_required": False,
            }
        if tool_name == "promote_draft_to_chapter":
            note_path = str(arguments.get("note_path") or context.get("note_path") or "").strip()
            if not note_path:
                raise AgentError("草稿转章节需要 note_path")
            adapter = self._chapter_adapter()
            existing = next((item for item in adapter.list() if item.get("note_path") == note_path), None)
            title = str(arguments.get("title") or Path(note_path).stem).strip()
            if not bool(arguments.get("confirm")):
                return {
                    "preview": True,
                    "note_path": note_path,
                    "title": title,
                    "status": str(arguments.get("status") or "drafting"),
                    "chapter": existing,
                    "next_actions": ["confirm_promote_draft"],
                    "author_confirmation_required": True,
                }
            content = arguments.get("content")
            if content is None:
                content = adapter._with_content({"note_path": note_path}).get("content", "") if existing else ""
            chapter = existing or adapter.create(
                note_path=note_path,
                title=title,
                content=str(content),
                status=str(arguments.get("status") or "drafting"),
            )
            return {
                "preview": False,
                "chapter": chapter,
                "next_actions": ["open_chapter"],
                "author_confirmation_required": False,
            }
        if tool_name == "apply_draft":
            candidate_id = str(arguments.get("candidate_id") or "").strip()
            if not candidate_id:
                raise AgentError("应用草稿需要 candidate_id")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            candidate = narrative.get_candidate(candidate_id)
            if not bool(arguments.get("confirm")):
                return {
                    "preview": True,
                    "candidate": candidate,
                    "next_actions": ["confirm_apply_draft", "reject_draft"],
                    "author_confirmation_required": True,
                }
            return {
                "preview": False,
                **narrative.apply_draft(
                    candidate_id,
                    adapter=self._chapter_adapter(),
                    author=str(arguments.get("author") or "author"),
                    expected_revision_id=arguments.get("expected_revision_id") or context.get("revision_id") or None,
                    author_message=str(arguments.get("author_message") or "").strip(),
                ),
                "next_actions": ["review_continuity", "check_delivery"],
                "author_confirmation_required": False,
            }
        raise AgentError(f"unsupported agent tool: {tool_name}")

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        store = self._require_project()
        return NarrativeStore(store, notes_root=self.notes_root or store.vault_root).cancel_run(str(run_id or "").strip())

    def retry_run(self, run_id: str, *, idempotency_key: str) -> dict[str, Any]:
        store = self._require_project()
        key = str(idempotency_key or "").strip()
        if not key:
            raise AgentError("重试任务需要 idempotency_key")
        return NarrativeStore(store, notes_root=self.notes_root or store.vault_root).retry_run(
            str(run_id or "").strip(), idempotency_key=key
        )

    def reply(
        self,
        *,
        project_id: str,
        session_id: str,
        content: str,
        intent: str = "",
        context_payload: Mapping[str, Any] | None = None,
        arguments: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        text = str(content or "").strip()
        if not text:
            raise AgentError("message content is required")
        context = self.context_snapshot(context_payload, content=text)
        context["history"] = self._recent_history(project_id, session_id)
        user = self.store.add_message(
            project_id=project_id,
            session_id=session_id,
            role="user",
            content={"type": "text", "text": text},
            context_snapshot=context,
        )
        tool_name = self.infer_intent(text, intent)
        tool_arguments = dict(arguments or {})
        tool_arguments.setdefault("message", text)
        if tool_name == "search_project" and not tool_arguments.get("query"):
            tool_arguments["query"] = str((context_payload or {}).get("query") or text).strip()
        tool_call = None
        try:
            result = self.run_tool(tool_name, tool_arguments, context)
            tool_call_status = "succeeded"
            error = None
            assistant_content = {
                "type": "tool_result",
                "tool_name": tool_name,
                "status": "succeeded",
                "result": result,
                "next_actions": result.get("next_actions", []) if isinstance(result, dict) else [],
                "author_confirmation_required": bool(result.get("author_confirmation_required", False)) if isinstance(result, dict) else False,
            }
        except (AgentError, NarrativeError, StoryStateError, ProviderError, ValueError, TypeError) as exc:
            tool_call_status = "failed"
            error = {"code": getattr(exc, "code", "agent_tool_failed"), "message": str(exc)}
            result = None
            assistant_content = {
                "type": "tool_result",
                "tool_name": tool_name,
                "status": "failed",
                "result": None,
                "error": error,
                "next_actions": ["retry"],
            }
        assistant = self.store.add_message(
            project_id=project_id,
            session_id=session_id,
            role="assistant",
            content=assistant_content,
            context_snapshot=context,
        )
        tool_call = self.store.add_tool_call(
            project_id=project_id,
            session_id=session_id,
            message_id=assistant["id"],
            tool_name=tool_name,
            arguments=tool_arguments,
            status=tool_call_status,
            result=result,
            error=error,
        )
        return {
            "project_id": project_id,
            "session_id": session_id,
            "user": user,
            "assistant": assistant,
            "tool_call": tool_call,
            "context_snapshot": context,
        }
