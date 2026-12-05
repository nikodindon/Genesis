"""Trusted collectors: only fixed Linux paths; never use caller-supplied paths."""

import os
import platform
import re
import shutil
from pathlib import Path


def _read(path: str, limit: int) -> str:
    with open(path, encoding="utf-8", errors="replace") as stream:
        return stream.read(limit)


def system_info() -> dict:
    mem = re.search(r"^MemTotal:\s+(\d+) kB", _read("/proc/meminfo", 8192), re.M)
    cpu = re.search(r"^model name\s*:\s*(.+)", _read("/proc/cpuinfo", 8192), re.M)
    distro = platform.freedesktop_os_release()
    return {
        "os": distro.get("PRETTY_NAME"),
        "architecture": platform.machine(),
        "cpu": cpu[1][:120] if cpu else None,
        "logical_cpus": os.cpu_count(),
        "ram_bytes": int(mem[1]) * 1024 if mem else None,
    }


def disk_info() -> dict:
    usage = shutil.disk_usage("/")
    return {"scope": "root filesystem", "total_bytes": usage.total, "free_bytes": usage.free}


def network_info() -> dict:
    root = Path("/sys/class/net")
    names = sorted(p.name for p in root.iterdir())
    return {
        "interfaces": [
            {"name": name, "state": _read(str(root / name / "operstate"), 32).strip()}
            for name in names[:24]
        ],
        "truncated": len(names) > 24,
    }


def list_packages() -> dict:
    limit = 4_000_000
    corpus = _read("/var/lib/dpkg/status", limit + 1)
    stanzas = corpus.split("\n\n")
    if len(corpus) > limit:
        stanzas.pop()  # The final stanza may be cut off.
    found = []
    for stanza in stanzas:
        if re.search(r"^Status: install ok installed$", stanza, re.M):
            name = re.search(r"^Package: ([a-z0-9+.-]{1,120})$", stanza, re.M)
            if name:
                found.append(name[1])
    return {
        "backend": "dpkg",
        "packages": sorted(found)[:50],
        "truncated": len(found) > 50 or len(corpus) > limit,
    }


COLLECTORS = {fn.__name__: fn for fn in (system_info, disk_info, network_info, list_packages)}
