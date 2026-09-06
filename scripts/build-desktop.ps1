$ErrorActionPreference = "Stop"
$python = if ($env:STORYOS_PYTHON) { $env:STORYOS_PYTHON } else { "python" }
$npm = if ($env:STORYOS_NPM) { $env:STORYOS_NPM } else { "npm" }
$buildStarted = Get-Date

& $python -m PyInstaller packaging/storyos-engine.spec --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
$rustInfo = if ($env:TAURI_ENV_TARGET_TRIPLE) { $null } else { & rustc -vV }
if (-not $env:TAURI_ENV_TARGET_TRIPLE -and $LASTEXITCODE -ne 0) { throw "rustc failed with exit code $LASTEXITCODE" }
$target = if ($env:TAURI_ENV_TARGET_TRIPLE) { $env:TAURI_ENV_TARGET_TRIPLE } else { ($rustInfo | Select-String 'host:' | ForEach-Object { ($_ -split '\s+')[-1] }) }
if ([string]::IsNullOrWhiteSpace($target)) { throw "Could not determine the Tauri target triple" }
$platformIsWindows = [System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT
$binary = if ($platformIsWindows) { Join-Path (Get-Location) 'dist/storyos-engine/storyos-engine.exe' } else { Join-Path (Get-Location) 'dist/storyos-engine/storyos-engine' }
$suffix = if ($binary.EndsWith('.exe')) { '.exe' } else { '' }
if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) { throw "Fresh PyInstaller output missing: $binary" }
$binaryInfo = Get-Item -LiteralPath $binary
if ($binaryInfo.LastWriteTime -lt $buildStarted) { throw "PyInstaller output is older than this build: $binary" }
New-Item -ItemType Directory -Force frontend/src-tauri/binaries | Out-Null
$destination = Join-Path (Get-Location) ("frontend/src-tauri/binaries/storyos-engine-{0}{1}" -f $target, $suffix)
Copy-Item $binary $destination -Force
if (-not (Test-Path -LiteralPath $destination -PathType Leaf)) { throw "Copying the sidecar did not produce $destination" }
if ((Get-FileHash -LiteralPath $binary).Hash -ne (Get-FileHash -LiteralPath $destination).Hash) { throw "Copied sidecar hash does not match the PyInstaller output" }
& $npm --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw "Frontend build failed with exit code $LASTEXITCODE" }
& $npm --prefix frontend run tauri:build
if ($LASTEXITCODE -ne 0) { throw "Tauri build failed with exit code $LASTEXITCODE" }
