import json
import struct
from pathlib import Path
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]


def _png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_032_brand_assets_and_pwa_metadata_use_storyide_contract():
    guidelines = (ROOT / "docs" / "brand-guidelines.md").read_text(encoding="utf-8")
    assert "StoryIDE" in guidelines
    assert "页面/正文承载体 + 连续故事线" in guidelines
    assert "#2563EB" in guidelines
    assert "APP_NAME" in guidelines

    manifest = json.loads((ROOT / "frontend" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["short_name"] == "StoryIDE"
    assert manifest["id"] == "/?source=pwa"
    assert manifest["description"] == "A local-first workspace for long-form writing"
    assert manifest["theme_color"] == "#2563EB"

    icons = {icon["src"]: icon for icon in manifest["icons"]}
    assert icons["/static/favicon.svg"]["type"] == "image/svg+xml"
    assert icons["/static/icon-192.png"]["type"] == "image/png"
    assert icons["/static/icon-192.png"]["sizes"] == "192x192"
    assert icons["/static/icon-192.png"]["purpose"] == "any maskable"
    assert icons["/static/icon-512.png"]["type"] == "image/png"
    assert icons["/static/icon-512.png"]["sizes"] == "512x512"

    for relative_path in ("frontend/index.html", "frontend/login.html"):
        content = (ROOT / relative_path).read_text(encoding="utf-8")
        assert 'type="image/png" href="/static/favicon.svg"' not in content
        assert '/static/favicon-16.png' in content
        assert '/static/favicon-32.png' in content
        assert '/static/apple-touch-icon.png' in content
        assert 'theme-color" content="#2563EB"' in content
        assert 'application-name" content="__APP_NAME__"' in content


def test_032_logo_assets_are_vector_marks_without_legacy_discovery_visuals():
    for relative_path in (
        "frontend/logo.svg",
        "frontend/favicon.svg",
        "frontend/wordmark.svg",
        "frontend/wordmark-reversed.svg",
    ):
        path = ROOT / relative_path
        root = ElementTree.fromstring(path.read_text(encoding="utf-8"))
        assert root.tag.endswith("svg")
        assert root.attrib.get("viewBox")
        content = path.read_text(encoding="utf-8").lower()
        if "wordmark" in path.name:
            assert "<text" not in content
            assert "storyide line sans" in content
        else:
            assert "lineargradient" not in content
        assert "magnifying" not in content
        assert "667eea" not in content
        assert "764ba2" not in content
        assert "5568d3" not in content


def test_032_raster_assets_and_build_cache_are_complete():
    expected_sizes = {
        "frontend/favicon-16.png": (16, 16),
        "frontend/favicon-32.png": (32, 32),
        "frontend/apple-touch-icon.png": (180, 180),
        "frontend/icon-192.png": (192, 192),
        "frontend/icon-512.png": (512, 512),
    }
    for relative_path, expected in expected_sizes.items():
        path = ROOT / relative_path
        assert path.is_file(), relative_path
        assert _png_dimensions(path) == expected

    build = (ROOT / "frontend" / "build.mjs").read_text(encoding="utf-8")
    for relative_path in expected_sizes:
        assert Path(relative_path).name in build

    index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    sw = (ROOT / "frontend" / "sw.js").read_text(encoding="utf-8")
    semantic_runtime = (ROOT / "frontend" / "story-language-runtime.js").read_text(encoding="utf-8")
    assert 'class="storyide-wordmark-heading storyide-wordmark-heading-light"' in index
    assert 'class="storyide-wordmark-heading storyide-wordmark-heading-reversed"' in index
    assert '/static/app.js?v=__APP_VERSION__&ui=98' in index
    assert '/static/app.js?v=__APP_VERSION__&ui=98' in sw
    assert '/static/story-language-runtime.js?v=__APP_VERSION__&ui=98' in index
    assert './story-language-service.js?ui=98' in semantic_runtime
    assert "/static/icon-192.png" in sw
    assert "/static/icon-512.png" in sw


def test_032_release_identity_is_0_4_0_and_active_surfaces_are_storyide():
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == "0.4.0"

    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["version"] == "0.4.0"
    assert lock["version"] == "0.4.0"
    assert lock["packages"][""]["version"] == "0.4.0"

    for relative_path in (
        "frontend/index.html",
        "frontend/login.html",
        "frontend/manifest.json",
        "frontend/sw.js",
        "README.md",
        "PRODUCT.md",
        "config.yaml",
        "run.py",
    ):
        content = (ROOT / relative_path).read_text(encoding="utf-8")
        assert "NoteDiscovery" not in content
        assert "notediscovery.com" not in content


def test_032_product_taglines_describe_story_creation_not_a_knowledge_base():
    zh = json.loads((ROOT / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "locales" / "en-US.json").read_text(encoding="utf-8"))

    assert zh["app"]["tagline"] == "本地优先的故事创作工作台"
    assert zh["login"]["tagline"] == "本地优先的故事创作工作台"
    assert en["app"]["tagline"] == "A local-first workspace for long-form writing"
    assert en["login"]["tagline"] == "A local-first workspace for long-form writing"


def test_all_locale_taglines_are_storyide_safe_and_partial_surfaces_are_explicit():
    locale_paths = sorted((ROOT / "locales").glob("*.json"))
    assert len(locale_paths) >= 2

    for path in locale_paths:
        locale = json.loads(path.read_text(encoding="utf-8"))
        tagline = f"{locale['app']['tagline']} {locale['login']['tagline']}".lower()
        assert tagline.strip()
        assert not any(term in tagline for term in ("knowledge base", "wissensdatenbank", "base de connaissances", "baza wiedzy", "база знаний", "ナレッジベース", "baza znanja", "tudásbázis"))
        assert locale["login"]["footer"] != "🔒 Secure & Self-Hosted"


def test_storyide_copy_and_status_labels_match_the_current_product_model():
    zh = json.loads((ROOT / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "locales" / "en-US.json").read_text(encoding="utf-8"))
    index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    mcp_tools = (ROOT / "mcp_server" / "tools.py").read_text(encoding="utf-8")

    assert zh["story"]["model_settings_description"] == "配置全局生效；密钥不会写入项目数据库或备份。"
    assert en["story"]["model_settings_description"] == "This configuration applies globally; the API key is not written to project databases or backups."
    assert "知识图谱和反向链接" in zh["story"]["rag_description"]
    assert "graph nodes, and backlinks" in en["story"]["rag_description"]
    assert zh["settings"]["backend_upload"] == "文档上传上限"
    assert en["settings"]["backend_upload"] == "Document upload limit"
    assert zh["sidebar"]["folders_and_notes"] == "项目文档"
    assert en["sidebar"]["folders_and_notes"] == "Project documents"

    assert "storyRagModeLabel" in app
    assert "storyRagScopeLabel" in app
    assert "storyRagStatusLabel" in app
    assert "storyModelStatusLabel" in app
    assert "storyRagModeLabel(storyRagSettings.retrieval_mode)" in index
    assert "storyRagScopeLabel(storyRagSettings.index_scope)" in index
    assert "storyModelStatusLabel" in index
    assert "storyRagStatusLabel(storyRagStatus)" in index

    assert "knowledge-base" not in pyproject
    assert "personal-wiki" not in pyproject
    assert "in the knowledge base" not in mcp_tools


def test_creation_entry_and_implicit_project_recovery_are_part_of_one_workspace():
    index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")

    assert 'id="story-new-story-actions"' in index
    assert "t('story.new_chapter')" in index
    assert "t('story.new_project')" in index
    assert "t('sidebar.new_drawing')" in index
    assert "storyProjectClaimId" in index
    assert "story.unclaimed_project_desc" in index
    assert "openStoryProjectClaimCreator" in index
    assert "projects/" in app
    assert "/claim" in app
    assert "new_button_option_project" in index
    assert "new_button_option_chapter" in index
    assert "case 'project'" in app
    assert "case 'chapter'" in app
