#!/usr/bin/env python3
"""Install an offline disposable Debian lab and measure cgroups; never enables Forge."""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

HERE = Path(__file__).resolve().parent
DISK = "forge-lab.qcow2"
MARKER = "forge-qualification-v1"
SIGNER = "DF9B9C49EAA9298432589D76DA87E80D6294BE9B"
PREFIX = b"FORGE_CGROUP_REPORT "
PROVENANCE = "forge-install-provenance.json"
SANDBOX_ROOT = "/usr/local/lib/forge-sandbox"
INSTALLED = {
    "forge-cgroup-probe.py": "/usr/local/lib/forge-cgroup-probe.py",
    "forge-cgroup-probe.service": "/etc/systemd/system/forge-cgroup-probe.service",
    "forge-sandbox-probe.py": f"{SANDBOX_ROOT}/forge-sandbox-probe.py",
    "plan.py": f"{SANDBOX_ROOT}/genesis/forge/plan.py",
    "sandbox.py": f"{SANDBOX_ROOT}/genesis/forge/sandbox.py",
    "schema.py": f"{SANDBOX_ROOT}/genesis/tools/schema.py",
}
SERVICE_FILES = {
    "forge-service-witness.py": f"{SANDBOX_ROOT}/forge-service-witness.py",
    "forge-service-witness.service": "/etc/systemd/system/forge-service-witness.service",
    "forge-service-loss.conf": "/etc/systemd/system/forge-cgroup-probe.service.d/loss.conf",
    "intake.py": f"{SANDBOX_ROOT}/genesis/forge/intake.py",
    "prepared.py": f"{SANDBOX_ROOT}/genesis/forge/prepared.py",
    "workspace.py": f"{SANDBOX_ROOT}/genesis/tools/workspace.py",
}
LINK_FILES = {
    "forge-link-probe.py": f"{SANDBOX_ROOT}/forge-link-probe.py",
    "link.py": f"{SANDBOX_ROOT}/genesis/forge/link.py",
    "supervisor.py": f"{SANDBOX_ROOT}/genesis/forge/supervisor.py",
    "bridge.py": f"{SANDBOX_ROOT}/genesis/forge/bridge.py",
    "results.py": f"{SANDBOX_ROOT}/genesis/forge/results.py",
    "store.py": f"{SANDBOX_ROOT}/genesis/memory/store.py",
    "memory-schema.py": f"{SANDBOX_ROOT}/genesis/memory/schema.py",
    "privacy.py": f"{SANDBOX_ROOT}/genesis/memory/privacy.py",
    "presentation.py": f"{SANDBOX_ROOT}/genesis/presentation.py",
}
PACKAGES = {
    "bubblewrap_0.12.0-1~deb13u1_amd64.deb": (
        "70aca4fa8daeacb677ec00e8063eb586f08ae3d94b1f11e684370b5524c43431"
    ),
    "libseccomp2_2.6.0-2_amd64.deb": (
        "89d5138e05fb6a86b9afd8b54dc0fb4b14f4c27c05e6c5f767c2132bdf808531"
    ),
}


def source_bytes(path: Path, revision: str | None) -> bytes:
    if revision is None:
        return path.read_bytes()
    root = HERE.parents[1]
    return subprocess.check_output(
        ["git", "-C", str(root), "show", f"{revision}:{path.relative_to(root).as_posix()}"],
        timeout=10,
    )


def agent_bundle(directory: Path, revision: str) -> dict[str, bytes]:
    buffer = io.BytesIO()
    lock = source_bytes(HERE / "forge-agent-wheels.sha256", revision).decode("ascii")
    with zipfile.ZipFile(buffer, "w") as archive:
        for line in lock.splitlines():
            digest, name = line.split()
            with (directory / name).open("rb") as stream:
                body = stream.read(2 * 1024**2 + 1)
            if hashlib.sha256(body).hexdigest() != digest:
                raise ValueError(f"Agent wheel digest mismatch: {name}")
            archive.writestr(name, body)
    app = subprocess.check_output(
        [
            "git",
            "-C",
            str(HERE.parents[1]),
            "archive",
            "--format=zip",
            revision,
            "src/genesis",
            "scripts/qemu/forge-agent-probe.py",
        ],
        timeout=15,
    )
    return {
        "agent-wheels.zip": buffer.getvalue(),
        "agent-app.zip": app,
        # A printed fixture failure must still power off; SIGKILL still restarts.
        "agent-runtime.conf": b"[Service]\nRuntimeMaxSec=100s\nSuccessExitStatus=1\n",
    }


