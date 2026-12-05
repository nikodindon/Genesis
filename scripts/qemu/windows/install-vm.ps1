param(
    [Parameter(Mandatory=$true)][string]$DiskPath,
    [Parameter(Mandatory=$true)][string]$IsoPath,
    [int]$MemoryMB = 4096,
    [int]$Cpus = 4,
    [int]$SshHostPort = 2222,
    [ValidateSet("whpx", "tcg")][string]$Accelerator = "whpx"
)

$ErrorActionPreference = "Stop"
$qemu = Get-Command qemu-system-x86_64 -ErrorAction SilentlyContinue
if (-not $qemu) { throw "qemu-system-x86_64 was not found in PATH." }
if (-not (Test-Path $DiskPath)) { throw "Disk not found: $DiskPath" }
if (-not (Test-Path $IsoPath)) { throw "ISO not found: $IsoPath" }

& qemu-system-x86_64 `
  -accel $Accelerator `
  -machine q35 `
  -cpu max `
  -smp $Cpus `
  -m $MemoryMB `
  -drive "file=$DiskPath,format=qcow2" `
  -cdrom $IsoPath `
  -boot order=d `
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:${SshHostPort}-:22" `
  -device virtio-net-pci,netdev=net0 `
  -device virtio-vga `
  -display default

if ($LASTEXITCODE -ne 0) { throw "QEMU exited with code $LASTEXITCODE" }
