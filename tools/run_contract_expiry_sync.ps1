[CmdletBinding()]
param(
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = "D:\NDT_MOTEL_ENV\Scripts\python.exe"
$logDirectory = Join-Path $projectRoot "logs"
$logFile = Join-Path $logDirectory ("contract-expiry-sync-{0}.log" -f (Get-Date -Format "yyyyMMdd"))
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-LogText {
    param([string]$Text)

    if ([string]::IsNullOrEmpty($Text)) {
        return
    }
    [System.IO.File]::AppendAllText($logFile, $Text, $utf8)
    if (-not $Text.EndsWith([Environment]::NewLine)) {
        [System.IO.File]::AppendAllText($logFile, [Environment]::NewLine, $utf8)
    }
}

function Write-LogLine {
    param([string]$Text)

    [System.IO.File]::AppendAllText(
        $logFile,
        $Text + [Environment]::NewLine,
        $utf8
    )
}

try {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Configured Python interpreter was not found."
    }

    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    Write-LogLine ("[{0}] START dry_run={1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss K"), $DryRun.IsPresent)

    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $python
    $startInfo.Arguments = "manage.py dong_bo_hop_dong"
    if ($DryRun) {
        $startInfo.Arguments += " --dry-run"
    }
    $startInfo.WorkingDirectory = $projectRoot
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $startInfo.StandardOutputEncoding = $utf8
    $startInfo.StandardErrorEncoding = $utf8
    $startInfo.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"

    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $startInfo
    if (-not $process.Start()) {
        throw "Python process did not start."
    }
    $stdoutTask = $process.StandardOutput.ReadToEndAsync()
    $stderrTask = $process.StandardError.ReadToEndAsync()
    $process.WaitForExit()
    $stdout = $stdoutTask.GetAwaiter().GetResult()
    $stderr = $stderrTask.GetAwaiter().GetResult()
    $exitCode = $process.ExitCode

    Write-LogText $stdout
    Write-LogText $stderr
    Write-LogLine ("[{0}] EXIT code={1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss K"), $exitCode)
    exit $exitCode
}
catch {
    if (Test-Path -LiteralPath $logDirectory) {
        Write-LogLine (
            "[{0}] WRAPPER FAILURE type={1} message={2}" -f (
                (Get-Date -Format "yyyy-MM-dd HH:mm:ss K"),
                $_.Exception.GetType().FullName,
                $_.Exception.Message
            )
        )
    }
    exit 1
}
