"""Contracts for the project-scoped, Agent Skills-compatible Skill Runtime.

0.6.0 P10：模型循环换成 Python core 之后，Skill 索引仍然只有 `agent_harness.instructions_for`
这一份实现 —— 服务层把它递给 `CoreHarness`，所以这些用例既钉那份字符串，也钉它真的进了模型请求。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend.agent_harness import instructions_for  # noqa: E402
from backend.agent_runtime.runner import CoreHarness  # noqa: E402
from backend.agent_skills import SkillError, SkillRuntime  # noqa: E402
from backend.agent_tools import (  # noqa: E402
    AgentToolContext,
    AgentToolRegistry,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def _write_skill(root: Path, name: str, *, parent: str = "skills", body: str = "# Workflow\n\nDo the thing.\n", extra: str = "") -> Path:
    directory = root / parent / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        "description: A reusable workflow for reviewing story material.\n"
        f"{extra}"
        "---\n"
        f"{body}",
        encoding="utf-8",
    )
    return directory


def _context(root: Path) -> AgentToolContext:
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(root, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
        context_snapshot={"scope": "author"},
    )


def test_runtime_reads_standard_skill_metadata_without_loading_the_body(tmp_path):
    directory = _write_skill(
        tmp_path,
        "story-review",
        extra=(
            "license: MIT\n"
            "compatibility: Requires the StoryIDE workspace.\n"
            "allowed-tools: read_file search_story_context\n"
            "metadata:\n"
            "  author: StoryIDE\n"
            "  version: '1.0'\n"
        ),
        body="# Private procedure\n\nDo not put this in the catalog.\n",
    )
    runtime = SkillRuntime(tmp_path, available_tools={"read_file", "search_story_context"}, platform="linux")

    catalog = runtime.list_skills()

    assert [item["name"] for item in catalog["skills"]] == ["story-review"]
    assert catalog["skills"][0]["description"].startswith("A reusable workflow")
    assert catalog["skills"][0]["license"] == "MIT"
    assert catalog["skills"][0]["allowed_tools"] == ["read_file", "search_story_context"]
    assert "Private procedure" not in json.dumps(catalog, ensure_ascii=False)
    assert directory.name == "story-review"


def test_runtime_discovers_project_skill_roots_with_canonical_precedence(tmp_path):
    _write_skill(tmp_path, "shared-workflow", parent="skills", body="# Shared\n")
    canonical = _write_skill(
        tmp_path,
        "shared-workflow",
        parent=".storyide/skills",
        body="# Canonical project skill\n",
    )
    _write_skill(
        tmp_path,
        "windows-only",
        extra="platforms: [windows]\n",
    )
    _write_skill(
        tmp_path,
        "needs-web",
        extra=(
            "metadata:\n"
            "  hermes:\n"
            "    requires_tools: [web_search]\n"
        ),
    )

    catalog = SkillRuntime(tmp_path, available_tools={"read_file"}, platform="linux").list_skills()

    assert [item["name"] for item in catalog["skills"]] == ["shared-workflow"]
    assert catalog["skills"][0]["path"].startswith(".storyide/skills/")
    skipped = {item["name"]: item["reason"] for item in catalog["skipped"]}
    assert skipped["windows-only"] == "platform_incompatible"
    assert skipped["needs-web"] == "required_tool_unavailable"
    assert canonical.exists()


def test_runtime_views_main_and_reference_files_with_workspace_boundaries(tmp_path):
    directory = _write_skill(tmp_path, "reference-workflow")
    (directory / "references").mkdir()
    (directory / "references" / "guide.md").write_text(
        "# Reference\n", encoding="utf-8", newline=""
    )
    (tmp_path / "outside.md").write_text("outside", encoding="utf-8")
    runtime = SkillRuntime(tmp_path)

    main = runtime.view_skill("reference-workflow")
    reference = runtime.view_skill("reference-workflow", "references/guide.md")

    assert main["path"].endswith("SKILL.md")
    assert "Do the thing" in main["content"]
    assert reference["content"] == "# Reference\n"
    with pytest.raises(SkillError, match="skill path"):
        runtime.view_skill("reference-workflow", "../outside.md")


def test_skill_tools_are_registered_and_manage_writes_are_approved(tmp_path):
    registry = build_story_tool_registry()
    definitions = {definition.name: definition for definition in registry.definitions()}

    assert {"list_skills", "view_skill", "manage_skill"} <= definitions.keys()
    assert {"list_skills", "view_skill", "manage_skill"} <= {tool.name for tool in registry.visible_definitions()}
    assert definitions["manage_skill"].requires_approval is True
    assert definitions["manage_skill"].access == "mutate"

    context = _context(tmp_path)
    definition = definitions["manage_skill"]
    args = definition.args_model.model_validate(
        {
            "action": "create",
            "name": "new-workflow",
            "content": "---\nname: new-workflow\ndescription: A new workflow for StoryIDE.\n---\n# New\n",
        }
    )

    preview = registry.preview_call(
        "manage_skill",
        context,
        args.model_dump(by_alias=True),
        operation_id="session-1:turn-1:skill-1",
    )
    result = definition.handler(context, args)

    assert preview["after_hash"] == result["after_hash"]
    assert (tmp_path / ".storyide" / "skills" / "new-workflow" / "SKILL.md").is_file()


async def _drop_event(_event):
    """`CoreHarness.on_event` 是被 await 的宿主面；这条用例只读模型请求。"""

    return None


def test_harness_injects_only_a_compact_skill_index(tmp_path):
    _write_skill(tmp_path, "compact-workflow", body="# Full private workflow\n" + ("step\n" * 20))
    context = _context(tmp_path)

    instructions = instructions_for(context, base="base instructions")

    assert "compact-workflow" in instructions
    assert "A reusable workflow for reviewing story material." in instructions
    assert "Full private workflow" not in instructions

    # 同一份指令真的进了模型请求：正文没被整份塞进 prompt，作者才看得见「按需 view_skill」。
    script = core_script(output_text="先看技能说明。")
    outcome = asyncio.run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=script,
            instructions_for=instructions_for,
        ).run(prompt="评审这段正文", context=context, on_event=_drop_event)
    )
    assert outcome.status == "completed"
    sent = script.calls[0].messages
    prompt = str(next(m for m in sent if getattr(m, "role", None) == "system").content)
    assert "compact-workflow" in prompt
    assert "Full private workflow" not in prompt


def test_builtin_prose_skill_is_discoverable_for_every_project(tmp_path):
    runtime = SkillRuntime(tmp_path)

    catalog = runtime.list_skills()
    builtin = next(item for item in catalog["skills"] if item["name"] == "humanized-chinese-prose")
    body = runtime.view_skill("humanized-chinese-prose")
    reference = runtime.view_skill("humanized-chinese-prose", "references/anti-ai-patterns-zh.md")

    assert builtin["source"] == "builtin"
    assert builtin["version"] == "2.0"
    assert builtin["allowed_tools"] == ["get_current_context", "read_chapter", "write_chapter"]
    assert "narrative prose" in builtin["description"]
    assert "preserve" in body["content"].lower()
    assert "write_chapter" in body["content"]
    assert "去 AI 味" in body["content"]
    assert "anti-ai-patterns-zh.md" in body["content"]
    assert "不是……而是……" in reference["content"]
    assert "不要机械禁用词" in reference["content"]


def test_harness_routes_prose_tasks_to_the_builtin_writing_skill(tmp_path):
    context = _context(tmp_path)

    instructions = instructions_for(context, base="base instructions")

    assert "humanized-chinese-prose" in instructions
    assert "正文生成或改写" in instructions
    assert "explicitly asks for 去 AI 味" in instructions
    assert "anti-ai-patterns-zh.md" in instructions


def test_skill_update_rejects_a_stale_author_preview(tmp_path):
    runtime = SkillRuntime(tmp_path)
    initial = "---\nname: stable-workflow\ndescription: A stable workflow.\n---\n# Initial\n"
    runtime.apply_manage(action="create", name="stable-workflow", content=initial)
    preview = runtime.preview_manage(
        action="update",
        name="stable-workflow",
        content="---\nname: stable-workflow\ndescription: A stable workflow.\n---\n# Updated\n",
    )
    (tmp_path / ".storyide" / "skills" / "stable-workflow" / "SKILL.md").write_text(
        "---\nname: stable-workflow\ndescription: A stable workflow.\n---\n# Changed by author\n",
        encoding="utf-8",
    )

    with pytest.raises(SkillError, match="hash"):
        runtime.apply_manage(
            action="update",
            name="stable-workflow",
            content="---\nname: stable-workflow\ndescription: A stable workflow.\n---\n# Updated\n",
            expected_hash=preview["before_hash"],
        )


def test_skill_delete_moves_to_recoverable_project_trash(tmp_path):
    runtime = SkillRuntime(tmp_path)
    content = "---\nname: recoverable-workflow\ndescription: A recoverable workflow.\n---\n# Keep me\n"
    runtime.apply_manage(action="create", name="recoverable-workflow", content=content)

    result = runtime.apply_manage(action="delete", name="recoverable-workflow")

    assert result["status"] == "deleted"
    assert result["reversible"] is True
    trash_path = Path(result["trash_path"])
    assert trash_path.is_dir()
    assert (trash_path / "SKILL.md").read_text(encoding="utf-8") == content
