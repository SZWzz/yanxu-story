"""The editorial methods are small, independently discoverable read-only skills."""

import pytest

from backend.agent_experts import EXPERTS
from backend.agent_skills import SkillRuntime


@pytest.mark.parametrize("role", sorted(EXPERTS))
def test_editorial_method_is_usable_with_bound_text_and_no_deployed_tools(tmp_path, role):
    runtime = SkillRuntime(tmp_path, deployable_tools=())
    name = role.replace("_", "-")
    profile = EXPERTS[role]
    descriptor = next((row for row in runtime.list_skills()["skills"] if row["name"] == name), None)
    assert descriptor is not None, f"{name} is missing from the built-in skill catalog"
    assert descriptor["source"] == "builtin"
    assert descriptor["requires_tools"] == []
    assert tuple(descriptor["allowed_tools"]) == tuple(profile["tools"])

    # A custom agent can offer just this one method without the other reviewers'
    # bodies or examples taking space in its initial instructions.
    index = runtime.system_prompt_index(allowed_names=[name])
    assert name in index and descriptor["description"] in index
    # expert-style is also a prefix of expert-style-consistency.
    assert [line.split(":", 1)[0] for line in index.splitlines() if line.startswith("- ")] == [f"- {name}"]
    assert runtime.system_prompt_index(allowed_names=[name], disabled_names=[name]) == ""

    package = runtime.view_skill(name)
    body = package["content"].split("\n---\n", 1)[1].strip()
    assert body.startswith("# " + profile["name"])
    assert len(body) <= 1100
    assert body not in index
    assert "references/provenance.md" in body


@pytest.mark.parametrize(("name", "title", "checks"), [
    ("expert-deai", "去 AI 味专家", ("不鉴定", "套话", "有意的重复", "只问哪里")),
    ("expert-style-consistency", "文风一致性检查专家", ("指定的样章", "前文", "视角", "口吻", "依据不足")),
])
def test_prose_expert_uses_quoted_evidence_and_never_commits(tmp_path, name, title, checks):
    runtime = SkillRuntime(tmp_path, deployable_tools=())
    descriptor = next(row for row in runtime.list_skills()["skills"] if row["name"] == name)
    assert descriptor["category"] == "story-review"
    assert descriptor["allowed_tools"] == ["read_chapter", "list_story_chapters"]
    body = runtime.view_skill(name)["content"].split("\n---\n", 1)[1].strip()
    assert body.startswith("# " + title + "\n")
    for cue in (*checks, "位置", "原句", "不写入"):
        assert cue in body
