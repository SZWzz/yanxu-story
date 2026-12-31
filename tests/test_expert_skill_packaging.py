"""Built-in methods must remain readable outside a source checkout."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

from child_process import run_python_child
from scripts import skill_package_install_proof as proof


ROOT = Path(__file__).resolve().parents[1]


def test_wheel_probe_expects_every_bundled_skill():
    names = {entry.parent.name for entry in (ROOT / "skills").glob("*/SKILL.md")}
    assert len(names) == 22
    assert proof.SKILL_NAMES == names


def test_wheel_stage_includes_project_license_and_excludes_local_plugin_data(tmp_path, monkeypatch):
    source = tmp_path / "source"
    stage = tmp_path / "stage"
    stage.mkdir()
    for name in ("backend", "mcp_server", "skills", "plugins/data", "plugins/packages"):
        (source / name).mkdir(parents=True)
    for name in ("LICENSE", "README.md", "VERSION", "pyproject.toml", "plugins/plugin_config.json"):
        (source / name).write_text(name, encoding="utf-8")
    monkeypatch.setattr(proof, "REPO", source)
    proof._copy_source(stage)
    assert (stage / "LICENSE").read_bytes() == (source / "LICENSE").read_bytes()
    assert not list((stage / "plugins").iterdir())


def test_install_probe_reads_expert_documents_from_a_standalone_resource_root(tmp_path):
    app = tmp_path / "app"
    # Mirror Docker's /app: no checkout on the import path, no resource override.
    for name in ("backend", "skills"):
        shutil.copytree(ROOT / name, app / name, ignore=shutil.ignore_patterns("__pycache__", "tests", ".DS_Store"))
    result = run_python_child(
        ["-c", proof.PROBE],
        cwd=app,
        env={key: value for key, value in os.environ.items() if key != "STORYIDE_RESOURCE_ROOT"},
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.splitlines()[-1])
    assert Path(report["resource_root"]) == app.resolve()
    assert Path(report["skill_module"]).parent == app.resolve() / "backend"
    assert Path(report["skills_package"]).parent == app.resolve() / "skills"
    assert report["skipped"] == []
    names = {entry.parent.name for entry in (app / "skills").glob("*/SKILL.md")}
    assert set(report["catalog_names"]) == set(report["loaded_names"]) == names
    expected = {
        path.relative_to(app / "skills").as_posix(): sha256(path.read_bytes()).hexdigest()
        for directory in (app / "skills").glob("expert-*")
        for path in directory.rglob("*")
        if path.is_file() and not path.name.startswith(".")
    }
    assert len([name for name in expected if name.endswith("/NOTICE")]) == 3
    assert report["expert_resource_hashes"] == expected


def test_docker_final_stage_ships_builtin_skills_without_their_tests():
    final = (ROOT / "Dockerfile").read_text(encoding="utf-8").rsplit("\nFROM ", 1)[1].splitlines()
    assert "WORKDIR /app" in final
    assert "COPY backend ./backend" in final
    assert "COPY skills ./skills" in final
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "skills/**/tests/" in ignored
    assert not {"skills", "skills/", "skills/**", "skills/*", "skills/**/.storyide-routing.json"} & set(ignored)
