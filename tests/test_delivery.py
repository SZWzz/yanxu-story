import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_current_base_has_rebuild_delivery_contract():
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == "0.4.0"
    package_path = ROOT / "frontend" / "package.json"
    assert package_path.is_file()
    package = json.loads(package_path.read_text(encoding="utf-8"))
    assert package["type"] == "module"
    assert {"build", "typecheck", "test"} <= set(package["scripts"])
    assert "test:browser" in package["scripts"]
    assert "@playwright/test" in package.get("devDependencies", {})
    assert (ROOT / "frontend" / "build.mjs").is_file()
    assert (ROOT / "frontend" / "playwright.config.mjs").is_file()
    assert (ROOT / "frontend" / "browser-tests" / "storyide-rebuild.spec.mjs").is_file()
    assert (ROOT / "frontend" / "host-adapter.js").is_file()
    assert (ROOT / "compose.yaml").is_file()
    assert (ROOT / ".github" / "workflows" / "quality.yml").is_file()
    assert (ROOT / "run.py").read_text(encoding="utf-8").find("backend.main:app") >= 0


def test_delivery_files_keep_the_single_current_runtime_and_semantic_adapter():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")
    index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "backend.main:app" in compose or "storyide" in compose
    assert "pytest" in workflow
    assert "/static/app.js" in index
    assert "story-language-runtime.js" in index
