"""Author-controlled generation adapters for the PydanticAI tool surface.

The legacy AgentService still owns its synchronous compatibility workflow.  The
new runtime uses this small adapter so a model-visible generation call creates
only a durable, project-scoped artifact and never performs a nested provider
request in the Agent tool itself.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from .agent_policy import AgentPolicy, AgentPolicyError, normalized_arguments_hash
from .agent_runtime_store import AgentRuntimeStore, RuntimeStoreError
from .story_narrative import NarrativeError, NarrativeStore


_NARRATIVE_KINDS = {
    "generate_direction": "direction",
    "generate_outline": "outline",
    "generate_draft": "draft",
    "review_continuity": "review",
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


class AgentGenerationService:
    """Translate model-visible generation calls to durable Story services."""

    def __init__(
        self,
        *,
        service: Any,
        context: Mapping[str, Any],
        policy: AgentPolicy,
        notes_root: Any = None,
        runtime_store: AgentRuntimeStore | None = None,
        tool_call_id: str | None = None,
    ) -> None:
        self.service = service
        self.context = dict(context)
        self.policy = policy
        self.notes_root = notes_root
        project_store = getattr(service, "project_store", None)
        if project_store is None:
            raise AgentPolicyError("story project is not available", "project_not_open")
        self.project_store = project_store
        self.runtime_store = runtime_store or AgentRuntimeStore(project_store)
        self.tool_call_id = str(tool_call_id or "direct")[:200]

    @property
    def narrative(self) -> NarrativeStore:
        return NarrativeStore(
            self.project_store,
            notes_root=self.notes_root or self.project_store.vault_root,
        )

    def _idempotency(self, tool_name: str, arguments: Mapping[str, Any]) -> tuple[str, str]:
        args_hash = normalized_arguments_hash(arguments)
        return self.policy.derive_idempotency_key(
            tool_name=tool_name,
            tool_call_id=self.tool_call_id,
            arguments=arguments,
        ), args_hash

    def _context_manifest(self) -> dict[str, Any]:
        """Keep provenance needed by the existing narrative job contract."""

        allowed = (
            "project_id",
            "chapter_id",
            "revision_id",
            "scope",
            "fingerprint",
            "sources",
            "model_input",
            "manifest",
            "budget",
            "retrieval_mode",
            "provider_status",
            "retrieval",
            "retrieval_index",
            "reranker",
            "graph_result_count",
            "project_summary",
        )
        result = {key: self.context[key] for key in allowed if key in self.context}
        result["project_id"] = self.policy.project_id
        result.setdefault("scope", "project")
        result.setdefault("sources", [])
        result.setdefault("retrieval", {})
        result.setdefault("reranker", {})
        return result

    @staticmethod
    def _workflow(tool_name: str, *, chapter_id: str = "", run_id: str = "", card_set: Any = None) -> dict[str, Any]:
        return {
            "id": f"agent-workflow:{tool_name}:{chapter_id or 'project'}",
            "stage": tool_name.removeprefix("generate_") or tool_name,
            "status": "awaiting_task",
            "chapter_id": chapter_id,
            "run_id": run_id,
            "card_set": card_set,
            "next_actions": [],
        }

    def _operation_before(
        self,
        *,
        tool_name: str,
        arguments: Mapping[str, Any],
        key: str,
        args_hash: str,
        before: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.runtime_store.create_operation(
            project_id=self.policy.project_id,
            run_id=self.policy.run_id,
            tool_call_id=self.tool_call_id,
            kind=tool_name,
            args_hash=args_hash,
            idempotency_key=key,
            before=before or {"arguments": dict(arguments)},
        )

    @staticmethod
    def _operation_json(operation: Mapping[str, Any], key: str, default: Any) -> Any:
        value = operation.get(key, default)
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return default
        return value if isinstance(value, Mapping) else default

    def _queued_run(
        self,
        *,
        tool_name: str,
        arguments: Mapping[str, Any],
        chapter_id: str,
        kind: str,
        card_set_id: str | None = None,
        selected_card_id: str | None = None,
    ) -> dict[str, Any]:
        key, args_hash = self._idempotency(tool_name, arguments)
        operation = self._operation_before(tool_name=tool_name, arguments=arguments, key=key, args_hash=args_hash)
        previous_after = self._operation_json(operation, "after_json", {})
        previous_run_id = str(previous_after.get("run_id") or "").strip()
        if previous_run_id:
            existing = self.narrative.get_run(previous_run_id, sync_job=False)
            if existing:
                existing["task_reference"] = {"type": "narrative_run", "id": existing["id"], "job_id": existing.get("job_id")}
                existing["idempotent_replay"] = True
                return self._generation_result(tool_name, kind, existing, chapter_id, card_set_id)
        if operation.get("status") in {"failed", "outcome_unknown"}:
            error = self._operation_json(operation, "error_json", {})
            raise AgentPolicyError(
                str(error.get("message") or "generation operation cannot be replayed"),
                str(error.get("code") or "generation_operation_failed"),
            )
        manifest = self._context_manifest()
        manifest["generation_request"] = {
            "tool_name": tool_name,
            "arguments": dict(arguments),
        }
        run = self.narrative.create_run(
            chapter_id=chapter_id,
            kind=kind,
            card_set_id=card_set_id,
            selected_card_id=selected_card_id,
            author_instruction=str(arguments.get("instruction") or "").strip(),
            context_manifest=manifest,
            idempotency_key=key,
            max_tokens=arguments.get("max_tokens"),
        )
        self.runtime_store.update_operation(
            operation["id"],
            project_id=self.policy.project_id,
            status="committed",
            after={"run_id": run["id"], "job_id": (run.get("job") or {}).get("id"), "kind": kind},
        )
        run["task_reference"] = {"type": "narrative_run", "id": run["id"], "job_id": (run.get("job") or {}).get("id")}
        run["idempotent_replay"] = bool(run.get("id") != operation.get("id")) and bool(operation.get("status") == "committed")
        return self._generation_result(tool_name, kind, run, chapter_id, card_set_id)

    def _generation_result(
        self,
        tool_name: str,
        kind: str,
        run: Mapping[str, Any],
        chapter_id: str,
        card_set_id: str | None,
    ) -> dict[str, Any]:
        status = str(run.get("status") or "queued")
        return {
            "project_id": self.policy.project_id,
            "tool_name": tool_name,
            "kind": kind,
            "status": status,
            "task_id": run.get("id"),
            "task_reference": run.get("task_reference") or {"type": "narrative_run", "id": run.get("id")},
            "run": dict(run),
            "candidates": [],
            "context": {
                "fingerprint": self.context.get("fingerprint", ""),
                "scope": self.context.get("scope", "project"),
                "sources": self.context.get("sources", []),
                "retrieval": self.context.get("retrieval", {}),
                "reranker": self.context.get("reranker", {}),
            },
            "chapter_id": chapter_id,
            "card_set_id": card_set_id,
            "next_actions": ["get_task_status", "cancel"],
            "author_confirmation_required": False,
        }

    def _latest_card_selection(self, chapter_id: str, card_set_id: str | None, selected_card_id: str | None) -> tuple[str | None, str | None, Any]:
        if card_set_id:
            card_set = self.narrative.get_card_set(card_set_id)
            return card_set_id, selected_card_id or card_set["card_set"].get("selected_card_id"), card_set
        latest = self.narrative.list_card_sets(chapter_id=chapter_id, limit=1)
        if not latest:
            return None, selected_card_id, None
        card_set = latest[0]
        return card_set["card_set"]["id"], selected_card_id or card_set["card_set"].get("selected_card_id"), card_set

    def _draw_cards(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        chapter_id = str(arguments.get("chapter_id") or self.context.get("chapter_id") or "").strip()
        if not chapter_id:
            raise AgentPolicyError("card generation requires a chapter", "chapter_context_required")
        count = int(arguments.get("count") or 3)
        if not 1 <= count <= 5:
            raise AgentPolicyError("card count must be between 1 and 5", "invalid_tool_arguments")
        key, args_hash = self._idempotency("draw_cards", arguments)
        operation = self._operation_before(
            tool_name="draw_cards",
            arguments=arguments,
            key=key,
            args_hash=args_hash,
            before={"chapter_id": chapter_id, "count": count},
        )
        after = self._operation_json(operation, "after_json", {})
        existing_card_set_id = str(after.get("card_set_id") or "").strip()
        if existing_card_set_id:
            existing = self.narrative.get_card_set(existing_card_set_id)
            return {
                "project_id": self.policy.project_id,
                "status": "succeeded",
                "card_set": existing["card_set"],
                "cards": existing["cards"],
                "card_schema": existing.get("card_schema"),
                "generation": {"source": "builtin", "provider": "offline", "model": "storyide-local-cards"},
                "idempotent_replay": True,
                "next_actions": ["select_card", "lock_card", "replace_card", "generate_direction"],
                "author_confirmation_required": False,
            }
        if operation.get("status") in {"failed", "outcome_unknown"}:
            error = self._operation_json(operation, "error_json", {})
            raise AgentPolicyError(str(error.get("message") or "card generation cannot be replayed"), str(error.get("code") or "generation_operation_failed"))
        manifest = self._context_manifest()
        manifest["generation"] = {
            "source": "builtin",
            "provider": "offline",
            "model": "storyide-local-cards",
            "instruction": str(arguments.get("instruction") or "").strip()[:1_000],
        }
        card_set = self.narrative.create_card_set(
            chapter_id=chapter_id,
            expected_revision_id=self.context.get("revision_id") or None,
            count=count,
            context_manifest=manifest,
            idempotency_key=key,
        )
        self.runtime_store.update_operation(
            operation["id"],
            project_id=self.policy.project_id,
            status="committed",
            after={"card_set_id": card_set["card_set"]["id"], "count": count},
        )
        return {
            "project_id": self.policy.project_id,
            "status": "succeeded",
            "card_set": card_set["card_set"],
            "cards": card_set["cards"],
            "card_schema": card_set.get("card_schema"),
            "generation": manifest["generation"],
            "idempotent_replay": False,
            "next_actions": ["select_card", "lock_card", "replace_card", "generate_direction"],
            "author_confirmation_required": False,
        }

    def _plan_workflow(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        chapter_id = str(arguments.get("chapter_id") or self.context.get("chapter_id") or "").strip()
        if not chapter_id:
            raise AgentPolicyError("workflow planning requires a chapter", "chapter_context_required")
        latest = self.narrative.list_card_sets(chapter_id=chapter_id, limit=1)
        card_result = latest[0] if latest else None
        card_set = card_result.get("card_set") if isinstance(card_result, Mapping) else None
        cards = card_result.get("cards", []) if isinstance(card_result, Mapping) else []
        next_actions = ["generate_direction", "review_continuity"] if card_set and card_set.get("selected_card_id") else ["select_card", "generate_direction"]
        return {
            "project_id": self.policy.project_id,
            "status": "succeeded",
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
            "cards": cards,
            "next_actions": next_actions,
            "workflow": self._workflow("plan_workflow", chapter_id=chapter_id, card_set=card_set),
            "author_confirmation_required": False,
        }

    def execute(self, tool_name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if tool_name == "plan_workflow":
            return self._plan_workflow(arguments)
        if tool_name == "draw_cards":
            return self._draw_cards(arguments)
        if tool_name == "generate_setting_candidates":
            return self._queued_run(
                tool_name=tool_name,
                arguments=arguments,
                chapter_id="",
                kind="setting",
            )
        kind = _NARRATIVE_KINDS.get(tool_name)
        if kind is None:
            raise AgentPolicyError(f"unsupported generation tool: {tool_name}", "unsupported_tool")
        chapter_id = str(arguments.get("chapter_id") or self.context.get("chapter_id") or "").strip()
        if not chapter_id:
            raise AgentPolicyError("generation requires a chapter", "chapter_context_required")
        card_set_id, selected_card_id, _card_set = self._latest_card_selection(
            chapter_id,
            str(arguments.get("card_set_id") or "").strip() or None,
            str(arguments.get("selected_card_id") or "").strip() or None,
        )
        if kind in {"direction", "outline", "draft"} and not selected_card_id:
            raise AgentPolicyError("a selected card is required for this generation step", "card_selection_required")
        return self._queued_run(
            tool_name=tool_name,
            arguments=arguments,
            chapter_id=chapter_id,
            kind=kind,
            card_set_id=card_set_id,
            selected_card_id=selected_card_id,
        )


__all__ = ["AgentGenerationService"]
