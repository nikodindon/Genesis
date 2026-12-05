"""Trusted, fixed fixture campaign; never accepts source from the host or model."""

import os
import select
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/forge-sandbox")

from genesis.forge.plan import Operation, manifest  # noqa: E402
from genesis.forge.sandbox import (  # noqa: E402
    STAGING,
    recover_interrupted,
    require_lab,
    run,
    runtime_profile,  # noqa: E402
)

ISOLATION = b"""\
import errno, os, resource, socket
assert dict(os.environ) == {'TMPDIR': '/scratch', 'LC_ALL': 'C.UTF-8'}
assert resource.getrlimit(resource.RLIMIT_NOFILE) == (32, 32)
assert os.getpid() == 1
for path in ('/run/forge-sandbox-lab/witness.txt', '/home', '/proc', '/sys/fs/cgroup',
             '/dev', '/var/lib/forge-cgroup-probe'):
    assert not os.path.exists(path), path
for family in (socket.AF_INET, socket.AF_INET6, socket.AF_UNIX):
    try:
        socket.socket(family)
    except PermissionError as exc:
        assert exc.errno == errno.EPERM
    else:
        raise AssertionError('socket allowed')
try:
    open('/sources/main.py', 'wb')
except OSError as exc:
    assert exc.errno == errno.EROFS
else:
    raise AssertionError('source is writable')
for descriptor in range(3, 32):
    try:
        os.fstat(descriptor)
    except OSError as exc:
        assert exc.errno == errno.EBADF
    else:
        raise AssertionError('inherited descriptor')
print('isolated')
"""


def crash_case(run_case):
    base = require_lab()
    reader, writer = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(reader)

        def ready(channel, data):
            if channel == "stdout" and data == b"ready\n":
                os.write(writer, b"!")
                time.sleep(2)  # Keep the worker alive until the guardian interrupts it.

        try:
            run_case(b"import time\nprint('ready')\ntime.sleep(8)\n", observe=ready)
        finally:
            os._exit(1)
    os.close(writer)
    try:
        ready = bool(select.select([reader], [], [], 4)[0]) and os.read(reader, 1) == b"!"
        staged = len(list(STAGING.glob("job-*"))) == 1
        groups = list(base.glob("job-*"))
        active = len(groups) == 1 and bool((groups[0] / "cgroup.procs").read_text().strip())
    finally:
        os.close(reader)
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        _, status = os.waitpid(pid, 0)
        removed = recover_interrupted()
    clean = not any(base.glob("job-*")) and not any(STAGING.glob("job-*"))
    return {
        "pass": ready and staged and active and status == signal.SIGKILL and removed == 1 and clean,
        "payload_ready": ready,
        "group_active": active,
        "worker_wait_status": status,
        "groups_removed": removed,
        "clean": clean,
    }


def network_case(run_case):
    # Real local listeners, accessible to the parent with no guest NIC attached.
    with ExitStack() as stack:
        for family, address in (
            (socket.AF_INET, ("127.0.0.1", 0)),
            (socket.AF_INET6, ("::1", 0)),
            (socket.AF_UNIX, str(STAGING / "witness.sock")),
        ):
            listener = stack.enter_context(socket.socket(family))
            listener.settimeout(1)
            listener.bind(address)
            listener.listen(1)
            with socket.socket(family) as client:
                client.settimeout(1)
                client.connect(listener.getsockname())
                accepted, _ = listener.accept()
                accepted.close()
        return run_case(ISOLATION)


