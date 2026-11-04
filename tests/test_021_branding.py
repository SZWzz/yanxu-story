import json
from pathlib import Path

from pwa_assets import require_pwa_assets


ROOT = Path(__file__).resolve().parents[1]


def test_021_user_facing_copy_does_not_contain_legacy_brand():
    """活跃用户文案不得重新引入已经退役的 NoteDiscovery 品牌。"""

    for locale_path in sorted((ROOT / "locales").glob("*.json")):
        locale = json.loads(locale_path.read_text(encoding="utf-8"))
        assert "NoteDiscovery" not in locale.get("homepage", {}).get("welcome", "")

    for relative_path in (
        "README.md",
        "PRODUCT.md",
        "pyproject.toml",
        "config.yaml",
        "frontend/index.html",
        "frontend/public/login.html",
    ):
        content = (ROOT / relative_path).read_text(encoding="utf-8")
        assert "NoteDiscovery" not in content, relative_path
        assert "notediscovery.com" not in content, relative_path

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


def test_021_pwa_manifest_names_the_product():
    require_pwa_assets()

    manifest = json.loads((ROOT / "frontend" / "public" / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["short_name"] == "Yanxu Story"
    assert "NoteDiscovery" not in manifest.get("description", "")