def sandbox_bundle(directory: Path, revision: str | None = None) -> tuple[dict[str, bytes], bytes]:
    files = {}
    commands = []
    for name, digest in PACKAGES.items():
        with (directory / name).open("rb") as stream:
            data = stream.read(1024 * 1024)
            if stream.read(1) or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Debian package digest mismatch: {name}")
        files[name] = data
        commands.append(f"cp /{name} /target/tmp/{name}")
    commands.append("in-target dpkg -i " + " ".join(f"/tmp/{name}" for name in PACKAGES))
    sources = {
        "forge-sandbox-probe.py": (HERE / "forge-sandbox-probe.py", "forge-sandbox-probe.py"),
    }
    for path in ("genesis/forge/plan.py", "genesis/forge/sandbox.py", "genesis/tools/schema.py"):
        sources[Path(path).name] = (HERE.parents[1] / "src" / path, path)
    for name, (source, dest) in sources.items():
        files[name] = source_bytes(source, revision)
        commands.append(f"install -D -m 0644 /{name} /target{SANDBOX_ROOT}/{dest}")
    return files, (" && " + " && ".join(commands)).encode("ascii")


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


def verify(iso: Path, keyring: Path) -> str:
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
    return actual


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


def install(
    directory: Path,
    media: Path,
    keyring: Path,
    packages: Path | None = None,
    revision: str | None = None,
    service_loss: bool = False,
    link_runtime: str | None = None,
    agent_wheels: Path | None = None,
) -> None:
    if directory.exists():
        raise ValueError("Refusing to install into an existing directory")
    if service_loss and revision is None:
        raise ValueError("The service-loss lab requires a pinned revision")
    if agent_wheels is not None and link_runtime is None:
        raise ValueError("Agent qualification requires the reviewed link runtime")
    if link_runtime is not None and (
        not service_loss or not re.fullmatch(r"[a-f0-9]{64}", link_runtime)
    ):
        raise ValueError("The link lab requires --service-loss and a reviewed runtime SHA-256")
    if revision is not None:
        if packages is None or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("--revision requires a full commit ID and --sandbox-packages")
        for path in (Path(__file__).resolve(), HERE / "forge-lab.py"):
            if source_bytes(path, revision).replace(b"\r\n", b"\n") != path.read_bytes().replace(
                b"\r\n", b"\n"
            ):
                raise ValueError(f"Host script differs from selected revision: {path.name}")
    with TemporaryDirectory(prefix="forge-install-", dir=directory.parent) as temp:
        staging = Path(temp)
        iso_digest = verify(media, keyring)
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
        preseed = source_bytes(HERE / "forge-preseed.cfg", revision)
        files, extra = sandbox_bundle(packages, revision) if packages is not None else ({}, b"")
        installed = dict(INSTALLED)
        if service_loss:
            extra_files = {**SERVICE_FILES, **(LINK_FILES if link_runtime else {})}
            installed.update(extra_files)
            for name, dest in extra_files.items():
                relative = dest.removeprefix(f"{SANDBOX_ROOT}/")
                path = (
                    HERE.parents[1] / "src" / relative
                    if relative.startswith("genesis/")
                    else HERE / name
                )
                files[name] = source_bytes(path, revision)
                extra += f" && install -D -m 0644 /{name} /target{dest}".encode("ascii")
        for name in ("forge-cgroup-probe.py", "forge-cgroup-probe.service"):
            files[name] = source_bytes(HERE / name, revision)
        if agent_wheels is not None:
            agent_files = agent_bundle(agent_wheels, revision)
            for name, body in agent_files.items():
                dest = (
                    "/etc/systemd/system/forge-cgroup-probe.service.d/agent-runtime.conf"
                    if name == "agent-runtime.conf"
                    else f"{SANDBOX_ROOT}/{name}"
                )
                installed[name] = dest
                files[name] = body
                extra += f" && install -D -m 0644 /{name} /target{dest}".encode("ascii")
        provenance = None
        if revision is not None:
            provenance = {
                "revision": revision,
                **({"link_runtime": link_runtime} if link_runtime else {}),
                "iso_sha512": iso_digest,
                "packages_sha256": PACKAGES,
                "installed_sha256": {
                    dest: hashlib.sha256(files[name]).hexdigest()
                    for name, dest in installed.items()
                },
            }
            files[PROVENANCE] = json.dumps(provenance, sort_keys=True).encode("ascii")
            extra += f" && install -m 0644 /{PROVENANCE} /target/etc/{PROVENANCE}".encode("ascii")
        files["preseed.cfg"] = preseed.replace(b"@UNUSABLE_RANDOM_HASH@", root_hash).replace(
            b"@SANDBOX_INSTALL@", extra
        )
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
        if provenance is not None:
            (directory / PROVENANCE).write_bytes(files[PROVENANCE])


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


