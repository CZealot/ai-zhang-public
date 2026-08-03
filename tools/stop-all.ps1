# Fully stop AI-Zhang: park mode, backend, offline fallback, tunnels.

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Root "start.ps1"))) {
    $Root = $PSScriptRoot
}
$LogDir = Join-Path $Root "logs"
$ParkFlag = Join-Path $LogDir "offline-park.flag"

Write-Host ""
Write-Host "======== Fully stop AI-Zhang ========" -ForegroundColor Yellow

if (Test-Path $ParkFlag) {
    Remove-Item $ParkFlag -Force -ErrorAction SilentlyContinue
    Write-Host "Cleared offline-park flag."
}

Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.CommandLine -and (
            $_.CommandLine -match "uvicorn app\.main" -or
            $_.CommandLine -match "offline_fallback" -or
            $_.CommandLine -match "park-offline" -or
            $_.CommandLine -match "cloudflared"
        )
    } |
    ForEach-Object {
        Write-Host ("Stopping PID $($_.ProcessId)")
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }

Get-NetTCPConnection -LocalPort 8100 -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object {
        Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
    }

Remove-Item (Join-Path $LogDir "offline-park.pid") -Force -ErrorAction SilentlyContinue
Write-Host "Done."
Write-Host "If Cloudflare Worker is deployed, public URL shows Chinese offline page."
Write-Host "If Worker is NOT deployed, public URL may show Cloudflare 502."
Write-Host ""
