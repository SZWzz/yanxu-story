#!/usr/bin/env python3
"""Verify and stage the pinned `yanxu-plugin-sdk` wheel into a wheelhouse."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PINS_PATH = REPO / "scripts" / "plugin_sdk_artifact_pins.py"


def _load_pins():
    spec = importlib.util.spec_from_file_location("plugin_sdk_artifact_pins", PINS_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {PINS_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=str(REPO / "build" / "plugin-sdk-wheelhouse"))
    args = parser.parse_args()
    pins = _load_pins()
    wheel = REPO / pins.PLUGIN_SDK_VENDOR_DIR / pins.PLUGIN_SDK_WHEEL_FILENAME
    if not wheel.is_file():
        print(f"missing {wheel}", file=sys.stderr)
        return 1
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    if digest != pins.PLUGIN_SDK_WHEEL_SHA256:
        print(f"digest mismatch: {digest} != {pins.PLUGIN_SDK_WHEEL_SHA256}", file=sys.stderr)
        return 1
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(wheel, dest / wheel.name)
    print(f"staged {dest / wheel.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
