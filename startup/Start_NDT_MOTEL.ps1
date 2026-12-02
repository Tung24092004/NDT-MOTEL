param([ValidateRange(1024, 65535)][int]$Port = 8000)

$ErrorActionPreference = "Stop"

$ProjectRoot = "D:\NDT_MOTEL"
$Python = "D:\NDT_MOTEL_ENV_DJ52\Scripts\python.exe"
$Distro = "Ubuntu-24.04"
$CredentialDir = Join-Path $env:LOCALAPPDATA "NDT_MOTEL\credentials"
$LogDir = Join-Path $env:LOCALAPPDATA "NDT_MOTEL\logs"
$Cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
$RunId = Get-Date -Format "yyyyMMdd_HHmmss"

$Keeper = $null
$MariaStart = $null
$Tunnel = $null
$Website = $null

$ManagedEnvironment = @(
    "NDT_DB_PASSWORD", "NDT_SECRET_KEY", "NDT_PUBLIC_HOST", "DJANGO_SETTINGS_MODULE",
    "PYTHONDONTWRITEBYTECODE", "PAYOS_ENABLED", "PAYOS_CLIENT_ID",
    "PAYOS_API_KEY", "PAYOS_CHECKSUM_KEY", "PAYOS_RECEIVING_ACCOUNT",
    "PAYOS_BANK_NAME", "PAYOS_RETURN_ORIGIN", "PAYOS_VIRTUAL_ACCOUNT_MODE"
)
$PreviousEnvironment = @{}
foreach ($Name in $ManagedEnvironment) {
    $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process")
}

function Import-DpapiValue {
    param([string]$EnvironmentName, [string]$FileName)

    $Path = Join-Path $CredentialDir $FileName
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Missing encrypted credential: $EnvironmentName"
    }
    $Secure = Get-Content -LiteralPath $Path | ConvertTo-SecureString
    $Credential = New-Object System.Management.Automation.PSCredential($EnvironmentName, $Secure)
    try {
        $Value = $Credential.GetNetworkCredential().Password
        if ([string]::IsNullOrWhiteSpace($Value)) {
            throw "Empty encrypted credential: $EnvironmentName"
        }
        [Environment]::SetEnvironmentVariable($EnvironmentName, $Value, "Process")
    }
    finally {
        Remove-Variable Value,Credential,Secure -ErrorAction SilentlyContinue
    }
}

function Test-LocalPort {
    param([int]$Port, [int]$TimeoutMilliseconds = 500)

    $Client = New-Object System.Net.Sockets.TcpClient
    try {
        $Attempt = $Client.BeginConnect("127.0.0.1", $Port, $null, $null)
        if (-not $Attempt.AsyncWaitHandle.WaitOne($TimeoutMilliseconds)) { return $false }
        $Client.EndConnect($Attempt)
        return $true
    }
    catch { return $false }
    finally { $Client.Dispose() }
}

function Wait-LocalPort {
    param([int]$Port, [int]$TimeoutSeconds, [System.Diagnostics.Process]$Process)

    $Deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $Deadline) {
        if ($Process -and $Process.HasExited) {
            throw "Process exited before port $Port became ready."
        }
        if (Test-LocalPort -Port $Port) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "Timed out waiting for local port $Port."
}

function Stop-OwnedProcess {
    param([System.Diagnostics.Process]$Process)

    if ($Process -and -not $Process.HasExited) {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
        $Process.WaitForExit(5000) | Out-Null
    }
}

function Get-HttpStatus {
    param([string]$Url)

    try {
        $Response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        return [int]$Response.StatusCode
    }
    catch {
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return 0
    }
}

