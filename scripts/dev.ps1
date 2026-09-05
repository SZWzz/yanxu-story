$ErrorActionPreference = "Stop"
$project = if ($env:STORYOS_PROJECT) { $env:STORYOS_PROJECT } else { Join-Path (Get-Location) "dev-project" }
$port = if ($env:STORYOS_PORT) { [int]$env:STORYOS_PORT } else { 8766 }
$python = if ($env:STORYOS_PYTHON) { $env:STORYOS_PYTHON } else { "python" }
& $python -m storyos_v1 --project $project --port $port
