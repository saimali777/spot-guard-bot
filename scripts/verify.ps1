$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$python = Join-Path $PWD ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Missing virtualenv python at $python"
}

$prevDbUrl = $env:DATABASE_URL
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/spot_guard_test"
try {
    & $python -m black --check .
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & $python -m pytest -q --tb=line
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    if ($null -ne $prevDbUrl -and $prevDbUrl -ne "") {
        $env:DATABASE_URL = $prevDbUrl
    } else {
        $env:DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/spot_guard"
    }
}
