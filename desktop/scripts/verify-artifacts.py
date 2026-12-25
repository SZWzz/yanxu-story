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
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAKE_ROOT = ROOT / "desktop" / "out" / "make"
WINDOWS_SETUP_PATTERN = re.compile(r"^Yanxu-Story-.+-win32-(?:x64|arm64)-Setup\.exe$")
# NSIS writes the installer plus a differential blockmap next to it. The blockmap
# is not a distributable on its own, so it must not be mistaken for the installer.
WINDOWS_BLOCKMAP_SUFFIX = ".blockmap"
# Every NSIS installer embeds this marker in its first data block. Checking it
# proves the file is a wizard installer rather than a renamed portable exe or a
# placeholder left behind by a maker that silently did nothing.
NSIS_SIGNATURE = b"NullsoftInst"
NSIS_SIGNATURE_WINDOW = 1024 * 1024


def _files(*suffixes: str) -> list[Path]:
    return [
        path
        for path in sorted(MAKE_ROOT.rglob("*"))
        if path.is_file() and any(path.name.endswith(suffix) for suffix in suffixes)
    ]


def _is_nsis_installer(path: Path) -> bool:
    """True when `path` is a PE file carrying the NSIS installer marker."""
    try:
        with path.open("rb") as stream:
            head = stream.read(NSIS_SIGNATURE_WINDOW)
    except OSError:
        return False
    return head[:2] == b"MZ" and NSIS_SIGNATURE in head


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
        arch_pattern = re.compile(rf"^Yanxu-Story-.+-win32-{re.escape(args.arch)}-Setup\.exe$")
        setups = [
            path
            for path in _files(".exe")
            if arch_pattern.match(path.name) and WINDOWS_SETUP_PATTERN.match(path.name)
        ]
        zips = [path for path in _files(".zip") if "win32" in path.as_posix()]
        found = {"setup": setups, "zip": zips}
        if not setups:
            problems.append(f"no Yanxu-Story-*-win32-{args.arch}-Setup.exe produced by the NSIS maker")
        if not zips:
            problems.append("no .zip for win32/x64")
        # A wizard installer is not a portable exe: the unpacked app directory is
        # an intermediate, and shipping it as "the Windows build" is the defect
        # this gate exists to catch.
        for setup in setups:
            if not _is_nsis_installer(setup):
                problems.append(f"{setup.name} is not an NSIS installer (no {NSIS_SIGNATURE.decode()} marker)")
            if setup.with_name(setup.name + WINDOWS_BLOCKMAP_SUFFIX).is_file():
                print(f"verify-artifacts: blockmap: {setup.name}{WINDOWS_BLOCKMAP_SUFFIX}")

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
