import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_021_user_facing_brand_is_storyide():
    for locale_path in (ROOT / "locales").glob("*.json"):
        locale = json.loads(locale_path.read_text(encoding="utf-8"))
        assert "NoteDiscovery" not in locale.get("homepage", {}).get("welcome", "")

    manifest = json.loads((ROOT / "frontend" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["short_name"] == "StoryIDE"
    assert "NoteDiscovery" not in manifest.get("description", "")

    for relative_path in (
        "frontend/index.html",
        "frontend/login.html",
        "frontend/sw.js",
        "README.md",
        "PRODUCT.md",
        "pyproject.toml",
        "config.yaml",
    ):
        content = (ROOT / relative_path).read_text(encoding="utf-8")
        assert "NoteDiscovery" not in content
        assert "notediscovery.com" not in content

