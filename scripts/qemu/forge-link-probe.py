"""Disposable guest only: exercise the real Unix client and sandbox."""

import io
import json
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/forge-sandbox")

from genesis.forge.bridge import dispatch, reconcile  # noqa: E402
from genesis.forge.link import Client  # noqa: E402
from genesis.forge.plan import Operation  # noqa: E402
from genesis.forge.prepared import LocalApproval, prepare  # noqa: E402
from genesis.forge.results import provider_result  # noqa: E402
from genesis.forge.sandbox import DEVELOPMENT, STAGING  # noqa: E402
from genesis.forge.supervisor import Supervisor  # noqa: E402
from genesis.memory.store import Store  # noqa: E402
from genesis.tools.workspace import Workspace  # noqa: E402


def fixture(client, root):
    memory = Store(root / "memory")
    memory.initialize()
    session, _ = memory.resume()
    turn = memory.begin(session["id"], "synthetic lab fixture", "test", "fixed")
    project = root / "workspace"
    project.mkdir(mode=0o700)
    source = project / "main.py"
    source.write_text("print('Hello, Genesis Forge!')\n")
    workspace = Workspace(project, (memory.directory,))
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
    memory.propose_run(first, turn, preview.snapshot.manifest, preview.digest, client.runtime)
    memory.decide_run(first, True)
    row = dispatch(memory, client, first, preview, ticket)
    result = json.loads(row["result"])
    assert result["status"] == "success" and result["stdout"] == "Hello, Genesis Forge!\n"
    assert client.receipt(first)["stdout"] == result["stdout"]
    assert provider_result(result) == {"status": "success", "output_shared": False}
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
    recovered = correction(client, memory, turn, workspace)
    return {
        "hello": result,
        "duplicate": duplicate,
        "client_disconnect": cancelled,
        "journal_hello_status": row["status"],
        "correction_fixture": recovered,
    }


def correction(client, memory, turn, workspace):
    module = workspace.path / "value.py"
    module.write_text("def answer():\n    return 40\n")
    (workspace.path / "test_value.py").write_text(
        "import unittest\nfrom value import answer\n"
        "class TestAnswer(unittest.TestCase):\n"
        "    def test_answer(self):\n        self.assertEqual(answer(), 42)\n"
    )

    def proposed():
        preview = prepare(
            workspace,
            Operation.TEST,
            "test_value.py",
            ("value.py", "test_value.py"),
            reviewed_runtime=client.runtime,
            resources=DEVELOPMENT,
        )
        run_id = client.new_id()
        memory.propose_run(run_id, turn, preview.snapshot.manifest, preview.digest, client.runtime)
        memory.decide_run(run_id, True)
        return preview, run_id

    preview, before = proposed()
    failed = json.loads(
        dispatch(memory, client, before, preview, LocalApproval(preview, preview.digest))["result"]
    )
    assert failed["status"] == "failed" and "40 != 42" in failed["stderr"]
    module.write_text("def answer():\n    return 42\n")
    corrected, after = proposed()
    assert preview.digest != corrected.digest
    memory.launch_run(after, corrected.digest, client.runtime)
    result = client.execute(corrected, LocalApproval(corrected, corrected.digest), after)
    assert result["status"] == "success"
    # Drop delivery at the local journal boundary; recovery must only ask for the receipt.
    restarted = Store(memory.directory)
    restarted.initialize()
    restarted.interrupt_runs()
    assert restarted.runs(run_id=after)[0]["status"] == "uncertain"
    reconcile(restarted, client, after)
    recovered = restarted.runs(run_id=after)[0]
    restored = json.loads(recovered["result"])
    assert recovered["status"] == "finished" and "OK" in restored["stderr"]
    assert client.execute(corrected, LocalApproval(corrected, corrected.digest), after) == {
        "status": "already_consumed"
    }
    return {
        "initial": failed,
        "reconciled": restored,
        "replay_denied": True,
        "journal_entries": len(restarted.runs()),
    }


def campaign(runtime):
    with tempfile.TemporaryDirectory(prefix="link-", dir=STAGING) as directory:
        root = Path(directory)
        supervisor = Supervisor(
            root / "forge.sock", Path("/var/lib/forge-cgroup-probe/link.sqlite3"), runtime
        )
        try:
            with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
                child = subprocess.Popen(
                    [sys.executable, "-I", "-B", __file__, str(supervisor.path), runtime],
                    stdout=output,
                    stderr=errors,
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
                    errors.seek(max(0, errors.tell() - 3000))
                    diagnostic = errors.read(3000).decode("utf-8", "replace")
                    raise RuntimeError(
                        f"Forge client fixture exited {child.returncode}: {diagnostic}"
                    )
                output.seek(0)
                return {"pass": True, **json.load(output)}
        finally:
            supervisor.db.close()


if __name__ == "__main__":
    endpoint = Path(sys.argv[1])
    client = Client(endpoint, sys.argv[2])
    deadline = time.monotonic() + 2
    while not client.available():
        if time.monotonic() >= deadline:
            raise RuntimeError("Pinned Forge endpoint unavailable")
        time.sleep(0.025)
    with tempfile.TemporaryDirectory(prefix="client-", dir=STAGING) as directory:
        root = Path(directory)
        result = fixture(client, root)
        app_zip = Path(__file__).with_name("agent-app.zip")
        if app_zip.is_file():
            app = root / "agent"
            with zipfile.ZipFile(app_zip) as archive:
                archive.extractall(app)
            deps = app / "dependencies"
            with zipfile.ZipFile(app_zip.with_name("agent-wheels.zip")) as wheelhouse:
                for name in wheelhouse.namelist():
                    with zipfile.ZipFile(io.BytesIO(wheelhouse.read(name))) as wheel:
                        wheel.extractall(deps)
            script = app / "scripts/qemu/forge-agent-probe.py"
            main = (
                "import json,runpy,sys; from pathlib import Path; "
                "sys.path[:0]=sys.argv[1:3]; from genesis.forge.link import Client; "
                "probe=runpy.run_path(sys.argv[3]); "
                "print(json.dumps(probe['campaign'](Client(Path(sys.argv[4]),sys.argv[5]),"
                "Path(sys.argv[6]))))"
            )
            result["agent"] = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-c",
                        main,
                        str(app / "src"),
                        str(deps),
                        str(script),
                        str(endpoint),
                        client.runtime,
                        str(app),
                    ],
                    env={},
                    timeout=70,
                )
            )
        print(json.dumps(result))
