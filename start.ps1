# AI-Zhang one-click start (backend + named Cloudflare tunnel)
# Double-click 一键启动.bat
# Prefers fixed URL via named tunnel; falls back to Quick Tunnel if not configured.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Port = 8100
$HealthUrl = "http://127.0.0.1:$Port/health"
$LocalChat = "http://127.0.0.1:$Port/"
$LocalAdmin = "http://127.0.0.1:$Port/admin"
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$ToolsDir = Join-Path $Root "tools"
$CloudflaredLocal = Join-Path $ToolsDir "cloudflared.exe"
$ProjectTunnelConfig = Join-Path $ToolsDir "cloudflared-config.yml"
$UserCloudflaredDir = Join-Path $env:USERPROFILE ".cloudflared"
$UserTunnelConfig = Join-Path $UserCloudflaredDir "config.yml"
$LogDir = Join-Path $Root "logs"
$TunnelOutLog = Join-Path $LogDir "tunnel.out.log"
$TunnelErrLog = Join-Path $LogDir "tunnel.err.log"
$ServerOutLog = Join-Path $LogDir "server.out.log"
$ServerErrLog = Join-Path $LogDir "server.err.log"
$MinCloudflaredBytes = 10MB
$DefaultPublicBaseUrl = "https://chat.example.com"
$DefaultTunnelName = "my-persona-chat"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null

# Keep a copy of console output for diagnosing double-click failures
$StartLastLog = Join-Path $LogDir "start-last.txt"
try {
    Start-Transcript -Path $StartLastLog -Force | Out-Null
} catch {
    # ignore transcript failures (e.g. already started)
}

function Write-Info([string]$msg) { Write-Host "[AI-Zhang] $msg" -ForegroundColor Cyan }
function Write-Warn([string]$msg) { Write-Host "[AI-Zhang] $msg" -ForegroundColor Yellow }
function Write-ErrMsg([string]$msg) { Write-Host "[AI-Zhang] $msg" -ForegroundColor Red }

function Get-EnvValue([string]$key) {
    $envFile = Join-Path $Root ".env"
    if (-not (Test-Path $envFile)) { return $null }
    $line = Get-Content $envFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$key\s*=" } | Select-Object -First 1
    if (-not $line) { return $null }
    return ($line -replace "^\s*$key\s*=\s*", "").Trim().Trim('"').Trim("'")
}

function Stop-PortListeners([int]$port) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object {
            Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
        }
}

function Stop-OrphanTunnels {
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match "cloudflared" -or
            ($_.CommandLine -and $_.CommandLine -match "cloudflared")
        } |
        ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
}

function Test-CloudflaredExe([string]$path) {
    if (-not (Test-Path $path)) { return $false }
    $len = (Get-Item $path).Length
    if ($len -lt $MinCloudflaredBytes) {
        Write-Warn ("cloudflared too small (" + $len + " bytes), treat as broken")
        return $false
    }
    try {
        $verOut = Join-Path $LogDir "cf-ver.out"
        $verErr = Join-Path $LogDir "cf-ver.err"
        $p = Start-Process -FilePath $path -ArgumentList @("--version") -Wait -PassThru -WindowStyle Hidden -RedirectStandardOutput $verOut -RedirectStandardError $verErr
        return ($p.ExitCode -eq 0)
    } catch {
        Write-Warn ("cloudflared cannot run: " + $_.Exception.Message)
        return $false
    }
}

function Find-Ngrok {
    $cmd = Get-Command ngrok -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $local = Join-Path $ToolsDir "ngrok.exe"
    if (Test-Path $local) { return $local }
    return $null
}

