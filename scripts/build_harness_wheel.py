#!/usr/bin/env python3
"""Stage the pinned Yanxu Harness release wheel into a local wheelhouse.

`requirements.txt` names `yanxu-harness`, which is a **local candidate** and is not on
any index. Every install path (developer venv, CI, the Docker build) therefore needs a
wheelhouse holding the one artifact the repository has accepted, and pip must resolve
the requirement from that wheelhouse — never from PyPI, never from an author's absolute
path, and never by rebuilding the in-tree copy.

The artifact is not rebuilt here. It lives in `vendor/harness/` with its provenance and
its digest pinned in `scripts/harness_artifact_pins.py`; this script only **verifies**
that copy and **stages** it. A missing or mismatched artifact is a hard failure: falling
back to the in-tree source would silently ship a different runtime than the one that was
verified (plan §6).

```bash
python scripts/build_harness_wheel.py                # verify + stage → build/harness-wheelhouse/
python scripts/build_harness_wheel.py --dest /wheelhouse
python scripts/build_harness_wheel.py --verify       # verify only, stage nothing
```

Exit codes: 0 verified/staged, 1 the pinned artifact is missing or does not match the pin.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DEST = REPO / "build" / "harness-wheelhouse"
PINS_PATH = REPO / "scripts" / "harness_artifact_pins.py"

# 报错文字里有中文/破折号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「—」就能让
# 仪器在打印自己的那条判据时 UnicodeEncodeError 崩掉。输出编码在入口写死，与
# `scripts/vendor_assets.py`、`scripts/docs_anchor_check.py` 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def _load_pins():
    spec = importlib.util.spec_from_file_location("harness_artifact_pins", PINS_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - broken checkout
        raise SystemExit(f"cannot load the artifact pins at {PINS_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(pins) -> Path:
    """Return the vendored wheel path, or exit 1 with a diagnosable reason."""

    wheel = REPO / pins.HARNESS_VENDOR_DIR / pins.HARNESS_WHEEL_FILENAME
    if not wheel.is_file():
        print(
            f"harness artifact not found at {wheel.relative_to(REPO)}; the repository must "
            "carry the verified wheel (see vendor/harness/PROVENANCE.md) — refusing to build "
            "a replacement from packages/agent-harness",
            file=sys.stderr,
        )
        raise SystemExit(1)
    actual = _sha256(wheel)
    if actual != pins.HARNESS_WHEEL_SHA256:
        print(
            f"harness artifact digest mismatch: {wheel.name} is {actual}, "
            f"pinned {pins.HARNESS_WHEEL_SHA256} (scripts/harness_artifact_pins.py)",
            file=sys.stderr,
        )
        raise SystemExit(1)
    if f"-{pins.HARNESS_VERSION}-" not in wheel.name:
        print(
            f"harness artifact name {wheel.name} does not carry the pinned version "
            f"{pins.HARNESS_VERSION}",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return wheel


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=str(DEFAULT_DEST), help="wheelhouse directory to fill")
    parser.add_argument("--verify", action="store_true", help="verify the pinned artifact and exit")
    args = parser.parse_args(argv)

    pins = _load_pins()
    wheel = verify(pins)
    print(f"verified {wheel.name} sha256={pins.HARNESS_WHEEL_SHA256} (version {pins.HARNESS_VERSION})")
    if args.verify:
        return 0

    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    staged = dest / wheel.name
    if staged.is_file() and _sha256(staged) == pins.HARNESS_WHEEL_SHA256:
        print(f"already staged {staged}")
        return 0
    shutil.copyfile(wheel, staged)
    os.utime(staged, None)
    print(f"staged {staged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