def verify_evidence(directory: Path, result: dict, revision: str | None, profile: str | None):
    if revision is not None:
        installed = json.loads((directory / PROVENANCE).read_bytes())
        if installed.get("revision") != revision or result.get("provenance") != installed:
            raise ValueError("Host, requested and measured fixture revisions differ")
    if profile is not None:
        sandbox = result.get("sandbox", {})
        if (
            sandbox.get("runtime_profile_stable") is not True
            or sandbox.get("runtime_profile", {}).get("sha256") != profile
        ):
            raise ValueError("Measured runtime does not match the reviewed profile")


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
    media = sub.add_parser("verify-media", help="Authenticate an ISO before extracting from it")
    media.add_argument("iso", type=Path)
    media.add_argument("--keyring", type=Path, required=True)
    installer = sub.add_parser("install")
    installer.add_argument("directory", type=Path)
    installer.add_argument("iso", type=Path)
    installer.add_argument("--keyring", type=Path, required=True)
    installer.add_argument("--sandbox-packages", type=Path)
    installer.add_argument(
        "--revision", help="Pin the installed fixture bundle to a full Git commit"
    )
    installer.add_argument("--service-loss", action="store_true", help="Install the crash witness")
    installer.add_argument("--link-runtime", help="Enable the link fixture with a reviewed runtime")
    installer.add_argument("--agent-wheels", type=Path, help="Offline hash-pinned agent wheelhouse")
    probe = sub.add_parser("measure")
    probe.add_argument("directory", type=Path)
    probe.add_argument("--sandbox", action="store_true", help="Require the sandbox fixture report")
    probe.add_argument("--expect-revision", help="Require matching host and guest provenance")
    probe.add_argument("--expect-profile", help="Require the same measured runtime fingerprint")
    probe.add_argument(
        "--service-loss", action="store_true", help="Require the unit crash evidence"
    )
    probe.add_argument("--link", action="store_true", help="Require real Unix link evidence")
    probe.add_argument("--agent", action="store_true", help="Require the real TUI agent fixture")
    args = parser.parse_args()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        parser.exit(1, "Do not run the lab as root.\n")
    try:
        if args.action == "verify-media":
            verify(args.iso.absolute(), args.keyring.absolute())
            print("Debian installer signature and SHA-512 verified")
        elif args.action == "install":
            install(
                args.directory.absolute(),
                args.iso.absolute(),
                args.keyring.absolute(),
                args.sandbox_packages,
                args.revision,
                args.service_loss,
                args.link_runtime,
                args.agent_wheels,
            )
        else:
            result = measure(args.directory.absolute())
            print(json.dumps(result, indent=2, sort_keys=True))
            verify_evidence(args.directory, result, args.expect_revision, args.expect_profile)
            checks = result.get("measurements", {})
            if (
                not all(
                    checks.get(name, {}).get("pass") is True
                    for name in ("cpu", "memory", "pids", "kill")
                )
                or checks.get("groups_removed") is not True
                or (args.sandbox and result.get("sandbox", {}).get("pass") is not True)
                or (args.service_loss and result.get("service_loss", {}).get("pass") is not True)
                or (args.link and result.get("link", {}).get("pass") is not True)
                or (args.agent and result.get("link", {}).get("agent", {}).get("pass") is not True)
            ):
                sys.exit(1)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Forge qualification unavailable: {error}\n")


if __name__ == "__main__":
    main()
