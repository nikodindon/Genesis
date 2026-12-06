"""Disposable guest only: exercise the real Unix client and sandbox."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/forge-sandbox")

from genesis.forge.link import Client  # noqa: E402
from genesis.forge.plan import Operation  # noqa: E402
from genesis.forge.prepared import LocalApproval, prepare  # noqa: E402
from genesis.forge.sandbox import DEVELOPMENT, STAGING  # noqa: E402
from genesis.forge.supervisor import Supervisor  # noqa: E402
from genesis.tools.workspace import Workspace  # noqa: E402


def fixture(client, root):
    source = root / "main.py"
    source.write_text("print('Hello, Genesis Forge!')\n")
    workspace = Workspace(root, ())
    preview = prepare(
        workspace,
        Operation.RUN,
        "main.py",
        ("main.py",),
        reviewed_runtime=client.runtime,
        resources=DEVELOPMENT,
    )
    ticket = LocalApproval(preview, preview.digest)
    source.write_text("print('not approved')\n")
    first = client.new_id()
    result = client.execute(preview, ticket, first)
    assert result["status"] == "success" and result["stdout"] == "Hello, Genesis Forge!\n"
    assert client.receipt(first) == result
    duplicate = client.execute(preview, LocalApproval(preview, preview.digest), first)
    assert duplicate == {"status": "already_consumed"}
    source.write_text("import time\nprint('waiting', flush=True)\ntime.sleep(10)\n")
    slow = prepare(
        workspace,
        Operation.RUN,
        "main.py",
        ("main.py",),
        reviewed_runtime=client.runtime,
        resources=DEVELOPMENT,
    )
    second = client.new_id()
    start = time.monotonic()
    disconnected = client.execute(
        slow,
        LocalApproval(slow, slow.digest),
        second,
        cancel=lambda: time.monotonic() - start > 0.6,
    )
    assert disconnected == {"status": "uncertain", "reason": "cancel_requested"}
    cancelled = client.receipt(second)
    assert cancelled["status"] == "cancelled" and cancelled["cleanup"] == "cgroup_removed"
    assert not Client(client.path, "0" * 64).available()
    return {"hello": result, "duplicate": duplicate, "client_disconnect": cancelled}


def campaign(runtime):
    import json

    with tempfile.TemporaryDirectory(prefix="link-", dir=STAGING) as directory:
        root = Path(directory)
        supervisor = Supervisor(
            root / "forge.sock", Path("/var/lib/forge-cgroup-probe/link.sqlite3"), runtime
        )
        try:
            with tempfile.TemporaryFile() as output:
                child = subprocess.Popen(
                    [sys.executable, "-I", "-B", __file__, str(supervisor.path), runtime],
                    stdout=output,
                    env={},
                    close_fds=True,
                )
                try:
                    supervisor.serve(lambda: child.poll() is not None)
                finally:
                    if child.poll() is None:
                        child.kill()
                    child.wait(timeout=2)
                if child.returncode:
                    raise RuntimeError(f"Forge client fixture exited {child.returncode}")
                output.seek(0)
                return {"pass": True, **json.load(output)}
        finally:
            supervisor.db.close()


if __name__ == "__main__":
    import json

    endpoint = Path(sys.argv[1])
    client = Client(endpoint, sys.argv[2])
    deadline = time.monotonic() + 2
    while not client.available():
        if time.monotonic() >= deadline:
            raise RuntimeError("Pinned Forge endpoint unavailable")
        time.sleep(0.025)
    with tempfile.TemporaryDirectory(prefix="client-", dir=STAGING) as directory:
        print(json.dumps(fixture(client, Path(directory))))
