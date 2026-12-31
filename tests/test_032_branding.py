import json
import struct
import zlib
from pathlib import Path
from xml.etree import ElementTree

import pytest

from pwa_assets import require_pwa_assets

_require_pwa_assets = require_pwa_assets


ROOT = Path(__file__).resolve().parents[1]
# 2026-11 起的记号是「纸色底 + 墨色线」，不再是蓝底反白（见 docs/brand-guidelines.md）。
BRAND_PAPER_TILE = (248, 244, 233)  # #F8F4E9：图标整块底色
BRAND_INK = (33, 32, 28)            # #21201C：记号的墨色


def _png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _png_pixels(path: Path) -> list[tuple[tuple[int, int, int], ...]]:
    """Decode an 8-bit, non-interlaced PNG into rows of (r, g, b).

    Dimensions alone prove nothing about the picture: the first version of the icon
    renderer wrote five correctly-sized PNGs of a broken-image placeholder, and every
    size assertion in this file was satisfied by them. So the raster gate looks at
    pixels.
    """

    data = path.read_bytes()
    position = 8
    width = height = 0
    channels = 3
    idat = bytearray()
    while position + 8 <= len(data):
        length = struct.unpack(">I", data[position : position + 4])[0]
        kind = data[position + 4 : position + 8]
        chunk = data[position + 8 : position + 8 + length]
        position += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
            assert bit_depth == 8 and interlace == 0, (bit_depth, interlace)
            assert color_type in {2, 6}, color_type
            channels = 4 if color_type == 6 else 3
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break

    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    rows: list[bytes] = []
    previous = bytearray(stride)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        offset += 1
        line = bytearray(raw[offset : offset + stride])
        offset += stride
        for index in range(stride):
            left = line[index - channels] if index >= channels else 0
            up = previous[index]
            up_left = previous[index - channels] if index >= channels else 0
            if filter_type == 1:
                line[index] = (line[index] + left) & 0xFF
            elif filter_type == 2:
                line[index] = (line[index] + up) & 0xFF
            elif filter_type == 3:
                line[index] = (line[index] + ((left + up) >> 1)) & 0xFF
            elif filter_type == 4:
                predictor = left + up - up_left
                distances = (abs(predictor - left), abs(predictor - up), abs(predictor - up_left))
                nearest = (left, up, up_left)[distances.index(min(distances))]
                line[index] = (line[index] + nearest) & 0xFF
            else:
                assert filter_type == 0, filter_type
        rows.append(bytes(line))
        previous = line
    assert offset == len(raw), (offset, len(raw))
    return [
        tuple(tuple(pixel[index : index + 3]) for index in range(0, stride, channels)) for pixel in rows
    ]


def _near(color: tuple[int, int, int], reference: tuple[int, int, int], tolerance: int = 12) -> bool:
    return all(abs(left - right) <= tolerance for left, right in zip(color, reference))


