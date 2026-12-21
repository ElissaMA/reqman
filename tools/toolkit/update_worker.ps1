param(
    [string]$ProtocolUrl = "",
    [string]$InstallDir = "",
    [string]$ServerUrl = ""
)

$ErrorActionPreference = "Stop"
$log = Join-Path $env:TEMP "reqman_toolkit_update.log"

function Log($message) {
    $line = (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + " " + $message
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Host $line
}

$zip = $null
$stage = $null

try {
    Log "start ProtocolUrl=$ProtocolUrl InstallDir=$InstallDir ServerUrl=$ServerUrl"
    if (-not $ServerUrl) { throw "missing ServerUrl" }

    $base = $ServerUrl.TrimEnd("/")
    $zip = Join-Path $env:TEMP ("reqman_toolkit_update_" + [guid]::NewGuid().ToString("N") + ".zip")
    $stage = Join-Path $env:TEMP ("reqman_toolkit_stage_" + [guid]::NewGuid().ToString("N"))

    Log "download $base/toolkit/setup-package"
    Invoke-WebRequest -Uri "$base/toolkit/setup-package" -OutFile $zip -UseBasicParsing

    Log "extract $zip -> $stage"
    Expand-Archive -Path $zip -DestinationPath $stage -Force

    if (-not (Test-Path (Join-Path $stage "toolkit_version.txt"))) {
        throw "missing toolkit_version.txt"
    }
    if (-not (Test-Path (Join-Path $stage "main.py"))) {
        throw "missing main.py"
    }

    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    Log "robocopy $stage -> $InstallDir"

    robocopy $stage $InstallDir /E /R:2 /W:2 /NFL /NDL /NJH /NJS /XD .runtime __pycache__ /XF *.pyc update.log | Out-Null
    $code = $LASTEXITCODE
    Log "robocopy exit $code"

    if ($code -ge 8) { throw "robocopy failed with code $code" }
    Log "DONE: ReqMan toolkit updated. Close this window and re-run reference manual export."
}
catch {
    Log ("ERROR " + $_.Exception.Message)
    Write-Host ("UPDATE_FAILED: " + $_.Exception.Message)
}
finally {
    if ($zip) { Remove-Item $zip -Force -ErrorAction SilentlyContinue }
    if ($stage) { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
}
