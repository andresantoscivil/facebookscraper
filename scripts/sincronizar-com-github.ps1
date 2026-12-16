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

$RepoUrl = "https://github.com/andresantoscivil/facebookscraper.git"
$FallbackDir = Join-Path $env:USERPROFILE "facebookscraper"

function Copy-LocalSecrets {
    param([string]$FromDir, [string]$ToDir)
    foreach ($name in @(".env", "data")) {
        $src = Join-Path $FromDir $name
        $dst = Join-Path $ToDir $name
        if (-not (Test-Path $src)) { continue }
        if (Test-Path $dst) { continue }
        if ((Get-Item $src).PSIsContainer) {
            Copy-Item -Recurse -Force $src $dst
        } else {
            Copy-Item -Force $src $dst
        }
        Write-Host "Mantive $name da pasta antiga."
    }
}

function Sync-GitMain {
    param([string]$Dir)
    Push-Location $Dir
    try {
        if (-not (Test-Path (Join-Path $Dir ".git"))) {
            Write-Host "Ligando esta pasta ao GitHub (mantem .env e data/)..."
            git init
            $existingRemotes = @(git remote)
            if ($existingRemotes -contains "origin") {
                git remote remove origin
            }
            git remote add origin $RepoUrl
        } else {
            Write-Host "Baixando ultima versao do main..."
            $remotes = @(git remote)
            if ($remotes -notcontains "origin") {
                Write-Host "Configurando remote origin..."
                git remote add origin $RepoUrl
            }
        }
        git fetch origin main
        git clean -fd
        git checkout -B main origin/main -f
        git reset --hard origin/main
    } finally {
        Pop-Location
    }
}

function Clone-Fresh {
    param([string]$Target)
    if (Test-Path $Target) {
        throw "Ja existe $Target - apague ou renomeie e tente de novo."
    }
    $parent = Split-Path $Target -Parent
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
    git clone --branch main $RepoUrl $Target
}

$syncOk = $false
try {
    Sync-GitMain -Dir $ProjectDir
    $syncOk = $true
} catch {
    Write-Host "Nao deu para atualizar esta pasta (ZIP misturado com Git)." -ForegroundColor Yellow
    Write-Host $_.Exception.Message
}

if (-not $syncOk) {
    if ($ProjectDir -ne $FallbackDir) {
        Write-Host "Clonando copia limpa em: $FallbackDir" -ForegroundColor Cyan
        if (Test-Path $FallbackDir) {
            Sync-GitMain -Dir $FallbackDir
        } else {
            Clone-Fresh -Target $FallbackDir
        }
        Copy-LocalSecrets -FromDir $ProjectDir -ToDir $FallbackDir
        $ProjectDir = $FallbackDir
        Set-Location $ProjectDir
        Write-Host "Use esta pasta daqui pra frente: $ProjectDir"
    } else {
        throw "Sync falhou. Apague a pasta e deixe o script clonar de novo."
    }
} else {
    Set-Location $ProjectDir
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
Write-Host "Pronto. De um duplo clique em RODAR-SCOUT.bat ou rode abrir-scout.ps1" -ForegroundColor Green