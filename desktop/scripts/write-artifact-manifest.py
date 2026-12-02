#!/usr/bin/env python3
"""Write the artifact manifest for a desktop build (name, size, sha256, arch).

Run after `npm --prefix desktop run make`. The manifest is what the handoff
report cites, so it records the honest facts: platform, architecture, version,
and whether the build is signed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
from pathlib import Path

SUFFIXES = {".dmg", ".zip", ".exe"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="desktop/out/make", help="directory produced by forge make")
    parser.add_argument("--arch", default=None, help="target architecture (default: this machine)")
    parser.add_argument("--platform-name", default=None, help="override the platform label")
    parser.add_argument("--signed", action="store_true", help="build is code signed")
    parser.add_argument("--note", default="")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        raise SystemExit(f"make output directory not found: {root}")

    artifacts = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in SUFFIXES:
            artifacts.append(
                {
                    "file": path.as_posix(),
                    "bytes": path.stat().st_size,
                    "sha256": sha256(path),
                }
            )
    if not artifacts:
        raise SystemExit(f"no distributables found under {root}")

    manifest = {
        "version": os.environ.get("DESKTOP_VERSION", "").strip() or None,
        "platform": args.platform_name or platform.system().lower(),
        "arch": args.arch or platform.machine(),
        "signed": bool(args.signed),
        "note": args.note or ("signed build" if args.signed else "unsigned internal test build"),
        "artifacts": artifacts,
    }
    target = root / "artifact-manifest.json"
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
