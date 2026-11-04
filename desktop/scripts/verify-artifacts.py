#!/usr/bin/env python3
"""Fail the build when a maker silently produced no installer.

Forge reports success for a make run that produced nothing (a maker can be
filtered out by platform, or a `setupExe` name can change). The release job must
not upload an empty artifact set, so this checks the expected files exist for the
platform/architecture that was just built.

    python desktop/scripts/verify-artifacts.py --platform darwin --arch arm64
    python desktop/scripts/verify-artifacts.py --platform win32 --arch x64
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAKE_ROOT = ROOT / "desktop" / "out" / "make"
WINDOWS_SETUP_NAME = "YanxuStorySetup.exe"


def _files(*suffixes: str) -> list[Path]:
    return [
        path
        for path in sorted(MAKE_ROOT.rglob("*"))
        if path.is_file() and any(path.name.endswith(suffix) for suffix in suffixes)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", required=True, choices=["darwin", "win32", "linux"])
    parser.add_argument("--arch", required=True, choices=["arm64", "x64"])
    args = parser.parse_args()

    if not MAKE_ROOT.is_dir():
        print(f"verify-artifacts: {MAKE_ROOT} does not exist (did `make` run?)")
        return 1

    problems: list[str] = []
    found: dict[str, list[Path]] = {}

    if args.platform == "darwin":
        dmgs = [path for path in _files(".dmg") if args.arch in path.as_posix()]
        zips = [
            path
            for path in _files(".zip")
            if args.arch in path.as_posix()
            or f"darwin-{args.arch}" in path.name
        ]
        found = {"dmg": dmgs, "zip": zips}
        if not dmgs:
            problems.append(f"no .dmg for darwin/{args.arch}")
        if not zips:
            problems.append(f"no .zip for darwin/{args.arch}")
    elif args.platform == "linux":
        zips = [path for path in _files(".zip")
                if f"linux/{args.arch}/" in path.as_posix()
                or f"linux-{args.arch}" in path.name]
        found = {"zip": zips}
        if not zips:
            problems.append(f"no portable .zip for linux/{args.arch}")
    else:
        setups = [path for path in _files(WINDOWS_SETUP_NAME)]
        zips = [path for path in _files(".zip") if "win32" in path.as_posix()]
        found = {"setup": setups, "zip": zips}
        if not setups:
            problems.append(f"no {WINDOWS_SETUP_NAME} produced by the Squirrel maker")
        if not zips:
            problems.append("no .zip for win32/x64")

    for kind, paths in found.items():
        for path in paths:
            print(f"verify-artifacts: {kind}: {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")

    if problems:
        for problem in problems:
            print(f"verify-artifacts: MISSING {problem}")
        return 1
    print(f"verify-artifacts: ok ({args.platform}/{args.arch})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
