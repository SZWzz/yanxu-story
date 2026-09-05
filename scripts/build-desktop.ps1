$ErrorActionPreference = "Stop"
$python = if ($env:STORYOS_PYTHON) { $env:STORYOS_PYTHON } else { "python" }
$npm = if ($env:STORYOS_NPM) { $env:STORYOS_NPM } else { "npm" }

& $python -m PyInstaller packaging/storyos-engine.spec --noconfirm
$target = if ($env:TAURI_ENV_TARGET_TRIPLE) { $env:TAURI_ENV_TARGET_TRIPLE } else { (& rustc -vV | Select-String 'host:' | ForEach-Object { ($_ -split '\s+')[-1] }) }
$binary = if ($IsWindows -or $env:OS -eq 'Windows_NT') { Join-Path (Get-Location) 'dist/storyos-engine/storyos-engine.exe' } else { Join-Path (Get-Location) 'dist/storyos-engine/storyos-engine' }
$suffix = if ($binary.EndsWith('.exe')) { '.exe' } else { '' }
New-Item -ItemType Directory -Force frontend/src-tauri/binaries | Out-Null
Copy-Item $binary ("frontend/src-tauri/binaries/storyos-engine-{0}{1}" -f $target, $suffix) -Force
& $npm --prefix frontend run build
& $npm --prefix frontend run tauri:build
