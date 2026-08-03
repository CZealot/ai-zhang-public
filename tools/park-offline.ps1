# Keep named tunnel + Chinese offline page after main service stops.
# Runs detached so closing 一键启动 still shows offline notice while PC is on.
# Full PC power-off still needs Cloudflare Worker (部署离线中文页.bat).

param(
    [int]$Port = 8100
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$Python = Join-Path $Root ".venv\Scripts\python.exe"
$OfflineScript = Join-Path $Root "tools\offline_fallback.py"
$Cloudflared = Join-Path $Root "tools\cloudflared.exe"
$RuntimeConfig = Join-Path $LogDir "cloudflared-runtime.yml"
$ParkFlag = Join-Path $LogDir "offline-park.flag"
$ParkPidFile = Join-Path $LogDir "offline-park.pid"

function Get-EnvValue([string]$key) {
    $envFile = Join-Path $Root ".env"
    if (-not (Test-Path $envFile)) { return $null }
    foreach ($line in Get-Content $envFile -Encoding UTF8) {
        if ($line -match "^\s*#" -or $line -notmatch "=") { continue }
        $parts = $line.Split("=", 2)
        if ($parts[0].Trim() -eq $key) { return $parts[1].Trim().Trim('"').Trim("'") }
    }
    return $null
}

function Stop-PortListeners([int]$port) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object {
            Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
        }
}

$tunnelName = Get-EnvValue "CLOUDFLARE_TUNNEL_NAME"
if (-not $tunnelName) { $tunnelName = "my-persona-chat" }

if (-not (Test-Path $Python)) { exit 1 }
if (-not (Test-Path $OfflineScript)) { exit 1 }
if (-not (Test-Path $Cloudflared)) { exit 1 }
if (-not (Test-Path $RuntimeConfig)) {
    # Fallback: rebuild minimal runtime config from tools\cloudflared-config.yml
    $src = Join-Path $Root "tools\cloudflared-config.yml"
    if (-not (Test-Path $src)) { exit 1 }
    $text = Get-Content $src -Raw -Encoding UTF8
    if ($text -notmatch "(?m)^\s*tunnel:\s*(\S+)") { exit 1 }
    $tunnelId = $Matches[1].Trim().Trim('"').Trim("'")
    if ($text -notmatch "(?m)^\s*hostname:\s*(\S+)") { exit 1 }
    $hostname = $Matches[1].Trim().Trim('"').Trim("'")
    $cred = Join-Path $Root "tools\cf-credentials.json"
    if (-not (Test-Path $cred)) {
        $cred = Join-Path $env:USERPROFILE (".cloudflared\" + $tunnelId + ".json")
    }
    @(
        "tunnel: $tunnelId",
        "credentials-file: '$($cred -replace '\\','/')'",
        "",
        "ingress:",
        "  - hostname: $hostname",
        "    service: http://127.0.0.1:$Port",
        "  - service: http_status:404"
    ) | Set-Content -Path $RuntimeConfig -Encoding UTF8
}

"parked $(Get-Date -Format o)" | Set-Content -Path $ParkFlag -Encoding UTF8
$PID | Set-Content -Path $ParkPidFile -Encoding ASCII

Stop-PortListeners -port $Port
Start-Sleep -Seconds 1

$offlineOut = Join-Path $LogDir "park-offline.out.log"
$offlineErr = Join-Path $LogDir "park-offline.err.log"
$tunnelOut = Join-Path $LogDir "park-tunnel.out.log"
$tunnelErr = Join-Path $LogDir "park-tunnel.err.log"

$offlineProc = Start-Process -FilePath $Python -ArgumentList @(
    $OfflineScript, "--host", "127.0.0.1", "--port", "$Port"
) -WorkingDirectory $Root -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $offlineOut -RedirectStandardError $offlineErr

$userCf = Join-Path $env:USERPROFILE ".cloudflared"
$tunnelProc = Start-Process -FilePath $Cloudflared -ArgumentList @(
    "tunnel", "--config", $RuntimeConfig, "--no-autoupdate", "run", $tunnelName
) -WorkingDirectory $userCf -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $tunnelOut -RedirectStandardError $tunnelErr

try {
    while ($true) {
        if (-not (Test-Path $ParkFlag)) { break }
        if ($offlineProc.HasExited -or $tunnelProc.HasExited) { break }
        Start-Sleep -Seconds 5
    }
} finally {
    if ($tunnelProc -and -not $tunnelProc.HasExited) {
        Stop-Process -Id $tunnelProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($offlineProc -and -not $offlineProc.HasExited) {
        Stop-Process -Id $offlineProc.Id -Force -ErrorAction SilentlyContinue
    }
    Stop-PortListeners -port $Port
    Remove-Item $ParkFlag -Force -ErrorAction SilentlyContinue
    Remove-Item $ParkPidFile -Force -ErrorAction SilentlyContinue
}
