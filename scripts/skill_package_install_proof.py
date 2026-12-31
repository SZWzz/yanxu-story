#!/usr/bin/env python3
"""Build and install the app wheel in an isolated target, then load built-in Skills.

This proves that the Skills directory is part of the distributable application
wheel, rather than merely available from the development checkout. The install
uses the current interpreter's already-installed runtime dependencies; the app
wheel itself is built from a temporary source copy and installed with --no-deps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO = Path(__file__).resolve().parents[1]
EVIDENCE = REPO / "docs" / "implementation" / "skill-readiness-routing" / "skill-package-install-proof.json"
SKILL_FILES_TO_COPY = (
    "pyproject.toml", "VERSION", "README.md", "LICENSE", "backend", "mcp_server", "plugins", "skills",
)
IGNORED_NAMES = {".DS_Store", "__pycache__", ".pytest_cache", ".mypy_cache"}
SKILL_NAMES = {
    "expert-character",
    "expert-continuity",
    "expert-deai",
    "expert-plot",
    "expert-reader",
    "expert-structure",
    "expert-style",
    "expert-style-consistency",
    "expert-suspense",
    "expert-world",
    "humanized-chinese-prose",
    "webnovel-corpus",
    "story",
    "story-brainstorm",
    "story-plan",
    "story-plot",
    "story-write",
    "story-import",
    "story-cover",
    "story-review",
    "story-research",
    "story-analyze",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _skill_files(root: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name in IGNORED_NAMES or any(part in IGNORED_NAMES for part in path.parts):
            continue
        if path.suffix == ".pyc":
            continue
        found[path.relative_to(root).as_posix()] = _sha256(path)
    return found


def _copy_source(stage: Path) -> None:
    def ignore(directory: str, names: list[str]) -> set[str]:
        local_state = {"data", "packages", "plugin_config.json"} if Path(directory) == REPO / "plugins" else set()
        return {
            name for name in names
            if name in IGNORED_NAMES or name in local_state or name.endswith(".pyc") or name == ".git"
        }

    for name in SKILL_FILES_TO_COPY:
        source = REPO / name
        target = stage / name
        if source.is_dir():
            shutil.copytree(source, target, ignore=ignore)
        elif source.is_file():
            shutil.copy2(source, target)
        else:
            raise FileNotFoundError(source)


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    # A developer's import path or desktop resource override must not mask a broken wheel.
    process_env = {
        key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "STORYIDE_RESOURCE_ROOT"}
    }
    process_env["PYTHONIOENCODING"] = "utf-8"
    process_env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    if env:
        process_env.update(env)
    return subprocess.run(
        command,
        cwd=cwd,
        env=process_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


PROBE = r"""
import hashlib
import json
from pathlib import Path

from backend.agent_skills import SkillRuntime
from backend.agent_tools import build_story_tool_registry
import backend.agent_skills as skill_module
from backend.resource_paths import resource_root
import skills

workspace = Path.cwd() / "empty-workspace"
workspace.mkdir()
registered = {item.name for item in build_story_tool_registry().definitions()}
runtime = SkillRuntime(workspace, deployable_tools=registered)
catalog = runtime.list_skills()
loaded = []
expert_resource_hashes = {}
for item in catalog.get("skills", []):
    name = item["name"]
    body = runtime.view_skill(name)
    if body.get("content") and body["source"] == "builtin":
        loaded.append(name)
    if name.startswith("expert-"):
        documents = ["SKILL.md", "LICENSE", "references/provenance.md"]
        if "Apache-2.0" in (item.get("license") or ""):
            documents.append("NOTICE")
        references = resource_root() / "skills" / name / "references"
        documents.extend(f"references/{path.name}" for path in sorted(references.glob("*-LICENSE.txt")))
        for relative in documents:
            document = body if relative == "SKILL.md" else runtime.view_skill(name, relative)
            if document["source"] == "builtin" and document["content"]:
                content = document["content"].encode("utf-8")
                expert_resource_hashes[f"{name}/{relative}"] = hashlib.sha256(content).hexdigest()
