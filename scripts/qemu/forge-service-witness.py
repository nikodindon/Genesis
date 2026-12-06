"""Independent, unprivileged observer for the disposable systemd crash lab."""

import json
import os
import re
import select
import signal
import time
from contextlib import ExitStack
from pathlib import Path

STATE = Path("/run/forge-service-witness")
UNIT = "/system.slice/forge-cgroup-probe.service"
BASE = Path("/sys/fs/cgroup") / UNIT.lstrip("/")
STAGING = Path("/run/forge-sandbox-lab")
WITNESS = "/system.slice/forge-service-witness.service"
FILLER = """
import errno, os, sys, time
if sys.stdin.read(1) != '!':
    sys.exit(1)
for _ in range(8):
    try:
        child = os.fork()
    except OSError as exc:
        if exc.errno != errno.EAGAIN:
            raise
        print('denied', flush=True)
        break
    if child == 0:
        time.sleep(8)
        os._exit(0)
time.sleep(8)
"""


def store(name, value):
    temporary = STATE / f"{name}.tmp"
    temporary.write_text(json.dumps(value))
    temporary.replace(STATE / name)


def wait(name, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            return json.loads((STATE / name).read_text())
        except FileNotFoundError:
            time.sleep(0.02)
    raise RuntimeError(f"Timed out waiting for {name}")


def member(pid):
    return Path(f"/proc/{pid}/cgroup").read_text().strip()


def witness():
    if os.geteuid() == 0 or member(os.getpid()) != f"0::{WITNESS}":
        raise RuntimeError("Wrong observer service")
    request = wait("pending", 18)
    name = request["leaf"]
    if not re.fullmatch(r"job-[a-z0-9_]{8}", name):
        raise RuntimeError("Invalid sandbox leaf")
    leaf = BASE / name
    pids = [int(value) for value in (leaf / "cgroup.procs").read_text().split()]
    main_pid = request["supervisor"]
    if not pids or request["status"] != "interrupted_pending" or pid_is_dead(main_pid):
        raise RuntimeError("No live supervisor or fixture")
    with ExitStack() as stack:
        handles = {}
        for pid, group in [(main_pid, "supervisor"), *((pid, name) for pid in pids)]:
            fd = os.pidfd_open(pid)
            stack.callback(os.close, fd)
            if member(pid) != f"0::{UNIT}/{group}":
                raise RuntimeError("Unexpected cgroup membership")
            handles[pid] = fd
        limits = {
            key: (leaf / key).read_text().strip()
            for key in ("cpu.max", "memory.max", "memory.swap.max", "pids.max")
        }
        staged = (STAGING / name / "main.py").is_file()
        if not staged:
            raise RuntimeError("Missing staged fixture")
        # Kill the unit's main supervisor, not a worker. systemd must deal with
        # everything else. The observer never sends a signal to descendants.
        signal.pidfd_send_signal(handles[main_pid], signal.SIGKILL)
        pending = set(handles.values())
        deadline = time.monotonic() + 4
        while pending and time.monotonic() < deadline:
            pending.difference_update(select.select(list(pending), [], [], 0.08)[0])
        # RestartSec leaves time to verify cleanup before the next invocation.
        while time.monotonic() < deadline and (leaf.exists() or (STAGING / name).exists()):
            time.sleep(0.02)
        cleaned = not leaf.exists() and not (STAGING / name).exists()
        return {
            "pass": not pending and cleaned and len(pids) == 8,
            "old_unit_processes": len(handles),
            "observed_leaf_processes": len(pids),
            "limits_before_sigkill": limits,
            "staged_before": staged,
            "old_pidfds_exited": not pending,
            "abandoned_leaf_and_staging_removed": cleaned,
            "outside_witness_alive": member(os.getpid()) == f"0::{WITNESS}",
        }


def pid_is_dead(pid):
    return type(pid) is not int or pid < 2 or not Path(f"/proc/{pid}").is_dir()


if __name__ == "__main__":
    try:
        store("observed", witness())
    except (OSError, RuntimeError, ValueError) as error:
        store("observed", {"pass": False, "error": str(error)})
    # Keep the independent witness alive through the service restart so its
    # private RuntimeDirectory survives and a new process can verify it.
    wait("done", 20)


def supervisor():
    # Imported only by the lab supervisor after its VM and cgroup checks.
    import subprocess
    import sys

    from genesis.forge.plan import Operation, manifest
    from genesis.forge.prepared import LocalApproval, execute_approved, prepare
    from genesis.forge.sandbox import DEVELOPMENT, run, runtime_profile, sample
    from genesis.tools.workspace import Workspace

    pending = STATE / "pending"
    if not pending.exists():

        def active(leaf):
            before = sample(leaf / "pids.events", "max")
            filler = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", FILLER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                env={},
            )
            try:
                (leaf / "cgroup.procs").write_text(str(filler.pid))
                if member(filler.pid) != f"0::{UNIT}/{leaf.name}":
                    raise RuntimeError("Filler is not in the sandbox leaf")
                filler.stdin.write(b"!")
                filler.stdin.flush()
                if not select.select([filler.stdout], [], [], 1.5)[0]:
                    raise RuntimeError("Saturation probe did not answer")
                if filler.stdout.readline() != b"denied\n":
                    raise RuntimeError("Expected a kernel task denial")
                after = sample(leaf / "pids.events", "max")
                if before is None or after is None or after <= before:
                    raise RuntimeError("No kernel task-limit event")
                store(
                    "pending",
                    {
                        "leaf": leaf.name,
                        "supervisor": os.getpid(),
                        "status": "interrupted_pending",
                        "pids_denials": after - before,
                    },
                )
                time.sleep(2)  # Observer must kill the main process before this returns.
                raise RuntimeError("Observer failed to stop the service")
            finally:
                filler.stdin.close()
                filler.stdout.close()

        files = {"main.py": b"import time\nprint('ready')\ntime.sleep(8)\n"}
        run(manifest(Operation.RUN, "main.py", files), files, probe_ready=active)
        raise RuntimeError("Interrupted execution unexpectedly returned")

    prior = wait("pending", 1)
    observation = wait("observed", 5)
    clean_start = not any(BASE.glob("job-*")) and not any(STAGING.glob("job-*"))
    if not observation["pass"] or not clean_start:
        store("done", {"pass": False})
        return {**observation, "pass": False, "clean_restart": clean_start}
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="workspace-", dir=STAGING) as directory:
        root = Path(directory)
        (root / "main.py").write_text(
            "import helper, time\nstart = time.process_time()\n"
            "while time.process_time() - start < 0.55: pass\nprint(helper.message)\n"
        )
        (root / "helper.py").write_text("message = 'fresh-after-restart'\n")
        workspace = Workspace(root, ())
        runtime = runtime_profile()["sha256"]
        selection = prepare(
            workspace,
            Operation.RUN,
            "main.py",
            ("main.py", "helper.py"),
            reviewed_runtime=runtime,
            resources=DEVELOPMENT,
        )
        # Fixed test-only local approval, after the exact preview is available.
        approved = selection.digest
        (root / "helper.py").write_text("message = 'not-approved'\n")
        fresh = execute_approved(selection, LocalApproval(selection, approved))
    result = {
        **observation,
        "new_supervisor": prior["supervisor"] != os.getpid(),
        "interrupted_status": "interrupted_not_success",
        "clean_restart": clean_start,
        "pids_denials": prior["pids_denials"],
        "new_execution": fresh,
        "development_approval_sha256": approved,
        "development_runtime_sha256": runtime,
        "development_used_frozen_dependency": fresh["stdout"] == "fresh-after-restart\n",
    }
    result["pass"] = (
        observation["pass"]
        and result["new_supervisor"]
        and clean_start
        and fresh["status"] == "success"
        and fresh["stdout"] == "fresh-after-restart\n"
    )
    store("done", result)
    return result
