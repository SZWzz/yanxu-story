"""Skill routing metadata: sidecar binding, legacy fallback, and manage classification."""

from __future__ import annotations

import asyncio
import hashlib
import json
from path_links import directory_link, try_file_link
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.agent_skills import SkillError, SkillRuntime
from backend.agent_tool_schemas import ManageSkillArgs
from backend.agent_tools import AgentToolContext
from backend.agent_tool_skills import manage_skill, preview_manage_skill
from backend.story_state import StoryStateStore


def _skill_text(name: str, *, body: str = "# Workflow\n\nDo the thing.\n", extra: str = "") -> str:
    return (
        "---\n"
        f"name: {name}\n"
        "description: A reusable workflow for reviewing story material.\n"
        f"{extra}"
        "---\n"
        f"{body}"
    )


def _write_skill(
    root: Path,
    name: str,
    *,
    body: str = "# Workflow\n\nDo the thing.\n",
    extra: str = "",
    parent: str = "skills",
) -> Path:
    directory = root / parent / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(_skill_text(name, body=body, extra=extra), encoding="utf-8", newline="")
    return directory


def _write_sidecar(directory: Path, **overrides) -> Path:
    skill = directory / "SKILL.md"
    payload = {
        "schema_version": 1,
        "skill_fingerprint": hashlib.sha256(skill.read_bytes()).hexdigest(),
        "category": "story-review",
        "when_to_use": ["检查剧情连续性与时间线"],
        "avoid_when": ["只需直接续写正文"],
        **overrides,
    }
    path = directory / ".storyide-routing.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _runtime(tmp_path: Path) -> SkillRuntime:
    return SkillRuntime(tmp_path, builtin_roots=[tmp_path / "empty-builtins"])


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
        deployable_tool_names=frozenset(
            {"manage_skill", "list_skills", "view_skill", "inspect_attached_skill_archive", "install_attached_skill_archive"}
        ),
    )


def _settings_service(tmp_path: Path):
    from backend.agent_service import AgentService

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
    )
    service.create_session("alpha")
    return service


