"""Run fixed, bounded cgroup fixtures only in the dedicated lab service."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path("/sys/fs/cgroup")
PROVENANCE = Path("/etc/forge-install-provenance.json")
CONTROLLERS = {"cpu", "memory", "pids"}


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="ascii")


def values(path: Path) -> dict[str, int]:
    return {
        key: int(value) for key, value in (line.split() for line in path.read_text().splitlines())
    }


def wait_empty(group: Path) -> None:
    deadline = time.monotonic() + 2
    while values(group / "cgroup.events")["populated"]:
        if time.monotonic() >= deadline:
            raise RuntimeError("Run cgroup is still populated")
        time.sleep(0.02)


@contextmanager
def leaf(base: Path, name: str, **limits):
    group = base / name
    group.mkdir()
    try:
        for key, limit in limits.items():
            control = group / key.replace("_", ".")
            write(control, limit)
            if control.read_text().strip() != limit:
                raise RuntimeError(f"Limit readback mismatch: {key}")
        yield group
    finally:
        write(group / "cgroup.kill", "1")
        wait_empty(group)
        group.rmdir()


FIXTURES = {
    # No host-supplied source: the input pipe gates only these trusted fixtures.
    "cpu": "end=time.monotonic()+1.3\nwhile time.monotonic()<end: pass",
    "memory": "buffers=[]\nfor _ in range(32): buffers.append(bytearray(2*1024*1024))",
    "pids": (
        "import threading\nthreads=[]\n"
        "try:\n for _ in range(8):\n"
        "  thread=threading.Thread(target=time.sleep,args=(0.8,)); thread.start();"
        " threads.append(thread)\n"
        "except RuntimeError: print('thread-denied',flush=True)\n"
        "for thread in threads: thread.join()"
    ),
    "descendants": (
        "import os\nif os.fork()==0:\n time.sleep(3); os._exit(0)\n"
        "print('child-started',flush=True); time.sleep(3)"
    ),
    "control": "time.sleep(2)",
}


@contextmanager
def fixture(name: str, group: Path):
    source = "import sys,time\nassert sys.stdin.read(1)=='!'\n" + FIXTURES[name]
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", source],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={},
    ) as proc:
        attached = False
        try:
            write(group / "cgroup.procs", str(proc.pid))
            attached = True
            proc.stdin.write("!")
            proc.stdin.flush()
            yield proc
        finally:
            if proc.poll() is None:
                if attached:
                    write(group / "cgroup.kill", "1")
                else:
                    proc.stdin.close()  # No fixture was released from the startup gate.
                proc.wait(timeout=2)


def campaign(base: Path) -> dict:
    output = {}
    with leaf(base, "forge-cpu", cpu_max="20000 100000") as group:
        with fixture("cpu", group) as proc:
            proc.communicate(timeout=3)
            if proc.returncode != 0:
                raise RuntimeError("CPU control fixture failed")
        cpu = values(group / "cpu.stat")
        output["cpu"] = {**cpu, "pass": cpu["nr_throttled"] > 0 and 0 < cpu["usage_usec"] < 450000}
    with leaf(
        base, "forge-memory", memory_max="33554432", memory_swap_max="0", memory_oom_group="1"
    ) as group:
        with fixture("memory", group) as proc:
            proc.communicate(timeout=3)
            events = values(group / "memory.events")
            output["memory"] = {
                **events,
                "peak_bytes": int((group / "memory.peak").read_text()),
                "pass": proc.returncode == -9 and events["oom_kill"] > 0,
            }
    with leaf(base, "forge-pids", pids_max="4") as group:
        with fixture("pids", group) as proc:
            stdout, _ = proc.communicate(timeout=3)
            events = values(group / "pids.events")
            output["pids"] = {
                **events,
                "pass": proc.returncode == 0 and events["max"] > 0 and "thread-denied" in stdout,
            }
    with leaf(base, "forge-control") as control, leaf(base, "forge-descendants") as group:
        with fixture("control", control) as other, fixture("descendants", group) as proc:
            # The fixed fixture has a 3 s fallback if the supervisor cannot reach it.
            started = proc.stdout.readline() == "child-started\n"
            count = len((group / "cgroup.procs").read_text().splitlines())
            write(group / "cgroup.kill", "1")
            proc.communicate(timeout=2)
            wait_empty(group)
            output["kill"] = {
                "members_before": count,
                "pass": started and count == 2 and proc.returncode == -9 and other.poll() is None,
            }
    output["groups_removed"] = not any(base.glob("forge-*"))
    return output


def main() -> dict:
    if (
        os.geteuid() == 0
        or subprocess.run(
            ["/usr/bin/systemd-detect-virt", "--vm", "--quiet"], timeout=2, check=False
        ).returncode
    ):
        raise RuntimeError("Requires an unprivileged user in the disposable VM")
    membership = Path("/proc/self/cgroup").read_text().strip()
    if membership != "0::/system.slice/forge-cgroup-probe.service":
        raise RuntimeError("Requires the dedicated delegated lab service")
    base = ROOT / membership[4:]
    available = set((base / "cgroup.controllers").read_text().split())
    if not CONTROLLERS <= available:
        raise RuntimeError(
            f"Controllers missing from delegated unit: {sorted(CONTROLLERS - available)}"
        )
    manager = base / "supervisor"
    if not manager.exists():
        manager.mkdir()
    write(manager / "cgroup.procs", str(os.getpid()))
    write(base / "cgroup.subtree_control", "+cpu +memory +pids")
    provenance = None
    if PROVENANCE.exists():
        provenance = json.loads(PROVENANCE.read_text())
        for path, digest in provenance["installed_sha256"].items():
            if hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"Installed fixture file differs from transfer: {path}")
    observer = Path("/usr/local/lib/forge-sandbox/forge-service-witness.py")
    loss = None
    if observer.is_file():
        sys.path.insert(0, str(observer.parent))
        loss = runpy.run_path(str(observer))["supervisor"]()
    report = {
        "kernel": os.uname().release,
        "debian_version": Path("/etc/debian_version").read_text().strip(),
        "controllers": sorted(available),
        "measurements": campaign(base),
    }
    if Path("/usr/local/lib/forge-sandbox/forge-sandbox-probe.py").is_file():
        report["sandbox"] = runpy.run_path("/usr/local/lib/forge-sandbox/forge-sandbox-probe.py")[
            "campaign"
        ]()
    if provenance is not None:
        report["provenance"] = provenance
    if loss is not None:
        report["service_loss"] = loss
    if provenance and provenance.get("link_runtime"):
        report["link"] = runpy.run_path("/usr/local/lib/forge-sandbox/forge-link-probe.py")[
            "campaign"
        ](provenance["link_runtime"])
    return report


if __name__ == "__main__":
    try:
        result = {"schema": 1, **main()}
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result = {"schema": 1, "blocked": str(exc)}
    report = json.dumps(result) + "\n"
    # Preserve evidence independently of the serial transport. Only systemd's
    # dedicated lab service supplies the state directory.
    if os.environ.get("STATE_DIRECTORY") == "/var/lib/forge-cgroup-probe":
        path = Path("/var/lib/forge-cgroup-probe")
        with (path / "latest.tmp").open("w", encoding="ascii") as stream:
            stream.write(report)
            stream.flush()
            os.fsync(stream.fileno())
        (path / "latest.tmp").replace(path / "latest.json")
    print("\nFORGE_CGROUP_REPORT " + report, end="", flush=True)
    sys.exit(1 if "blocked" in result else 0)
