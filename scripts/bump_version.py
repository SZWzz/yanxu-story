#!/usr/bin/env python3
"""Single-source-of-truth version checker and updater for Yanxu Story.

Reads or writes PEP 440 version in `VERSION` and converts it to npm semver
prerelease format for `desktop/package.json`, `frontend/package.json`, and
their corresponding `package-lock.json` files.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIRS = ("desktop", "frontend")


def pep440_to_npm(version: str) -> str:
    """Convert PEP 440 version (e.g. `0.6.4a1`) to npm semver (`0.6.4-a1`)."""
    cleaned = version.strip()
    match = re.fullmatch(r"(\d+\.\d+\.\d+)([ab]|rc)(\d+)", cleaned)
    if match:
        return f"{match.group(1)}-{match.group(2)}{match.group(3)}"
    if re.fullmatch(r"\d+\.\d+\.\d+", cleaned):
        return cleaned
    raise ValueError(f"Unsupported PEP 440 version format: {version!r}")


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def check_versions(root: Path) -> list[str]:
    """Return a list of drift errors; empty means everything matches `VERSION`."""
    errors: list[str] = []
    version_file = root / "VERSION"
    if not version_file.is_file():
        return [f"Missing VERSION file: {version_file}"]

    pep_version = version_file.read_text(encoding="utf-8").strip()
    try:
        npm_version = pep440_to_npm(pep_version)
    except ValueError as exc:
        return [str(exc)]

    for rel_dir in PACKAGE_DIRS:
        pkg_path = root / rel_dir / "package.json"
        if not pkg_path.is_file():
            errors.append(f"Missing {rel_dir}/package.json")
        else:
            pkg = _load_json(pkg_path)
            if pkg.get("version") != npm_version:
                errors.append(
                    f"{rel_dir}/package.json version is {pkg.get('version')!r}, expected {npm_version!r}"
                )

        lock_path = root / rel_dir / "package-lock.json"
        if not lock_path.is_file():
            errors.append(f"Missing {rel_dir}/package-lock.json")
        else:
            lock = _load_json(lock_path)
            if lock.get("version") != npm_version:
                errors.append(
                    f"{rel_dir}/package-lock.json version is {lock.get('version')!r}, expected {npm_version!r}"
                )
            root_pkg = lock.get("packages", {}).get("")
            if not isinstance(root_pkg, dict) or root_pkg.get("version") != npm_version:
                actual = root_pkg.get("version") if isinstance(root_pkg, dict) else None
                errors.append(
                    f"{rel_dir}/package-lock.json packages[''].version is {actual!r}, expected {npm_version!r}"
                )

    return errors


def set_versions(root: Path, new_version: str) -> None:
    """Update `VERSION` and synchronized npm manifests/lockfiles."""
    pep_version = new_version.strip()
    npm_version = pep440_to_npm(pep_version)

    (root / "VERSION").write_text(f"{pep_version}\n", encoding="utf-8")

    for rel_dir in PACKAGE_DIRS:
        pkg_path = root / rel_dir / "package.json"
        if pkg_path.is_file():
            pkg = _load_json(pkg_path)
            pkg["version"] = npm_version
            _write_json(pkg_path, pkg)

        lock_path = root / rel_dir / "package-lock.json"
        if lock_path.is_file():
            lock = _load_json(lock_path)
            lock["version"] = npm_version
            packages = lock.get("packages")
            if isinstance(packages, dict) and isinstance(packages.get(""), dict):
                packages[""]["version"] = npm_version
            _write_json(lock_path, lock)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or update Yanxu Story version SSOT.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root directory.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="Verify all version files match VERSION.")
    group.add_argument("--set", dest="set_version", metavar="PEP440_VERSION", help="Set version everywhere.")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if args.check:
        errors = check_versions(root)
        if errors:
            for err in errors:
                print(err, file=sys.stderr)
            return 1
        pep_version = (root / "VERSION").read_text(encoding="utf-8").strip()
        print(f"Version SSOT OK: {pep_version} (npm: {pep440_to_npm(pep_version)})")
        return 0

    try:
        set_versions(root, args.set_version)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Updated version to {args.set_version.strip()} (npm: {pep440_to_npm(args.set_version)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
