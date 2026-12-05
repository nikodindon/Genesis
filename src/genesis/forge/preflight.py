"""Read-only Linux prerequisite inventory. Never qualifies or enables Forge."""

import json
import os
import sys
from pathlib import Path

_CONTROLLERS = ("cpu", "memory", "pids")
_NAMESPACES = ("user", "mnt", "pid", "net", "ipc", "uts", "cgroup")


def _read(path: Path) -> str:
    try:
        with path.open(encoding="ascii") as stream:
            return stream.read(16_384)
    except (OSError, UnicodeError):
        return ""


def _cgroup_path(membership: str, root: Path) -> Path | None:
    entries = [line[3:] for line in membership.splitlines() if line.startswith("0::/")]
    if len(entries) != 1 or ".." in entries[0].split("/"):
        return None
    return root / entries[0].lstrip("/")


def inspect(proc: Path = Path("/proc"), cgroups: Path = Path("/sys/fs/cgroup")) -> dict:
    group = _cgroup_path(_read(proc / "self/cgroup"), cgroups)
    controllers = _read(group / "cgroup.controllers").split() if group is not None else []
    enabled = _read(group / "cgroup.subtree_control").split() if group is not None else []
    status = dict(
        line.split(":", 1) for line in _read(proc / "self/status").splitlines() if ":" in line
    )
    return {
        "schema": 1,
        "forge": "disabled",
        "qualification": "not_run",
        "linux": sys.platform.startswith("linux"),
        "unprivileged": hasattr(os, "geteuid") and os.geteuid() != 0,
        "bubblewrap_executable": os.access("/usr/bin/bwrap", os.X_OK),
        "namespaces_present": {name: (proc / "self/ns" / name).exists() for name in _NAMESPACES},
        "calling_process": {
            key: status.get(key, "").strip() or None
            for key in (
                "NoNewPrivs",
                "Seccomp",
                "CapEff",
            )
        },
        "cgroup_v2": {
            "membership_visible": group is not None and (group / "cgroup.type").is_file(),
            "controllers_available_to_current_group": {
                name: name in controllers for name in _CONTROLLERS
            },
            "subtree_controllers_enabled": {name: name in enabled for name in _CONTROLLERS},
            "group_write_access_hint": group is not None and os.access(group, os.W_OK | os.X_OK),
            "subtree_control_write_access_hint": group is not None
            and os.access(group / "cgroup.subtree_control", os.W_OK),
            "cgroup_kill_present_here": group is not None and (group / "cgroup.kill").is_file(),
        },
    }


if __name__ == "__main__":
    print(json.dumps(inspect(), indent=2, sort_keys=True))
