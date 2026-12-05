"""Experimental Debian amd64 launcher, reachable only from the disposable lab unit."""

import ctypes
import errno
import hashlib
import json
import os
import platform
import selectors
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from genesis.forge.plan import Manifest, manifest

CGROUP = "/system.slice/forge-cgroup-probe.service"
PYTHON = "/usr/bin/python3.13"
STDLIB = "/usr/lib/python3.13"
BWRAP = "/usr/bin/bwrap"
LIBRARIES = tuple(
    f"/lib/x86_64-linux-gnu/{name}"
    for name in ("libc.so.6", "libm.so.6", "libz.so.1", "libexpat.so.1", "libffi.so.8")
) + ("/lib64/ld-linux-x86-64.so.2",)
OUTPUT_CAP = 8192
WALL_SECONDS = 3
CPU_BUDGET_USEC = 350_000  # sampled, not a hard per-instruction boundary
STAGING = Path("/run/forge-sandbox-lab")


@dataclass(frozen=True, slots=True)
class ResourceProfile:
    cpu_quota_usec: int
    cpu_budget_usec: int
    memory_bytes: int
    wall_seconds: int


QUALIFICATION = ResourceProfile(20_000, CPU_BUDGET_USEC, 64 * 1024**2, WALL_SECONDS)
DEVELOPMENT = ResourceProfile(50_000, 1_500_000, 96 * 1024**2, 6)


def runtime_profile() -> dict:
    """Record the trusted lab runtime; not an attestation or an activation token."""

    def digest(path):
        with Path(path).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    tree = []
    for path in sorted(Path(STDLIB).rglob("*")):
        relative = path.relative_to(STDLIB).as_posix()
        if path.is_symlink():
            tree.append((relative, "symlink", os.readlink(path)))
        elif path.is_file():
            tree.append((relative, "file", digest(path)))
        elif not path.is_dir():
            raise RuntimeError("Unexpected runtime file type")
    profile = {
        "kernel": platform.release(),
        "arch": platform.machine(),
        "stdlib": STDLIB,
        "stdlib_sha256": hashlib.sha256(json.dumps(tree).encode()).hexdigest(),
        "files_sha256": {
            path: digest(path)
            for path in (BWRAP, PYTHON, *LIBRARIES, "/lib/x86_64-linux-gnu/libseccomp.so.2")
        },
        "sandbox_sha256": digest(__file__),
    }
    return {
        **profile,
        "sha256": hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest(),
    }


# Native amd64 only. No sockets, fork/clone, mount, namespace creation, ptrace,
# ioctl, io_uring, pidfds, memfd, executable permission changes or signal sending.
SYSCALLS = """
read write readv writev close fstat newfstatat statx lseek pread64 getdents64
openat access faccessat faccessat2 readlink readlinkat getcwd
mmap mprotect munmap mremap brk madvise arch_prctl set_tid_address
set_robust_list rseq futex sched_getaffinity getrandom
rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack restart_syscall
clock_gettime clock_getres clock_nanosleep nanosleep gettimeofday
getuid geteuid getgid getegid getgroups getpid gettid getppid uname sysinfo
fcntl dup dup2 dup3 pipe2 prlimit64 getrlimit
mkdir mkdirat unlink unlinkat rmdir rename renameat renameat2 ftruncate
execve exit exit_group
""".split()

# The gate runs trusted code before entering Bubblewrap. It cannot reach the
# Python payload until the supervisor verifies its cgroup and releases one byte.
GATE = """
import os, resource, sys
fd = int(sys.argv[1])
try:
    if os.read(fd, 1) != b'!':
        sys.exit(125)
finally:
    os.close(fd)
resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
resource.setrlimit(resource.RLIMIT_FSIZE, (1048576, 1048576))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
os.execve(sys.argv[2], sys.argv[2:], {})
"""

PAYLOAD = """
import ctypes, os, runpy, sys
prctl = ctypes.CDLL(None).prctl
if (prctl(39, 0, 0, 0, 0), prctl(21, 0, 0, 0, 0)) != (1, 2):
    sys.exit('Forge: required kernel protections missing')
# CPython startup and the launcher may add locale or working-directory variables.
os.environ.clear()
os.environ.update(TMPDIR='/scratch', LC_ALL='C.UTF-8')
operation, entry = sys.argv[1:]
sys.argv = [entry]
sys.path.append('/sources')
if operation == 'check_python':
    with open(entry, 'rb') as stream:
        compile(stream.read(), entry, 'exec')
elif operation == 'run_python':
    runpy.run_path(entry, run_name='__main__')
else:
    import unittest
    case = runpy.run_path(entry, run_name='_forge_tests')
    import types
    module = types.ModuleType('_forge_tests')
    module.__dict__.update(case)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    if not suite.countTestCases():
        sys.exit('No tests found')
    sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful())
"""