function Install-Cloudflared {
    Write-Info "Downloading cloudflared to tools\cloudflared.exe (about 50MB, please wait)..."
    $url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
    $tmp = $CloudflaredLocal + ".download"
    try {
        if (Test-Path $tmp) { Remove-Item $tmp -Force }
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
        if (-not (Test-Path $tmp)) { throw "download file missing" }
        $len = (Get-Item $tmp).Length
        if ($len -lt $MinCloudflaredBytes) { throw ("download too small: " + $len + " bytes") }
        Move-Item -Path $tmp -Destination $CloudflaredLocal -Force
    } catch {
        Write-ErrMsg ("Download failed: " + $_.Exception.Message)
        Write-ErrMsg ("Manual: put cloudflared.exe here -> " + $CloudflaredLocal)
        if (Test-Path $tmp) { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
        return $null
    }
    if (-not (Test-CloudflaredExe $CloudflaredLocal)) {
        Write-ErrMsg "Downloaded cloudflared failed --version check"
        return $null
    }
    Write-Info ("cloudflared ready, size=" + (Get-Item $CloudflaredLocal).Length)
    return $CloudflaredLocal
}

function Resolve-Cloudflared {
    $candidates = @()
    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
    if (Test-Path $CloudflaredLocal) { $candidates += $CloudflaredLocal }

    foreach ($c in $candidates) {
        if (Test-CloudflaredExe $c) { return $c }
        Write-Warn ("Invalid cloudflared, remove: " + $c)
        if ($c -eq $CloudflaredLocal) {
            Remove-Item $c -Force -ErrorAction SilentlyContinue
        }
    }
    return Install-Cloudflared
}

function Wait-Health([int]$timeoutSec = 60) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        # SilentlyContinue：避免 $ErrorActionPreference=Stop 时把偶发超时打进 start-last 转录
        try {
            $resp = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 5 -ErrorAction SilentlyContinue
            if ($null -ne $resp) { return $resp }
        } catch {
            # still warming up
        }
        Start-Sleep -Milliseconds 800
    }
    return $null
}

function Get-PublicUrlFromLogs([string[]]$logPaths, [int]$timeoutSec = 90) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    $patterns = @(
        "https://[a-zA-Z0-9\-.]+\.trycloudflare\.com",
        "https://[a-zA-Z0-9\-.]+\.ngrok-free\.app",
        "https://[a-zA-Z0-9\-.]+\.ngrok\.io",
        "https://[a-zA-Z0-9\-.]+\.ngrok\.app"
    )
    while ((Get-Date) -lt $deadline) {
        foreach ($logPath in $logPaths) {
            if (-not (Test-Path $logPath)) { continue }
            $text = Get-Content $logPath -Raw -ErrorAction SilentlyContinue
            if (-not $text) { continue }
            foreach ($pat in $patterns) {
                $m = [regex]::Match($text, $pat)
                if ($m.Success) { return $m.Value.TrimEnd("/") }
            }
        }
        Start-Sleep -Milliseconds 800
    }
    return $null
}

function Read-TunnelConfigText([string]$configPath) {
    if (-not $configPath -or -not (Test-Path -LiteralPath $configPath)) { return $null }
    # Default encoding avoids UTF-8/ANSI mismatches on Chinese Windows paths in YAML
    return (Get-Content -LiteralPath $configPath -Raw -ErrorAction SilentlyContinue)
}

