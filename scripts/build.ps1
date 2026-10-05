$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
& ./.venv/Scripts/python.exe -m pip install -e ".[build]"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& ./.venv/Scripts/python.exe -m PyInstaller --noconfirm apium-library-manager.spec
exit $LASTEXITCODE
