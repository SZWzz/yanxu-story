#!/usr/bin/env python3
"""Print the reproducible source/fixture fingerprint used by the N evaluation report."""

from __future__ import annotations

import hashlib
import json
import platform
import sqlite3
import sys
from pathlib import Path
from typing import Iterable

REPO = Path(__file__).resolve().parents[1]
EVALUATION_VERSION = "n-evaluation-v1"
FIXTURE_FILES = (
    "tests/synthetic_novel.py",
    "tests/test_k10_acceptance_fixture.py",
)
CODE_ROOTS = ("backend", "frontend/src", "scripts", "tests")
IGNORED_DIRECTORY_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache"}


def tree_fingerprint(root: Path, paths: Iterable[str]) -> str:
    """Hash sorted relative paths and content digests, independent of caller order."""

    digest = hashlib.sha256()
    for relative in sorted({Path(path).as_posix() for path in paths}):
        content = (root / relative).read_bytes()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def code_paths(root: Path = REPO) -> list[str]:
    paths: list[str] = []
    for scope in CODE_ROOTS:
        base = root / scope
        for path in base.rglob("*"):
            if not path.is_file() or any(part in IGNORED_DIRECTORY_NAMES for part in path.parts):
                continue
            if path.suffix in {".pyc", ".pyo"}:
                continue
            paths.append(path.relative_to(root).as_posix())
    return sorted(paths)


def fingerprint_report(root: Path = REPO) -> dict[str, object]:
    paths = code_paths(root)
    return {
        "evaluation_version": EVALUATION_VERSION,
        "fixture": {
            "version": "k10-synthetic-v1",
            "files": list(FIXTURE_FILES),
            "sha256": tree_fingerprint(root, FIXTURE_FILES),
        },
        "code": {
            "scope": list(CODE_ROOTS),
            "file_count": len(paths),
            "sha256": tree_fingerprint(root, paths),
        },
        "environment": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(fingerprint_report(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