def test_032_brand_assets_and_pwa_metadata_use_yanxu_story_contract():
    guidelines = (ROOT / "docs" / "brand-guidelines.md").read_text(encoding="utf-8")
    assert "Yanxu Story" in guidelines
    assert "页面/正文承载体 + 连续故事线" in guidelines
    assert "#5757C3" in guidelines
    assert "APP_NAME" in guidelines

    _require_pwa_assets()

    manifest = json.loads((ROOT / "frontend" / "public" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "__APP_NAME__"
    assert manifest["short_name"] == "Yanxu Story"
    assert manifest["id"] == "/?source=pwa"
    assert manifest["description"] == "A local-first workspace for long-form writing"
    assert manifest["theme_color"] == "#5757C3"
    assert manifest["background_color"] == "#F0F1F5"

    icons = {icon["src"]: icon for icon in manifest["icons"]}
    assert icons["/static/favicon.svg"]["type"] == "image/svg+xml"
    assert icons["/static/icon-192.png"]["type"] == "image/png"
    assert icons["/static/icon-192.png"]["sizes"] == "192x192"
    assert icons["/static/icon-192.png"]["purpose"] == "any maskable"
    assert icons["/static/icon-512.png"]["type"] == "image/png"
    assert icons["/static/icon-512.png"]["sizes"] == "512x512"

    # `frontend/dist/index.html` 是**构建产物**（`dist/` 不入库，Dockerfile 也是现构建再 COPY）：
    # 未构建的工作树里点名跳过并给出重建命令，与 `require_pwa_assets` 同一口径。CI 的 python job
    # 先跑 `npm run build`，所以那一趟量的是真产物；两份源 HTML 没有这个前提，永远硬判。
    for relative_path in ("frontend/index.html",):
        _assert_brand_contract_in_html(relative_path)
    built = "frontend/dist/index.html"
    if not (ROOT / built).is_file():
        pytest.skip(f"{built} 还没构建：npm --prefix frontend run build")
    _assert_brand_contract_in_html(built)


def _assert_brand_contract_in_html(relative_path: str) -> None:
    content = (ROOT / relative_path).read_text(encoding="utf-8")
    assert 'type="image/png" href="/static/favicon.svg"' not in content
    assert '/static/favicon-16.png' in content
    assert '/static/favicon-32.png' in content
    assert '/static/apple-touch-icon.png' in content
    assert 'theme-color" content="#5757C3"' in content
    assert 'application-name" content="__APP_NAME__"' in content


def test_032_logo_assets_are_vector_marks_without_legacy_discovery_visuals():
    _require_pwa_assets()

    for relative_path in (
        "frontend/public/logo.svg",
        "frontend/public/favicon.svg",
        "frontend/brand/icon-master.svg",
    ):
        path = ROOT / relative_path
        root = ElementTree.fromstring(path.read_text(encoding="utf-8"))
        assert root.tag.endswith("svg")
        assert root.attrib.get("viewBox")
        content = path.read_text(encoding="utf-8").lower()
        assert "lineargradient" not in content
        assert "magnifying" not in content
        assert "667eea" not in content
        assert "764ba2" not in content
        assert "5568d3" not in content


def test_032_raster_assets_are_the_declared_sizes():
    """旧构建（build.mjs/sw.js/ui=98 版本号）的等价规则已换人守：
    `tests/test_release_paths.py`（Dockerfile/CI 与发布产物）、`tests/test_static_cache_gates.py`
    （哈希资产永久缓存 + 入口页每次复核）、`tests/test_delivery.py`（构建入口本身）。
    """

    _require_pwa_assets()

    expected_sizes = {
        "frontend/public/favicon-16.png": (16, 16),
        "frontend/public/favicon-32.png": (32, 32),
        "frontend/public/apple-touch-icon.png": (180, 180),
        "frontend/public/icon-192.png": (192, 192),
        "frontend/public/icon-512.png": (512, 512),
    }
    for relative_path, expected in expected_sizes.items():
        path = ROOT / relative_path
        assert path.is_file(), relative_path
        assert _png_dimensions(path) == expected


def test_032_raster_assets_actually_draw_the_mark():
    """尺寸对不代表画对了。

    图标渲染脚本的第一版写出过五张尺寸完全正确、内容却是浏览器"图片加载失败"占位符的
    PNG，上面那条按尺寸断言的用例对它们全部放行。所以这里逐像素看三件事：整块底色是
    纸色（启动器遮罩下不留透明角）、墨色记号真的被画出来、以及这个记号唯一的识别点
    —— 那条线越过了页面右边缘，而不是缩在纸里。
    """

    _require_pwa_assets()

    for relative_path in (
        "frontend/public/favicon-16.png",
        "frontend/public/favicon-32.png",
        "frontend/public/apple-touch-icon.png",
        "frontend/public/icon-192.png",
        "frontend/public/icon-512.png",
    ):
        pixels = _png_pixels(ROOT / relative_path)
        height = len(pixels)
        width = len(pixels[0])
        assert (width, height) == _png_dimensions(ROOT / relative_path)

        corner = pixels[0][0]
        assert _near(corner, BRAND_PAPER_TILE), f"{relative_path}: 角落是 {corner}，不是纸色底"
        colours = {pixel for row in pixels for pixel in row}
        assert len(colours) >= 6, f"{relative_path}: 整张只有 {len(colours)} 种颜色，这是空图"

        ink = [
            (x, y)
            for y in range(height)
            for x in range(width)
            if _near(pixels[y][x], BRAND_INK, 40)
        ]
        share = len(ink) / (width * height)
        assert 0.02 <= share <= 0.45, f"{relative_path}: 墨色占 {share:.1%}，记号没画出来或糊死了"
        if width >= 180:
            assert share >= 0.10, f"{relative_path}: 大图上墨色只占 {share:.1%}，记号退化了"

        story_line = [point for point in ink if point[0] / width >= 0.63]
        assert story_line, f"{relative_path}: 页面右边缘之外没有那条故事线，记号缩进了纸里"


def test_032_release_identity_matches_the_version_file():
    import re

    pep_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    match = re.fullmatch(r"(\d+\.\d+\.\d+)([ab]|rc)(\d+)", pep_version)
    npm_version = f"{match.group(1)}-{match.group(2)}{match.group(3)}" if match else pep_version

    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["version"] == npm_version
    assert lock["version"] == npm_version
    assert lock["packages"][""]["version"] == npm_version

    for relative_path in (
        "frontend/index.html",
        "README.md",
        "PRODUCT.md",
        "config.yaml",
        "run.py",
    ):
        content = (ROOT / relative_path).read_text(encoding="utf-8")
        assert "NoteDiscovery" not in content, relative_path
        assert "notediscovery.com" not in content, relative_path

    # 整棵前端源码树一并扫：新前端是这轮新写的，旧品牌混进来没人会发现。
    sources = [
        path
        for pattern in ("src/**/*.tsx", "src/**/*.ts", "public/*.html", "index.html")
        for path in (ROOT / "frontend").glob(pattern)
    ]
    assert sources, "前端源码树扫不到任何文件，这条门禁就没测到东西"
    for path in sources:
        content = path.read_text(encoding="utf-8")
        assert "NoteDiscovery" not in content, path
        assert "notediscovery.com" not in content, path


def test_default_app_name_matches_yanxu_story_browser_title():
    config = (ROOT / "config.yaml").read_text(encoding="utf-8")
    assert '  name: "Yanxu Story"' in config
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["name"] == "yanxu-story-frontend"
    assert lock["name"] == "yanxu-story-frontend"


def test_python_distribution_exposes_new_cli_and_keeps_storyide_alias(monkeypatch):
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "yanxu-story"' in pyproject
    assert 'yanxu-story = "backend.cli:main"' in pyproject
    assert 'storyide = "backend.cli:main"' in pyproject
    from backend.bootstrap.config import _validate_and_default

    fallback = _validate_and_default({
        "app": {}, "server": {}, "storage": {}, "authentication": {},
    })
    assert fallback["app"]["name"] == "Yanxu Story"
    from backend.cli import _parser

    assert _parser().prog == "yanxu-story"
    import backend.cli as cli

    calls = []
    monkeypatch.setattr(cli.sys, "argv", ["yanxu-story", "--help"])
    monkeypatch.setattr(cli, "cli_main", lambda args: calls.append(args))
    with pytest.raises(SystemExit):
        cli.main()
    assert calls == [["--help"]]
    proof = (ROOT / "scripts" / "skill_package_install_proof.py").read_text(encoding="utf-8")
    assert 'wheelhouse.glob("yanxu_story-*.whl")' in proof


def test_active_branding_copy_is_yanxu_story_across_ui_mcp_and_locales():
    about = (ROOT / "frontend" / "src" / "features" / "settings" / "AboutPanel.tsx").read_text(encoding="utf-8")
    mcp_panel = (ROOT / "frontend" / "src" / "features" / "settings" / "McpSettingsPanel.tsx").read_text(encoding="utf-8")
    auth = (ROOT / "frontend" / "src" / "features" / "agent" / "AuthorizationModeControl.tsx").read_text(encoding="utf-8")
    assert "关于 Yanxu Story" in about
    # MCP 面板改成按能力命名（「外部工具（MCP）」），产品名只留在关于页与设置外壳，
    # 这里断面板自己的身份，不再要求它复述产品名。
    assert "外部工具（MCP）" in mcp_panel
    assert "Yanxu Story 的安全限制仍然有效" in auth

    zh = json.loads((ROOT / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "locales" / "en-US.json").read_text(encoding="utf-8"))
    assert zh["homepage"]["welcome"] == "欢迎使用 Yanxu Story"
    assert en["homepage"]["welcome"] == "Welcome to Yanxu Story"
    assert "Yanxu Story 的版本" in zh["settings"]["backend_description"]
    assert "Yanxu Story version" in en["settings"]["backend_description"]
    assert "Yanxu Story 的内置" in zh["settings"]["embedding_description"]
    assert "Yanxu Story's built-in" in en["settings"]["embedding_description"]

    tools = (ROOT / "mcp_server" / "tools.py").read_text(encoding="utf-8")
    server = (ROOT / "mcp_server" / "server.py").read_text(encoding="utf-8")
    assert "Yanxu Story writing workspace" in tools
    assert "Yanxu Story is healthy" in server
    assert "Yanxu Story Server Configuration" in server

    translated_welcome = {
        "de-DE": "Willkommen bei Yanxu Story",
        "en-GB": "Welcome to Yanxu Story",
        "es-ES": "Bienvenido a Yanxu Story",
        "fr-FR": "Bienvenue sur Yanxu Story",
        "hu-HU": "Üdvözöllek a Yanxu Storyben",
        "it-IT": "Benvenuto in Yanxu Story",
        "ja-JP": "Yanxu Storyへようこそ",
        "pl-PL": "Witaj w Yanxu Story",
        "ru-RU": "Добро пожаловать в Yanxu Story",
        "sl-SI": "Dobrodošli v Yanxu Story",
    }
    for locale, welcome in translated_welcome.items():
        values = json.loads((ROOT / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
        assert values["homepage"]["welcome"] == welcome


def test_032_product_taglines_describe_story_creation_not_a_knowledge_base():
    zh = json.loads((ROOT / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "locales" / "en-US.json").read_text(encoding="utf-8"))

    uk = json.loads((ROOT / "locales" / "en-GB.json").read_text(encoding="utf-8"))
    for section in ("app", "login"):
        assert zh[section]["tagline"] == "在自己的电脑上写长篇，整理故事设定"
        assert en[section]["tagline"] == "Write your novel and keep your story notes on your computer"
        assert uk[section]["tagline"] == en[section]["tagline"]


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
    # 旧实现里这一条还断言 `app.js` 的 storyRagModeLabel 等函数名与 index.html 的插值；
    # 那些标签属于被删掉的 RAG 面板（本版未承接，coverage §5 已记），文案口径留下。
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    mcp_tools = (ROOT / "mcp_server" / "tools.py").read_text(encoding="utf-8")

    assert zh["story"]["model_settings_description"] == "所有项目共用这些设置。密钥只保存在本机，不会随项目备份导出。"
    assert en["story"]["model_settings_description"] == "These settings apply to all projects. Your key stays on this device and out of project backups."
    assert "人物关系和引用" in zh["story"]["rag_description"]
    assert "relationships and references" in en["story"]["rag_description"]
    assert zh["settings"]["backend_upload"] == "文档上传上限"
    assert en["settings"]["backend_upload"] == "Document upload limit"
    assert zh["sidebar"]["folders_and_notes"] == "项目文档"
    assert en["sidebar"]["folders_and_notes"] == "Project documents"

    assert "knowledge-base" not in pyproject
    assert "personal-wiki" not in pyproject
    assert "in the knowledge base" not in mcp_tools


def test_claiming_an_implicit_project_is_still_one_request():
    """旧版这条断言写的是 Alpine 模板里的按钮 id 与 `case 'project'` 分支。

    规则本身（未认领项目要能在同一工作区里被认领，不另开一套入口）由真实路由守着；
    这里只保留能对上现实现的那半边，其余随 `tests/test_story_ui.py` 一起归档。
    """

    routes = (ROOT / "backend" / "http" / "routers" / "projects.py").read_text(encoding="utf-8")

    assert '@api_router.post("/story/projects/{project_id}/claim", tags=["Story"])' in routes
    state = (ROOT / "backend" / "story_state.py").read_text(encoding="utf-8")
    assert "def claim_project(" in state
    # 行为面（认领后 is_implicit 变 0、跨项目不回显存在性）由
    # tests/test_story_api.py 对真实路由的断言守着，这里不重复一遍假想形状。
