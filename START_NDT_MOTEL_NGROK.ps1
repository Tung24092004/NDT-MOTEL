param(
    [switch]$EnablePayOS
)

$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

$Python = "D:\NDT_MOTEL_ENV_OFFICIAL\Scripts\python.exe"
$GatewayFile = Join-Path $PSScriptRoot "tools\payos_webhook_gateway.py"
$Cloudflare = "C:\Program Files (x86)\cloudflared\cloudflared.exe"

$CredentialDir = Join-Path $env:LOCALAPPDATA "NDT_MOTEL\credentials"

$LogDir = Join-Path $env:LOCALAPPDATA "NDT_MOTEL\logs"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

$RunId = Get-Date -Format yyyyMMdd_HHmmss

$GatewayProcess = $null
$TunnelProcess = $null
$WebsiteProcess = $null

function Test-Port {
    param([int]$Port)

    $Tcp = New-Object System.Net.Sockets.TcpClient

    try {
        $Result = $Tcp.BeginConnect(
            "127.0.0.1", $Port, $null, $null
        )

        if (-not $Result.AsyncWaitHandle.WaitOne(500)) {
            return $false
        }

        $Tcp.EndConnect($Result)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $Tcp.Dispose()
    }
}

function Wait-Port {
    param([int]$Port)

    for ($i = 0; $i -lt 60; $i++) {
        if (Test-Port $Port) {
            return
        }

        Start-Sleep -Seconds 1
    }

    throw "PORT $Port NOT AVAILABLE"
}

function Import-Credential {
    param(
        [string]$Name,
        [string]$File
    )

    $Secure = Get-Content (
        Join-Path $CredentialDir $File
    ) | ConvertTo-SecureString

    $Value = [System.Net.NetworkCredential]::new(
        "", $Secure
    ).Password

    if ([string]::IsNullOrWhiteSpace($Value)) {
        throw "EMPTY CREDENTIAL: $Name"
    }

    [Environment]::SetEnvironmentVariable(
        $Name, $Value, "Process"
    )
}

function Stop-OwnedProcess {
    param($Process)

    if ($Process -and -not $Process.HasExited) {
        & taskkill.exe /PID $Process.Id /T /F 2>&1 |
            Out-Null
    }
}

