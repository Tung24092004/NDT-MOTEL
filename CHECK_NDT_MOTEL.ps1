$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

$Python = ".\.venv\Scripts\python.exe"
$CredentialDir = Join-Path $env:LOCALAPPDATA "NDT_MOTEL\credentials"

$Credentials = @{
    NDT_SECRET_KEY  = "django_secret.dpapi"
    NDT_DB_PASSWORD = "website_db_password.dat"
}

$PreviousEnv = @{}

$EnvNames = @(
    "NDT_SECRET_KEY",
    "NDT_DB_PASSWORD",
    "PAYOS_ENABLED"
)

foreach ($Name in $EnvNames) {
    $PreviousEnv[$Name] = [Environment]::GetEnvironmentVariable(
        $Name, "Process"
    )
}

function Invoke-DjangoCheck {
    param(
        [string]$Title,
        [string[]]$Arguments
    )

    Write-Host "`n========== $Title ==========" -ForegroundColor Cyan

    & $Python manage.py @Arguments

    if ($LASTEXITCODE -ne 0) {
        throw "$Title FAILED"
    }

    Write-Host "$Title : PASS" -ForegroundColor Green
}

try {
    Write-Host "`n========== ENVIRONMENT ==========" -ForegroundColor Cyan

    foreach ($Name in $Credentials.Keys) {
        $File = Join-Path $CredentialDir $Credentials[$Name]

        if (!(Test-Path $File)) {
            throw "CREDENTIAL NOT FOUND: $Name"
        }

        $Secure = Get-Content $File | ConvertTo-SecureString

        $Value = [System.Net.NetworkCredential]::new(
            "", $Secure
        ).Password

        if ([string]::IsNullOrWhiteSpace($Value)) {
            throw "EMPTY CREDENTIAL: $Name"
        }

        [Environment]::SetEnvironmentVariable(
            $Name, $Value, "Process"
        )

        Write-Host "$Name : LOADED" -ForegroundColor Green
    }

    $env:PAYOS_ENABLED = "false"

    if (!(Test-NetConnection 127.0.0.1 -Port 3307 -InformationLevel Quiet)) {
        throw "MARIADB PORT 3307 NOT AVAILABLE"
    }

    Write-Host "DATABASE PORT: PASS" -ForegroundColor Green

    Write-Host "`n========== DJANGO VERSION ==========" -ForegroundColor Cyan
    & $Python -m django --version

    Invoke-DjangoCheck -Title "SYSTEM CHECK" `
        -Arguments @("check")

    Invoke-DjangoCheck -Title "DATABASE MIGRATIONS" `
        -Arguments @("showmigrations", "--plan")

    Invoke-DjangoCheck -Title "MIGRATION CONSISTENCY" `
        -Arguments @("migrate", "--check")

    Invoke-DjangoCheck -Title "MODEL CONSISTENCY" `
        -Arguments @("makemigrations", "--check", "--dry-run")

    Invoke-DjangoCheck -Title "DATABASE COLLATION INTEGRITY" `
        -Arguments @("kiem_tra_collation")

    Write-Host "`n========== FINAL RESULT ==========" -ForegroundColor Cyan
    Write-Host "SYSTEM HEALTH CHECK: PASS" -ForegroundColor Green
}
finally {
    foreach ($Name in $EnvNames) {
        [Environment]::SetEnvironmentVariable(
            $Name,
            $PreviousEnv[$Name],
            "Process"
        )
    }

    Remove-Variable Value, Secure -ErrorAction SilentlyContinue

    Write-Host "ENVIRONMENT RESTORED"
}
