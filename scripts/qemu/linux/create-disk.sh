#!/usr/bin/env bash
set -euo pipefail

DISK_PATH="${1:-$HOME/Genesis/vm/genesis-dev.qcow2}"
DISK_SIZE="${2:-30G}"

command -v qemu-img >/dev/null || {
  echo "qemu-img not found. Install qemu-utils." >&2
  exit 1
}

mkdir -p "$(dirname "$DISK_PATH")"
if [[ -e "$DISK_PATH" ]]; then
  echo "Disk already exists: $DISK_PATH" >&2
  exit 1
fi

qemu-img create -f qcow2 "$DISK_PATH" "$DISK_SIZE"
echo "Created Genesis disk: $DISK_PATH"
