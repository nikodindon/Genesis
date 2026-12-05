#!/usr/bin/env python3
"""Create and boot a fresh offline Forge development VM (no runner qualification)."""

import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

DISK = "forge-lab.qcow2"


def create(directory: Path) -> None:
    # Never adopt an existing directory, disk, or clone as a new lab.
    directory.mkdir(mode=0o700)
    subprocess.run(["qemu-img", "create", "-f", "qcow2", str(directory / DISK), "20G"], check=True)


def plain_file(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve() != path:
        raise ValueError("Lab input must be an unlinked, regular file at its real path")
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Lab input must not be a reparse point")


def boot(directory: Path, iso: Path | None, platform: str) -> None:
    if platform not in {"linux", "win32"}:
        raise ValueError("Supported host platforms: Linux/KVM or Windows/WHPX")
    disk = directory / DISK
    plain_file(disk)
    info = json.loads(
        subprocess.check_output(["qemu-img", "info", "-f", "qcow2", "--output=json", str(disk)])
    )
    specific = info.get("format-specific", {}).get("data", {})
    if (
        info.get("format") != "qcow2"
        or "backing-filename" in info
        or "full-backing-filename" in info
        or "data-file" in specific
    ):
        raise ValueError("Lab disk must be standalone QCOW2 without backing or external data")
    accel = ["-accel", "kvm", "-cpu", "host"] if platform == "linux" else ["-accel", "whpx"]
    args = [
        "qemu-system-x86_64",
        *accel,
        "-machine",
        "q35",
        "-smp",
        "4",
        "-m",
        "4G",
        "-drive",
        f"file={str(disk).replace(',', ',,')},format=qcow2",
        "-nic",
        "none",
        "-monitor",
        "none",
        "-serial",
        "none",
        "-parallel",
        "none",
    ]
    if iso is not None:
        plain_file(iso)
        args += ["-cdrom", str(iso), "-boot", "order=c,once=d"]
    subprocess.run(args, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("create", "boot"):
        command = commands.add_parser(action)
        command.add_argument("directory", type=Path)
        if action == "boot":
            command.add_argument("--iso", type=Path)
    args = parser.parse_args()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        parser.exit(1, "Do not run the lab launcher as root.\n")
    try:
        directory = args.directory.absolute()
        if args.action == "create":
            create(directory)
        else:
            boot(directory, args.iso.absolute() if args.iso else None, sys.platform)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Forge lab unavailable: {error}\n")


if __name__ == "__main__":
    main()
