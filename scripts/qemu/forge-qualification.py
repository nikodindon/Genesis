#!/usr/bin/env python3
"""Install an offline disposable Debian lab and measure cgroups; never enables Forge."""

import argparse
import gzip
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

HERE = Path(__file__).resolve().parent
DISK = "forge-lab.qcow2"
MARKER = "forge-qualification-v1"
SIGNER = "DF9B9C49EAA9298432589D76DA87E80D6294BE9B"
PREFIX = b"FORGE_CGROUP_REPORT "


def archive(files: dict[str, bytes]) -> bytes:
    """The small deterministic newc overlay supported by the Linux initramfs loader."""
    output = bytearray()
    for inode, (name, body) in enumerate([*files.items(), ("TRAILER!!!", b"")], 1):
        path = name.encode("ascii") + b"\x00"
        header = (inode, 0o100644, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(path), 0)
        output.extend(("070701" + "".join(f"{word:08x}" for word in header)).encode())
        output.extend(path)
        output.extend(b"\0" * (-len(output) % 4))
        output.extend(body)
        output.extend(b"\0" * (-len(output) % 4))
    return gzip.compress(output, mtime=0)


def verify(iso: Path, keyring: Path) -> None:
    if not re.fullmatch(r"debian-13\.\d+\.\d+-amd64-netinst\.iso", iso.name):
        raise ValueError("An official Debian 13 amd64 netinst ISO filename is required")
    sums = iso.parent / "SHA512SUMS"
    signature = iso.parent / "SHA512SUMS.sign"
    output = subprocess.check_output(
        ["gpgv", "--status-fd", "1", "--keyring", str(keyring), str(signature), str(sums)],
        timeout=15,
    ).decode("ascii")
    signers = [
        line.split()[2] for line in output.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")
    ]
    if signers != [SIGNER]:
        raise ValueError("Unexpected Debian media signer; review official signing key rotation")
    text = sums.read_text(encoding="ascii")
    matches = re.findall(rf"(?m)^([a-f0-9]{{128}}) [ *]{re.escape(iso.name)}$", text)
    with iso.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha512").hexdigest()
    if matches != [actual]:
        raise ValueError("Debian ISO digest mismatch")


def common(directory: Path) -> list[str]:
    if sys.platform == "linux":
        accel = "kvm"
    elif sys.platform == "win32":
        accel = "whpx"
    else:
        raise ValueError("Requires Linux/KVM or Windows/WHPX")
    disk = str(directory / DISK).replace(",", ",,")
    return [
        "qemu-system-x86_64",
        "-accel",
        accel,
        "-machine",
        "q35",
        "-smp",
        "2",
        "-m",
        "2G",
        "-nic",
        "none",
        "-monitor",
        "none",
        "-display",
        "none",
        "-parallel",
        "none",
        "-drive",
        f"file={disk},if=virtio,format=qcow2",
    ]


def install(directory: Path, media: Path, keyring: Path) -> None:
    if directory.exists():
        raise ValueError("Refusing to install into an existing directory")
    with TemporaryDirectory(prefix="forge-install-", dir=directory.parent) as temp:
        staging = Path(temp)
        verify(media, keyring)
        kernel = staging / "vmlinuz"
        initrd = staging / "initrd.gz"
        for path in (kernel, initrd):
            with path.open("xb") as stream:
                subprocess.run(
                    ["7z", "x", "-so", str(media), f"install.amd/{path.name}"],
                    stdout=stream,
                    timeout=30,
                    check=True,
                )
            if not path.stat().st_size:
                raise ValueError("Missing Debian installer member")
        # The installer requires a syntactically valid hash if there is no login
        # user. Generate a hash-shaped random value, not a known password, then
        # explicitly lock root in late_command before first boot.
        alphabet = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        digest = "".join(secrets.choice(alphabet) for _ in range(85)) + secrets.choice("./01")
        root_hash = f"$6${secrets.token_hex(8)}${digest}".encode("ascii")
        preseed = (HERE / "forge-preseed.cfg").read_bytes()
        files = {"preseed.cfg": preseed.replace(b"@UNUSABLE_RANDOM_HASH@", root_hash)}
        for name in ("forge-cgroup-probe.py", "forge-cgroup-probe.service"):
            files[name] = (HERE / name).read_bytes()
        with initrd.open("ab") as stream:
            stream.write(archive(files))
        subprocess.run(
            [sys.executable, str(HERE / "forge-lab.py"), "create", str(directory)],
            check=True,
            timeout=30,
        )
        serial = str(directory / "installer.log").replace(",", ",,")
        subprocess.run(
            common(directory)
            + [
                "-serial",
                f"file:{serial}",
                "-no-reboot",
                "-cdrom",
                str(media),
                "-kernel",
                str(kernel),
                "-initrd",
                str(initrd),
                "-append",
                "auto=true priority=critical console=ttyS0,115200 TERM=vt102",
            ],
            check=True,
            timeout=600,
        )
        (directory / MARKER).write_text("Installer exited; verify with measure.\n")


