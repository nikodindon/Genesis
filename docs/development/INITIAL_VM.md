# Initial VM notes

Target guest: Debian Stable AMD64, minimal installation, QEMU.

Initial resources: 4 vCPU, 4 GiB RAM, 30 GiB QCOW2.

Windows host: QEMU + WHPX. Linux host: QEMU + KVM where available.

Use QEMU user-mode networking and forward host TCP 2222 to guest TCP 22 for initial SSH access.

Do not commit VM disk images or installer ISOs. Keep independent backups of important guest state.