def require_lab() -> Path:
    if (
        os.geteuid() == 0
        or platform.machine() != "x86_64"
        or Path("/proc/self/cgroup").read_text().strip() != f"0::{CGROUP}/supervisor"
        or subprocess.run(
            ["/usr/bin/systemd-detect-virt", "--vm", "--quiet"], timeout=2, check=False
        ).returncode
    ):
        raise RuntimeError("Not the unprivileged Forge lab supervisor")
    status = Path("/proc/self/status").read_text().splitlines()
    if "NoNewPrivs:\t1" not in status or "CapEff:\t0000000000000000" not in status:
        raise RuntimeError("NoNewPrivs or capability requirement not met")
    return Path("/sys/fs/cgroup") / CGROUP.lstrip("/")


@contextmanager
def seccomp():
    lib = ctypes.CDLL("libseccomp.so.2")
    # libseccomp adds only the native architecture to a new context.
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]

    class ArgCompare(ctypes.Structure):
        _fields_ = [
            ("arg", ctypes.c_uint),
            ("op", ctypes.c_int),
            ("a", ctypes.c_uint64),
            ("b", ctypes.c_uint64),
        ]

    lib.seccomp_rule_add_array.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.POINTER(ArgCompare),
    ]
    ctx = lib.seccomp_init(0x00050000 | errno.EPERM)
    if not ctx:
        raise RuntimeError("Could not initialize seccomp")
    try:
        for name in SYSCALLS:
            nr = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x7FFF0000, nr, 0):
                raise RuntimeError(f"Could not allow {name}")
        # Permit only PR_GET_SECCOMP and PR_GET_NO_NEW_PRIVS, not prctl setters.
        for option in (21, 39):
            cmp = ArgCompare(0, 4, option, 0)  # SCMP_CMP_EQ
            if lib.seccomp_rule_add_array(
                ctx, 0x7FFF0000, lib.seccomp_syscall_resolve_name(b"prctl"), 1, ctypes.byref(cmp)
            ):
                raise RuntimeError("Could not authorize read-only protection checks")
        with tempfile.TemporaryFile() as output:
            if lib.seccomp_export_bpf(ctx, output.fileno()):
                raise RuntimeError("Could not export seccomp")
            output.seek(0)
            yield output.fileno()
    finally:
        lib.seccomp_release(ctx)


def command(sources: Path, filter_fd: int, approved: Manifest) -> list[str]:
    args = [
        BWRAP,
        "--unshare-all",
        "--unshare-user",
        "--unshare-cgroup",
        "--as-pid-1",
        "--disable-userns",
        "--assert-userns-disabled",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--ro-bind",
        PYTHON,
        PYTHON,
        "--ro-bind",
        STDLIB,
        STDLIB,
        "--ro-bind",
        str(sources),
        "/sources",
    ]
    for path in LIBRARIES:
        args += ["--ro-bind", path, path]
    return args + [
        "--size",
        "1048576",
        "--tmpfs",
        "/scratch",
        "--remount-ro",
        "/",
        "--setenv",
        "TMPDIR",
        "/scratch",
        "--setenv",
        "LC_ALL",
        "C.UTF-8",
        "--chdir",
        "/scratch",
        "--seccomp",
        str(filter_fd),
        "--",
        PYTHON,
        "-I",
        "-B",
        "-S",
        "-u",
        "-c",
        PAYLOAD,
        approved.operation.value,
        f"/sources/{approved.entry}",
    ]


def sample(path: Path, field: str) -> int | None:
    try:
        lines = path.read_text().splitlines()
        return next(int(value) for key, value in map(str.split, lines) if key == field)
    except (OSError, ValueError, StopIteration):
        return None


def wait_empty(group: Path) -> None:
    deadline = time.monotonic() + 2
    while sample(group / "cgroup.events", "populated") != 0:
        if time.monotonic() >= deadline:
            raise RuntimeError("Execution cgroup still populated or unverifiable")
        time.sleep(0.02)


def recover_interrupted() -> int:
    """Only the lab guardian may call this, after reaping its sole worker."""
    base = require_lab()
    groups = sorted(base.glob("job-*"))
    for group in groups:
        (group / "cgroup.kill").write_text("1")
        wait_empty(group)
        group.rmdir()
    for path in STAGING.glob("job-*"):
        shutil.rmtree(path)
    return len(groups)


