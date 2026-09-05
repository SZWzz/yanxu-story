#!/usr/bin/env sh
set -eu
python3 -m PyInstaller packaging/storyos-engine.spec --noconfirm
target="${TAURI_ENV_TARGET_TRIPLE:-$(rustc -vV | awk '/host:/ {print $2}')}"
mkdir -p frontend/src-tauri/binaries
if [ "$(uname -s)" = "MINGW64_NT" ] || [ "$(uname -s)" = "MSYS_NT" ]; then
  cp "dist/storyos-engine/storyos-engine.exe" "frontend/src-tauri/binaries/storyos-engine-${target}.exe"
else
  cp "dist/storyos-engine/storyos-engine" "frontend/src-tauri/binaries/storyos-engine-${target}"
fi
npm --prefix frontend run build
npm --prefix frontend run tauri:build
