param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
if (-not $Python) {
    foreach ($candidate in @('venv312/Scripts/python.exe', '.venv/Scripts/python.exe')) {
        $executable = Join-Path $projectRoot $candidate
        if (Test-Path -LiteralPath $executable) { $Python = $executable; break }
    }
}
if (-not $Python) { $Python = (Get-Command python -ErrorAction Stop).Source }
& $Python (Join-Path $PSScriptRoot 'install_runtime_assets.py') --root $projectRoot
if ($LASTEXITCODE -ne 0) { throw 'Installation des ressources Cesium impossible.' }