# ── A. 内置 sidecar 指纹不再过期 ─────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["humanized-chinese-prose", "story-plan", "story-write", "story-brainstorm", "story-review", "story-research", "story-analyze"])
def test_builtin_skill_sidecars_are_bound_to_current_skill_bytes_and_load_routed(name: str) -> None:
    from backend.agent_skill_routing import normalize_skill_routing

    repo = Path(__file__).resolve().parents[1]
    directory = repo / "skills" / name
    payload = json.loads((directory / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert payload["skill_fingerprint"] == hashlib.sha256((directory / "SKILL.md").read_bytes()).hexdigest()
    normalized = normalize_skill_routing(
        payload["category"],
        payload.get("category_description"),
        payload.get("when_to_use"),
        payload.get("avoid_when"),
    )
    assert normalized["category"] != "unclassified"
    assert normalized["when_to_use"]

    runtime = SkillRuntime(
        repository_root(),
        builtin_roots=[repo / "skills"],
        deployable_tools=frozenset({"get_current_context", "read_chapter", "write_chapter"}),
    )
    catalog = runtime.list_skills()
    descriptors = {item["name"]: item for item in catalog["skills"]}
    assert name in descriptors
    assert descriptors[name]["category"] == payload["category"]
    assert descriptors[name]["when_to_use"] == payload["when_to_use"]
    assert descriptors[name]["avoid_when"] == payload["avoid_when"]
    assert descriptors[name]["fingerprint"] == payload["skill_fingerprint"]


def repository_root() -> Path:
    import tempfile

    return Path(tempfile.mkdtemp(prefix="skill-route-root-"))


# ── B. 旧式 frontmatter 路由回退 ─────────────────────────────────────────────────


LEGACY_ROUTING = (
    "  category: story-writing\n"
    "  when_to_use:\n"
    "    - 续写章节时保持人物声音\n"
    "    - 润色对话与场景节奏\n"
    "  avoid_when:\n"
    "    - 只讨论写作方法时\n"
    "  author: legacy-author\n"
)


def test_legacy_frontmatter_routing_is_used_without_a_sidecar(tmp_path: Path) -> None:
    directory = _write_skill(tmp_path, "legacy-style", extra=f"metadata:\n{LEGACY_ROUTING}")
    runtime = _runtime(tmp_path)

    descriptor = next(item for item in runtime.list_skills()["skills"] if item["name"] == "legacy-style")
    index = runtime.system_prompt_index()

    assert descriptor["category"] == "story-writing"
    assert descriptor["category_description"] == "中文正文起草、改写、叙事表达与场景写作"
    assert descriptor["when_to_use"] == ["续写章节时保持人物声音", "润色对话与场景节奏"]
    assert descriptor["avoid_when"] == ["只讨论写作方法时"]
    # 原始 metadata 仍保留给调用方；路由信息是顶层字段。
    assert descriptor["metadata"]["author"] == "legacy-author"
    assert "[story-writing:" in index
    assert "续写章节时保持人物声音" in index
    assert (directory / ".storyide-routing.json").exists() is False


def test_legacy_frontmatter_supports_custom_category_definition(tmp_path: Path) -> None:
    extra = (
        "metadata:\n"
        "  category: poetry-review\n"
        "  category_description: 诗歌节奏、意象与跨行审阅\n"
        "  when_to_use:\n"
        "    - 审阅现代诗的跨行和节奏\n"
        "  avoid_when: []\n"
    )
    _write_skill(tmp_path, "poem-review", extra=extra)

    descriptor = _runtime(tmp_path).list_skills()["skills"][0]

    assert descriptor["category"] == "poetry-review"
    assert descriptor["category_description"] == "诗歌节奏、意象与跨行审阅"
    assert descriptor["when_to_use"] == ["审阅现代诗的跨行和节奏"]
    assert descriptor["avoid_when"] == []


def test_valid_sidecar_takes_precedence_over_legacy_frontmatter(tmp_path: Path) -> None:
    directory = _write_skill(tmp_path, "sidecar-wins", extra=f"metadata:\n{LEGACY_ROUTING}")
    _write_sidecar(directory, category="story-review", when_to_use=["只信有效 sidecar"], avoid_when=[])

    descriptor = _runtime(tmp_path).list_skills()["skills"][0]

    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["只信有效 sidecar"]
    assert descriptor["avoid_when"] == []


def test_invalid_or_stale_sidecar_falls_back_to_legacy_frontmatter(tmp_path: Path) -> None:
    stale = _write_skill(tmp_path, "stale-with-legacy", extra=f"metadata:\n{LEGACY_ROUTING}")
    _write_sidecar(stale, skill_fingerprint="0" * 64, category="story-review", when_to_use=["过期 sidecar"])
    invalid = _write_skill(tmp_path, "invalid-with-legacy", extra=f"metadata:\n{LEGACY_ROUTING}")
    _write_sidecar(invalid, category="Not A Category", when_to_use=["无效 sidecar"])

    by_name = {item["name"]: item for item in _runtime(tmp_path).list_skills()["skills"]}

    for name in ("stale-with-legacy", "invalid-with-legacy"):
        assert by_name[name]["category"] == "story-writing", name
        assert by_name[name]["when_to_use"] == ["续写章节时保持人物声音", "润色对话与场景节奏"], name
        assert by_name[name]["avoid_when"] == ["只讨论写作方法时"], name


def test_invalid_legacy_frontmatter_falls_back_safely_without_skipping_skill(tmp_path: Path) -> None:
    bad_cues = _write_skill(
        tmp_path, "bad-legacy-cues",
        extra="metadata:\n  category: story-writing\n  when_to_use: []\n",
    )
    bad_category = _write_skill(
        tmp_path, "bad-legacy-category",
        extra="metadata:\n  category: Bad Category\n  when_to_use: [续写]\n",
    )
    bad_custom = _write_skill(
        tmp_path, "bad-legacy-custom",
        extra="metadata:\n  category: my-custom\n  when_to_use: [续写]\n",
    )
    bad_types = _write_skill(
        tmp_path, "bad-legacy-types",
        extra="metadata:\n  category: story-writing\n  when_to_use: not-a-list\n  avoid_when: not-a-list\n",
    )
    assert bad_cues and bad_category and bad_custom and bad_types
    catalog = _runtime(tmp_path).list_skills()

    assert catalog["skipped"] == []
    by_name = {item["name"]: item for item in catalog["skills"]}
    assert set(by_name) == {
        "bad-legacy-cues", "bad-legacy-category", "bad-legacy-custom", "bad-legacy-types",
    }
    for name, item in by_name.items():
        assert item["category"] == "unclassified", name
        assert item["when_to_use"] == [], name
        assert item["avoid_when"] == [], name
        assert item["category_description"] == "尚未归类；没有足够的路由信息", name


def test_unrelated_frontmatter_metadata_only_stays_unclassified(tmp_path: Path) -> None:
    _write_skill(tmp_path, "plain-skill", extra="metadata:\n  author: Someone\n  version: '1.0'\n")

    descriptor = _runtime(tmp_path).list_skills()["skills"][0]

    assert descriptor["category"] == "unclassified"
    assert descriptor["when_to_use"] == []


def test_legacy_frontmatter_never_falls_back_when_sidecar_is_valid_but_unclassified(tmp_path: Path) -> None:
    # Sidecar 是权威；即使它说 unclassified，也不该被 frontmatter 路由覆盖。
    directory = _write_skill(tmp_path, "sidecar-unclassified", extra=f"metadata:\n{LEGACY_ROUTING}")
    _write_sidecar(directory, category="unclassified", category_description="尚未归类；没有足够的路由信息", when_to_use=[], avoid_when=[])

    descriptor = _runtime(tmp_path).list_skills()["skills"][0]

    assert descriptor["category"] == "unclassified"
    assert descriptor["when_to_use"] == []


# ── C. manage create/update 维护 sidecar ───────────────────────────────────────


def test_create_preview_reports_classification_and_routing_diff(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    content = _skill_text("new-skill", body="# New\n")

    preview = runtime.preview_manage(
        action="create",
        name="new-skill",
        content=content,
        category="story-review",
        when_to_use=["检查时间线与人物一致性", "审阅情节漏洞"],
        avoid_when=["只续写正文"],
    )

    assert preview["classification"] == {
        "category": "story-review",
        "category_description": "连贯性、事实一致性、逻辑、校对与文稿质量审阅",
        "when_to_use": ["检查时间线与人物一致性", "审阅情节漏洞"],
        "avoid_when": ["只续写正文"],
    }
    assert "new-skill" in preview["diff"]
    assert ".storyide-routing.json" in preview["diff"]
    assert "story-review" in preview["diff"]
    assert "检查时间线与人物一致性" in preview["diff"]
    assert not (tmp_path / ".storyide" / "skills" / "new-skill").exists()


def test_create_apply_writes_sidecar_bound_to_new_skill_bytes(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    content = _skill_text("new-skill", body="# New\n")

    applied = runtime.apply_manage(
        action="create",
        name="new-skill",
        content=content,
        category="story-review",
        when_to_use=["检查时间线与人物一致性"],
        avoid_when=["只续写正文"],
    )

    skill = tmp_path / ".storyide" / "skills" / "new-skill" / "SKILL.md"
    sidecar = skill.parent / ".storyide-routing.json"
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    assert applied["status"] == "applied"
    assert applied["after_hash"] == hashlib.sha256(content.encode("utf-8")).hexdigest()
    assert payload["schema_version"] == 1
    assert payload["skill_fingerprint"] == hashlib.sha256(skill.read_bytes()).hexdigest()
    assert payload["category"] == "story-review"
    assert payload["category_description"] == "连贯性、事实一致性、逻辑、校对与文稿质量审阅"
    assert payload["when_to_use"] == ["检查时间线与人物一致性"]
    assert payload["avoid_when"] == ["只续写正文"]
    assert applied["classification"] == {key: payload[key] for key in ("category", "category_description", "when_to_use", "avoid_when")}

    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["检查时间线与人物一致性"]
    assert descriptor["avoid_when"] == ["只续写正文"]


def test_legacy_only_create_without_explicit_category_uses_new_frontmatter(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)

    applied = runtime.apply_manage(
        action="create", name="legacy-create", content=_skill_text("legacy-create", extra=f"metadata:\n{LEGACY_ROUTING}"),
    )

    assert applied["status"] == "applied"
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-writing"
    assert descriptor["when_to_use"] == ["续写章节时保持人物声音", "润色对话与场景节奏"]
    sidecar = tmp_path / ".storyide" / "skills" / "legacy-create" / ".storyide-routing.json"
    assert sidecar.is_file()
    assert json.loads(sidecar.read_text(encoding="utf-8"))["skill_fingerprint"] == descriptor["fingerprint"]


def test_create_with_only_frontmatter_routing_and_no_fields_keeps_route(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)

    runtime.apply_manage(
        action="create", name="fm-route", content=_skill_text("fm-route", extra=f"metadata:\n{LEGACY_ROUTING}"),
    )

    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-writing"
    assert descriptor["when_to_use"] == ["续写章节时保持人物声音", "润色对话与场景节奏"]


def test_create_without_any_routing_defaults_to_unclassified_and_empty_cues(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)

    preview = runtime.preview_manage(action="create", name="plain", content=_skill_text("plain"))
    applied = runtime.apply_manage(action="create", name="plain", content=_skill_text("plain"))

    assert preview["classification"] == {
        "category": "unclassified",
        "category_description": "尚未归类；没有足够的路由信息",
        "when_to_use": [],
        "avoid_when": [],
    }
    assert applied["status"] == "applied"
    sidecar = json.loads((tmp_path / ".storyide" / "skills" / "plain" / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert sidecar["category"] == "unclassified"
    assert sidecar["when_to_use"] == []
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "unclassified"
    assert descriptor["fingerprint"] == hashlib.sha256((tmp_path / ".storyide" / "skills" / "plain" / "SKILL.md").read_bytes()).hexdigest()


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_skill_update_preserves_exact_approved_bytes_and_classification(tmp_path: Path, newline: str) -> None:
    runtime = _runtime(tmp_path)
    directory = _write_skill(tmp_path, "portable", parent=".storyide/skills")
    target = directory / "SKILL.md"
    before = _skill_text("portable").replace("\n", "\r\n").encode("utf-8")
    target.write_bytes(before)
    _write_sidecar(directory)
    text = _skill_text("portable", body="核对章节\n").replace("\n", newline)
    update = dict(action="update", name="portable", content=text, expected_hash=hashlib.sha256(before).hexdigest())
    preview = runtime.preview_manage(**update)
    result = runtime.apply_manage(**update)
    assert target.read_bytes() == text.encode("utf-8")
    assert result["after_hash"] == preview["after_hash"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert runtime.list_skills()["skills"][0]["category"] == "story-review"


def test_update_with_explicit_category_and_cues_rewrites_sidecar_and_fingerprint(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.apply_manage(
        action="create",
        name="evolving",
        content=_skill_text("evolving"),
        category="story-review",
        when_to_use=["检查连续性"],
        avoid_when=["直接续写"],
    )
    before = (tmp_path / ".storyide" / "skills" / "evolving" / "SKILL.md").read_text(encoding="utf-8")
    new_content = _skill_text("evolving", body="# Updated workflow\n\nStep two.\n")

    preview = runtime.preview_manage(
        action="update",
        name="evolving",
        content=new_content,
        expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest(),
        category="story-writing",
        when_to_use=["续写正文时统一语气", "润色对白"],
        avoid_when=["只讨论写作方法"],
    )
    assert preview["classification"]["category"] == "story-writing"
    assert preview["classification"]["category_description"] == "中文正文起草、改写、叙事表达与场景写作"
    assert preview["classification"]["when_to_use"] == ["续写正文时统一语气", "润色对白"]
    assert ".storyide-routing.json" in preview["diff"]
    assert "续写正文时统一语气" in preview["diff"]

    applied = runtime.apply_manage(
        action="update",
        name="evolving",
        content=new_content,
        expected_hash=preview["before_hash"],
        category="story-writing",
        when_to_use=["续写正文时统一语气", "润色对白"],
        avoid_when=["只讨论写作方法"],
    )

    assert applied["status"] == "applied"
    skill_file = tmp_path / ".storyide" / "skills" / "evolving" / "SKILL.md"
    sidecar = json.loads((skill_file.parent / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert skill_file.read_text(encoding="utf-8") == new_content
    assert sidecar["skill_fingerprint"] == hashlib.sha256(skill_file.read_bytes()).hexdigest() == applied["after_hash"]
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-writing"
    assert descriptor["when_to_use"] == ["续写正文时统一语气", "润色对白"]
    assert descriptor["avoid_when"] == ["只讨论写作方法"]
    assert descriptor["fingerprint"] == sidecar["skill_fingerprint"]


def test_old_signature_update_preserves_existing_sidecar_classification(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.apply_manage(
        action="create",
        name="keep-route",
        content=_skill_text("keep-route"),
        category="story-review",
        when_to_use=["检查连续性"],
        avoid_when=["继续写正文"],
    )
    before = (tmp_path / ".storyide" / "skills" / "keep-route" / "SKILL.md").read_text(encoding="utf-8")
    new_content = _skill_text("keep-route", body="# Revised body\n")

    preview = runtime.preview_manage(action="update", name="keep-route", content=new_content, expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest())
    assert preview["classification"]["category"] == "story-review"
    applied = runtime.apply_manage(action="update", name="keep-route", content=new_content, expected_hash=preview["before_hash"])

    assert applied["status"] == "applied"
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["检查连续性"]
    assert descriptor["avoid_when"] == ["继续写正文"]
    sidecar = json.loads((tmp_path / ".storyide" / "skills" / "keep-route" / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert sidecar["skill_fingerprint"] == descriptor["fingerprint"] == applied["after_hash"]


def test_old_signature_update_of_legacy_frontmatter_skill_preserves_and_writes_sidecar(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    directory = _write_skill(tmp_path, "legacy-edit", extra=f"metadata:\n{LEGACY_ROUTING}", parent=".storyide/skills")
    before = (directory / "SKILL.md").read_text(encoding="utf-8")
    new_content = before + "\nMore procedure.\n"

    preview = runtime.preview_manage(action="update", name="legacy-edit", content=new_content, expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest())
    assert preview["classification"]["category"] == "story-writing"
    runtime.apply_manage(action="update", name="legacy-edit", content=new_content, expected_hash=preview["before_hash"])

    sidecar = json.loads((directory / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert sidecar["category"] == "story-writing"
    assert sidecar["when_to_use"] == ["续写章节时保持人物声音", "润色对话与场景节奏"]
    assert sidecar["skill_fingerprint"] == hashlib.sha256((directory / "SKILL.md").read_bytes()).hexdigest()
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-writing"


def test_update_of_legacy_skill_with_changed_frontmatter_uses_new_frontmatter(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    directory = _write_skill(tmp_path, "legacy-change", extra=f"metadata:\n{LEGACY_ROUTING}", parent=".storyide/skills")
    before = (directory / "SKILL.md").read_text(encoding="utf-8")
    new_extra = (
        "metadata:\n"
        "  category: story-review\n"
        "  when_to_use:\n"
        "    - 审阅章节事实一致性\n"
        "  avoid_when:\n"
        "    - 续写正文时\n"
    )
    new_content = _skill_text("legacy-change", extra=new_extra, body="# Changed\n")

    preview = runtime.preview_manage(action="update", name="legacy-change", content=new_content, expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest())
    assert preview["classification"]["category"] == "story-review"
    assert preview["classification"]["when_to_use"] == ["审阅章节事实一致性"]
    runtime.apply_manage(action="update", name="legacy-change", content=new_content, expected_hash=preview["before_hash"])

    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["审阅章节事实一致性"]
    assert descriptor["avoid_when"] == ["续写正文时"]


def test_update_keeps_unspecified_fields_and_can_clear_avoid_when(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.apply_manage(
        action="create", name="partial", content=_skill_text("partial"),
        category="story-review", when_to_use=["检查连续性"], avoid_when=["直接续写"],
    )
    before = (tmp_path / ".storyide" / "skills" / "partial" / "SKILL.md").read_text(encoding="utf-8")
    new_content = _skill_text("partial", body="# Updated\n")

    preview = runtime.preview_manage(
        action="update", name="partial", content=new_content,
        expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest(),
        when_to_use=["检查连续性", "审阅前后矛盾"],
        avoid_when=[],
    )
    assert preview["classification"] == {
        "category": "story-review",
        "category_description": "连贯性、事实一致性、逻辑、校对与文稿质量审阅",
        "when_to_use": ["检查连续性", "审阅前后矛盾"],
        "avoid_when": [],
    }
    runtime.apply_manage(
        action="update", name="partial", content=new_content, expected_hash=preview["before_hash"],
        when_to_use=["检查连续性", "审阅前后矛盾"], avoid_when=[],
    )
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["when_to_use"] == ["检查连续性", "审阅前后矛盾"]
    assert descriptor["avoid_when"] == []


def test_custom_category_requires_a_definition_and_can_reuse_existing_one(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    with pytest.raises(SkillError):
        runtime.preview_manage(
            action="create", name="custom-no-desc", content=_skill_text("custom-no-desc"),
            category="poetry-review", when_to_use=["审阅现代诗"],
        )
    assert not (tmp_path / ".storyide" / "skills" / "custom-no-desc").exists()

    runtime.apply_manage(
        action="create", name="poetry-first", content=_skill_text("poetry-first"),
        category="poetry-review", category_description="  诗歌节奏、意象与跨行审阅  ",
        when_to_use=["审阅现代诗的节奏"],
    )
    second = runtime.apply_manage(
        action="create", name="poetry-second", content=_skill_text("poetry-second"),
        category="poetry-review", when_to_use=["检查诗歌的意象一致性"],
    )

    assert second["classification"]["category_description"] == "诗歌节奏、意象与跨行审阅"
    by_name = {item["name"]: item for item in runtime.list_skills()["skills"]}
    assert by_name["poetry-first"]["category_description"] == "诗歌节奏、意象与跨行审阅"
    assert by_name["poetry-second"]["category_description"] == "诗歌节奏、意象与跨行审阅"

    with pytest.raises(SkillError):
        runtime.preview_manage(
            action="create", name="poetry-third", content=_skill_text("poetry-third"),
            category="poetry-review", category_description="另一个冲突定义",
            when_to_use=["检查诗歌押韵"],
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"category": "story-review", "when_to_use": []},
        {"category": "story-writing", "category_description": "改过的内置描述", "when_to_use": ["续写"]},
        {"category": "Not Kebab", "when_to_use": ["续写"]},
        {"category": "story-review", "when_to_use": ["x" * 241]},
        {"category": "story-review", "when_to_use": [f"条件{i}" for i in range(7)]},
        {"category": "story-review", "when_to_use": ["  "]},
        {"category": "unclassified", "when_to_use": ["多余的路由提示"], "avoid_when": []},
    ],
)
def test_invalid_manage_classification_raises_skill_error_not_value_error(tmp_path: Path, kwargs: dict) -> None:
    runtime = _runtime(tmp_path)
    name = "invalid-route"
    with pytest.raises(SkillError):
        runtime.apply_manage(action="create", name=name, content=_skill_text(name), **kwargs)
    assert not (tmp_path / ".storyide" / "skills" / name).exists()


def test_unclassified_create_with_empty_cues_is_allowed(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    applied = runtime.apply_manage(
        action="create", name="explicit-unclassified", content=_skill_text("explicit-unclassified"),
        category="unclassified", when_to_use=[], avoid_when=[],
    )
    assert applied["classification"]["category"] == "unclassified"
    assert applied["classification"]["when_to_use"] == []
    assert runtime.list_skills()["skills"][0]["category"] == "unclassified"


def test_legacy_only_update_explicitly_retains_existing_route_when_no_sidecar(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    directory = _write_skill(tmp_path, "legacy-manual", extra=f"metadata:\n{LEGACY_ROUTING}", parent=".storyide/skills")
    before = (directory / "SKILL.md").read_text(encoding="utf-8")
    new_content = _skill_text("legacy-manual", body="# New body\n")

    preview = runtime.preview_manage(
        action="update", name="legacy-manual", content=new_content,
        expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest(),
    )
    assert preview["classification"]["category"] == "story-writing"
    assert "when_to_use" not in json.loads((directory / ".storyide-routing.json").read_text(encoding="utf-8")) if (directory / ".storyide-routing.json").exists() else True


def test_sidecar_symlink_is_refused_for_create_and_update(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    directory = _write_skill(tmp_path, "symlinked", parent=".storyide/skills")
    sidecar = directory / ".storyide-routing.json"
    if not try_file_link(sidecar, outside):
        external = tmp_path / "external"
        external.mkdir()
        outside = outside.rename(external / "outside.json")
        directory_link(sidecar, external)
    before = (directory / "SKILL.md").read_text(encoding="utf-8")

    with pytest.raises(SkillError):
        runtime.preview_manage(
            action="update", name="symlinked", content=_skill_text("symlinked", body="# Changed\n"),
            expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest(),
            category="story-writing", when_to_use=["续写"],
        )
    with pytest.raises(SkillError):
        runtime.apply_manage(
            action="update", name="symlinked", content=_skill_text("symlinked", body="# Changed\n"),
            expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest(),
            category="story-writing", when_to_use=["续写"],
        )
    assert outside.read_text(encoding="utf-8") == "{}"
    assert (directory / "SKILL.md").read_text(encoding="utf-8") == before


def test_update_rolls_back_both_files_when_the_sidecar_replace_fails(tmp_path: Path, monkeypatch) -> None:
    """SKILL.md 与 sidecar 必须一起成功或一起保持原样，不能留下新正文配旧指纹。"""

    import backend.agent_skills as agent_skills_module

    runtime = _runtime(tmp_path)
    runtime.apply_manage(
        action="create", name="atomic-update", content=_skill_text("atomic-update"),
        category="story-review", when_to_use=["检查连续性"], avoid_when=["直接续写"],
    )
    directory = tmp_path / ".storyide" / "skills" / "atomic-update"
    skill_file = directory / "SKILL.md"
    sidecar_file = directory / ".storyide-routing.json"
    skill_before = skill_file.read_bytes()
    sidecar_before = sidecar_file.read_bytes()

    real_replace = agent_skills_module.os.replace
    calls: list[tuple[Path, Path]] = []

    def failing_sidecar_replace(source, destination, *args, **kwargs):
        calls.append((Path(source), Path(destination)))
        if Path(destination) == sidecar_file:
            raise OSError("simulated sidecar replace failure")
        return real_replace(source, destination, *args, **kwargs)

    monkeypatch.setattr(agent_skills_module.os, "replace", failing_sidecar_replace)
    new_content = _skill_text("atomic-update", body="# Should not remain\n")

    with pytest.raises(SkillError):
        runtime.apply_manage(
            action="update", name="atomic-update", content=new_content,
            expected_hash=hashlib.sha256(skill_before).hexdigest(),
            when_to_use=["检查连续性", "审阅前后矛盾"],
        )

    assert calls, "the update should have attempted the sidecar replacement"
    assert skill_file.read_bytes() == skill_before
    assert sidecar_file.read_bytes() == sidecar_before
    assert sorted(path.name for path in directory.iterdir()) == [".storyide-routing.json", "SKILL.md"]


@pytest.mark.parametrize("linked_area", [".storyide", ".storyide/skills", ".storyide/skills/other"])
def test_skill_directory_links_are_not_indexed_or_made_editable(tmp_path: Path, linked_area: str) -> None:
    book = tmp_path / "book"
    book.mkdir()
    runtime = _runtime(book)
    external = tmp_path / "outside"
    skill = _write_skill(external, "other")
    link = book / linked_area
    link.parent.mkdir(parents=True, exist_ok=True)
    target = external / Path(linked_area).relative_to(".storyide")
    directory_link(link, target)
    for view in (runtime, _runtime(book)):
        assert view.list_skills()["skills"] == []
        with pytest.raises(SkillError):
            view.view_skill("other")
    assert (skill / "SKILL.md").is_file()


@pytest.mark.parametrize("linked_area", [".storyide", ".storyide/skills"])
def test_sidecar_directory_symlink_is_refused(tmp_path: Path, linked_area: str) -> None:
    runtime = _runtime(tmp_path)
    external = tmp_path / "external-skills"
    external.mkdir()
    skills_root = tmp_path / linked_area
    skills_root.parent.mkdir(parents=True, exist_ok=True)
    directory_link(skills_root, external)

    with pytest.raises(SkillError):
        runtime.apply_manage(
            action="create", name="under-symlink", content=_skill_text("under-symlink"),
            category="story-writing", when_to_use=["续写"],
        )
    assert list(external.iterdir()) == []


def test_non_content_actions_reject_classification_fields_and_leave_sidecar_alone(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    directory = _write_skill(tmp_path, "fixed-route", extra=f"metadata:\n{LEGACY_ROUTING}", parent=".storyide/skills")
    _write_sidecar(directory)
    sidecar_before = (directory / ".storyide-routing.json").read_bytes()
    skill_before = (directory / "SKILL.md").read_bytes()

    with pytest.raises(SkillError):
        runtime.preview_manage(action="write_file", name="fixed-route", relative_path="notes.md", file_content="x", category="story-writing", when_to_use=["续写"])
    with pytest.raises(SkillError):
        runtime.apply_manage(action="write_file", name="fixed-route", relative_path="notes.md", file_content="x", avoid_when=["不适用"])
    with pytest.raises(SkillError):
        runtime.apply_manage(action="delete", name="fixed-route", category="story-writing")

    assert (directory / ".storyide-routing.json").read_bytes() == sidecar_before
    assert (directory / "SKILL.md").read_bytes() == skill_before
    assert not (directory / "notes.md").exists()

    runtime.apply_manage(action="write_file", name="fixed-route", relative_path="notes.md", file_content="support")
    assert (directory / "notes.md").read_text(encoding="utf-8") == "support"
    assert (directory / ".storyide-routing.json").read_bytes() == sidecar_before

    runtime.apply_manage(action="delete", name="fixed-route")
    assert not directory.exists()
    assert (tmp_path / ".storyide" / "trash" / "skills").is_dir()


def test_edit_action_alias_also_updates_route(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.apply_manage(
        action="create", name="aliased", content=_skill_text("aliased"),
        category="story-review", when_to_use=["检查连续性"],
    )
    before = (tmp_path / ".storyide" / "skills" / "aliased" / "SKILL.md").read_text(encoding="utf-8")
    preview = runtime.preview_manage(
        action="edit", name="aliased", content=_skill_text("aliased", body="# Edited\n"),
        expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest(),
    )
    applied = runtime.apply_manage(
        action="edit", name="aliased", content=_skill_text("aliased", body="# Edited\n"),
        expected_hash=preview["before_hash"],
    )
    assert applied["status"] == "applied"
    descriptor = runtime.list_skills()["skills"][0]
    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["检查连续性"]


# ── D. 工具参数、Agent 工具与设置服务透传 ──────────────────────────────────────


def test_manage_skill_args_optional_classification_and_validation() -> None:
    legacy = ManageSkillArgs(action="create", name="legacy", content="x")
    assert legacy.category is None
    assert legacy.category_description is None
    assert legacy.when_to_use is None
    assert legacy.avoid_when is None

    args = ManageSkillArgs(
        action="create",
        name="classified",
        content="x",
        category="story-review",
        category_description="  前后 空白  ",
        when_to_use=["  检查 连续性 ", "检查 连续性", "审阅 矛盾"],
        avoid_when=[" 续写正文 "],
    )
    assert args.category == "story-review"
    assert args.category_description == "前后 空白"
    assert args.when_to_use == ["检查 连续性", "审阅 矛盾"]
    assert args.avoid_when == ["续写正文"]

    unclassified = ManageSkillArgs(action="create", name="u", content="x", category="unclassified", when_to_use=[], avoid_when=[])
    assert unclassified.category == "unclassified"
    assert unclassified.when_to_use == []
    assert unclassified.avoid_when == []

    assert ManageSkillArgs(action="delete", name="legacy").category is None

    for bad in (
        {"category": "Bad Category"},
        {"category": "story-review", "when_to_use": []},
        {"when_to_use": [f"cue-{i}" for i in range(7)]},
        {"avoid_when": [f"cue-{i}" for i in range(7)]},
        {"when_to_use": [""]},
        {"when_to_use": ["  "]},
        {"avoid_when": ["x" * 241]},
        {"category_description": "x" * 241},
    ):
        with pytest.raises(ValidationError):
            ManageSkillArgs(action="create", name="bad", content="x", **bad)


def test_agent_tool_manage_forwards_classification_and_persists_route(tmp_path: Path) -> None:
    context = _context(tmp_path)
    content = _skill_text("tool-created")
    args = ManageSkillArgs(
        action="create",
        name="tool-created",
        content=content,
        category="story-review",
        when_to_use=["检查角色行为一致性", "审阅伏笔回收"],
        avoid_when=["直接续写正文"],
    )

    preview = preview_manage_skill(context, args)
    assert isinstance(preview, dict)
    assert preview["classification"]["category"] == "story-review"
    assert preview["classification"]["when_to_use"] == ["检查角色行为一致性", "审阅伏笔回收"]
    assert preview["classification"]["avoid_when"] == ["直接续写正文"]

    applied = manage_skill(context, args)
    assert applied["status"] == "applied"
    descriptor = _runtime(tmp_path).list_skills()["skills"][0]
    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["检查角色行为一致性", "审阅伏笔回收"]
    assert descriptor["avoid_when"] == ["直接续写正文"]


def test_agent_tool_update_without_classification_fields_keeps_route(tmp_path: Path) -> None:
    context = _context(tmp_path)
    content = _skill_text("tool-updated")
    manage_skill(
        context,
        ManageSkillArgs(
            action="create", name="tool-updated", content=content,
            category="story-writing", when_to_use=["续写正文"], avoid_when=["只读资料"],
        ),
    )
    before = (tmp_path / ".storyide" / "skills" / "tool-updated" / "SKILL.md").read_text(encoding="utf-8")
    new_content = _skill_text("tool-updated", body="# Updated by tool\n")
    update_args = ManageSkillArgs(action="update", name="tool-updated", content=new_content, expected_hash=hashlib.sha256(before.encode("utf-8")).hexdigest())

    preview = preview_manage_skill(context, update_args)
    assert preview["classification"]["category"] == "story-writing"
    assert preview["classification"]["when_to_use"] == ["续写正文"]
    applied = manage_skill(context, update_args)
    assert applied["status"] == "applied"
    descriptor = _runtime(tmp_path).list_skills()["skills"][0]
    assert descriptor["category"] == "story-writing"
    assert descriptor["when_to_use"] == ["续写正文"]
    assert descriptor["avoid_when"] == ["只读资料"]


def test_settings_service_preview_and_apply_forward_classification(tmp_path: Path) -> None:
    service = _settings_service(tmp_path)
    content = _skill_text("settings-created")
    payload = {
        "action": "create",
        "name": "settings-created",
        "content": content,
        "category": "story-review",
        "when_to_use": ["检查时间线", "审阅前后矛盾"],
        "avoid_when": ["直接续写正文"],
    }

    preview = service.preview_manage_skill_for_settings("alpha", payload)
    assert preview["classification"]["category"] == "story-review"
    assert preview["classification"]["when_to_use"] == ["检查时间线", "审阅前后矛盾"]
    assert preview["classification"]["avoid_when"] == ["直接续写正文"]
    assert ".storyide-routing.json" in preview["diff"]

    applied = service.apply_manage_skill_for_settings("alpha", payload)
    assert applied["status"] == "applied"
    descriptor = next(item for item in service.list_skills_for_settings("alpha")["skills"] if item["name"] == "settings-created")
    assert descriptor["category"] == "story-review"
    assert descriptor["when_to_use"] == ["检查时间线", "审阅前后矛盾"]
    assert descriptor["avoid_when"] == ["直接续写正文"]
    sidecar = json.loads((tmp_path / ".storyide" / "skills" / "settings-created" / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert sidecar["skill_fingerprint"] == descriptor["fingerprint"] == applied["after_hash"]


def test_settings_service_update_can_clear_avoid_when_and_change_category(tmp_path: Path) -> None:
    service = _settings_service(tmp_path)
    created = service.apply_manage_skill_for_settings("alpha", {
        "action": "create", "name": "settings-edit", "content": _skill_text("settings-edit"),
        "category": "story-review", "when_to_use": ["检查连续性"], "avoid_when": ["直接续写"],
    })
    before_hash = created["after_hash"]
    updated_content = _skill_text("settings-edit", body="# Updated settings body\n")
    payload = {
        "action": "update", "name": "settings-edit", "content": updated_content,
        "expected_hash": before_hash, "category": "story-writing",
        "when_to_use": ["续写章节"], "avoid_when": [],
    }
    preview = service.preview_manage_skill_for_settings("alpha", payload)
    assert preview["classification"]["category"] == "story-writing"
    assert preview["classification"]["avoid_when"] == []
    applied = service.apply_manage_skill_for_settings("alpha", payload)
    assert applied["classification"]["avoid_when"] == []
    descriptor = next(item for item in service.list_skills_for_settings("alpha")["skills"] if item["name"] == "settings-edit")
    assert descriptor["category"] == "story-writing"
    assert descriptor["when_to_use"] == ["续写章节"]
    assert descriptor["avoid_when"] == []


def test_settings_service_legacy_payloads_without_classification_still_work(tmp_path: Path) -> None:
    service = _settings_service(tmp_path)
    content = _skill_text("settings-legacy")
    preview = service.preview_manage_skill_for_settings("alpha", {"action": "create", "name": "settings-legacy", "content": content})
    assert preview["classification"]["category"] == "unclassified"
    applied = service.apply_manage_skill_for_settings("alpha", {"action": "create", "name": "settings-legacy", "content": content})
    assert applied["status"] == "applied"
    descriptor = next(item for item in service.list_skills_for_settings("alpha")["skills"] if item["name"] == "settings-legacy")
    assert descriptor["category"] == "unclassified"


def test_settings_service_rejects_invalid_classification_as_skill_error(tmp_path: Path) -> None:
    service = _settings_service(tmp_path)
    with pytest.raises(SkillError):
        service.preview_manage_skill_for_settings("alpha", {
            "action": "create", "name": "bad-settings", "content": _skill_text("bad-settings"),
            "category": "story-review", "when_to_use": [],
        })
    assert not (tmp_path / ".storyide" / "skills" / "bad-settings").exists()
