# Abre o Facebook Community Scout no PC (janela ou navegador).
param(
    [string]$ProjectDir = "",
    [int]$Port = 8765,
    [switch]$Browser
)

$ErrorActionPreference = "Stop"

if (-not $ProjectDir) {
    if ($PSScriptRoot -match '[\\/]scripts$') {
        $ProjectDir = Split-Path $PSScriptRoot -Parent
    } else {
        $ProjectDir = (Get-Location).Path
    }
}

Set-Location $ProjectDir
$py = Join-Path $ProjectDir ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    throw "Sem .venv. Rode primeiro: .\scripts\sincronizar-com-github.ps1"
}

if ($Browser) {
    & $py -m community_scout.interfaces.cli ui --browser --host 127.0.0.1 --port $Port
} else {
    & $py -m community_scout.interfaces.gui
}