def supervise(proc, cancel, deadline, group, observe, *, cpu_budget=CPU_BUDGET_USEC):
    output = {"stdout": bytearray(), "stderr": bytearray()}
    reason = None
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
        while selector.get_map() or proc.poll() is None:
            if cancel():
                reason = "cancelled"
                break
            if time.monotonic() >= deadline:
                reason = "timeout"
                break
            usage = sample(group / "cpu.stat", "usage_usec")
            if usage is None or usage >= cpu_budget:
                reason = "measurement_unavailable" if usage is None else "cpu_limit"
                break
            for key, _ in selector.select(0.03):
                data = os.read(key.fd, 4096)
                if not data:
                    selector.unregister(key.fileobj)
                    continue
                target = output[key.data]
                room = OUTPUT_CAP - len(target)
                target.extend(data[:room])
                if observe is not None:
                    observe(key.data, target)
                if len(data) > room:
                    return output, "output_limit"
    return output, reason


def run(
    approved: Manifest,
    sources: dict[str, bytes],
    *,
    cancel=lambda: False,
    observe=None,
    probe_one_task: bool = False,
    probe_ready=None,
    resources: ResourceProfile = QUALIFICATION,
    expected_runtime: str | None = None,
) -> dict:
    """The lab passes in-memory fixtures; no workspace intake or approval UI exists."""
    base = require_lab()
    sources = dict(sources)
    if manifest(approved.operation, approved.entry, sources) != approved:
        raise ValueError("Source manifest mismatch")
    if resources not in (QUALIFICATION, DEVELOPMENT) or (
        resources == DEVELOPMENT and expected_runtime is None
    ):
        raise ValueError("Resource profile unavailable")
    if expected_runtime is not None and runtime_profile()["sha256"] != expected_runtime:
        raise RuntimeError("Runtime fingerprint changed")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=STAGING, prefix="job-") as temp, seccomp() as filter_fd:
        for name, body in sources.items():
            path = Path(temp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(body)
            path.chmod(0o400)
        group = base / Path(temp).name
        group.mkdir()
        proc = None
        reader, writer = os.pipe()
        try:
            for name, limit in {
                "cpu.max": f"{resources.cpu_quota_usec} 100000",
                "memory.max": str(resources.memory_bytes),
                "memory.swap.max": "0",
                "pids.max": "1" if probe_one_task else "8",
            }.items():
                control = group / name
                control.write_text(limit)
                if control.read_text().strip() != limit:
                    raise RuntimeError(f"Could not enforce {name}")
            killer = (group / "cgroup.kill").open("w")
            with killer:
                # Exercise the kill interface while the leaf is still empty.
                killer.write("1")
                killer.flush()
            proc = subprocess.Popen(
                [
                    PYTHON,
                    "-I",
                    "-S",
                    "-c",
                    GATE,
                    str(reader),
                    *command(Path(temp), filter_fd, approved),
                ],
                pass_fds=(reader, filter_fd),
                close_fds=True,
                env={},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            (group / "cgroup.procs").write_text(str(proc.pid))
            if Path(f"/proc/{proc.pid}/cgroup").read_text().strip() != f"0::{CGROUP}/{group.name}":
                raise RuntimeError("Launcher did not enter the execution cgroup")
            os.write(writer, b"!")

            def observed(channel, data):
                if observe is not None:
                    observe(channel, data)
                if probe_ready is not None and channel == "stdout" and data == b"ready\n":
                    probe_ready(group)

            output, reason = supervise(
                proc,
                cancel,
                start + resources.wall_seconds,
                group,
                observed,
                cpu_budget=resources.cpu_budget_usec,
            )
        finally:
            os.close(reader)
            os.close(writer)
            (group / "cgroup.kill").write_text("1")
            if proc is not None:
                proc.wait(timeout=2)
                proc.stdout.close()
                proc.stderr.close()
            wait_empty(group)
            cpu = sample(group / "cpu.stat", "usage_usec")
            oom = sample(group / "memory.events", "oom_kill")
            throttled = sample(group / "cpu.stat", "nr_throttled")
            pids_denials = sample(group / "pids.events", "max")
            peak = (
                (group / "memory.peak").read_text().strip()
                if (group / "memory.peak").exists()
                else None
            )
            group.rmdir()
        return {
            **{key: bytes(value).decode("utf-8", "replace") for key, value in output.items()},
            "status": reason
            or (
                "measurement_unavailable"
                if None in (cpu, oom, peak, pids_denials)
                else "resource_limit"
                if oom
                else "cpu_limit"
                if cpu >= resources.cpu_budget_usec
                else "success"
                if proc.returncode == 0
                else "failed"
            ),
            "exit_code": proc.returncode,
            "cpu_usec": cpu,
            "cpu_throttled_periods": throttled,
            "oom_kill_events": oom,
            "pids_denials": pids_denials,
            "memory_peak_bytes": int(peak) if peak is not None else None,
            "wall_ms": round((time.monotonic() - start) * 1000),
            "truncated": reason == "output_limit",
            "cleanup": "cgroup_removed",
        }