function Get-HttpStatus {
    param([string]$Url)

    try {
        $Response = Invoke-WebRequest `
            -Uri $Url `
            -UseBasicParsing `
            -TimeoutSec 5

        return [int]$Response.StatusCode
    }
    catch {
        if ($_.Exception.Response) {
            return [int]$_.Exception.Response.StatusCode
        }

        return 0
    }
}

$EnvNames = @(
    "NDT_SECRET_KEY",
    "PAYOS_RETURN_ORIGIN",
    "PAYOS_CLIENT_ID",
    "PAYOS_API_KEY",
    "PAYOS_CHECKSUM_KEY"
)

$PreviousEnv = @{}

foreach ($Name in $EnvNames) {
    $PreviousEnv[$Name] = [Environment]::GetEnvironmentVariable(
        $Name, "Process"
    )
}

try {
    Write-Host "`n========== NDT MOTEL =========="

    if (Test-Port 8000) {
        throw "PORT 8000 ALREADY IN USE. STOP OLD WEBSITE FIRST."
    }

    Import-Credential "NDT_SECRET_KEY" "django_secret.dpapi"

    Write-Host "SECRET_KEY: PASS"

    if (-not $EnablePayOS) {
        & "$PSScriptRoot\START_NDT_MOTEL_WEB.ps1"
        return
    }

    if (Test-Port 8765) {
        throw "PORT 8765 ALREADY IN USE. STOP OLD GATEWAY FIRST."
    }

    if (-not (Test-Path $GatewayFile)) {
        throw "WEBHOOK GATEWAY NOT FOUND"
    }

    $Ngrok = "D:\Tools\ngrok\ngrok.exe"

    if (-not (Test-Path $Ngrok)) {
        throw "NGROK NOT FOUND"
    }

    if (Test-Port 4040) {
        throw "NGROK API PORT 4040 ALREADY IN USE"
    }

    $GatewayProcess = Start-Process `
        -FilePath $Python `
        -ArgumentList "`"$GatewayFile`"" `
        -WorkingDirectory $PSScriptRoot `
        -RedirectStandardOutput "$LogDir\gateway_$RunId.out.log" `
        -RedirectStandardError "$LogDir\gateway_$RunId.err.log" `
        -WindowStyle Hidden `
        -PassThru

    Wait-Port 8765

    Write-Host "WEBHOOK GATEWAY: PASS"

    $TunnelProcess = Start-Process `
        -FilePath $Ngrok `
        -ArgumentList @(
            "http",
            "http://127.0.0.1:8765",
            "--inspect=false"
        ) `
        -RedirectStandardOutput "$LogDir\ngrok_$RunId.out.log" `
        -RedirectStandardError "$LogDir\ngrok_$RunId.err.log" `
        -WindowStyle Hidden `
        -PassThru

    $Origin = $null

    for ($i = 0; $i -lt 90; $i++) {
        $TunnelProcess.Refresh()

        if ($TunnelProcess.HasExited) {
            throw "NGROK PROCESS EXITED"
        }

        try {
            $api = Invoke-RestMethod `
                -Uri "http://127.0.0.1:4040/api/tunnels" `
                -TimeoutSec 2 -ErrorAction Stop

            $t = $api.tunnels | Where-Object {
                $_.public_url -match '^https://' -and
                $_.config.addr -match '^(http://)?127\.0\.0\.1:8765/?$'
            } | Select-Object -First 1

            if ($t) {
                $Origin = $t.public_url.TrimEnd('/')
                break
            }
        } catch {}

        Start-Sleep -Seconds 1
    }

    if (-not $Origin) {
        throw "NGROK URL NOT FOUND"
    }

    $env:PAYOS_RETURN_ORIGIN = $Origin

    Write-Host "NGROK URL: $Origin"

    $WebsiteProcess = Start-Process `
        -FilePath "powershell.exe" `
        -ArgumentList @(
            "-NoProfile",
            "-File",
            "`"$PSScriptRoot\START_NDT_MOTEL_WEB.ps1`"",
            "-EnablePayOS"
        ) `
        -WorkingDirectory $PSScriptRoot `
        -RedirectStandardOutput "$LogDir\django_$RunId.out.log" `
        -RedirectStandardError "$LogDir\django_$RunId.err.log" `
        -WindowStyle Hidden `
        -PassThru

    Wait-Port 8000

    if ($WebsiteProcess.HasExited) {
        throw "DJANGO PROCESS EXITED"
    }

    Write-Host "DJANGO PORT: PASS"

    $Webhook = "$Origin/webhooks/payos/"

    $Status = 0
    $WebhookDeadline = [DateTime]::UtcNow.AddSeconds(90)

    while ([DateTime]::UtcNow -lt $WebhookDeadline) {
        $Status = 0

        $result = & curl.exe -sS `
            --max-time 10 `
            -H "ngrok-skip-browser-warning: 1" `
            -H "Accept: application/json" `
            -o NUL `
            -w "%{http_code}" `
            $Webhook

        if ($LASTEXITCODE -eq 0 -and $result -match '^\d{3}$') {
            $Status = [int]$result
        }

        Write-Host "WEBHOOK HTTP: $Status"

        if ($Status -eq 405) {
            break
        }

        Start-Sleep -Seconds 2
    }

    if ($Status -ne 405) {
        throw "PUBLIC WEBHOOK NOT READY: HTTP $Status"
    }

    Write-Host "PUBLIC WEBHOOK: PASS"

    foreach ($Name in @(
        "PAYOS_CLIENT_ID",
        "PAYOS_API_KEY",
        "PAYOS_CHECKSUM_KEY"
    )) {
        Import-Credential $Name "$Name.dat"
    }

    @"
import os
from payos import PayOS

url = os.environ["PAYOS_RETURN_ORIGIN"] + "/webhooks/payos/"

try:
    with PayOS(
        http_client=__import__("httpx").Client(
            transport=__import__("httpx").HTTPTransport(
                local_address="0.0.0.0",
                retries=0
            ),
            trust_env=False,
            timeout=15.0
        ),
        client_id=os.environ["PAYOS_CLIENT_ID"],
        api_key=os.environ["PAYOS_API_KEY"],
        checksum_key=os.environ["PAYOS_CHECKSUM_KEY"],
        timeout=15,
        max_retries=0
    ) as client:
        client.webhooks.confirm(url)

except Exception as exc:
    print("WEBHOOK CONFIRM FAILED:", type(exc).__name__)

    cause = exc.__cause__ or exc
    message = str(cause)

    for name, value in os.environ.items():
        if name.startswith(("PAYOS_", "NDT_")) and len(value) >= 6:
            message = message.replace(value, "[REDACTED]")

    print("ERROR TYPE:", type(cause).__name__)
    print("HTTP STATUS:", getattr(cause, "status_code", None))
    print("ERROR CODE:", getattr(cause, "error_code", None))
    print("ERROR DETAIL:", message[:500])
    raise SystemExit(1)

print("PAYOS WEBHOOK CONFIRM: PASS")
"@ | & $Python -

    if ($LASTEXITCODE -ne 0) {
        throw "PAYOS WEBHOOK CONFIRM FAILED"
    }

    Write-Host "`n========== NDT MOTEL READY ==========" `
        -ForegroundColor Green

    Write-Host "Website: http://127.0.0.1:8000"
    Write-Host "Webhook: $Webhook"
    Write-Host "Logs: $LogDir"
    Write-Host "Press Ctrl+C to stop."

    Start-Process "http://127.0.0.1:8000"

    while ($true) {

        if (
            $WebsiteProcess.HasExited -or
            $GatewayProcess.HasExited -or
            $TunnelProcess.HasExited
        ) {
            throw "A REQUIRED SERVICE HAS STOPPED"
        }

        Start-Sleep -Seconds 2
    }
}
finally {

    Write-Host "`n========== STOPPING NDT MOTEL =========="

    Stop-OwnedProcess $TunnelProcess
    Stop-OwnedProcess $GatewayProcess
    Stop-OwnedProcess $WebsiteProcess

    foreach ($Name in $EnvNames) {
        [Environment]::SetEnvironmentVariable(
            $Name,
            $PreviousEnv[$Name],
            "Process"
        )
    }

    Write-Host "STARTUP SESSION CLEANUP: COMPLETE"
}
