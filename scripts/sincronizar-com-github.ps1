# Atualiza o projeto com origin/main e reinstala o app desktop (Windows).
# Uso (na pasta do projeto):  powershell -ExecutionPolicy Bypass -File .\scripts\sincronizar-com-github.ps1
param(
    [string]$ProjectDir = ""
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
Write-Host "Pasta do projeto: $ProjectDir"

if (-not (Test-Path (Join-Path $ProjectDir "pyproject.toml"))) {
    throw "pyproject.toml não encontrado. Abra o PowerShell dentro da pasta facebookscraper."
}

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "Python não encontrado. Instale Python 3.11+ em https://www.python.org/downloads/"
}

if (-not (Test-Path (Join-Path $ProjectDir ".git"))) {
    Write-Host "Ligando esta pasta ao GitHub (mantém .env e data/)..."
    git init
    git remote remove origin 2>$null
    git remote add origin https://github.com/andresantoscivil/facebookscraper.git
    git fetch origin main
    git checkout -B main origin/main
} else {
    Write-Host "Baixando última versão do main..."
    git fetch origin main
    git checkout main 2>$null
    git reset --hard origin/main
}

if (-not (Test-Path .venv)) {
    Write-Host "Criando ambiente .venv..."
    py -m venv .venv
}

$py = Join-Path $ProjectDir ".venv\Scripts\python.exe"
& $py -m pip install -q -U pip
Write-Host "Instalando dependências (pode demorar um pouco)..."
& $py -m pip install -q -e ".[gui]"

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host "Criei .env — edite e cole APIFY_TOKEN antes da primeira busca Apify."
}

Write-Host ""
Write-Host "Pronto. Para abrir o app:" -ForegroundColor Green
Write-Host "  powershell -ExecutionPolicy Bypass -File .\scripts\abrir-scout.ps1"