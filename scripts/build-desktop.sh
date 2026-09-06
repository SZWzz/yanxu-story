#!/usr/bin/env sh
set -eu

run_checked() {
  if "$@"; then
    return 0
  else
    status=$?
    printf 'command failed with exit code %s: %s\n' "$status" "$*" >&2
    exit "$status"
  fi
}

build_started="$(date +%s)"
run_checked python3 -m PyInstaller packaging/storyos-engine.spec --noconfirm
if [ -n "${TAURI_ENV_TARGET_TRIPLE:-}" ]; then
  target="$TAURI_ENV_TARGET_TRIPLE"
else
  if rust_info="$(rustc -vV)"; then
    target="$(printf '%s\n' "$rust_info" | awk '/host:/ {print $2}')"
  else
    status=$?
    printf 'rustc failed with exit code %s\n' "$status" >&2
    exit "$status"
  fi
fi
if [ -z "${target:-}" ]; then
  printf 'could not determine the Tauri target triple\n' >&2
  exit 1
fi
mkdir -p frontend/src-tauri/binaries
if [ "$(uname -s)" = "MINGW64_NT" ] || [ "$(uname -s)" = "MSYS_NT" ]; then
  binary="dist/storyos-engine/storyos-engine.exe"
  suffix='.exe'
else
  binary="dist/storyos-engine/storyos-engine"
  suffix=''
fi
if [ ! -f "$binary" ]; then
  printf 'fresh PyInstaller output missing: %s\n' "$binary" >&2
  exit 1
fi
source_mtime="$(stat -c %Y "$binary" 2>/dev/null || stat -f %m "$binary")"
if [ "$source_mtime" -lt "$build_started" ]; then
  printf 'PyInstaller output is older than this build: %s\n' "$binary" >&2
  exit 1
fi
destination="frontend/src-tauri/binaries/storyos-engine-${target}${suffix}"
run_checked cp "$binary" "$destination"
if ! cmp -s "$binary" "$destination"; then
  printf 'copied sidecar does not match the PyInstaller output\n' >&2
  exit 1
fi
run_checked npm --prefix frontend run build
run_checked npm --prefix frontend run tauri:build