function Get-ResolvedHttpStatus {
    param([string]$Url, [string]$HostName, [string]$Address)

    $Status = & curl.exe --silent --output NUL --write-out "%{http_code}" `
        --max-time 8 --resolve "${HostName}:443:${Address}" $Url
    if ($LASTEXITCODE -ne 0 -or $Status -notmatch "^\d{3}$") { return 0 }
    return [int]$Status
}

try {
    Set-Location -LiteralPath $ProjectRoot
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw "Python environment not found: $Python"
    }
    if (-not (Test-Path -LiteralPath $Cloudflared -PathType Leaf)) {
        throw "cloudflared is required for the HTTPS payOS callback."
    }
    if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
        throw "curl.exe is required for the public HTTPS readiness check."
    }
    if (Test-LocalPort -Port $Port) {
        throw "Website port $Port is already in use."
    }

    Write-Host "`n========== WSL / MARIADB ==========" -ForegroundColor Cyan
    $Keeper = Start-Process -FilePath "wsl.exe" -ArgumentList @(
        "-d", $Distro, "--", "sleep", "infinity"
    ) -WindowStyle Hidden -PassThru

    $MariaStart = Start-Process -FilePath "wsl.exe" -ArgumentList @(
        "-d", $Distro, "-u", "root", "--", "systemctl", "start", "mariadb"
    ) -WindowStyle Hidden -PassThru
    if (-not $MariaStart.WaitForExit(20000)) {
        Stop-OwnedProcess $MariaStart
        throw "Timed out while starting MariaDB."
    }
    if ($MariaStart.ExitCode -ne 0) { throw "MariaDB startup failed." }
    Wait-LocalPort -Port 3307 -TimeoutSeconds 30 -Process $Keeper
    Write-Host "MariaDB transport: PASS"

    Write-Host "`n========== CREDENTIALS / DEPENDENCIES ==========" -ForegroundColor Cyan
    Import-DpapiValue "NDT_DB_PASSWORD" "website_db_password.dat"
    Import-DpapiValue "NDT_SECRET_KEY" "django_secret.dpapi"
    Import-DpapiValue "PAYOS_CLIENT_ID" "payos_client_id.dpapi"
    Import-DpapiValue "PAYOS_API_KEY" "payos_api_key.dpapi"
    Import-DpapiValue "PAYOS_CHECKSUM_KEY" "payos_checksum_key.dpapi"
    Import-DpapiValue "PAYOS_RECEIVING_ACCOUNT" "PAYOS_RECEIVING_ACCOUNT.dat"
    Import-DpapiValue "PAYOS_BANK_NAME" "PAYOS_BANK_NAME.dat"

    $env:DJANGO_SETTINGS_MODULE = "motel_management.settings_development"
    $env:PYTHONDONTWRITEBYTECODE = "1"
    $env:PAYOS_ENABLED = "true"
    $env:PAYOS_VIRTUAL_ACCOUNT_MODE = "true"

    & $Python -B -c "import django, httpx, payos, qrcode; print('Python dependencies: PASS')"
    if ($LASTEXITCODE -ne 0) { throw "Python dependency check failed." }

    Write-Host "`n========== DATABASE / DJANGO ==========" -ForegroundColor Cyan
    $DatabaseCheck = @'
import django
django.setup()
from django.db import connection
with connection.cursor() as cursor:
    cursor.execute("SELECT DATABASE(), CURRENT_USER(), @@port")
    identity = cursor.fetchone()
if identity != ("ndt_motel_candidate", "ndt_candidate@localhost", 3307):
    raise RuntimeError("Unexpected database identity")
connection.close()
print("Database identity: PASS")
'@
    $DatabaseCheck | & $Python -B -
    if ($LASTEXITCODE -ne 0) { throw "Database identity check failed." }
    & $Python -B manage.py check
    if ($LASTEXITCODE -ne 0) { throw "Django system check failed." }
    Write-Host "Website preflight: PASS"

    Write-Host "`n========== PAYOS HTTPS CALLBACK ==========" -ForegroundColor Cyan
    $TunnelLog = Join-Path $LogDir "cloudflare_$RunId.err.log"
    $Tunnel = Start-Process -FilePath $Cloudflared -ArgumentList @(
        "tunnel", "--url", "http://127.0.0.1:$Port"
    ) -RedirectStandardOutput (Join-Path $LogDir "cloudflare_$RunId.out.log") `
      -RedirectStandardError $TunnelLog -WindowStyle Hidden -PassThru

    $Origin = $null
    $TunnelDeadline = [DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $TunnelDeadline) {
        if ($Tunnel.HasExited) { throw "cloudflared stopped before publishing an HTTPS URL." }
        if (Test-Path -LiteralPath $TunnelLog) {
            $TunnelText = Get-Content -LiteralPath $TunnelLog -Raw
            if ($TunnelText -match "https://[a-z0-9-]+\.trycloudflare\.com") {
                $Origin = $Matches[0]
                break
            }
        }
        Start-Sleep -Seconds 1
    }
    if (-not $Origin) { throw "Timed out waiting for the HTTPS callback URL." }
    $env:PAYOS_RETURN_ORIGIN = $Origin
    $env:NDT_PUBLIC_HOST = ([uri]$Origin).Host

    $Transport = Test-NetConnection "api-merchant.payos.vn" -Port 443 `
        -InformationLevel Quiet -WarningAction SilentlyContinue
    if (-not $Transport) { throw "payOS API TLS endpoint is unreachable." }
    Write-Host "payOS credentials/configuration: PASS"
    Write-Host "payOS API transport: PASS (no financial request created)"

    $Website = Start-Process -FilePath $Python -ArgumentList @(
        "-B", "manage.py", "runserver", "127.0.0.1:$Port", "--noreload"
    ) -WorkingDirectory $ProjectRoot `
      -RedirectStandardOutput (Join-Path $LogDir "django_$RunId.out.log") `
      -RedirectStandardError (Join-Path $LogDir "django_$RunId.err.log") `
      -WindowStyle Hidden -PassThru
    Wait-LocalPort -Port $Port -TimeoutSeconds 30 -Process $Website

    $WebhookUrl = "$Origin/webhooks/payos/"
    $PublicHost = ([uri]$Origin).Host
    $PublicAddress = Resolve-DnsName $PublicHost -Type A -Server 1.1.1.1 `
        -ErrorAction Stop | Where-Object IPAddress | Select-Object -First 1 `
        -ExpandProperty IPAddress
    if (-not $PublicAddress) { throw "Public DNS has no IPv4 address for the payOS callback." }
    $WebhookReady = $false
    $WebhookDeadline = [DateTime]::UtcNow.AddSeconds(60)
    while ([DateTime]::UtcNow -lt $WebhookDeadline) {
        if ((Get-ResolvedHttpStatus $WebhookUrl $PublicHost $PublicAddress) -eq 405) {
            $WebhookReady = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $WebhookReady) { throw "Public payOS webhook route is not ready." }

    Write-Host "`n========== NDT MOTEL READY ==========" -ForegroundColor Green
    Write-Host "Website ready: http://127.0.0.1:$Port/"
    Write-Host "Database ready: ndt_motel_candidate / ndt_candidate@localhost / 3307"
    Write-Host "payOS callback ready: $WebhookUrl"
    Write-Host "No real payOS transaction was created by startup checks."
    Write-Host "Logs: $LogDir"
    Write-Host "Press Ctrl+C to stop this session."

    while ($true) {
        if ($Website.HasExited) { throw "Django server stopped unexpectedly." }
        if ($Tunnel.HasExited) { throw "payOS HTTPS tunnel stopped unexpectedly." }
        if ($Keeper.HasExited) { throw "WSL keeper stopped unexpectedly." }
        Start-Sleep -Seconds 2
    }
}
finally {
    Write-Host "`nStopping NDT MOTEL session..."
    Stop-OwnedProcess $Website
    Stop-OwnedProcess $Tunnel
    Stop-OwnedProcess $Keeper
    foreach ($Name in $ManagedEnvironment) {
        [Environment]::SetEnvironmentVariable($Name, $PreviousEnvironment[$Name], "Process")
    }
    Write-Host "Session cleanup: COMPLETE"
}
