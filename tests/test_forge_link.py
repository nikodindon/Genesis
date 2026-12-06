import base64
import json
import socket
from types import MappingProxyType

import pytest

from genesis.forge import link, supervisor
from genesis.forge.intake import Snapshot
from genesis.forge.plan import Operation, manifest
from genesis.forge.prepared import Prepared
from genesis.forge.sandbox import DEVELOPMENT

RUNTIME = "a" * 64


@pytest.fixture
def paths(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(supervisor, "require_lab", lambda: None)
    return tmp_path / "link.sock", tmp_path / "receipts.sqlite3"


def request():
    files = {"main.py": b"pass"}
    preview = Prepared(
        Snapshot(manifest(Operation.RUN, "main.py", files), MappingProxyType(files)),
        RUNTIME,
        DEVELOPMENT,
    )
    return {
        "op": "run",
        "id": "b" * 32,
        "runtime": RUNTIME,
        "digest": preview.digest,
        "operation": "run_python",
        "entry": "main.py",
        "sources": {"main.py": base64.b64encode(files["main.py"]).decode("ascii")},
    }


def test_packet_rejects_truncation_and_version():
    writer, reader = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with writer, reader:
        writer.send(b"x" * (link.PACKET_LIMIT + 1))
        with pytest.raises(ValueError, match="oversized"):
            link.receive(reader)
        writer.send(b'{"v":99}')
        with pytest.raises(ValueError, match="Incompatible"):
            link.receive(reader)


def test_client_refuses_exposed_socket(paths):
    endpoint, _ = paths
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(endpoint))
        endpoint.chmod(0o666)
        with pytest.raises(ValueError, match="ownership or permissions"):
            link.Client(endpoint, RUNTIME).request({"op": "status"})


def test_durable_receipt_blocks_replay_and_refuses_unconfirmed_success(paths, monkeypatch):
    command = request()
    monkeypatch.setattr(supervisor, "execute_approved", lambda *a, **k: {"status": "success"})
    service = supervisor.Supervisor(*paths, RUNTIME)
    assert service.dispatch(command, lambda: False) == {"status": "uncertain"}
    service.db.close()
    service = supervisor.Supervisor(*paths, RUNTIME)
    try:
        assert service.dispatch(command, lambda: False) == {"status": "already_consumed"}
        receipt = {"op": "receipt", "id": command["id"], "runtime": RUNTIME}
        assert service.dispatch(receipt, lambda: False) == {"status": "uncertain"}
    finally:
        service.db.close()


def test_restart_reconciles_spent_running_request_without_dispatch(paths, monkeypatch):
    command = request()

    def die(*args, **kwargs):
        raise SystemExit(9)

    monkeypatch.setattr(supervisor, "execute_approved", die)
    service = supervisor.Supervisor(*paths, RUNTIME)
    with pytest.raises(SystemExit):
        service.dispatch(command, lambda: False)
    assert json.loads(service.db.execute("SELECT result FROM receipts").fetchone()[0]) == {
        "status": "running"
    }
    service.db.close()
    service = supervisor.Supervisor(*paths, RUNTIME)
    try:
        receipt = {"op": "receipt", "id": command["id"], "runtime": RUNTIME}
        assert service.dispatch(receipt, lambda: False) == {"status": "uncertain"}
        assert service.dispatch(command, lambda: False) == {"status": "already_consumed"}
    finally:
        service.db.close()


def test_mismatched_runtime_and_sources_refused_before_execution(paths, monkeypatch):
    monkeypatch.setattr(supervisor, "execute_approved", lambda *a, **k: pytest.fail("dispatch"))
    service = supervisor.Supervisor(*paths, RUNTIME)
    try:
        command = request()
        assert service.dispatch({**command, "runtime": "0" * 64}, lambda: False) == {
            "status": "sandbox_unavailable"
        }
        with pytest.raises(ValueError, match="Approval does not match"):
            service.dispatch({**command, "sources": {"main.py": "bm90IHBhc3M="}}, lambda: False)
        assert service.db.execute("SELECT count(*) FROM receipts").fetchone() == (0,)
    finally:
        service.db.close()
