# Deploy Cloudflare Worker that shows Chinese offline page when origin/tunnel is down.
# Requires: Node.js + one-time Cloudflare login (browser).

param(
    [switch]$LoginOnly
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$WorkerDir = Join-Path $PSScriptRoot "cf-offline-worker"

Write-Host ""
Write-Host "======== Deploy offline Chinese page (Cloudflare Worker) ========" -ForegroundColor Green
Write-Host " Target: https://chat.example.com/"
Write-Host " When service is OFF, visitors see Chinese offline notice instead of 502."
Write-Host ""

if (-not (Get-Command npx -ErrorAction SilentlyContinue)) {
    Write-Host "[ERROR] Node.js / npx not found. Install Node.js LTS first." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Push-Location $WorkerDir
try {
    if ($LoginOnly) {
        Write-Host "Opening Cloudflare login ..." -ForegroundColor Cyan
        npx --yes wrangler@4 login
        exit $LASTEXITCODE
    }

    Write-Host "Checking Cloudflare auth ..." -ForegroundColor Cyan
    $who = & npx --yes wrangler@4 whoami 2>&1 | Out-String
    Write-Host $who
    if ($who -match "(?i)not authenticated|log in|not logged in|Unable to authenticate") {
        Write-Host "Not logged in. Starting wrangler login (browser) ..." -ForegroundColor Yellow
        npx --yes wrangler@4 login
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Login failed." -ForegroundColor Red
            exit 1
        }
    }

    Write-Host "Deploying Worker + route chat.example.com/* ..." -ForegroundColor Cyan
    npx --yes wrangler@4 deploy
    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        Write-Host "[ERROR] Deploy failed." -ForegroundColor Red
        Write-Host " Common fixes:"
        Write-Host "  1) Domain example.com must be on the same Cloudflare account"
        Write-Host "  2) DNS for chat.example.com must be proxied (orange cloud)"
        Write-Host "  3) Re-run: npx wrangler login"
        exit 1
    }

    Write-Host ""
    Write-Host "Deploy OK." -ForegroundColor Green
    Write-Host " Test: stop 一键启动, then open https://chat.example.com/"
    Write-Host " You should see: 管理员没开电脑，AI镜像聊天助手没有运行..."
    Write-Host ""
} finally {
    Pop-Location
}

Read-Host "Press Enter to exit"
