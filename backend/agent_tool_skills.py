"""Agent tool adapters for author- and project-scoped Skills."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .agent_skills import SkillError, SkillRuntime
from .agent_tool_contracts import AgentToolContext
from .agent_tool_files import bounded_text, project_skill_material_hidden
from .agent_tool_schemas import (
    InstallAttachedSkillArchiveArgs,
    ListSkillsArgs,
    ManageSkillArgs,
    SkillStoreInspectArgs,
    SkillStoreSearchArgs,
    ViewSkillArgs,
)
from .agent_tool_workspace import workspace_root


def skill_runtime(ctx: AgentToolContext) -> SkillRuntime:
    from .plugin_host import plugin_skill_mounts

    return SkillRuntime(
        workspace_root(ctx),
        deployable_tools=ctx.deployable_tool_names,
        plugin_skills=plugin_skill_mounts(),
    )


def _agent_skill_allowed(ctx: AgentToolContext, skill_name: str) -> bool:
    snapshot = ctx.context_snapshot if isinstance(ctx.context_snapshot, Mapping) else {}
    mode = str(snapshot.get("_agent_skills_mode") or "all").strip().lower()
    if mode == "selected":
        allowed = snapshot.get("_agent_enabled_skills")
        if isinstance(allowed, (list, tuple, set, frozenset)):
            return skill_name in {str(item) for item in allowed}
        return False
    disabled = snapshot.get("_agent_disabled_skills")
    if isinstance(disabled, (list, tuple, set, frozenset)):
        return skill_name not in {str(item) for item in disabled}
    return True


def list_skills(ctx: AgentToolContext, args: ListSkillsArgs) -> dict[str, Any]:
    catalog = skill_runtime(ctx).list_skills()
    hidden = project_skill_material_hidden(ctx)

    def authored_by_project(item: Mapping[str, Any]) -> bool:
        return str(item.get("source") or "") == "project"

    def visible_to_agent(item: Mapping[str, Any]) -> bool:
        return _agent_skill_allowed(ctx, str(item.get("name") or ""))

    # The main list and skipped rows are separate carriers; both reveal names and paths.
    visible = [
        item
        for item in catalog["skills"]
        if not (hidden and authored_by_project(item)) and visible_to_agent(item)
    ]
    visible_skipped = [
        item
        for item in catalog["skipped"]
        if not (hidden and authored_by_project(item)) and visible_to_agent(item)
    ]
    excluded_project_skills = (
        sum(1 for item in catalog["skills"] if authored_by_project(item))
        + sum(1 for item in catalog["skipped"] if authored_by_project(item))
        if hidden
        else 0
    )

    query = args.query.strip().casefold()
    skills = [
        item
        for item in visible
        if (args.category is None or str(item.get("category") or "unclassified") == args.category)
        and (
            not query
            or query in str(item.get("name") or "").casefold()
            or query in str(item.get("description") or "").casefold()
            or query in str(item.get("category_description") or "").casefold()
            or any(query in str(value).casefold() for value in item.get("when_to_use", []))
            or any(query in str(value).casefold() for value in item.get("avoid_when", []))
            or any(
                query in str(tag).casefold()
                for tag in (item.get("metadata") or {}).get("tags", [])
                if isinstance(item.get("metadata"), Mapping)
            )
        )
    ][: args.limit]
    categories: dict[str, dict[str, Any]] = {}
    for item in visible:
        key = str(item.get("category") or "unclassified")
        row = categories.setdefault(
            key,
            {"category": key, "description": str(item.get("category_description") or ""), "count": 0},
        )
        row["count"] += 1
    return {
        "project_id": ctx.project_id,
        "skills": skills,
        "categories": [categories[key] for key in sorted(categories)],
        "skipped": visible_skipped,
        "count": len(skills),
        # A silent omission would tell the model that no project Skills exist.
        "excluded": {"project_skills": excluded_project_skills},
        "catalog_fingerprint": catalog["fingerprint"],
    }


def view_skill(ctx: AgentToolContext, args: ViewSkillArgs) -> dict[str, Any]:
    hidden = project_skill_material_hidden(ctx)
    if not _agent_skill_allowed(ctx, args.name):
        raise SkillError("skill unavailable")
    try:
        result = skill_runtime(ctx).view_skill(args.name, args.path)
    except SkillError:
        if not hidden:
            raise
        # Missing and withheld project Skills must use the same response.
        raise SkillError("skill unavailable") from None
    if hidden and str(result.get("source") or "") == "project":
        raise SkillError("skill unavailable")
    result["project_id"] = ctx.project_id
    content, truncated = bounded_text(str(result.get("content") or ""), args.max_chars)
    result["content"] = content
    result["truncated"] = truncated
    return result


def preview_manage_skill(ctx: AgentToolContext, args: ManageSkillArgs) -> Mapping[str, Any]:
    if project_skill_material_hidden(ctx):
        raise SkillError("project skill management is unavailable in the current scope")
    return skill_runtime(ctx).preview_manage(
        action=args.action,
        name=args.name,
        content=args.content,
        relative_path=args.path,
        file_content=args.file_content,
        expected_hash=args.expected_hash,
        reason=args.reason,
        category=args.category,
        category_description=args.category_description,
        when_to_use=args.when_to_use,
        avoid_when=args.avoid_when,
        allowed_tools=args.allowed_tools,
        requires_tools=args.requires_tools,
    )


def manage_skill(ctx: AgentToolContext, args: ManageSkillArgs) -> dict[str, Any]:
    if project_skill_material_hidden(ctx):
        raise SkillError("project skill management is unavailable in the current scope")
    result = skill_runtime(ctx).apply_manage(
        action=args.action,
        name=args.name,
        content=args.content,
        relative_path=args.path,
        file_content=args.file_content,
        expected_hash=args.expected_hash,
        reason=args.reason,
        category=args.category,
        category_description=args.category_description,
        when_to_use=args.when_to_use,
        avoid_when=args.avoid_when,
        allowed_tools=args.allowed_tools,
        requires_tools=args.requires_tools,
    )
    return {"project_id": ctx.project_id, **result}


def _attached_skill_archive(ctx: AgentToolContext, args: Any = None) -> tuple[str, str]:
    explicit_id = str(getattr(args, "archive_id", None) or "").strip().lower()
    explicit_hash = str(getattr(args, "sha256", None) or "").strip().lower()
    if explicit_id or explicit_hash:
        if not explicit_id or not explicit_hash:
            raise SkillError("archive_id 与 sha256 必须成对使用")
        if len(explicit_id) != 32 or any(character not in "0123456789abcdef" for character in explicit_id):
            raise SkillError("Skill 压缩包附件信息无效")
        if len(explicit_hash) != 64 or any(character not in "0123456789abcdef" for character in explicit_hash):
            raise SkillError("Skill 压缩包附件信息无效")
        return explicit_id, explicit_hash
    attachments = ctx.context_snapshot.get("skill_archive_attachments")
    if not isinstance(attachments, (list, tuple)) or len(attachments) != 1:
        raise SkillError("当前消息没有附加一个可安装的 Skill 压缩包")
    attachment = attachments[0]
    if not isinstance(attachment, Mapping):
        raise SkillError("Skill 压缩包附件信息无效")
    archive_id = str(attachment.get("archive_id") or "").strip().lower()
    archive_hash = str(attachment.get("sha256") or "").strip().lower()
    if len(archive_id) != 32 or any(character not in "0123456789abcdef" for character in archive_id):
        raise SkillError("Skill 压缩包附件信息无效")
    if len(archive_hash) != 64 or any(character not in "0123456789abcdef" for character in archive_hash):
        raise SkillError("Skill 压缩包附件信息无效")
    return archive_id, archive_hash


def inspect_attached_skill_archive(ctx: AgentToolContext, _args: Any) -> dict[str, Any]:
    """Let the Agent read bounded SKILL.md text before it classifies the package."""

    archive_id, archive_hash = _attached_skill_archive(ctx)
    result = skill_runtime(ctx).inspect_uploaded_archive(
        archive_id=archive_id,
        session_id=ctx.session_id,
        expected_hash=archive_hash,
    )
    return {"project_id": ctx.project_id, "host_tools": _deployed_host_tool_names(ctx), **result}


def preview_install_attached_skill_archive(
    ctx: AgentToolContext,
    args: InstallAttachedSkillArchiveArgs,
) -> Mapping[str, Any]:
    archive_id, archive_hash = _attached_skill_archive(ctx, args)
    return skill_runtime(ctx).preview_install_uploaded_archive(
        archive_id=archive_id,
        session_id=ctx.session_id,
        expected_hash=archive_hash,
        category=args.category,
        category_description=args.category_description or "",
        when_to_use=args.when_to_use,
        avoid_when=args.avoid_when,
        allowed_tools=args.allowed_tools,
        requires_tools=args.requires_tools,
    )


def install_attached_skill_archive(ctx: AgentToolContext, args: InstallAttachedSkillArchiveArgs) -> dict[str, Any]:
    archive_id, archive_hash = _attached_skill_archive(ctx, args)
    result = skill_runtime(ctx).install_uploaded_archive(
        archive_id=archive_id,
        session_id=ctx.session_id,
        expected_hash=archive_hash,
        category=args.category,
        category_description=args.category_description or "",
        when_to_use=args.when_to_use,
        avoid_when=args.avoid_when,
        allowed_tools=args.allowed_tools,
        requires_tools=args.requires_tools,
    )
    return {"project_id": ctx.project_id, **result}


def _deployed_host_tool_names(ctx: AgentToolContext) -> list[str]:
    """Names only: the real deployment catalogue for Skill tool-declaration adaptation."""

    deployable = ctx.deployable_tool_names
    if deployable is None:
        try:
            from .agent_tools import build_story_tool_registry

            deployable = {item.name for item in build_story_tool_registry().definitions()}
        except Exception:
            deployable = frozenset()
    return sorted(str(name) for name in deployable)


def skill_store_search(ctx: AgentToolContext, args: SkillStoreSearchArgs) -> dict[str, Any]:
    """Search SkillHub for candidate Skills. Bounded, read-only, no credentials."""

    from .agent_skill_store import SkillStoreError, search_skillhub

    if ctx.is_cancelled is not None and ctx.is_cancelled():
        from .agent_tool_outcomes import ToolCancelled

        raise ToolCancelled("The Agent run was cancelled before SkillHub search started.")
    try:
        return {"project_id": ctx.project_id, **search_skillhub(args.keyword, limit=args.limit, page=args.page)}
    except SkillStoreError as exc:
        from .agent_tool_outcomes import ToolRejected

        raise ToolRejected(f"{exc.code}: {exc.message}") from None


def skill_store_inspect(ctx: AgentToolContext, args: SkillStoreInspectArgs) -> dict[str, Any]:
    """Download one SkillHub package into private uploads and return its bounded SKILL.md."""

    from .agent_skill_store import SkillStoreError, stage_skillhub_package

    if ctx.is_cancelled is not None and ctx.is_cancelled():
        from .agent_tool_outcomes import ToolCancelled

        raise ToolCancelled("The Agent run was cancelled before SkillHub download started.")
    runtime = skill_runtime(ctx)
    try:
        staged = stage_skillhub_package(
            runtime.workspace_root,
            session_id=ctx.session_id,
            namespace=args.namespace,
            slug=args.slug,
            version=args.version,
        )
    except SkillStoreError as exc:
        from .agent_tool_outcomes import ToolRejected

        raise ToolRejected(f"{exc.code}: {exc.message}") from None
    try:
        inspection = runtime.inspect_uploaded_archive(
            archive_id=staged["archive_id"], session_id=ctx.session_id, expected_hash=staged["sha256"],
        )
    except SkillError as exc:
        from .agent_skills import skill_archive_upload_path
        from .agent_tool_outcomes import ToolRejected

        try:
            skill_archive_upload_path(runtime.workspace_root, ctx.session_id, staged["archive_id"]).unlink(
                missing_ok=True
            )
        except (OSError, SkillError):
            pass
        raise ToolRejected(f"skillhub_package_invalid: {exc}") from None
    return {
        "project_id": ctx.project_id,
        "status": "staged_not_installed",
        "note": "只下载到私有暂存区并检查，尚未安装。安装需另用 install_attached_skill_archive 并带上这个 archive_id/sha256，经预览与授权。",
        "archive_id": staged["archive_id"],
        "sha256": staged["sha256"],
        "filename": staged["filename"],
        "size_bytes": staged["size_bytes"],
        "source": staged["source"],
        "host_tools": _deployed_host_tool_names(ctx),
        **inspection,
    }