def campaign():
    profile = runtime_profile()

    def run_case(source, operation=Operation.RUN, *, dependencies=None, **options):
        files = {"main.py": source, **(dependencies or {})}
        return run(manifest(operation, "main.py", files), files, **options)

    witness = Path("/run/forge-sandbox-lab/witness.txt")
    witness.write_text("synthetic witness")
    results = {
        "normal": run_case(b"import sys\nprint('hello')\nprint('diagnostic', file=sys.stderr)\n"),
        "syntax": run_case(b"if :\n", Operation.CHECK),
        "exception": run_case(b"raise ValueError('synthetic exception')\n"),
        "unittest": run_case(
            b"import unittest, helper\nclass Test(unittest.TestCase):\n"
            b" def test_value(self): self.assertEqual(helper.value(), 42)\n",
            Operation.TEST,
            dependencies={"helper.py": b"def value(): return 42\n"},
        ),
        "isolation": network_case(run_case),
        "timeout": run_case(b"import time\ntime.sleep(8)\n"),
        "cancel": run_case(
            b"import time\ntime.sleep(8)\n",
            cancel=(lambda end=time.monotonic() + 0.3: time.monotonic() >= end),
        ),
        "output": run_case(b"print('x' * 20000)\n"),
        "cpu": run_case(b"import time\nend=time.monotonic()+4\nwhile time.monotonic()<end: pass\n"),
        "memory": run_case(
            b"import time\na=[]\nfor _ in range(48):\n"
            b" a.append(bytearray(2*1024*1024)); time.sleep(.015)\n"
        ),
        "scratch": run_case(
            b"import errno\ntry:\n"
            b" open('one', 'wb').write(b'x' * 786432)\n"
            b" open('two', 'wb').write(b'x' * 786432)\n"
            b"except OSError as exc: assert exc.errno == errno.ENOSPC\n"
            b"else: raise AssertionError('scratch limit missing')\n",
        ),
    }
    for name in ("stdout", "stderr"):
        # Preserve a short synthetic diagnostic only, never massive output in reports.
        results["output"][name] = results["output"][name][:40]
    expected = {
        "normal": "success",
        "syntax": "failed",
        "exception": "failed",
        "unittest": "success",
        "isolation": "success",
        "timeout": "timeout",
        "cancel": "cancelled",
        "output": "output_limit",
        "scratch": "success",
        "cpu": "cpu_limit",
        "memory": "resource_limit",
    }
    passed = (
        all(results[name]["status"] == status for name, status in expected.items())
        and results["normal"]["stdout"] == "hello\n"
        and results["normal"]["stderr"] == "diagnostic\n"
        and "SyntaxError" in results["syntax"]["stderr"]
        and "synthetic exception" in results["exception"]["stderr"]
        and results["isolation"]["stdout"] == "isolated\n"
        and witness.read_text() == "synthetic witness"
    )
    witness.unlink()
    changed = {"main.py": b"print('changed')"}
    try:
        run(manifest(Operation.RUN, "main.py", {"main.py": b"print('approved')"}), changed)
    except ValueError as exc:
        mismatch_denied = str(exc) == "Source manifest mismatch"
    else:
        mismatch_denied = False
    crash = (
        crash_case(run_case)
        if results["normal"]["status"] == "success"
        else {"pass": False, "not_run": True}
    )
    versions = subprocess.run(
        [
            "/usr/bin/dpkg-query",
            "-W",
            "-f=${Package}=${Version}\n",
            "bubblewrap",
            "libseccomp2",
            "python3.13",
            "systemd",
        ],
        capture_output=True,
        text=True,
        timeout=2,
        check=False,
    ).stdout.splitlines()
    versions.append(
        subprocess.check_output(["/usr/bin/bwrap", "--version"], text=True, timeout=2).strip()
    )
    task_probe = run_case(b"print('must-not-launch')\n", probe_one_task=True)
    task_pass = (
        task_probe["status"] == "failed"
        and task_probe["stdout"] == ""
        and bool(task_probe["pids_denials"])
        and task_probe["cleanup"] == "cgroup_removed"
    )
    profile_stable = runtime_profile() == profile
    return {
        "pass": passed and mismatch_denied and crash["pass"] and task_pass and profile_stable,
        "task_bootstrap": {"pass": task_pass, **task_probe},
        "runtime_profile": profile,
        "runtime_profile_stable": profile_stable,
        "cases": results,
        "manifest_mismatch_denied": mismatch_denied,
        "crash": crash,
        "python": sys.version.split()[0],
        "packages": versions,
    }
