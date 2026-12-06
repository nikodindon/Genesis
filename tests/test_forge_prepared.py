from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import MappingProxyType

import pytest

from genesis.forge import prepared, sandbox
from genesis.forge.intake import Snapshot
from genesis.forge.plan import Operation, manifest


def selection(runtime="a" * 64, resources=sandbox.QUALIFICATION):
    files = {"main.py": b"import helper\n", "helper.py": b"value = 1\n"}
    snapshot = Snapshot(manifest(Operation.RUN, "main.py", files), MappingProxyType(files))
    return prepared.Prepared(snapshot, runtime, resources)


def test_preview_is_bound_to_runtime_and_limits():
    reference = selection()
    assert selection(runtime="b" * 64).digest != reference.digest
    assert selection(resources=sandbox.DEVELOPMENT).digest != reference.digest


def test_mismatched_preview_never_calls_sandbox(monkeypatch):
    monkeypatch.setattr(prepared, "run", lambda *a, **k: pytest.fail("Unsafe dispatch"))
    request = selection()
    distinct = selection()
    assert distinct.digest == request.digest
    with pytest.raises(ValueError, match="Approval does not match"):
        prepared.LocalApproval(request, selection(resources=sandbox.DEVELOPMENT).digest)
    with pytest.raises(ValueError, match="Approval does not match"):
        prepared.execute_approved(distinct, prepared.LocalApproval(request, request.digest))


def test_exact_bytes_and_runtime_sent_to_lab(monkeypatch):
    request = selection()

    def run(plan, sources, *, expected_runtime, resources, cancel):
        assert plan == request.snapshot.manifest
        assert sources == dict(request.snapshot.sources)
        assert expected_runtime == request.runtime and resources == request.resources
        assert not cancel()
        return {"status": "fixture"}

    monkeypatch.setattr(prepared, "run", run)
    approval = prepared.LocalApproval(request, request.digest)
    assert prepared.execute_approved(request, approval) == {"status": "fixture"}
    with pytest.raises(ValueError, match="already used"):
        prepared.execute_approved(request, approval)


def test_runtime_change_refuses_before_staging(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox, "require_lab", lambda: tmp_path)
    monkeypatch.setattr(sandbox, "runtime_profile", lambda: {"sha256": "b" * 64})
    monkeypatch.setattr(sandbox, "STAGING", tmp_path)
    request = selection()
    approval = prepared.LocalApproval(request, request.digest)
    with pytest.raises(RuntimeError, match="fingerprint changed"):
        prepared.execute_approved(request, approval)
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError, match="already used"):
        prepared.execute_approved(request, approval)


def test_concurrent_dispatch_cannot_reuse_approval(monkeypatch):
    request = selection()
    approval = prepared.LocalApproval(request, request.digest)
    entered, finish = Event(), Event()

    def run(*args, **kwargs):
        entered.set()
        assert finish.wait(5)
        return {"status": "fixture"}

    monkeypatch.setattr(prepared, "run", run)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(prepared.execute_approved, request, approval)
        try:
            assert entered.wait(5)
            with pytest.raises(ValueError, match="already used"):
                prepared.execute_approved(request, approval)
        finally:
            finish.set()
        assert first.result(timeout=5) == {"status": "fixture"}