reference = runtime.view_skill(
    "humanized-chinese-prose", "references/anti-ai-patterns-zh.md"
)
plot_references = [
    runtime.view_skill("story-plot", f"references/{name}.md")
    for name in ("scene-causality", "local-replan", "branching", "plot-graph-schema")
]
print(json.dumps({
    "skill_module": str(Path(skill_module.__file__).resolve()),
    "skills_package": str(Path(skills.__file__).resolve()),
    "resource_root": str(resource_root()),
    "expert_resource_hashes": expert_resource_hashes,
    "catalog_names": sorted(item["name"] for item in catalog.get("skills", [])),
    "skipped": catalog.get("skipped", []),
    "loaded_names": sorted(loaded),
    "reference_kind": reference.get("kind"),
    "plot_references_loaded": all(
        item.get("kind") == "resource" and item.get("content") for item in plot_references
    ),
    "reference_has_diagnostic_heading": "模板化连接和老师腔" in str(reference.get("content") or ""),
    "workspace": str(workspace),
}, ensure_ascii=False))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    parser.add_argument("--keep", action="store_true", help="retain the temporary install directory for inspection")
    args = parser.parse_args(argv)

    report: dict[str, Any] = {
        "schema_version": 1,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "proof": "temporary source copy -> app wheel -> --target install -> import/list/load outside checkout",
        "claims": [],
    }
    work = Path(tempfile.mkdtemp(prefix="yanxu-skill-install-proof-")).resolve()
    try:
        stage = work / "source"
        stage.mkdir()
        _copy_source(stage)
        staged_skills = stage / "skills"
        expected_files = _skill_files(staged_skills)
        report["source_skill_file_count"] = len(expected_files)
        report["source_skill_digest"] = hashlib.sha256(
            json.dumps(expected_files, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        wheelhouse = work / "wheelhouse"
        wheelhouse.mkdir()
        built = _run(
            [sys.executable, "-m", "pip", "wheel", str(stage), "--no-deps", "-w", str(wheelhouse)],
            cwd=work,
        )
        if built.returncode != 0:
            raise RuntimeError(f"wheel build failed\n{built.stdout[-3000:]}\n{built.stderr[-3000:]}")
        wheels = sorted(wheelhouse.glob("yanxu_story-*.whl"))
        if len(wheels) != 1:
            raise RuntimeError(f"expected exactly one yanxu-story wheel, found {[p.name for p in wheels]}")
        wheel = wheels[0]
        report["wheel_filename"] = wheel.name
        report["wheel_sha256"] = _sha256(wheel)

        target = work / "installed"
        installed = _run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(target), str(wheel)],
            cwd=work,
        )
        if installed.returncode != 0:
            raise RuntimeError(f"wheel install failed\n{installed.stdout[-3000:]}\n{installed.stderr[-3000:]}")

        probe = _run(
            [sys.executable, "-c", PROBE],
            cwd=work,
            env={"PYTHONPATH": str(target)},
        )
        if probe.returncode != 0:
            raise RuntimeError(f"installed skill probe failed\n{probe.stdout[-3000:]}\n{probe.stderr[-3000:]}")
        installed_report = json.loads(probe.stdout.strip().splitlines()[-1])
        report["installed_probe"] = installed_report
        actual_files = _skill_files(target / "skills")
        report["installed_skill_file_count"] = len(actual_files)
        report["installed_skill_digest"] = hashlib.sha256(
            json.dumps(actual_files, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        missing = sorted(set(expected_files) - set(actual_files))
        extra = sorted(set(actual_files) - set(expected_files))
        hash_mismatches = sorted(
            name for name in set(expected_files) & set(actual_files)
            if expected_files[name] != actual_files[name]
        )
        report["resource_comparison"] = {
            "missing": missing,
            "extra": extra,
            "hash_mismatches": hash_mismatches,
        }
        expert_files = {
            name: digest for name, digest in expected_files.items()
            if name.startswith("expert-") and not Path(name).name.startswith(".")
        }
        checks = {
            "installed_application_imports_from_temporary_target": (
                Path(installed_report["skill_module"]).is_relative_to(target)
                and Path(installed_report["skills_package"]).is_relative_to(target)
                and Path(installed_report["resource_root"]) == target
            ),
            "all_builtin_skill_directories_listed": (
                not installed_report["skipped"] and set(installed_report["catalog_names"]) == SKILL_NAMES
            ),
            "all_builtin_skill_bodies_load": set(installed_report["loaded_names"]) == SKILL_NAMES,
            "expert_documents_load_from_wheel_identically": installed_report["expert_resource_hashes"] == expert_files,
            "plot_references_load_from_wheel": installed_report["plot_references_loaded"],
            "humanized_reference_loads_from_wheel": (
                installed_report["reference_kind"] == "resource"
                and installed_report["reference_has_diagnostic_heading"]
            ),
            "all_source_skill_files_are_packaged_identically": not missing and not extra and not hash_mismatches,
        }
        report["claims"] = [{"claim": key, "ok": ok} for key, ok in checks.items()]
        report["passed"] = all(checks.values())
        print(json.dumps(report, ensure_ascii=False, indent=2))
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.keep:
            print(f"temporary install retained at {work}")
        return 0 if report["passed"] else 1
    except Exception as exc:  # report build and import diagnostics as evidence too
        report["passed"] = False
        report["error"] = f"{type(exc).__name__}: {exc}"
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
