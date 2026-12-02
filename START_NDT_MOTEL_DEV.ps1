param(
    [switch]$EnablePayOS
)

$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

$SecretFile = Join-Path $env:LOCALAPPDATA `
    "NDT_MOTEL\credentials\django_secret.dpapi"

$Secret = Get-Content $SecretFile | ConvertTo-SecureString

$env:NDT_SECRET_KEY = [System.Net.NetworkCredential]::new(
    "", $Secret
).Password

Remove-Variable Secret

$Python = "D:\NDT_MOTEL_ENV_OFFICIAL\Scripts\python.exe"

Write-Host "`n========== NDT MOTEL STARTUP =========="

if (!(Test-Path $Python)) {
    throw "PYTHON ENVIRONMENT NOT FOUND"
}

# Start WSL and keep MariaDB available during website operation.

$Keeper = Start-Process -FilePath "wsl.exe" `
    -ArgumentList @(
        "-d", "Ubuntu-24.04",
        "-u", "root",
        "--", "bash", "-c",
        '"systemctl start mariadb && exec sleep infinity"'
    ) `
    -WindowStyle Hidden `
    -PassThru

try {

    Write-Host "`n========== WAIT FOR MARIADB =========="

    $Ready = $false

    for ($i = 0; $i -lt 30; $i++) {

        if (Test-NetConnection 127.0.0.1 -Port 3307 `
            -InformationLevel Quiet `
            -WarningAction SilentlyContinue) {

            $Ready = $true
            break
        }

        Start-Sleep -Seconds 1
    }

    if (-not $Ready) {
        throw "MARIADB PORT 3307 NOT AVAILABLE"
    }

    Write-Host "MARIADB: PASS"

    # Load encrypted database credential.

    $CredentialFile = Join-Path $env:LOCALAPPDATA `
        "NDT_MOTEL\credentials\website_db_password.dat"

    if (!(Test-Path $CredentialFile)) {
        throw "WEBSITE CREDENTIAL NOT FOUND"
    }

    $SecurePassword = Get-Content $CredentialFile |
        ConvertTo-SecureString

    $env:NDT_DB_PASSWORD = [System.Net.NetworkCredential]::new(
        "",
        $SecurePassword
    ).Password

    Remove-Variable SecurePassword

    $env:DJANGO_SETTINGS_MODULE = "motel_management.settings_ui_dev"
    $env:PAYOS_ENABLED = "false"

    if ($EnablePayOS) {

        $PayOSNames = @(
            "PAYOS_CLIENT_ID",
            "PAYOS_API_KEY",
            "PAYOS_CHECKSUM_KEY",
            "PAYOS_RECEIVING_ACCOUNT",
            "PAYOS_BANK_NAME"
        )

        $CredentialDir = Join-Path $env:LOCALAPPDATA "NDT_MOTEL\credentials"

        foreach ($Name in $PayOSNames) {

            $File = Join-Path $CredentialDir "$Name.dat"

            if (!(Test-Path $File)) {
                throw "PAYOS CREDENTIAL NOT FOUND: $Name"
            }

            $Secure = Get-Content $File | ConvertTo-SecureString

            $Value = [System.Net.NetworkCredential]::new(
                "",
                $Secure
            ).Password

            if ([string]::IsNullOrWhiteSpace($Value)) {
                throw "EMPTY PAYOS CREDENTIAL: $Name"
            }

            [Environment]::SetEnvironmentVariable(
                $Name,
                $Value,
                "Process"
            )

            Remove-Variable Secure,Value

            Write-Host "$Name LOADED: PASS"
        }

        if (-not $env:PAYOS_RETURN_ORIGIN) {
            throw "PAYOS RETURN ORIGIN NOT CONFIGURED"
        }
        $env:PAYOS_ENABLED = "true"
    }
    $env:PYTHONDONTWRITEBYTECODE = "1"

    if (-not $env:NDT_SECRET_KEY) {
        throw "NDT_SECRET_KEY NOT LOADED"
    }

    Write-Host "`n========== DATABASE IDENTITY =========="

    & $Python manage.py shell -c "from django.db import connection; c=connection.cursor(); c.execute('SELECT DATABASE(), CURRENT_USER(), @@port'); r=c.fetchone(); print(r); assert r==('ndt_motel_candidate','ndt_candidate@localhost',3307)"

    if ($LASTEXITCODE -ne 0) {
        throw "DATABASE VERIFICATION FAILED"
    }

    Write-Host "`n========== DJANGO SYSTEM CHECK =========="

    & $Python manage.py check

    if ($LASTEXITCODE -ne 0) {
        throw "DJANGO SYSTEM CHECK FAILED"
    }

    & $Python manage.py migrate --check

    if ($LASTEXITCODE -ne 0) {
        throw "PENDING MIGRATIONS DETECTED"
    }

    Write-Host "`nNDT MOTEL STARTUP: PASS" -ForegroundColor Green
    Write-Host "Website: http://127.0.0.1:8000"
    Write-Host "PayOS enabled: $env:PAYOS_ENABLED"
    Write-Host "Press Ctrl+C to stop website."

    if ($EnablePayOS) {
        $env:PAYOS_VIRTUAL_ACCOUNT_MODE = "true"
        Write-Host "VIETQR PRO MODE: ENABLED"
    } else {
        $env:PAYOS_VIRTUAL_ACCOUNT_MODE = "false"
    }
    & $Python manage.py runserver 127.0.0.1:8000

}
finally {

    Remove-Item Env:NDT_DB_PASSWORD -ErrorAction SilentlyContinue

    foreach ($Name in @(
        "PAYOS_CLIENT_ID",
        "PAYOS_API_KEY",
        "PAYOS_CHECKSUM_KEY",
        "PAYOS_RECEIVING_ACCOUNT",
        "PAYOS_BANK_NAME",
        "PAYOS_RETURN_ORIGIN",
        "PAYOS_VIRTUAL_ACCOUNT_MODE",
        "PAYOS_ENABLED"
    )) {
        Remove-Item "Env:$Name" -ErrorAction SilentlyContinue
    }

    if ($Keeper -and -not $Keeper.HasExited) {
        Stop-Process -Id $Keeper.Id -ErrorAction SilentlyContinue
    }
}