def measurement(log: Path) -> dict | None:
    if not log.is_file():
        return None
    with log.open("rb") as stream:
        if log.stat().st_size > 1_000_000:
            raise ValueError("Excessive lab serial output")
        for line in stream:
            if line.endswith(b"\n") and line.startswith(PREFIX):
                return json.loads(line[len(PREFIX) :])
    return None


def measure(directory: Path) -> dict:
    if not (directory / MARKER).is_file() or directory.resolve() != directory:
        raise ValueError("Requires its own completed installer directory")
    disk = directory / DISK
    if not disk.is_file() or disk.resolve() != disk or disk.stat().st_nlink != 1:
        raise ValueError("Invalid lab disk path")
    info = json.loads(
        subprocess.check_output(
            ["qemu-img", "info", "-f", "qcow2", "--output=json", str(disk)], timeout=15
        )
    )
    if (
        info.get("format") != "qcow2"
        or "backing-filename" in info
        or "full-backing-filename" in info
        or "data-file" in info.get("format-specific", {}).get("data", {})
    ):
        raise ValueError("Requires an independent lab disk")
    target = Path(mkdtemp(prefix="measurement-", dir=directory))
    log = target / "serial.log"
    serial = str(log).replace(",", ",,")
    console = str(target / "console.log").replace(",", ",,")
    with (target / "qmp.log").open("wb") as qmp:
        with subprocess.Popen(
            common(directory)
            + ["-serial", f"file:{console}", "-serial", f"file:{serial}", "-qmp", "stdio"],
            stdin=subprocess.PIPE,
            stdout=qmp,
        ) as vm:
            try:
                deadline = time.monotonic() + 120
                while vm.poll() is None and time.monotonic() < deadline:
                    result = measurement(log)
                    if result is not None:
                        vm.wait(timeout=20)
                        if vm.returncode != 0:
                            raise ValueError(f"Guest/QEMU shutdown failed; inspect {target}")
                        return result
                    time.sleep(0.25)
                result = measurement(log)
                if result is not None and vm.returncode == 0:
                    return result
                raise ValueError(f"No complete report from the offline guest; inspect {target}")
            finally:
                if vm.poll() is None:
                    vm.terminate()
                    try:
                        vm.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        vm.kill()
    raise AssertionError("Measurement terminated without a result")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    installer = sub.add_parser("install")
    installer.add_argument("directory", type=Path)
    installer.add_argument("iso", type=Path)
    installer.add_argument("--keyring", type=Path, required=True)
    sub.add_parser("measure").add_argument("directory", type=Path)
    args = parser.parse_args()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        parser.exit(1, "Do not run the lab as root.\n")
    try:
        directory = args.directory.absolute()
        if args.action == "install":
            install(directory, args.iso.absolute(), args.keyring.absolute())
        else:
            result = measure(directory)
            print(json.dumps(result, indent=2, sort_keys=True))
            checks = result.get("measurements", {})
            if (
                not all(
                    checks.get(name, {}).get("pass") is True
                    for name in ("cpu", "memory", "pids", "kill")
                )
                or checks.get("groups_removed") is not True
            ):
                sys.exit(1)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Forge qualification unavailable: {error}\n")


if __name__ == "__main__":
    main()
