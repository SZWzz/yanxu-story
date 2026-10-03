"""Tests must monkeypatch the owner module, never a facade.

After the 2026-10-02 splits (`utils`, `story_knowledge`, `ai`) these modules are
facades: they re-export the *same objects* the owner modules define. A test that
does ``monkeypatch.setattr("backend.ai.get_model_settings", ...)`` therefore
replaces the facade attribute while the implementation keeps reading its own
module global -- the patch silently stops taking effect and the test keeps
passing (or fails with a misleading message).

This gate scans the suite for patches aimed at a facade attribute whose owner
lives elsewhere, so the next extraction cannot reintroduce the trap. Found and
fixed this way: 12 sites across 4 files in step 3, 2 sites in step 2.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FACADES = ("backend.ai", "backend.utils", "backend.story_knowledge")
STRICT_MODULES = {"backend.model_settings", "backend.provider_credentials", "backend.provider_openai"}


def _module_aliases(tree: ast.AST) -> dict[str, str]:
    """Local names that refer to a facade module."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "backend":
            for alias in node.names:
                if f"backend.{alias.name}" in FACADES:
                    aliases[alias.asname or alias.name] = f"backend.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in FACADES:
                    aliases[(alias.asname or alias.name).split(".")[-1]] = alias.name
    return aliases


def _patched_target(node: ast.Call, aliases: dict[str, str]) -> tuple[str, str] | None:
    if not (isinstance(node.func, ast.Attribute) and node.func.attr == "setattr" and len(node.args) >= 2):
        return None
    target, name = node.args[0], node.args[1]
    if isinstance(target, ast.Constant) and isinstance(target.value, str) and "." in target.value:
        module, attr = target.value.rsplit(".", 1)
        if module in FACADES and isinstance(name, ast.Constant):
            return module, attr
    if isinstance(target, ast.Name) and target.id in aliases and isinstance(name, ast.Constant):
        return aliases[target.id], name.value
    return None


def _lazy_facade_imports() -> set[tuple[str, str]]:
    """(facade, name) pairs that some module imports *inside a function*.

    Those are read from the facade at call time -- `story_rag` does
    `from .ai import OpenAICompatibleProvider` inside the planner -- so patching
    the facade attribute is the correct target for them, unlike the module-level
    imports an owner module resolved at import time.
    """
    lazy: set[tuple[str, str]] = set()
    for path in (REPO_ROOT / "backend").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for inner in ast.walk(node):
                if isinstance(inner, ast.ImportFrom) and inner.module:
                    module = inner.module.lstrip(".")
                    for alias in inner.names:
                        lazy.add((f"backend.{module}", alias.name))
    return lazy


def find_facade_patches() -> list[tuple[str, int, str, str]]:
    owners = {name: importlib.import_module(name) for name in FACADES}
    lazy = _lazy_facade_imports()
    hits: list[tuple[str, int, str, str]] = []
    for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        aliases = _module_aliases(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target = _patched_target(node, aliases)
            if target is None:
                continue
            facade_name, attr = target
            owner = getattr(owners[facade_name], attr, None)
            owner_module = getattr(owner, "__module__", facade_name)
            if owner is None or owner_module == facade_name:
                continue
            if (facade_name, attr) in lazy:
                continue  # read from the facade at call time; patching it is right
            hits.append((str(path.relative_to(REPO_ROOT)), node.lineno, f"{facade_name}.{attr}", owner_module))
    return hits


def test_no_test_patches_a_facade_attribute() -> None:
    hits = find_facade_patches()
    assert hits == [], "这些 monkeypatch 打在 facade 上，实现读的是 owner 模块的全局：" + "; ".join(
        f"{path}:{line} {what} -> {owner}" for path, line, what, owner in hits
    )


@pytest.mark.parametrize("module_name", sorted(STRICT_MODULES))
def test_owner_modules_are_reachable_and_real(module_name: str) -> None:
    """The owners the gate points at must exist (guards a typo'd re-point)."""
    module = importlib.import_module(module_name)
    assert Path(module.__file__).name in {Path(module_name.replace(".", "/") + ".py").name}
