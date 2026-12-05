param(
    [Parameter(Mandatory=$true)][string]$DiskPath,
    [Parameter(Mandatory=$true)][string]$IsoPath,
    [int]$MemoryMB = 4096,
    [int]$Cpus = 4,
    [ValidateRange(1,65535)][int]$SshHostPort = 2222,
    [ValidateSet("whpx", "tcg")][string]$Accelerator = "whpx"
)

$ErrorActionPreference = "Stop"
$qemu = Get-Command qemu-system-x86_64 -ErrorAction SilentlyContinue
if (-not $qemu) { throw "qemu-system-x86_64 was not found in PATH." }
if (-not (Test-Path -LiteralPath $DiskPath -PathType Leaf)) { throw "Disk not found: $DiskPath" }
if (-not (Test-Path -LiteralPath $IsoPath -PathType Leaf)) { throw "ISO not found: $IsoPath" }
$DiskPath = (Resolve-Path -LiteralPath $DiskPath).Path.Replace(',', ',,')

& qemu-system-x86_64 `
  -accel $Accelerator `
  -machine q35 `
  -smp $Cpus `
  -m $MemoryMB `
  -drive "file=$DiskPath,format=qcow2" `
  -cdrom $IsoPath `
  -boot "order=c,once=d" `
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:${SshHostPort}-:22" `
  -device virtio-net-pci,netdev=net0 `
  -device virtio-vga `
  -display default

if ($LASTEXITCODE -ne 0) { throw "QEMU exited with code $LASTEXITCODE" }
