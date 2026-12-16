# Atualiza o projeto com origin/main e reinstala o app desktop (Windows).
# Uso: powershell -ExecutionPolicy Bypass -File .\scripts\sincronizar-com-github.ps1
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
    throw "pyproject.toml nao encontrado. Rode dentro da pasta facebookscraper."
}

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "Python nao encontrado. Instale Python 3.11+ de python.org"
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git nao encontrado. Instale de git-scm.com/download/win"
}

if (-not (Test-Path (Join-Path $ProjectDir ".git"))) {
    Write-Host "Ligando esta pasta ao GitHub (mantem .env e data/)..."
    git init
    $existingRemotes = @(git remote)
    if ($existingRemotes -contains "origin") {
        git remote remove origin
    }
    git remote add origin https://github.com/andresantoscivil/facebookscraper.git
    git fetch origin main
    git clean -fd
    git checkout -B main origin/main -f
} else {
    Write-Host "Baixando ultima versao do main..."
    $remotes = @(git remote)
    if ($remotes -notcontains "origin") {
        Write-Host "Configurando remote origin..."
        git remote add origin https://github.com/andresantoscivil/facebookscraper.git
    }
    git fetch origin main
    # Remove untracked files that block checkout (.env, data/, .venv stay ignored)
    git clean -fd
    git checkout -B main origin/main -f
    git reset --hard origin/main
}

if (-not (Test-Path .venv)) {
    Write-Host "Criando ambiente .venv..."
    py -m venv .venv
}

$py = Join-Path $ProjectDir ".venv\Scripts\python.exe"
& $py -m pip install -q -U pip
Write-Host "Instalando dependencias..."
& $py -m pip install -q -e ".[gui]"

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host "Criei .env - edite e cole APIFY_TOKEN."
}

Write-Host ""
Write-Host "Pronto. Para abrir o app:" -ForegroundColor Green
Write-Host '  powershell -ExecutionPolicy Bypass -File .\scripts\abrir-scout.ps1'