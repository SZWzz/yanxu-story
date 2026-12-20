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
    ViewSkillArgs,
)
from .agent_tool_workspace import workspace_root


def skill_runtime(ctx: AgentToolContext) -> SkillRuntime:
    return SkillRuntime(workspace_root(ctx), deployable_tools=ctx.deployable_tool_names)


def list_skills(ctx: AgentToolContext, args: ListSkillsArgs) -> dict[str, Any]:
    catalog = skill_runtime(ctx).list_skills()
    hidden = project_skill_material_hidden(ctx)

    def authored_by_project(item: Mapping[str, Any]) -> bool:
        return str(item.get("source") or "") == "project"

    # The main list and skipped rows are separate carriers; both reveal names and paths.
    visible = [item for item in catalog["skills"] if not (hidden and authored_by_project(item))]
    visible_skipped = [item for item in catalog["skipped"] if not (hidden and authored_by_project(item))]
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
    )


def manage_skill(ctx: AgentToolContext, args: ManageSkillArgs) -> dict[str, Any]:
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
    )
    return {"project_id": ctx.project_id, **result}


def _attached_skill_archive(ctx: AgentToolContext) -> tuple[str, str]:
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
    return {"project_id": ctx.project_id, **result}


def preview_install_attached_skill_archive(
    ctx: AgentToolContext,
    args: InstallAttachedSkillArchiveArgs,
) -> Mapping[str, Any]:
    archive_id, archive_hash = _attached_skill_archive(ctx)
    return skill_runtime(ctx).preview_install_uploaded_archive(
        archive_id=archive_id,
        session_id=ctx.session_id,
        expected_hash=archive_hash,
        category=args.category,
        category_description=args.category_description or "",
        when_to_use=args.when_to_use,
        avoid_when=args.avoid_when,
    )


def install_attached_skill_archive(ctx: AgentToolContext, args: InstallAttachedSkillArchiveArgs) -> dict[str, Any]:
    archive_id, archive_hash = _attached_skill_archive(ctx)
    result = skill_runtime(ctx).install_uploaded_archive(
        archive_id=archive_id,
        session_id=ctx.session_id,
        expected_hash=archive_hash,
        category=args.category,
        category_description=args.category_description or "",
        when_to_use=args.when_to_use,
        avoid_when=args.avoid_when,
    )
    return {"project_id": ctx.project_id, **result}