function Get-YamlScalar([string]$text, [string]$key) {
    if (-not $text) { return $null }
    foreach ($line in ($text -split "`r?`n")) {
        # Match both "key: value" and list item "- key: value"
        if ($line -match ("^\s*-?\s*" + [regex]::Escape($key) + ":\s*(.+)\s*$")) {
            return $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return $null
}

function Resolve-TunnelConfigPath {
    if (Test-Path -LiteralPath $ProjectTunnelConfig) { return $ProjectTunnelConfig }
    if (Test-Path -LiteralPath $UserTunnelConfig) { return $UserTunnelConfig }
    return $null
}

function Get-HostnameFromTunnelConfig([string]$configPath) {
    $text = Read-TunnelConfigText $configPath
    return Get-YamlScalar $text "hostname"
}

function Get-TunnelIdFromConfig([string]$configPath) {
    $text = Read-TunnelConfigText $configPath
    $id = Get-YamlScalar $text "tunnel"
    if ($id -and $id -match "^[0-9a-fA-F\-]{36}$") { return $id }
    return $null
}

function Test-NamedTunnelReady([string]$configPath, [string]$tunnelName) {
    if (-not $tunnelName) { return $false }
    if (-not $configPath) { return $false }
    $text = Read-TunnelConfigText $configPath
    if (-not $text) { return $false }
    if ($text -notmatch "(?m)^\s*-?\s*hostname:\s*\S+") { return $false }

    $tunnelId = Get-YamlScalar $text "tunnel"
    $credCandidates = @()
    $credCandidates += (Join-Path $ToolsDir "cf-credentials.json")
    $credFromYaml = Get-YamlScalar $text "credentials-file"
    if ($credFromYaml) { $credCandidates += $credFromYaml }
    if ($tunnelId -and $tunnelId -match "^[0-9a-fA-F\-]{36}$") {
        $credCandidates += (Join-Path $UserCloudflaredDir ($tunnelId + ".json"))
    }

    $credOk = $false
    foreach ($c in $credCandidates) {
        if ($c -and (Test-Path -LiteralPath $c)) {
            $credOk = $true
            break
        }
    }
    if (-not $credOk) {
        Write-Warn "Named tunnel credentials .json not found (tools\cf-credentials.json or .cloudflared)"
        return $false
    }
    return $true
}

function New-RuntimeTunnelConfig([string]$sourceConfigPath, [int]$port) {
    # Prefer ASCII project credential path to avoid YAML/Unicode issues under Chinese usernames
    $text = Read-TunnelConfigText $sourceConfigPath
    $tunnelId = Get-YamlScalar $text "tunnel"
    $hostname = Get-YamlScalar $text "hostname"
    if (-not $tunnelId -or -not $hostname) { return $null }

    $projectCred = Join-Path $ToolsDir "cf-credentials.json"
    $userCred = Join-Path $UserCloudflaredDir ($tunnelId + ".json")
    if (-not (Test-Path -LiteralPath $projectCred) -and (Test-Path -LiteralPath $userCred)) {
        Copy-Item -LiteralPath $userCred -Destination $projectCred -Force
    }
    $credPath = $null
    if (Test-Path -LiteralPath $projectCred) {
        $credPath = $projectCred
    } elseif (Test-Path -LiteralPath $userCred) {
        $credPath = $userCred
    } else {
        return $null
    }

    $outPath = Join-Path $LogDir "cloudflared-runtime.yml"
    # Forward slashes; no double quotes (YAML \U escape pitfall on Windows paths)
    $credPathYaml = ($credPath -replace "\\", "/")
    $lines = @(
        "tunnel: $tunnelId",
        "credentials-file: $credPathYaml",
        "",
        "ingress:",
        "  - hostname: $hostname",
        "    service: http://127.0.0.1:$port",
        "  - service: http_status:404",
        ""
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($outPath, ($lines -join "`n") + "`n", $utf8NoBom)
    return $outPath
}

function Wait-NamedTunnelConnected([string[]]$logPaths, [int]$timeoutSec = 90) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    $patterns = @(
        "Registered tunnel connection",
        "Registered connection",
        "connIndex=",
        "Connection registered"
    )
    while ((Get-Date) -lt $deadline) {
        foreach ($logPath in $logPaths) {
            if (-not (Test-Path $logPath)) { continue }
            $text = Get-Content $logPath -Raw -ErrorAction SilentlyContinue
            if (-not $text) { continue }
            foreach ($pat in $patterns) {
                if ($text -match $pat) { return $true }
            }
            if ($text -match "(?i)failed to|error.*(tunnel|credential|config)") {
                # keep waiting unless process already exited; caller checks process
            }
        }
        Start-Sleep -Milliseconds 800
    }
    return $false
}

function Wait-PublicHealth([string]$baseUrl, [int]$timeoutSec = 60) {
    $url = $baseUrl.TrimEnd("/") + "/health"
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-RestMethod -Uri $url -TimeoutSec 10 -ErrorAction SilentlyContinue
            if ($resp) { return $true }
        } catch {
            # tunnel / DNS still warming up
        }
        Start-Sleep -Milliseconds 1000
    }
    return $false
}

