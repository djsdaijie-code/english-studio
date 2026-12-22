$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Virtual environment not found. Recreate it first with Python 3.14."
}

& $Python (Join-Path $ProjectRoot "main.py")
if ($LASTEXITCODE -ne 0) {
    throw "Shiju could not start or exited with code $LASTEXITCODE. Check the project Python 3.14 environment and application log."
}
