"""开源仓库文档守卫：README、社区文件与相对链接不能悄悄失效。"""

from __future__ import annotations

import re
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]

COMMUNITY_DOCS = (
    "README.md",
    "README.en.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CODE_OF_CONDUCT.md",
    "CHANGELOG.md",
    "NOTICE",
    "docs/README.md",
)

GUIDE_DOCS = (
    "docs/guide/README.md",
    "docs/guide/README.en.md",
    "docs/guide/installation.md",
    "docs/guide/workspace.md",
    "docs/guide/manuscripts.md",
    "docs/guide/story-materials.md",
    "docs/guide/blueprints.md",
    "docs/guide/chapter-plot.md",
    "docs/guide/delivery.md",
    "docs/guide/agent.md",
    "docs/guide/retrieval.md",
    "docs/guide/plugins.md",
    "docs/guide/desktop.md",
    "docs/guide/backup-upgrade.md",
    "docs/guide/faq.md",
    "docs/guide/troubleshooting.md",
)

ISSUE_TEMPLATES = (
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/feature_request.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
)


def _relative_links(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]+)\)", text)
    links += re.findall(r'href="([^"]+)"', text)
    return [
        link
        for link in links
        if not link.startswith(("http://", "https://", "#", "mailto:"))
    ]


def test_community_docs_exist_and_relative_links_resolve():
    for relative in COMMUNITY_DOCS:
        path = ROOT / relative
        assert path.is_file(), relative
        for link in _relative_links(path):
            target = link.split("#", 1)[0]
            if not target:
                continue
            assert (path.parent / target).exists(), f"{relative}: {link}"


def test_guide_docs_exist_and_relative_links_resolve():
    for relative in GUIDE_DOCS:
        path = ROOT / relative
        assert path.is_file(), relative
        for link in _relative_links(path):
            target = link.split("#", 1)[0]
            if not target:
                continue
            assert (path.parent / target).exists(), f"{relative}: {link}"


def test_readme_language_switch_and_current_version():
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    chinese = (ROOT / "README.md").read_text(encoding="utf-8")
    english = (ROOT / "README.en.md").read_text(encoding="utf-8")

    assert "README.en.md" in chinese
    assert "README.md" in english
    assert version in chinese
    assert version in english


def test_author_guides_use_the_workspace_vocabulary():
    jargon = (
        "project_id", "Story Commit", "Python sidecar", "backend.main:app",
        "数据形状", "服务端权威", "执行 payload", "设置 → Agent 技能",
    )
    for relative in GUIDE_DOCS:
        text = (ROOT / relative).read_text(encoding="utf-8")
        prose = re.sub(r"```.*?```", "", text, flags=re.S)
        for term in jargon:
            assert term not in prose, f"{relative}: {term}"

    guide = (ROOT / "docs/guide/agent.md").read_text(encoding="utf-8")
    for option in ("帮我批准", "这条消息允许的修改", "只读", "只给候选", "不建候选"):
        assert option in guide


def test_readme_does_not_reintroduce_retired_brand_or_version():
    for relative in ("README.md", "README.en.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        for retired in ("NoteDiscovery", "notediscovery.com", "UNLICENSED"):
            assert retired not in text, f"{relative}: {retired}"
        assert "The current rebuild is `0.6.0a1`" not in text, relative
        assert "当前仓库版本为 `0.6.0a1`" not in text, relative


def test_readme_mentions_yanxu_harness():
    for relative in ("README.md", "README.en.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "https://github.com/SZWzz/yanxu-harness" in text, relative
        assert "packages/agent-harness" in text, relative


def test_readme_capability_table_links_to_user_guide():
    cases = (
        ("README.md", "## 能做什么", "## 作者始终掌控"),
        ("README.en.md", "## What it can do", "## The author stays in control"),
    )
    expected = (
        "docs/guide/manuscripts.md",
        "docs/guide/story-materials.md",
        "docs/guide/blueprints.md",
        "docs/guide/chapter-plot.md",
        "docs/guide/delivery.md",
        "docs/guide/agent.md",
        "docs/guide/retrieval.md",
        "docs/guide/plugins.md",
        "docs/guide/desktop.md",
        "docs/guide/backup-upgrade.md",
    )
    for relative, start_heading, end_heading in cases:
        text = (ROOT / relative).read_text(encoding="utf-8")
        section = text.split(start_heading, 1)[1].split(end_heading, 1)[0]
        for page in expected:
            assert page in section, f"{relative}: {page}"
        assert "docs/implementation/" not in section, relative


def test_readme_highlights_plugin_extensions():
    cases = (
        ("README.md", "## 插件与扩展能力"),
        ("README.en.md", "## Plugin and extension capabilities"),
    )
    for relative, heading in cases:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert heading in text, relative
        section = text.split(heading, 1)[1].split("\n## ", 1)[0]
        for token in ("agent:tools", "ui:pages", "story:propose", "provider:read", "notes:read", "notes:write"):
            assert token in section, f"{relative}: {token}"


def test_readme_mentions_agent_skills_settings():
    cases = (
        ("README.md", "设置 → 技能库"),
        ("README.en.md", "Settings → Skill library"),
    )
    for relative, token in cases:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert token in text, relative
        assert "SKILL.md" in text, relative
        assert "ZIP" in text, relative
        assert "卸载" in text or "uninstall" in text, relative


def test_source_run_port_in_user_docs_matches_config():
    """源码运行示例/入口 URL 必须跟 config.yaml 的 server.port 一致。

    README 的 ``--port 8765`` 曾与 ``config.yaml`` 的 ``server.port: 8000`` 漂移，
    导致照文档启动后浏览器打开的是错误端口；这里从配置读取真值，禁止再手写旧端口。
    """

    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    port = str(config["server"]["port"])
    docs = (
        "README.md",
        "README.en.md",
        "CONTRIBUTING.md",
        "docs/guide/installation.md",
        "docs/guide/troubleshooting.md",
    )
    for relative in docs:
        text = (ROOT / relative).read_text(encoding="utf-8")
        for match in re.finditer(r"--port\s+(\d+)", text):
            assert match.group(1) == port, f"{relative}: --port {match.group(1)} != config {port}"
        for match in re.finditer(r"http://127\.0\.0\.1:(\d+)/>", text):
            assert match.group(1) == port, f"{relative}: URL port {match.group(1)} != config {port}"


def test_issue_templates_are_valid_yaml():
    for relative in ISSUE_TEMPLATES:
        path = ROOT / relative
        assert path.is_file(), relative
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), relative
