param(
    [string]$DiskPath = (Join-Path $HOME "Genesis\vm\genesis-dev.qcow2"),
    [string]$Size = "30G"
)

$ErrorActionPreference = "Stop"
$qemuImg = Get-Command qemu-img -ErrorAction SilentlyContinue
if (-not $qemuImg) {
    throw "qemu-img was not found. Install QEMU and add its directory to PATH."
}

$DiskPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DiskPath)
$parent = Split-Path -Parent $DiskPath
New-Item -ItemType Directory -Force -Path $parent | Out-Null

if (Test-Path $DiskPath) {
    throw "Disk already exists: $DiskPath"
}

& $qemuImg create -f qcow2 $DiskPath $Size
if ($LASTEXITCODE -ne 0) { throw "qemu-img failed." }
Write-Host "Created Genesis disk: $DiskPath"