function Start-Backend {
    foreach ($f in @($ServerOutLog, $ServerErrLog)) {
        if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue }
    }
    $proc = Start-Process -FilePath $Python -ArgumentList @(
        "-m", "uvicorn", "app.main:app",
        "--host", "0.0.0.0",
        "--port", "$Port"
    ) -WorkingDirectory $Root -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $ServerOutLog `
        -RedirectStandardError $ServerErrLog
    return $proc
}

Write-Host ""
Write-Host "======== AI-Zhang one-click start ========" -ForegroundColor Green
Write-Host ""

if (-not (Test-Path $Python)) {
    Write-ErrMsg ("venv not found: " + $Python)
    Write-ErrMsg "Run: python -m venv .venv ; .\.venv\Scripts\pip install -r requirements.txt"
    Read-Host "Press Enter to exit"
    exit 1
}

$portFromEnv = Get-EnvValue "PORT"
if ($portFromEnv -and $portFromEnv -match "^\d+$") {
    $Port = [int]$portFromEnv
    $HealthUrl = "http://127.0.0.1:$Port/health"
    $LocalChat = "http://127.0.0.1:$Port/"
    $LocalAdmin = "http://127.0.0.1:$Port/admin"
}

$apiKey = Get-EnvValue "LLM_API_KEY"
if (-not $apiKey) {
    Write-Warn "WARNING: LLM_API_KEY is empty in .env. Chat will only return fallback replies."
}

$tunnelBin = Resolve-Cloudflared
$tunnelType = "cloudflared"
if (-not $tunnelBin) {
    $ngrok = Find-Ngrok
    if ($ngrok) {
        $tunnelBin = $ngrok
        $tunnelType = "ngrok"
    }
}
if (-not $tunnelBin) {
    Write-ErrMsg "No tunnel tool available. Cannot create public URL."
    Read-Host "Press Enter to exit"
    exit 1
}
Write-Info ("Tunnel binary: " + $tunnelType + " -> " + $tunnelBin)

$tunnelName = Get-EnvValue "CLOUDFLARE_TUNNEL_NAME"
if (-not $tunnelName) { $tunnelName = $DefaultTunnelName }

$tunnelConfigPath = Resolve-TunnelConfigPath
$useNamedTunnel = ($tunnelType -eq "cloudflared") -and (Test-NamedTunnelReady $tunnelConfigPath $tunnelName)

$publicBaseFromEnv = Get-EnvValue "PUBLIC_BASE_URL"
$hostFromConfig = Get-HostnameFromTunnelConfig $tunnelConfigPath
if ($publicBaseFromEnv) {
    $fixedPublicUrl = $publicBaseFromEnv.TrimEnd("/")
} elseif ($hostFromConfig) {
    $fixedPublicUrl = "https://" + $hostFromConfig.TrimEnd("/")
} else {
    $fixedPublicUrl = $DefaultPublicBaseUrl.TrimEnd("/")
}

# Fixed domain is configured: never silently fall back to trycloudflare.com
$requireNamedTunnel = $true
if ($publicBaseFromEnv -or $hostFromConfig -or $DefaultPublicBaseUrl) {
    $requireNamedTunnel = $true
}

if (-not $useNamedTunnel) {
    # Last chance: default user config + credentials by known tunnel id file pattern
    if ((Test-Path -LiteralPath $UserTunnelConfig) -and ($tunnelType -eq "cloudflared")) {
        $tunnelConfigPath = $UserTunnelConfig
        $useNamedTunnel = Test-NamedTunnelReady $tunnelConfigPath $tunnelName
    }
}

if ($useNamedTunnel) {
    Write-Info ("Named tunnel: " + $tunnelName)
    Write-Info ("Config: " + $tunnelConfigPath)
    Write-Info ("Fixed URL: " + $fixedPublicUrl)
} elseif ($requireNamedTunnel) {
    Write-ErrMsg "Named tunnel is required for fixed URL, but config/credentials were not found."
    Write-ErrMsg ("Expected: " + $UserTunnelConfig)
    Write-ErrMsg ("Credentials: " + (Join-Path $UserCloudflaredDir "<tunnel-uuid>.json"))
    Write-ErrMsg "Do NOT use temporary trycloudflare.com when PUBLIC_BASE_URL is set."
    Read-Host "Press Enter to exit"
    exit 1
} else {
    Write-Warn "Named tunnel config not ready; will use temporary Quick Tunnel (URL changes each start)."
}

Write-Info "Cleaning leftover processes on this port / old tunnels / offline park ..."
$parkFlag = Join-Path $LogDir "offline-park.flag"
if (Test-Path $parkFlag) {
    Remove-Item $parkFlag -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.CommandLine -and (
            $_.CommandLine -match "offline_fallback" -or
            $_.CommandLine -match "park-offline"
        )
    } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Stop-OrphanTunnels
Stop-PortListeners -port $Port
Start-Sleep -Seconds 1

$serverProc = $null
$tunnelProc = $null
$offlineProc = $null

try {
    Write-Info ("Starting backend on port " + $Port + " ...")
    $serverProc = Start-Backend
    $health = Wait-Health
    if (-not $health) {
        Write-ErrMsg "Backend health check timed out."
        if (Test-Path $ServerErrLog) {
            Write-Host "---- server.err.log ----" -ForegroundColor DarkGray
            Get-Content $ServerErrLog -Tail 40
        }
        throw "health timeout"
    }
    Write-Info ("Backend ready. llm=" + $health.llm + " persona=" + $health.persona_loaded + " version=" + $health.version)

    foreach ($f in @($TunnelOutLog, $TunnelErrLog)) {
        if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue }
    }

    $publicUrl = $null

    if ($useNamedTunnel) {
        Write-Info "Starting named Cloudflare tunnel ..."
        $runtimeConfig = New-RuntimeTunnelConfig $tunnelConfigPath $Port
        if (-not $runtimeConfig) {
            Write-ErrMsg "Failed to build runtime tunnel config from: $tunnelConfigPath"
            throw "runtime config"
        }
        Write-Info ("Runtime config: " + $runtimeConfig)

        # Run from user .cloudflared so cert.pem is found; pass absolute runtime config
        $tunnelArgs = @(
            "tunnel",
            "--config", $runtimeConfig,
            "--no-autoupdate",
            "run",
            $tunnelName
        )
        $tunnelProc = Start-Process -FilePath $tunnelBin -ArgumentList $tunnelArgs `
            -WorkingDirectory $UserCloudflaredDir -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput $TunnelOutLog `
            -RedirectStandardError $TunnelErrLog

        Write-Info "Waiting for tunnel connection ..."
        $connected = Wait-NamedTunnelConnected @($TunnelErrLog, $TunnelOutLog)
        if (-not $connected) {
            if ($tunnelProc.HasExited) {
                Write-ErrMsg ("Tunnel exited early. code=" + $tunnelProc.ExitCode)
                foreach ($f in @($TunnelErrLog, $TunnelOutLog)) {
                    if (Test-Path $f) {
                        Write-Host ("---- " + (Split-Path $f -Leaf) + " ----") -ForegroundColor DarkGray
                        Get-Content $f -Tail 40
                    }
                }
                throw "tunnel exited"
            } else {
                Write-Warn "Did not see 'Registered tunnel connection' in logs; probing public URL anyway ..."
            }
        }

        # Ensure we did NOT accidentally start a Quick Tunnel
        $errText = ""
        if (Test-Path $TunnelErrLog) {
            $errText = Get-Content $TunnelErrLog -Raw -ErrorAction SilentlyContinue
        }
        if ($errText -and $errText -match "trycloudflare\.com|Requesting new quick Tunnel") {
            Write-ErrMsg "Quick Tunnel started by mistake; refusing to open trycloudflare.com."
            throw "wrong tunnel mode"
        }

        Write-Info ("Probing public health: " + $fixedPublicUrl + "/health")
        if (-not (Wait-PublicHealth $fixedPublicUrl -timeoutSec 90)) {
            Write-ErrMsg "Public URL health check failed. Tunnel or DNS may not be ready."
            foreach ($f in @($TunnelErrLog, $TunnelOutLog)) {
                if (Test-Path $f) {
                    Write-Host ("---- " + (Split-Path $f -Leaf) + " ----") -ForegroundColor DarkGray
                    Get-Content $f -Tail 40
                }
            }
            throw "public health failed"
        }
        $publicUrl = $fixedPublicUrl
        Write-Info "Named tunnel ready."
    } elseif ($tunnelType -eq "cloudflared") {
        Write-Info "Starting Quick Tunnel (temporary URL) ..."
        $tunnelProc = Start-Process -FilePath $tunnelBin -ArgumentList @(
            "tunnel", "--url", ("http://127.0.0.1:" + $Port), "--no-autoupdate"
        ) -WorkingDirectory $Root -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput $TunnelOutLog `
            -RedirectStandardError $TunnelErrLog

        Write-Info "Waiting for public URL ..."
        $publicUrl = Get-PublicUrlFromLogs @($TunnelErrLog, $TunnelOutLog)
        if (-not $publicUrl) {
            Write-ErrMsg "Failed to parse public URL from tunnel logs."
            foreach ($f in @($TunnelErrLog, $TunnelOutLog)) {
                if (Test-Path $f) {
                    Write-Host ("---- " + (Split-Path $f -Leaf) + " ----") -ForegroundColor DarkGray
                    Get-Content $f -Tail 30
                }
            }
            throw "no public url"
        }
    } else {
        $tunnelProc = Start-Process -FilePath $tunnelBin -ArgumentList @(
            "http", "$Port", "--log", "stdout"
        ) -WorkingDirectory $Root -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput $TunnelOutLog `
            -RedirectStandardError $TunnelErrLog

        Write-Info "Waiting for public URL ..."
        $publicUrl = Get-PublicUrlFromLogs @($TunnelErrLog, $TunnelOutLog)
        if (-not $publicUrl) {
            Write-ErrMsg "Failed to parse public URL from tunnel logs."
            throw "no public url"
        }
    }

    $health2 = Wait-Health -timeoutSec 5
    if (-not $health2) {
        Write-ErrMsg "Backend died after tunnel start. See logs\server.err.log"
        throw "backend dead"
    }

    $clipNote = ""
    try {
        Set-Clipboard -Value ($publicUrl + "/")
        $clipNote = "[copied to clipboard]"
    } catch {
        $clipNote = ""
    }

    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host " Share with friends (chat):" -ForegroundColor Green
    Write-Host ("   " + $publicUrl + "/") -ForegroundColor White
    Write-Host " Your admin console:" -ForegroundColor Green
    Write-Host ("   " + $publicUrl + "/admin") -ForegroundColor White
    Write-Host " Local (no tunnel needed):" -ForegroundColor DarkGray
    Write-Host ("   " + $LocalChat) -ForegroundColor DarkGray
    Write-Host ("   " + $LocalAdmin) -ForegroundColor DarkGray
    if ($useNamedTunnel) {
        Write-Host " Mode: fixed named tunnel (URL stays the same)" -ForegroundColor Cyan
    } else {
        Write-Host " Mode: temporary tunnel (URL may change next start)" -ForegroundColor Yellow
    }
    Write-Host "========================================" -ForegroundColor Green
    Write-Host ("Public URL " + $clipNote) -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Keep THIS window open. Do not close other hidden windows." -ForegroundColor Yellow
    Write-Host "Ctrl+C = stop chat service, keep Chinese offline page online (park mode)." -ForegroundColor Yellow
    Write-Host "Fully stop tunnel: double-click 完全停止服务.bat" -ForegroundColor Yellow
    Write-Host "PC power-off Chinese page: run 部署离线中文页.bat once (Cloudflare Worker)." -ForegroundColor Yellow
    Write-Host ""

    try {
        Start-Process ($publicUrl + "/admin") | Out-Null
    } catch {
        Write-Warn ("Could not open browser: " + $_.Exception.Message)
        Write-Info ("Open manually: " + $publicUrl + "/admin")
    }
    $failCount = 0
    $inOfflineMode = $false
    while ($true) {
        if ($tunnelProc -and $tunnelProc.HasExited) {
            Write-ErrMsg ("Tunnel exited. code=" + $tunnelProc.ExitCode)
            if (Test-Path $TunnelErrLog) { Get-Content $TunnelErrLog -Tail 30 }
            break
        }

        $backendAlive = $false
        if ($serverProc -and -not $serverProc.HasExited) {
            try {
                $probe = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 5 -ErrorAction SilentlyContinue
                if ($null -ne $probe) {
                    $backendAlive = $true
                    $failCount = 0
                } else {
                    $failCount++
                }
            } catch {
                $failCount++
            }
        } else {
            $failCount++
        }

        if ($backendAlive) {
            if ($inOfflineMode -and $offlineProc) {
                Write-Info "Backend recovered; stopping offline fallback page."
                if (-not $offlineProc.HasExited) {
                    Stop-Process -Id $offlineProc.Id -Force -ErrorAction SilentlyContinue
                }
                $offlineProc = $null
                $inOfflineMode = $false
            }
        } elseif (-not $inOfflineMode -and $failCount -ge 3) {
            Write-Warn "Backend unavailable. Serving offline notice page on the same port (keep tunnel) ..."
            if ($serverProc -and -not $serverProc.HasExited) {
                Stop-Process -Id $serverProc.Id -Force -ErrorAction SilentlyContinue
            }
            Stop-PortListeners -port $Port
            Start-Sleep -Seconds 1
            $offlineScript = Join-Path $Root "tools\offline_fallback.py"
            $offlineProc = Start-Process -FilePath $Python -ArgumentList @(
                $offlineScript, "--host", "127.0.0.1", "--port", "$Port"
            ) -WorkingDirectory $Root -PassThru -WindowStyle Hidden `
                -RedirectStandardOutput (Join-Path $LogDir "offline.out.log") `
                -RedirectStandardError (Join-Path $LogDir "offline.err.log")
            $inOfflineMode = $true
            Write-Info "Public URL now shows offline notice. Ctrl+C to stop tunnel + fallback."
        } elseif ($inOfflineMode -and $offlineProc -and $offlineProc.HasExited) {
            Write-ErrMsg ("Offline fallback exited. code=" + $offlineProc.ExitCode)
            break
        }
        Start-Sleep -Seconds 3
    }
}
finally {
    Write-Info "Cleaning up chat service ..."
    if ($serverProc -and -not $serverProc.HasExited) {
        Stop-Process -Id $serverProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($offlineProc -and -not $offlineProc.HasExited) {
        Stop-Process -Id $offlineProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($tunnelProc -and -not $tunnelProc.HasExited) {
        Stop-Process -Id $tunnelProc.Id -Force -ErrorAction SilentlyContinue
    }
    Stop-PortListeners -port $Port
    Start-Sleep -Seconds 1

    # Park mode: keep Chinese offline page reachable while PC is still on
    $parkScript = Join-Path $Root "tools\park-offline.ps1"
    if ((Test-Path $parkScript) -and (Test-Path (Join-Path $Root "tools\cloudflared.exe"))) {
        Write-Info "Starting offline park (Chinese page stays on public URL) ..."
        Start-Process -FilePath "powershell.exe" -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", $parkScript, "-Port", "$Port"
        ) -WorkingDirectory $Root -WindowStyle Hidden | Out-Null
        Write-Info "Parked. https://chat.example.com/ should show Chinese offline notice."
        Write-Info "To fully stop tunnel: double-click 完全停止服务.bat"
    } else {
        Stop-OrphanTunnels
        Write-Info "Stopped. (Offline park unavailable — deploy Worker for Chinese page when off.)"
    }
    try { Stop-Transcript | Out-Null } catch { }
}
