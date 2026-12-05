#!/usr/bin/env bash
set -euo pipefail

DISK_PATH="${1:?Usage: run-vm.sh DISK_PATH}"
MEMORY="${MEMORY:-4G}"
CPUS="${CPUS:-4}"
SSH_PORT="${SSH_PORT:-2222}"

[[ -f "$DISK_PATH" ]] || { echo "Disk not found: $DISK_PATH" >&2; exit 1; }

ACCEL=()
if [[ -r /dev/kvm && -w /dev/kvm ]]; then
  ACCEL=(-enable-kvm -cpu host)
else
  ACCEL=(-accel tcg -cpu max)
  echo "Warning: /dev/kvm unavailable; using slower TCG emulation." >&2
fi

qemu-system-x86_64 \
  "${ACCEL[@]}" \
  -machine q35 \
  -smp "$CPUS" \
  -m "$MEMORY" \
  -drive "file=${DISK_PATH//,/,,},format=qcow2" \
  -boot order=c \
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$SSH_PORT-:22" \
  -device virtio-net-pci,netdev=net0 \
  -device virtio-vga \
  -display gtk
