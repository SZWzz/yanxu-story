"""Skill listing, viewing, management, upload, install, and adaptation for AgentService."""

from __future__ import annotations

from .agent_authorization import normalize_authorization_mode
from .agent_tools import AgentToolContext
from .ai import input_fingerprint
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
import hashlib
import json
import uuid
from . import agent_service as _service_host


class AgentSkillServiceMixin:
    """Skill listing, viewing, management, upload, install, and adaptation for AgentService."""
    def _skill_tool_context(
        self,
        project_id: str,
        session_id: str | None,
        context: Mapping[str, Any] | None,
        *,
        store: Any | None = None,
    ) -> AgentToolContext:
        """Build the same project, task-scope, and deployment view for every Skill entry point."""

        store = store or self._store(project_id)
        session = store.get_session(session_id) if session_id else None
        if session_id and session is None:
            raise KeyError("agent session not found")
        # The homepage has no conversation yet. Use project-level defaults so
        # Skills can be selected before the first message creates a session.
        session = session or {"id": "", "context": {}, "chapter_id": None}
        requested = self._validate_context(context)
        target_selection = requested.get("target_selection")
        if isinstance(target_selection, Mapping):
            target_binding = self._resolve_target_selection(project_id, target_selection)
            target_chapter_id = str(target_binding.get("target_chapter_id") or "").strip()
            requested["chapter_id"] = target_chapter_id
        else:
            target_chapter_id = str(
                requested.get("chapter_id") or session.get("chapter_id") or ""
            ).strip()
        snapshot, _task_policy = self._context_with_task_policy(
            store.story_store,
            session,
            requested,
            workflow=str(requested.get("workflow") or ""),
            target={"chapter_id": target_chapter_id},
            legacy="scope" in requested and not any(
                key in requested for key in ("context_version", "knowledge_mode")
            ),
        )
        from .agent_environment import AgentEnvironment, DEFAULT_AGENT_ENV_ID

        notes_root = Path(self.notes_root_provider(project_id)).resolve()
        principal = (session.get("context") or {}).get("custom_agent_id") or DEFAULT_AGENT_ENV_ID
        policy = AgentEnvironment(notes_root, principal).read_extensions()
        snapshot = {
            **snapshot,
            "_agent_skills_mode": policy["skills_mode"],
            "_agent_enabled_skills": policy["enabled_skills"],
            "_agent_disabled_skills": policy["disabled_skills"],
        }
        tool_context = AgentToolContext(
            project_id=project_id,
            session_id=session_id or "",
            turn_id="skill-catalog",
            run_id="skill-catalog",
            attempt_id="skill-catalog",
            store=store.story_store,
            notes_root=notes_root,
            agent_store=store,
            workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
            context_snapshot=snapshot,
            authorization_mode=normalize_authorization_mode(session.get("authorization_mode")),
        )
        from .agent_runtime.extensions import core_tools_for

        deployment_tools = core_tools_for(self.registry_factory(), tool_context)
        return replace(
            tool_context,
            deployable_tool_names=frozenset(tool.name for tool in deployment_tools),
        )

    def list_project_skills(
        self,
        project_id: str,
        session_id: str | None,
        *,
        context: Mapping[str, Any] | None = None,
        query: str = "",
        store: Any | None = None,
    ) -> dict[str, Any]:
        """Return only safe, currently visible project Skill descriptors."""

        from .agent_experts import EXPERTS, PROSE_REVIEWERS
        from .agent_tool_schemas import ListSkillsArgs
        from .agent_tool_skills import _agent_skill_allowed, list_skills
        from .licensing_gate import capability_denied

        tool_context = self._skill_tool_context(project_id, session_id, context, store=store)
        catalog = list_skills(
            tool_context,
            ListSkillsArgs(query=str(query or "")[:200], limit=50),
        )
        items = [
            {
                "name": str(item.get("name") or ""),
                "description": str(item.get("description") or ""),
                "fingerprint": str(item.get("fingerprint") or ""),
            }
            for item in catalog.get("skills", [])
            if isinstance(item, Mapping)
        ]
        return {
            "project_id": project_id,
            "session_id": session_id,
            "items": items,
            # Invitations use the bundled expert and the principal's switches,
            # independently of skill search pagination or same-name project files.
            "prose_reviewers": [] if capability_denied("agent.child_runs") else [
                key for key in PROSE_REVIEWERS if _agent_skill_allowed(tool_context, EXPERTS[key]["skill"])
            ],
            "has_more": len(items) >= 50,
        }

    def _settings_skill_runtime(self, project_id: str):
        from .agent_skills import SkillRuntime

        tool_context = self._skill_tool_context(project_id, None, {})
        from .plugin_host import plugin_skill_mounts

        return SkillRuntime(
            tool_context.workspace_root,
            deployable_tools=tool_context.deployable_tool_names,
            plugin_skills=plugin_skill_mounts(),
        )

    def list_skills_for_settings(self, project_id: str) -> dict[str, Any]:
        runtime = self._settings_skill_runtime(project_id)
        catalog = runtime.list_skills()
        return {"project_id": project_id, **catalog}

    def view_skill_for_settings(
        self,
        project_id: str,
        name: str,
        path: str | None = None,
    ) -> dict[str, Any]:
        runtime = self._settings_skill_runtime(project_id)
        result = runtime.view_skill(name, path)
        return {"project_id": project_id, **result}

    def preview_manage_skill_for_settings(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        runtime = self._settings_skill_runtime(project_id)
        result = runtime.preview_manage(
            action=str(payload.get("action") or ""),
            name=str(payload.get("name") or ""),
            content=str(payload.get("content") or ""),
            relative_path=str(payload.get("relative_path") or ""),
            file_content=str(payload.get("file_content") or ""),
            expected_hash=(
                str(payload.get("expected_hash"))
                if payload.get("expected_hash") is not None
                else None
            ),
            reason=str(payload.get("reason") or ""),
            category=payload.get("category"),
            category_description=payload.get("category_description"),
            when_to_use=payload.get("when_to_use"),
            avoid_when=payload.get("avoid_when"),
            allowed_tools=payload.get("allowed_tools"),
            requires_tools=payload.get("requires_tools"),
        )
        return {"project_id": project_id, **result}

    def apply_manage_skill_for_settings(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        runtime = self._settings_skill_runtime(project_id)
        result = runtime.apply_manage(
            action=str(payload.get("action") or ""),
            name=str(payload.get("name") or ""),
            content=str(payload.get("content") or ""),
            relative_path=str(payload.get("relative_path") or ""),
            file_content=str(payload.get("file_content") or ""),
            expected_hash=(
                str(payload.get("expected_hash"))
                if payload.get("expected_hash") is not None
                else None
            ),
            reason=str(payload.get("reason") or ""),
            category=payload.get("category"),
            category_description=payload.get("category_description"),
            when_to_use=payload.get("when_to_use"),
            avoid_when=payload.get("avoid_when"),
            allowed_tools=payload.get("allowed_tools"),
            requires_tools=payload.get("requires_tools"),
        )
        return {"project_id": project_id, **result}

    def upload_skill_archive_for_settings(
        self,
        project_id: str,
        *,
        filename: str,
        archive_bytes: bytes,
    ) -> dict[str, Any]:
        """Store one bounded Skill ZIP in the project's private settings upload area.

        The settings page has no conversation. It uses the same bounded parser,
        private ``skill-uploads`` store and preview/apply install flow as the
        attached-archive path, under a dedicated per-project session key.
        """

        from .agent_skills import (
            MAX_SKILL_ARCHIVE_BYTES,
            cleanup_stale_skill_uploads,
            skill_archive_upload_path,
        )

        name = str(filename or "")
        if (
            len(name) < 5
            or len(name) > 240
            or not name.lower().endswith(".zip")
            or "/" in name
            or "\\" in name
            or any(ord(character) < 32 or ord(character) == 127 for character in name)
        ):
            raise ValueError("请选择 ZIP 格式的 Skill 压缩包")
        if not archive_bytes:
            raise ValueError("Skill 压缩包是空的")
        if len(archive_bytes) > MAX_SKILL_ARCHIVE_BYTES:
            raise ValueError("Skill 压缩包不能超过 10 MB")
        runtime = self._settings_skill_runtime(project_id)
        cleanup_stale_skill_uploads(runtime.workspace_root)
        archive_id = uuid.uuid4().hex
        archive_path = skill_archive_upload_path(
            runtime.workspace_root, "settings", archive_id
        )
        archive_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        archive_path = skill_archive_upload_path(
            runtime.workspace_root, "settings", archive_id
        )
        with archive_path.open("xb") as handle:
            handle.write(archive_bytes)
            handle.flush()
        return {
            "project_id": project_id,
            "archive_id": archive_id,
            "filename": name,
            "sha256": hashlib.sha256(archive_bytes).hexdigest(),
            "size_bytes": len(archive_bytes),
        }

    def preview_install_skill_for_settings(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        runtime = self._settings_skill_runtime(project_id)
        result = runtime.preview_install_uploaded_archive(
            archive_id=str(payload.get("archive_id") or ""),
            session_id="settings",
            expected_hash=(
                str(payload.get("sha256"))
                if payload.get("sha256") is not None
                else None
            ),
            category=str(payload.get("category") or "unclassified"),
            category_description=str(payload.get("category_description") or ""),
            when_to_use=payload.get("when_to_use") or (),
            avoid_when=payload.get("avoid_when") or (),
            allowed_tools=payload.get("allowed_tools"),
            requires_tools=payload.get("requires_tools"),
        )
        return {"project_id": project_id, **result}

    def install_skill_for_settings(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        runtime = self._settings_skill_runtime(project_id)
        result = runtime.install_uploaded_archive(
            archive_id=str(payload.get("archive_id") or ""),
            session_id="settings",
            expected_hash=(
                str(payload.get("sha256"))
                if payload.get("sha256") is not None
                else None
            ),
            category=str(payload.get("category") or "unclassified"),
            category_description=str(payload.get("category_description") or ""),
            when_to_use=payload.get("when_to_use") or (),
            avoid_when=payload.get("avoid_when") or (),
            allowed_tools=payload.get("allowed_tools"),
            requires_tools=payload.get("requires_tools"),
        )
        return {"project_id": project_id, **result}

    def _finalize_skill_adaptation(
        self,
        project_id: str,
        *,
        archive_id: str,
        expected_hash: str | None,
        runtime: Any,
        tools: list[dict[str, Any]],
        result: Any,
    ) -> dict[str, Any]:
        from .agent_skill_adaptation import existing_category_definitions, normalize_adaptation

        if str(getattr(result, "status", "")) != "succeeded":
            return {"project_id": project_id, "status": "invalid_output", "detail": "模型没有返回成功的适配结果。"}
        data = result.output
        if not isinstance(data, Mapping):
            try:
                data = json.loads(str(result.text))
            except (TypeError, json.JSONDecodeError):
                return {"project_id": project_id, "status": "invalid_output", "detail": "模型返回的内容不是合法 JSON 对象，没有生成建议。"}
        known = {row["name"] for row in tools}
        categories = existing_category_definitions(runtime.list_skills()["skills"])
        normalized = normalize_adaptation(data, known_tools=known, project_categories=categories)
        if not normalized["ok"]:
            response = {"project_id": project_id, "status": normalized["code"], "detail": normalized["detail"]}
            if "unknown_tools" in normalized:
                response["unknown_tools"] = normalized["unknown_tools"]
            return response
        suggestion = normalized["suggestion"]
        if suggestion["category"] not in categories and suggestion["category"] != "unclassified":
            suggestion["custom_category"] = suggestion["category_description"]
        return {
            "project_id": project_id,
            "status": "suggested",
            "suggestion": suggestion,
            "reason": str(data.get("reason") or "")[:400],
            "note": "AI 建议只作参考，尚未保存；工具声明是兼容元数据，不授予权限。确认后通过预览/安装流程应用。",
            "archive_id": archive_id,
            "archive_hash": expected_hash,
        }

    def _prepare_skill_adaptation(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        from .agent_skill_adaptation import build_adaptation_prompt, tool_catalog_rows
        from .agent_skills import SkillError
        from .provider_contracts import ModelRequest

        archive_id = str(payload.get("archive_id") or "")
        expected_hash = str(payload.get("sha256") or "") or None
        runtime = self._settings_skill_runtime(project_id)
        try:
            inspection = runtime.inspect_uploaded_archive(
                archive_id=archive_id, session_id="settings", expected_hash=expected_hash,
            )
        except SkillError as exc:
            return None, {"project_id": project_id, "status": "invalid_archive", "detail": str(exc)}

        snapshot = self._provider_snapshot(project_id)
        provider_name = str(snapshot.get("provider") or "offline").strip().lower()
        if provider_name in {"offline", "fake", "test"} or not str(snapshot.get("model") or "").strip():
            return None, {
                "project_id": project_id,
                "status": "provider_unavailable",
                "detail": "当前没有启用的模型供应商，无法生成适配建议；请手动填写分类与工具声明，或先配置模型。",
            }
        tools = tool_catalog_rows()
        prompt = build_adaptation_prompt(inspection, tools)
        request = ModelRequest(
            task="agent_skill_adaptation",
            prompt=prompt,
            output_mode="json",
            model=str(snapshot.get("model") or ""),
            project_id=project_id,
            input_fingerprint=input_fingerprint({"task": "agent_skill_adaptation", "prompt": prompt}),
            max_tokens=1_500,
        )
        provider = _service_host.provider_for(self._store(project_id).story_store, model_override=request.model)
        return {
            "archive_id": archive_id,
            "expected_hash": expected_hash,
            "runtime": runtime,
            "tools": tools,
            "request": request,
            "provider": provider,
        }, None

    def _adaptation_error_response(self, project_id: str, exc: Exception) -> dict[str, Any]:
        from .provider_contracts import InvalidModelOutput, ProviderTimeout, ProviderUnavailable

        if isinstance(exc, ProviderUnavailable):
            return {"project_id": project_id, "status": "provider_unavailable", "detail": "模型供应商不可用，没有生成建议。"}
        if isinstance(exc, ProviderTimeout):
            return {"project_id": project_id, "status": "provider_timeout", "detail": "模型供应商超时，没有生成建议。"}
        if isinstance(exc, InvalidModelOutput):
            return {"project_id": project_id, "status": "invalid_output", "detail": "模型返回的内容不是合法 JSON，没有生成建议。"}
        code = str(getattr(exc, "code", "provider_failed") or "provider_failed")
        return {"project_id": project_id, "status": "provider_failed", "detail": f"适配建议生成失败（{code}），没有生成建议。"}

    def adapt_skill_install_for_settings(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Ask the configured model for routing/tool metadata for an uploaded Skill.

        The suggestion is advisory and is never written here. Invalid output,
        unavailable providers and timeouts are explicit states with no
        fabricated suggestion; the caller may still fill metadata manually.
        """

        prepared, early = self._prepare_skill_adaptation(project_id, payload)
        if early is not None or prepared is None:
            return early or {"project_id": project_id, "status": "invalid_archive", "detail": "无法准备适配请求。"}
        try:
            result = prepared["provider"].generate(prepared["request"])
        except Exception as exc:
            return self._adaptation_error_response(project_id, exc)
        return self._finalize_skill_adaptation(
            project_id,
            archive_id=prepared["archive_id"],
            expected_hash=prepared["expected_hash"],
            runtime=prepared["runtime"],
            tools=prepared["tools"],
            result=result,
        )

    async def adapt_skill_install_for_settings_async(
        self,
        project_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Async wrapper keeping SQLite reads on the caller thread and offloading LLM I/O."""

        import asyncio

        prepared, early = self._prepare_skill_adaptation(project_id, payload)
        if early is not None or prepared is None:
            return early or {"project_id": project_id, "status": "invalid_archive", "detail": "无法准备适配请求。"}
        try:
            result = await asyncio.to_thread(prepared["provider"].generate, prepared["request"])
        except Exception as exc:
            return self._adaptation_error_response(project_id, exc)
        return self._finalize_skill_adaptation(
            project_id,
            archive_id=prepared["archive_id"],
            expected_hash=prepared["expected_hash"],
            runtime=prepared["runtime"],
            tools=prepared["tools"],
            result=result,
        )
