import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from genesis.forge import sandbox
from genesis.forge.plan import Operation, manifest


def test_sandbox_rejects_bad_manifest_before_staging(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox, "require_lab", lambda: tmp_path)
    approved = manifest(Operation.RUN, "main.py", {"main.py": b"pass\n"})
    with pytest.raises(ValueError, match="manifest mismatch"):
        sandbox.run(approved, {"main.py": b"print('different')\n"})
    assert not list(tmp_path.iterdir())


def test_lab_guard_precedes_launch(monkeypatch):
    monkeypatch.setattr(sandbox.os, "geteuid", lambda: 0)
    files = {"main.py": b"pass\n"}
    with pytest.raises(RuntimeError, match="lab supervisor"):
        sandbox.run(manifest(Operation.RUN, "main.py", files), files)


def test_command_requires_namespaces_staging_and_filter():
    approved = manifest(Operation.CHECK, "main.py", {"main.py": b"pass\n"})
    args = sandbox.command(Path("/private/stage"), 17, approved)
    assert args[0] == "/usr/bin/bwrap"
    assert {
        "--unshare-all",
        "--unshare-user",
        "--unshare-cgroup",
        "--disable-userns",
        "--clearenv",
        "--new-session",
        "--as-pid-1",
        "--remount-ro",
    } <= set(args)
    source = args.index("/private/stage")
    assert args[source - 1 : source + 2] == ["--ro-bind", "/private/stage", "/sources"]
    assert args[args.index("--seccomp") + 1] == "17"
    assert args[-2:] == ["check_python", "/sources/main.py"]
    assert not {"/home", "/proc", "/dev", "/sys", "--share-net"} & set(args)


def test_missing_cpu_measurement_never_becomes_zero_or_success(tmp_path):
    out, out_writer = os.pipe()
    err, err_writer = os.pipe()
    try:
        proc = SimpleNamespace(stdout=out, stderr=err, poll=lambda: None)
        output, reason = sandbox.supervise(proc, lambda: False, float("inf"), tmp_path, None)
        assert output == {"stdout": b"", "stderr": b""}
        assert reason == "measurement_unavailable"
    finally:
        for fd in (out, out_writer, err, err_writer):
            os.close(fd)
