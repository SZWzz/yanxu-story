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

from .ai import InvalidModelOutput, ModelRequest, ProviderError, provider_for
from .context_builder import build_context
from .story_narrative import NarrativeError, NarrativeStore
from .story_documents import ChapterDocumentAdapter
from .story_job_worker import StoryJobWorker
from .story_knowledge import build_unified_graph
from .story_rag import retrieve_story_context
from .story_state import ENTITY_KINDS, RELATION_TYPES, StoryStateError, StoryStateStore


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
        "get_story_entities",
        "get_story_relationships",
        "get_story_facts",
        "get_story_threads",
        "get_graph_context",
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
        "generate_setting_candidates",
        "list_setting_candidates",
        "apply_setting_candidate",
        "reject_setting_candidate",
        "check_delivery",
        "promote_draft_to_chapter",
        "apply_draft",
    }

    def __init__(self, store: AgentStore, *, project_store: StoryStateStore | None = None, notes_root: str | Path | None = None) -> None:
        self.store = store
        self.project_store = project_store
        self.notes_root = Path(notes_root).expanduser().resolve() if notes_root else None

    @staticmethod
    def _request_profile(model: Any = "", reasoning_effort: Any = "") -> dict[str, str]:
        allowed = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
        effort = str(reasoning_effort or "none").strip().lower()
        if effort not in allowed:
            effort = "none"
        return {
            "model": str(model or "").strip()[:160],
            "reasoning_effort": effort,
        }

    @staticmethod
    def _attachments(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, (list, tuple)):
            return []
        attachments: list[dict[str, Any]] = []
        total_chars = 0
        for item in value[:5]:
            if not isinstance(item, Mapping):
                continue
            name = str(item.get("name") or "附件").strip()[:160]
            mime_type = str(item.get("type") or "text/plain").strip()[:120]
            text = str(item.get("text") or "")
            remaining = max(0, 20_000 - total_chars)
            text = text[: min(8_000, remaining)]
            total_chars += len(text)
            try:
                size = max(0, int(item.get("size") or len(text)))
            except (TypeError, ValueError):
                size = len(text)
            attachments.append({"name": name, "type": mime_type, "size": size, "text": text})
            if total_chars >= 20_000:
                break
        return attachments

    @staticmethod
    def _activity_trace(
        *,
        tool_name: str,
        tool_status: str,
        context: Mapping[str, Any],
        result: Any = None,
        error: Mapping[str, Any] | None = None,
        request_profile: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        sources = context.get("sources") or []
        trace: list[dict[str, Any]] = [{
            "id": "context",
            "type": "thinking",
            "status": "completed",
            "label": "读取项目上下文",
            "detail": f"已整理 {len(sources)} 个来源，并保留当前项目的故事线、人物、关系和世界设定。",
        }]
        profile = dict(request_profile or {})
        if tool_name == "ask_agent":
            trace.append({
                "id": "model",
                "type": "thinking",
                "status": "completed" if tool_status == "succeeded" else "failed",
                "label": "准备模型请求",
                "detail": "模型已收到当前上下文" + (f"，推理强度：{profile.get('reasoning_effort')}。" if profile.get("reasoning_effort") not in {None, "", "none"} else "。"),
                "model": profile.get("model", ""),
            })
        tool_detail = f"工具 {tool_name} 已{'完成' if tool_status == 'succeeded' else '失败'}。"
        if isinstance(error, Mapping):
            code = str(error.get("code") or "agent_tool_failed")
            tool_detail = f"工具 {tool_name} 未完成（{code}）。"
        trace.append({
            "id": "tool",
            "type": "tool",
            "status": tool_status,
            "tool_name": tool_name,
            "label": tool_name,
            "detail": tool_detail,
        })
        if isinstance(result, Mapping) and result.get("author_confirmation_required"):
            final_detail = "结果已准备好，等待作者确认后才会写入。"
        elif tool_status == "succeeded":
            final_detail = "结果已整理到会话中。"
        else:
            final_detail = "本次操作没有写入正文或故事正典。"
        trace.append({
            "id": "result",
            "type": "thinking",
            "status": "completed" if tool_status == "succeeded" else "failed",
            "label": "整理可审阅结果",
            "detail": final_detail,
        })
        return trace

    def context_snapshot(self, payload: Mapping[str, Any] | None = None, *, content: str = "") -> dict[str, Any]:
        raw = dict(payload or {})
        chapter_id = str(raw.get("chapter_id") or "").strip()
        note_path = str(raw.get("note_path") or "").strip().replace("\\", "/")
        page = str(raw.get("page") or "workspace").strip()
        selection = str(raw.get("selection") or "")[:4000]
        requested_scope = str(raw.get("scope") or ("chapter" if chapter_id else "project")).strip()
        # The Agent is a global project surface. The open chapter remains a
        # high-priority source, but it must be accompanied by the project's
        # story-line, relationship, character, world and canon records.
        scope = "project"
        snapshot: dict[str, Any] = {
            "project_id": self.project_store.project_id if self.project_store else "",
            "page": page,
            "note_path": note_path,
            "chapter_id": chapter_id,
            "revision_id": "",
            "selection": selection,
            "scope": scope,
            "requested_scope": requested_scope,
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
                max_chars=16_000,
                scope=scope,
            )
            snapshot["sources"] = bundle.get("visible_sources", [])[:30]
            snapshot["model_input"] = bundle.get("model_input", "")[:12000]
            snapshot["fingerprint"] = bundle.get("fingerprint", "")
            snapshot["retrieval_mode"] = bundle.get("retrieval_mode", "hybrid")
            snapshot["provider_status"] = bundle.get("provider_status", "offline")
            snapshot["retrieval"] = bundle.get("retrieval", {})
            snapshot["retrieval_index"] = bundle.get("retrieval_index", {})
            snapshot["reranker"] = bundle.get("reranker", {})
            snapshot["graph_result_count"] = bundle.get("graph_result_count", 0)
            snapshot["project_summary"] = bundle.get("project_summary", {})
            snapshot["budget"] = bundle.get("budget", {})
        except (StoryStateError, OSError, ValueError):
            snapshot["fingerprint"] = f"project:{self.project_store.project_id}:{snapshot['chapter_id']}"
        return snapshot

    @staticmethod
    def infer_intent(content: str, explicit: str = "") -> str:
        if explicit:
            # Preserve an explicit tool name so unsupported requests produce
            # a truthful tool error instead of silently taking another path.
            return explicit
        text = str(content or "").strip().lower()
        if any(token in text for token in ("生成设定", "生成世界", "生成世界观", "补充人物", "补充关系", "创建人物候选", "setting candidate")):
            return "generate_setting_candidates"
        if any(token in text for token in ("图谱", "知识图谱", "knowledge graph", "graph context")):
            return "get_graph_context"
        if any(token in text for token in ("故事线", "故事線", "剧情线", "线程", "storyline", "story threads", "threads")):
            return "get_story_threads"
        if any(token in text for token in ("关系列表", "查看关系", "人物关系", "有哪些关系", "relationships")):
            return "get_story_relationships"
        if any(token in text for token in ("事实列表", "查看事实", "有哪些事实", "事实", "facts")):
            return "get_story_facts"
        if any(token in text for token in ("人物列表", "查看人物", "有哪些人物", "人物", "角色", "世界观", "世界设定", "story setting", "characters", "entities")):
            return "get_story_entities"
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

    @staticmethod
    def _bounded_limit(arguments: Mapping[str, Any], *, default: int, maximum: int) -> int:
        raw = arguments.get("limit", default)
        try:
            limit = int(raw)
        except (TypeError, ValueError) as exc:
            raise AgentError("limit 必须是整数") from exc
        if not 1 <= limit <= maximum:
            raise AgentError(f"limit 必须在 1 到 {maximum} 之间")
        return limit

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

    @staticmethod
    def _normalize_model_cards(output: Any, count: int) -> list[dict[str, Any]]:
        payload = output.get("cards") if isinstance(output, Mapping) else output
        if not isinstance(payload, list) or len(payload) != count:
            raise InvalidModelOutput(f"card output must contain exactly {count} cards")
        normalized: list[dict[str, Any]] = []
        allowed_types = {"event", "conflict", "reveal", "cost", "image"}
        for index, raw_card in enumerate(payload, start=1):
            if not isinstance(raw_card, Mapping):
                raise InvalidModelOutput(f"card {index} must be an object")
            card_type = str(raw_card.get("type") or "").strip().lower()
            title = str(raw_card.get("title") or "").strip()
            premise = str(raw_card.get("premise") or "").strip()
            if card_type not in allowed_types:
                raise InvalidModelOutput(f"card {index} has an unsupported type")
            if not title or not premise:
                raise InvalidModelOutput(f"card {index} must include title and premise")

            def _string_list(value: Any) -> list[str]:
                if not isinstance(value, list):
                    return []
                return [str(item).strip() for item in value if str(item).strip()]

            normalized.append({
                "type": card_type,
                "title": title,
                "premise": premise,
                "instruction": str(raw_card.get("instruction") or "").strip(),
                "beats": _string_list(raw_card.get("beats")),
                "entity_impacts": _string_list(raw_card.get("entity_impacts")),
                "thread_impacts": _string_list(raw_card.get("thread_impacts")),
                "continuity_risks": _string_list(raw_card.get("continuity_risks")),
            })
        return normalized

    def _draw_cards_with_provider(
        self,
        store: StoryStateStore,
        narrative: NarrativeStore,
        *,
        chapter_id: str,
        count: int,
        context: Mapping[str, Any],
        instruction: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        request_profile = context.get("request_profile") or {}
        selected_model = str(request_profile.get("model") or "").strip()
        provider = provider_for(store, model_override=selected_model) if selected_model else provider_for(store)
        chapter = narrative._chapter(chapter_id)
        provider_name = str(getattr(provider, "name", "") or "")
        generation: dict[str, str] = {
            "source": "builtin" if provider_name in {"", "offline"} else "model",
            "provider": provider_name or "offline",
            "model": str(getattr(provider, "model", "") or ""),
        }
        manifest = {
            "fingerprint": context.get("fingerprint", ""),
            "manifest": context.get("sources", []),
            "generation": generation,
        }
        if generation["source"] == "builtin":
            return narrative.create_card_set(
                chapter_id=chapter_id,
                expected_revision_id=context.get("revision_id") or None,
                count=count,
                seed=None,
                context_manifest=manifest,
            ), generation

        chapter_content = str(chapter.get("content") or "").strip()
        if not chapter_content:
            chapter_content = narrative._chapter_content(chapter) or ""
        prompt_payload = {
            "task": "draw_narrative_cards",
            "count": count,
            "allowed_types": ["event", "conflict", "reveal", "cost", "image"],
            "chapter": {
                "id": chapter_id,
                "title": chapter.get("title", "本章"),
                "revision_id": chapter.get("current_revision_id", ""),
                "content": chapter_content,
            },
            "context_input": str(context.get("model_input") or "")[:12000],
            "author_instruction": instruction,
            "response_contract": {
                "cards": "exactly count objects",
                "card_fields": ["type", "title", "premise", "instruction", "beats", "entity_impacts", "thread_impacts", "continuity_risks"],
                "no_markdown": True,
            },
        }
        model_result = provider.generate(ModelRequest(
            task="cards",
            prompt=json.dumps(prompt_payload, ensure_ascii=False, sort_keys=True),
            output_mode="json",
            project_id=store.project_id,
            input_fingerprint=str(context.get("fingerprint") or ""),
            chapter_id=chapter_id,
            chapter_revision_id=str(context.get("revision_id") or chapter.get("current_revision_id") or ""),
            max_tokens=2400,
            metadata={
                "agent": True,
                "surface": "narrative-card-set",
                "reasoning_effort": str(request_profile.get("reasoning_effort") or "none"),
            },
        ))
        generated_cards = self._normalize_model_cards(model_result.output, count)
        generation = {
            "source": "model",
            "provider": str(model_result.provider or generation["provider"]),
            "model": str(model_result.model or generation["model"]),
        }
        manifest["generation"] = generation
        return narrative.create_card_set(
            chapter_id=chapter_id,
            expected_revision_id=context.get("revision_id") or None,
            count=count,
            seed=None,
            context_manifest=manifest,
            card_contents=generated_cards,
        ), generation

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
                "retrieval_mode": context.get("retrieval_mode", "hybrid"),
                "provider_status": context.get("provider_status", "offline"),
                "retrieval": context.get("retrieval", {}),
                "retrieval_index": context.get("retrieval_index", {}),
                "reranker": context.get("reranker", {}),
                "graph_result_count": context.get("graph_result_count", 0),
                "project_summary": context.get("project_summary", {}),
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
                raise AgentError("本章创作计划需要先打开一个章节", code="chapter_context_required")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            workflow_id = str(arguments.get("workflow_id") or f"workflow_{uuid.uuid4().hex}").strip()
            card_sets = narrative.list_card_sets(chapter_id=chapter_id, limit=1)
            tool_trace = ["plan_workflow"]
            card_result = card_sets[0] if card_sets else None
            existing_card_set = card_result.get("card_set") if isinstance(card_result, dict) else {}
            existing_generation = (existing_card_set.get("context_manifest") or {}).get("generation", {})
            request_profile = context.get("request_profile") or {}
            selected_model = str(request_profile.get("model") or "").strip()
            configured_provider = provider_for(store, model_override=selected_model) if selected_model else provider_for(store)
            configured_generation = {
                "source": "builtin" if str(getattr(configured_provider, "name", "") or "") in {"", "offline"} else "model",
                "provider": str(getattr(configured_provider, "name", "") or "offline"),
                "model": str(getattr(configured_provider, "model", "") or ""),
            }
            reuse_existing = bool(card_result and (
                existing_card_set.get("selected_card_id")
                or (
                    existing_generation.get("source") == configured_generation["source"]
                    and existing_generation.get("provider", configured_generation["provider"]) == configured_generation["provider"]
                    and existing_generation.get("model", configured_generation["model"]) == configured_generation["model"]
                )
            ))
            if not reuse_existing:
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
                "generation": card_result.get("generation") or (card_set.get("context_manifest") or {}).get("generation", {}),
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
            retrieval = retrieve_story_context(
                self.notes_root or store.vault_root,
                store,
                query,
                limit=20,
                include_story_data=True,
            ) if query else {
                "results": [],
                "story_results": [],
                "graph_results": [],
                "trace": {"mode": "hybrid", "status": "empty_query"},
                "reranker": {"status": "skipped", "reason": "empty_query"},
            }
            return {
                "query": query,
                "results": retrieval.get("results", []),
                "story_results": retrieval.get("story_results", []),
                "graph_results": retrieval.get("graph_results", []),
                "retrieval": retrieval.get("trace", {}),
                "reranker": retrieval.get("reranker", {}),
                "next_actions": ["open_result"],
            }
        if tool_name == "get_story_entities":
            entity_id = str(arguments.get("entity_id") or "").strip()
            if entity_id:
                entity = store.get_entity(entity_id)
                if entity is None:
                    raise AgentError("未找到指定故事对象", code="story_entity_not_found")
                entities = [entity]
            else:
                kind = str(arguments.get("kind") or "").strip() or None
                query = str(arguments.get("query") or "").strip() or None
                status = str(arguments.get("status") or "active").strip() or None
                limit = self._bounded_limit(arguments, default=50, maximum=200)
                entities = store.list_entities(kind=kind, query=query, status=status, limit=limit)
            options = [
                {
                    "id": item["id"],
                    "project_id": item["project_id"],
                    "kind": item["kind"],
                    "label": item["name"],
                    "aliases": item["aliases"],
                    "definition": item["summary"],
                    "status": item["status"],
                    "matched_by": "id" if entity_id else "definition",
                }
                for item in entities
            ]
            return {
                "entities": entities,
                "options": options,
                "entity_kinds": sorted(ENTITY_KINDS),
                "filters": {
                    "entity_id": entity_id,
                    "kind": str(arguments.get("kind") or ""),
                    "query": str(arguments.get("query") or ""),
                    "status": str(arguments.get("status") or "active"),
                },
                "next_actions": ["get_story_relationships", "get_story_facts", "get_story_threads", "get_graph_context"],
                "author_confirmation_required": False,
            }
        if tool_name == "get_story_relationships":
            entity_id = str(arguments.get("entity_id") or "").strip() or None
            source_entity_id = str(arguments.get("source_entity_id") or "").strip() or None
            target_entity_id = str(arguments.get("target_entity_id") or "").strip() or None
            relation_type = str(arguments.get("relation_type") or "").strip() or None
            status = str(arguments.get("status") or "").strip() or None
            relationships = store.list_relationships(
                entity_id=entity_id,
                source_entity_id=source_entity_id,
                target_entity_id=target_entity_id,
                relation_type=relation_type,
                status=status,
            )
            entities_by_id = {item["id"]: item for item in store.list_entities(status=None)}
            enriched = []
            limit = self._bounded_limit(arguments, default=100, maximum=200)
            for relationship in relationships[:limit]:
                item = dict(relationship)
                item["source_entity"] = entities_by_id.get(relationship["source_entity_id"])
                item["target_entity"] = entities_by_id.get(relationship["target_entity_id"])
                enriched.append(item)
            return {
                "relationships": enriched,
                "relation_types": [
                    {"id": relation_id, **definition}
                    for relation_id, definition in RELATION_TYPES.items()
                ],
                "filters": {
                    "entity_id": entity_id or "",
                    "source_entity_id": source_entity_id or "",
                    "target_entity_id": target_entity_id or "",
                    "relation_type": relation_type or "",
                    "status": status or "",
                },
                "next_actions": ["get_story_entities", "get_story_facts", "get_story_threads", "get_graph_context"],
                "author_confirmation_required": False,
            }
        if tool_name == "get_story_facts":
            entity_id = str(arguments.get("entity_id") or "").strip() or None
            predicate = str(arguments.get("predicate") or "").strip() or None
            status = str(arguments.get("status") or "").strip() or None
            facts = store.list_facts(entity_id=entity_id, predicate=predicate, status=status)
            entities_by_id = {item["id"]: item for item in store.list_entities(status=None)}
            enriched = []
            limit = self._bounded_limit(arguments, default=100, maximum=200)
            for fact in facts[:limit]:
                item = dict(fact)
                item["subject_entity"] = entities_by_id.get(fact["subject_entity_id"])
                item["object_entity"] = entities_by_id.get(fact["object_entity_id"]) if fact.get("object_entity_id") else None
                enriched.append(item)
            return {
                "facts": enriched,
                "filters": {
                    "entity_id": entity_id or "",
                    "predicate": predicate or "",
                    "status": status or "",
                },
                "next_actions": ["get_story_entities", "get_story_relationships", "get_story_threads", "get_graph_context"],
                "author_confirmation_required": False,
            }
        if tool_name == "get_story_threads":
            status = str(arguments.get("status") or "").strip() or None
            query = str(arguments.get("query") or "").strip().casefold()
            limit = self._bounded_limit(arguments, default=100, maximum=200)
            threads = store.list_threads(status=status)
            if query:
                threads = [
                    item for item in threads
                    if query in str(item.get("title") or "").casefold()
                    or query in str(item.get("summary") or "").casefold()
                ]
            return {
                "threads": threads[:limit],
                "filters": {
                    "status": status or "",
                    "query": str(arguments.get("query") or ""),
                    "limit": limit,
                },
                "next_actions": ["get_story_entities", "get_story_relationships", "get_story_facts", "get_graph_context"],
                "author_confirmation_required": False,
            }
        if tool_name == "get_graph_context":
            view = str(arguments.get("view") or "unified").strip() or "unified"
            def _list_argument(name: str) -> list[str]:
                value = arguments.get(name) or []
                if isinstance(value, str):
                    value = value.split(",")
                if not isinstance(value, (list, tuple, set)):
                    raise AgentError(f"{name} must be a list")
                return [str(item).strip() for item in value if str(item).strip()]

            graph = build_unified_graph(
                self.notes_root or store.vault_root,
                store,
                view=view,
                node_types=_list_argument("node_types"),
                edge_types=_list_argument("edge_types"),
                tag=str(arguments.get("tag") or "").strip() or None,
                root=str(arguments.get("root") or "").strip() or None,
                depth=int(arguments.get("depth") or 1),
                query=str(arguments.get("query") or ""),
                limit=self._bounded_limit(arguments, default=200, maximum=1000),
            )
            return {
                "graph": graph,
                "next_actions": ["get_story_entities", "get_story_relationships", "get_story_facts", "get_story_threads"],
                "author_confirmation_required": False,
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
            request_profile = context.get("request_profile") or {}
            selected_model = str(request_profile.get("model") or "").strip()
            model_provider = provider_for(store, model_override=selected_model) if selected_model else provider_for(store)
            model_result = model_provider.generate(ModelRequest(
                task="agent",
                prompt=prompt,
                output_mode="text",
                project_id=store.project_id,
                input_fingerprint=str(context.get("fingerprint") or ""),
                chapter_id=str(context.get("chapter_id") or "") or None,
                chapter_revision_id=str(context.get("revision_id") or "") or None,
                metadata={
                    "agent": True,
                    "page": context.get("page", "workspace"),
                    "reasoning_effort": str(request_profile.get("reasoning_effort") or "none"),
                },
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
            count = int(arguments.get("count") or 3)
            instruction = str(arguments.get("instruction") or arguments.get("message") or "").strip()
            result, generation = self._draw_cards_with_provider(
                store,
                narrative,
                chapter_id=chapter_id,
                count=count,
                context=context,
                instruction=instruction,
            )
            return {
                **result,
                "generation": generation,
                "instruction": instruction,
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
        if tool_name == "generate_setting_candidates":
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            supplied_context = arguments.get("context_manifest")
            if isinstance(supplied_context, Mapping) and supplied_context.get("fingerprint"):
                context_manifest = dict(supplied_context)
            else:
                context_bundle = build_context(
                    self.notes_root or store.vault_root,
                    store,
                    scene="relationship_analysis",
                    query=str(arguments.get("query") or ""),
                    tag_filters=arguments.get("tag_filters") or [],
                    source_ids=arguments.get("source_ids") or [],
                    max_chars=int(arguments.get("max_chars") or 12_000),
                    scope="project",
                )
                context_manifest = {
                    "fingerprint": context_bundle["fingerprint"],
                    "manifest": context_bundle["manifest"],
                    "budget": context_bundle["budget"],
                    "model_input": context_bundle["model_input"],
                    "scene": context_bundle["scene"],
                    "scope": context_bundle["scope"],
                }
            run = narrative.create_run(
                chapter_id="",
                kind="setting",
                author_instruction=str(arguments.get("instruction") or arguments.get("message") or "").strip(),
                context_manifest=context_manifest,
                story_commit_id=arguments.get("story_commit_id"),
                idempotency_key=arguments.get("idempotency_key"),
                max_tokens=arguments.get("max_tokens"),
            )
            if arguments.get("run", True) is True and run.get("job") and run["job"].get("status") == "queued":
                StoryJobWorker(
                    store,
                    worker_id=str(arguments.get("worker_id") or "storyide-agent-worker"),
                    lease_seconds=int(arguments.get("lease_seconds") or 120),
                ).run_once(run["job"]["id"])
                run = narrative.sync_run(run["id"])
            candidates = (
                narrative.stage_setting_candidates(run["id"])["candidates"]
                if run.get("status") == "succeeded"
                else []
            )
            manifest = context_manifest.get("manifest")
            sources = manifest.get("sources", []) if isinstance(manifest, Mapping) else (manifest if isinstance(manifest, list) else [])
            run_status = str(run.get("status") or "unknown")
            if run_status in {"queued", "running"}:
                next_actions = ["get_task_status", "cancel"]
            elif run_status == "succeeded":
                next_actions = ["apply_setting_candidate", "reject_setting_candidate"]
            else:
                next_actions = ["get_task_status", "retry"]
            return {
                "run": run,
                "candidates": candidates,
                "context": {
                    "fingerprint": context_manifest.get("fingerprint", ""),
                    "scope": context_manifest.get("scope", "project"),
                    "sources": sources,
                },
                "next_actions": next_actions,
                "author_confirmation_required": False,
            }
        if tool_name == "list_setting_candidates":
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            status = str(arguments.get("status") or "staged").strip() or None
            limit = self._bounded_limit(arguments, default=50, maximum=200)
            candidates = narrative.list_setting_candidates(
                run_id=str(arguments.get("run_id") or "").strip() or None,
                status=status,
                limit=limit,
            )
            return {
                "candidates": candidates,
                "filters": {"run_id": str(arguments.get("run_id") or ""), "status": status or "", "limit": limit},
                "next_actions": ["apply_setting_candidate", "reject_setting_candidate"] if candidates else ["generate_setting_candidates"],
                "author_confirmation_required": False,
            }
        if tool_name == "apply_setting_candidate":
            candidate_id = str(arguments.get("candidate_id") or "").strip()
            if not candidate_id:
                raise AgentError("应用设定候选需要 candidate_id")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            candidate = narrative.get_setting_candidate(candidate_id)
            if arguments.get("confirm") is not True:
                return {
                    "preview": True,
                    "candidate": candidate,
                    "next_actions": ["confirm_apply_setting_candidate", "reject_setting_candidate"],
                    "author_confirmation_required": True,
                }
            return {
                "preview": False,
                **narrative.apply_setting_candidate(
                    candidate_id,
                    author=str(arguments.get("author") or "author"),
                    author_message=str(arguments.get("author_message") or "").strip(),
                ),
                "next_actions": ["get_story_entities", "get_story_relationships", "get_story_facts", "get_story_threads", "get_graph_context"],
                "author_confirmation_required": False,
            }
        if tool_name == "reject_setting_candidate":
            candidate_id = str(arguments.get("candidate_id") or "").strip()
            if not candidate_id:
                raise AgentError("拒绝设定候选需要 candidate_id")
            narrative = NarrativeStore(store, notes_root=self.notes_root or store.vault_root)
            candidate = narrative.reject_setting_candidate(candidate_id)
            return {
                "candidate": candidate,
                "next_actions": ["list_setting_candidates"],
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
            if arguments.get("confirm") is not True:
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
            if arguments.get("confirm") is not True:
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
        model: str = "",
        reasoning_effort: str = "none",
        attachments: Any = None,
    ) -> dict[str, Any]:
        text = str(content or "").strip()
        if not text:
            raise AgentError("message content is required")
        tool_name = self.infer_intent(text, intent)
        snapshot_payload = dict(context_payload or {})
        if not str(snapshot_payload.get("query") or "").strip() and tool_name in {
            "ask_agent",
            "search_project",
            "get_current_context",
            "generate_setting_candidates",
        }:
            snapshot_payload["query"] = text[:500]
        request_profile = self._request_profile(model, reasoning_effort)
        normalized_attachments = self._attachments(attachments)
        context = self.context_snapshot(snapshot_payload, content=text)
        context["request_profile"] = request_profile
        if normalized_attachments:
            context["attachments"] = normalized_attachments
            attachment_input = "\n\n附件参考：\n" + "\n".join(
                f"[{item['name']}]\n{item['text']}" for item in normalized_attachments if item.get("text")
            )
            context["model_input"] = (str(context.get("model_input") or "") + attachment_input)[:12000]
        context["history"] = self._recent_history(project_id, session_id)
        user = self.store.add_message(
            project_id=project_id,
            session_id=session_id,
            role="user",
            content={"type": "text", "text": text},
            context_snapshot=context,
        )
        tool_arguments = dict(arguments or {})
        tool_arguments.setdefault("message", text)
        if tool_name == "search_project" and not tool_arguments.get("query"):
            tool_arguments["query"] = str((context_payload or {}).get("query") or text).strip()
        tool_call = None
        try:
            result = self.run_tool(tool_name, tool_arguments, context)
            tool_call_status = "succeeded"
            error = None
            activity_trace = self._activity_trace(
                tool_name=tool_name,
                tool_status=tool_call_status,
                context=context,
                result=result,
                request_profile=request_profile,
            )
            assistant_content = {
                "type": "tool_result",
                "tool_name": tool_name,
                "status": "succeeded",
                "result": result,
                "activity_trace": activity_trace,
                "next_actions": result.get("next_actions", []) if isinstance(result, dict) else [],
                "author_confirmation_required": bool(result.get("author_confirmation_required", False)) if isinstance(result, dict) else False,
            }
        except (AgentError, NarrativeError, StoryStateError, ProviderError, ValueError, TypeError) as exc:
            tool_call_status = "failed"
            error = {"code": getattr(exc, "code", "agent_tool_failed"), "message": str(exc)}
            result = None
            activity_trace = self._activity_trace(
                tool_name=tool_name,
                tool_status=tool_call_status,
                context=context,
                error=error,
                request_profile=request_profile,
            )
            assistant_content = {
                "type": "tool_result",
                "tool_name": tool_name,
                "status": "failed",
                "result": None,
                "error": error,
                "activity_trace": activity_trace,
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
            "request_profile": request_profile,
            "activity_trace": activity_trace,
        }
