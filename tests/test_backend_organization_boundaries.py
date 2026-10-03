"""R08 guards for module ownership, registration, and installed entry points."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
from collections import Counter
from pathlib import Path

from child_process import run_python_child


REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALL_PROOF = REPO_ROOT / "scripts" / "p10_install_start_proof.py"


def _module_and_package(path: Path) -> tuple[str, str]:
    relative = path.relative_to(REPO_ROOT).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        parts.pop()
        module = ".".join(parts)
        return module, module
    module = ".".join(parts)
    return module, ".".join(parts[:-1])


def _absolute_imports(tree: ast.AST, package: str) -> set[str]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package_parts = package.split(".")
                base = package_parts[: len(package_parts) - node.level + 1]
                if node.module:
                    base.extend(node.module.split("."))
                imports.add(".".join(base))
            elif node.module:
                imports.add(node.module)
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            first = node.args[0]
            if name in {"import_module", "__import__"} and isinstance(first, ast.Constant) and isinstance(first.value, str):
                imports.add(first.value)
    return imports


def _production_modules(*roots: str) -> list[Path]:
    return [
        path
        for root in roots
        for path in sorted((REPO_ROOT / root).rglob("*.py"))
        if "__pycache__" not in path.parts
    ]


def test_migrated_layers_do_not_import_the_composition_root_or_each_other_backwards():
    forbidden_by_prefix = {
        "backend.bootstrap": ("backend.main", "backend.http", "backend.cli", "mcp_server"),
        "backend.http": ("backend.main", "backend.cli", "mcp_server"),
        "backend.agent_core": ("backend.main", "backend.http", "backend.bootstrap", "mcp_server"),
        "backend.project_service": ("backend.main", "backend.http", "backend.cli", "mcp_server"),
        "backend.project_backup_service": ("backend.main", "backend.http", "backend.cli", "mcp_server"),
        "backend.attachment_service": ("backend.main", "backend.http", "backend.cli", "mcp_server"),
        "backend.archive_service": ("backend.main", "backend.http", "backend.cli", "mcp_server"),
        "mcp_server": ("backend",),
    }
    offenders: list[str] = []
    for path in _production_modules("backend", "mcp_server"):
        module, package = _module_and_package(path)
        rules = next((items for prefix, items in forbidden_by_prefix.items()
                      if module == prefix or module.startswith(prefix + ".")), ())
        if not rules:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for imported in _absolute_imports(tree, package):
            if any(imported == blocked or imported.startswith(blocked + ".") for blocked in rules):
                offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()} -> {imported}")
    for path in _production_modules("backend"):
        module, package = _module_and_package(path)
        if module in {"backend.main", "backend.cli"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for imported in _absolute_imports(tree, package):
            if imported == "backend.main" or imported.startswith("backend.main."):
                offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()} -> {imported}")
            if imported.startswith("backend.http") and not module.startswith("backend.http."):
                offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()} -> {imported}")
    assert offenders == [], "模块依赖方向回指了组合根或上层：\n" + "\n".join(offenders)


def test_pure_story_rule_modules_have_no_io_imports_or_calls():
    pure_modules = (
        REPO_ROOT / "backend" / "story_graph_rules.py",
        REPO_ROOT / "backend" / "story_timeline_rules.py",
        REPO_ROOT / "backend" / "story_graph_projection.py",
    )
    forbidden_imports = {
        "builtins", "io", "os", "pathlib", "shutil", "sqlite3", "socket", "subprocess",
        "urllib", "httpx", "requests",
    }
    forbidden_calls = {"open", "connect", "mkdir", "read_text", "write_text", "urlopen", "Popen", "system"}
    offenders: list[str] = []
    for path in pure_modules:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        _, package = _module_and_package(path)
        for imported in _absolute_imports(tree, package):
            if imported.split(".")[0] in forbidden_imports:
                offenders.append(f"{path.name}: import {imported}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                called = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
                if called in forbidden_calls:
                    offenders.append(f"{path.name}: call {called} at line {node.lineno}")
    assert offenders == [], "纯规则模块出现了 I/O 入口：\n" + "\n".join(offenders)


def test_main_registers_each_router_once():
    source = REPO_ROOT / "backend" / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    registrations: Counter[tuple[str, str]] = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "include_router" or not node.args:
            continue
        receiver = ast.unparse(node.func.value)
        router = ast.unparse(node.args[0])
        registrations[(receiver, router)] += 1
    duplicates = sorted((receiver, router, count) for (receiver, router), count in registrations.items() if count > 1)
    assert duplicates == [], f"FastAPI router 被同一组合器重复注册：{duplicates}"


def test_main_does_not_reexport_the_migrated_attachment_writer():
    source = REPO_ROOT / "backend" / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    exported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "utils"
        for alias in node.names
    }
    assert "save_uploaded_image" not in exported


def test_mcp_import_does_not_load_a_second_story_service(tmp_path):
    env = dict(os.environ)
    env.update({"NOTES_DIR": str(tmp_path / "vault"), "PLUGINS_DIR": str(tmp_path / "plugins")})
    script = (
        "import importlib, json, sys; importlib.import_module('mcp_server'); "
        "print(json.dumps({'story_app': 'backend.main' in sys.modules, "
        "'story_state': 'backend.story_state' in sys.modules}))"
    )
    result = run_python_child(["-c", script], cwd=REPO_ROOT, env=env)
    assert result.returncode == 0, result.stderr[-1200:]
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {"story_app": False, "story_state": False}
    assert not (tmp_path / "vault").exists()
    assert not (tmp_path / "plugins").exists()


def test_install_proof_never_inspects_the_repository_vault():
    source = INSTALL_PROOF.read_text(encoding="utf-8")
    assert "REAL_VAULT" not in source
    assert "vault_stamp" not in source
    tree = ast.parse(source)
    repository_vault_paths = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
        and ast.unparse(node).startswith("REPO / 'data'")
    ]
    assert repository_vault_paths == []


def test_install_proof_detects_any_runtime_python_module_missing_from_a_wheel():
    spec = importlib.util.spec_from_file_location("p10_install_start_proof", INSTALL_PROOF)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    all_sources = module._expected_runtime_python_files()
    omitted = "backend/archive_service.py"
    assert omitted in all_sources
    missing = module._missing_runtime_python_files(all_sources - {omitted})
    assert missing == {omitted}


def test_install_proof_reports_runtime_sources_missing_from_the_git_index(tmp_path):
    spec = importlib.util.spec_from_file_location("p10_install_start_proof", INSTALL_PROOF)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    repo = tmp_path / "snapshot"
    package = repo / "backend"
    package.mkdir(parents=True)
    (repo / "pyproject.toml").write_text('packages = ["backend"]\n', encoding="utf-8")
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "new_service.py").write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "backend/__init__.py", "pyproject.toml"], cwd=repo, check=True)

    assert module._runtime_python_files_missing_from_index(repo) == {"backend/new_service.py"}
    assert module._git_worktree_is_clean(repo) is False
