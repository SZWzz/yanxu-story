#!/usr/bin/env bash
# Verify the Linux bwrap confinement on a real Linux kernel.
#
# Runs a tiny plugin that tries to read /etc/passwd; the sandbox must hide it.
# Uses Docker because the development machine is macOS. Run it on a Linux host too:
#   scripts/verify_plugin_sandbox_linux.sh
#
# The probe runs as root inside a privileged container. Unprivileged bwrap additionally
# needs a real host with user namespaces (uidmap/newuidmap); a nested container blocks
# the loopback setup, so that path must be accepted on a Linux workstation.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROBE="${ROOT}/.scratch/plugin-sandbox-probe"

if ! command -v docker >/dev/null 2>&1; then
  echo "docker is not installed; run this on a Linux host with docker or bubblewrap" >&2
  exit 2
fi
if ! docker info >/dev/null 2>&1; then
  echo "docker daemon is not running; start it and retry" >&2
  exit 2
fi

rm -rf "${PROBE}"
mkdir -p "${PROBE}/pkg/plugin" "${PROBE}/storage"
: > "${PROBE}/pkg/plugin/__init__.py"
cat > "${PROBE}/pkg/plugin/main.py" <<'PY'
from pathlib import Path


class Plugin:
    def on_note_load(self, note_path, content):
        try:
            return Path("/etc/passwd").read_text()
        except Exception as exc:
            return "BLOCKED: " + type(exc).__name__
PY
cat > "${PROBE}/probe.py" <<'PY'
import sys

sys.path.insert(0, "/repo")
from pathlib import Path

from backend.plugin_sandbox.runtime import PluginProcess

process = PluginProcess(
    plugin_id="probe",
    package_dir=Path("/probe/pkg"),
    storage_dir=Path("/probe/storage"),
    entry="plugin.main:Plugin",
    permissions=("notes:read",),
)
try:
    process.start()
    result = process.hook("on_note_load", note_path="a.md", content="x")
    print(result)
    if not str(result.get("result", "")).startswith("BLOCKED:"):
        raise SystemExit("sandbox leak: /etc/passwd was readable")
finally:
    process.stop()
PY

docker run --rm --privileged \
  -v "${ROOT}:/repo" -v "${PROBE}:/probe" -w /probe \
  ubuntu:24.04 bash -lc '
    set -e
    apt-get update -qq >/dev/null
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 bubblewrap >/dev/null
    python3 /probe/probe.py
    echo "linux sandbox probe: PASS"
  '
