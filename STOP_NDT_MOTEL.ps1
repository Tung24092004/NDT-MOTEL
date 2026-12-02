$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

Write-Host "`n========== STOP NDT MOTEL =========="

$Processes = @(Get-CimInstance Win32_Process)

$Targets = @()

foreach ($Port in @(8000, 8765)) {

    $Listeners = @(
        Get-NetTCPConnection `
            -LocalPort $Port `
            -State Listen `
            -ErrorAction SilentlyContinue
    )

    foreach ($Listener in $Listeners) {

        $Proc = $Processes | Where-Object {
            $_.ProcessId -eq $Listener.OwningProcess
        }

        if (-not $Proc) {
            continue
        }

        $Command = [string]$Proc.CommandLine

        $Valid = $false

        if (
            $Port -eq 8000 -and
            $Command -match "manage\.py\s+runserver\s+127\.0\.0\.1:8000" -and
            $Proc.Name -eq "python.exe"
        ) {
            $Parent = $Processes | Where-Object {
                $_.ProcessId -eq $Proc.ParentProcessId
            }

            if (
                $Proc.ExecutablePath -like "$PSScriptRoot\*" -or
                $Parent.ExecutablePath -like "$PSScriptRoot\*"
            ) {
                $Valid = $true
            }
        }

        if (
            $Port -eq 8765 -and
            $Proc.Name -eq "python.exe" -and
            $Command -like "*$PSScriptRoot\tools\payos_webhook_gateway.py*"
        ) {
            $Valid = $true
        }

        if (-not $Valid) {
            throw "UNKNOWN PROCESS ON PORT $Port - NO PROCESS STOPPED"
        }

        $Targets += $Proc
    }
}

$Tunnel = @(
    $Processes | Where-Object {
        $_.Name -eq "cloudflared.exe" -and
        $_.CommandLine -match "tunnel\s+--url\s+http://127\.0\.0\.1:8765"
    }
)

foreach ($Proc in @($Tunnel) + @($Targets)) {

    $Current = Get-CimInstance Win32_Process `
        -Filter "ProcessId=$($Proc.ProcessId)" `
        -ErrorAction SilentlyContinue

    if (
        $Current -and
        $Current.CreationDate -eq $Proc.CreationDate
    ) {
        Stop-Process -Id $Proc.ProcessId -Force

        Write-Host "STOPPED: $($Proc.Name) PID=$($Proc.ProcessId)"
    }
}

Start-Sleep -Seconds 3

$Passed = $true

foreach ($Port in @(8000, 8765)) {

    $Active = Get-NetTCPConnection `
        -LocalPort $Port `
        -State Listen `
        -ErrorAction SilentlyContinue

    if ($Active) {
        Write-Host "PORT ${Port}: FAIL" -ForegroundColor Red
        $Passed = $false
    } else {
        Write-Host "PORT ${Port}: PASS - STOPPED" -ForegroundColor Green
    }
}

$RemainingTunnel = Get-CimInstance Win32_Process |
    Where-Object {
        $_.Name -eq "cloudflared.exe" -and
        $_.CommandLine -match "tunnel\s+--url\s+http://127\.0\.0\.1:8765"
    }

if ($RemainingTunnel) {
    Write-Host "CLOUDFLARE: FAIL" -ForegroundColor Red
    $Passed = $false
} else {
    Write-Host "CLOUDFLARE: PASS - STOPPED" -ForegroundColor Green
}

Write-Host "MariaDB and WSL: PRESERVED"

if (-not $Passed) {
    throw "SHUTDOWN ACCEPTANCE: FAIL"
}

Write-Host "`nSHUTDOWN ACCEPTANCE: PASS" -ForegroundColor Green
