import json
from types import MappingProxyType

import pytest

from genesis.forge.bridge import dispatch, reconcile
from genesis.forge.intake import Snapshot
from genesis.forge.plan import Operation, manifest
from genesis.forge.prepared import LocalApproval, Prepared
from genesis.forge.results import provider_result
from genesis.forge.sandbox import DEVELOPMENT
from genesis.memory.store import StorageError, Store

RUNTIME = "a" * 64
RUN_ID = "b" * 32
RECEIPT = {
    "status": "success",
    "cleanup": "cgroup_removed",
    "exit_code": 0,
    "stdout": "\x1b[31m[bold]local-only\n",
    "stderr": "private error",
}


@pytest.fixture
def journal(tmp_path):
    store = Store(tmp_path / "memory")
    store.initialize()
    session, _ = store.resume()
    turn = store.begin(session["id"], "synthetic", "fake", "model")
    files = {"main.py": b"pass"}
    plan = manifest(Operation.RUN, "main.py", files)
    preview = Prepared(Snapshot(plan, MappingProxyType(files)), RUNTIME, DEVELOPMENT)
    store.propose_run(RUN_ID, turn, plan, preview.digest, RUNTIME)
    return store, turn, preview


def test_restart_interrupts_unspent_local_approval(journal):
    store, _, preview = journal
    store.decide_run(RUN_ID, True)
    restarted = Store(store.directory)
    restarted.initialize()
    restarted.interrupt_runs()
    assert restarted.runs(run_id=RUN_ID)[0]["status"] == "interrupted"
    with pytest.raises(StorageError):
        restarted.launch_run(RUN_ID, preview.digest, RUNTIME)


@pytest.mark.parametrize("receipt", [{"status": "unknown"}, RECEIPT])
def test_lost_reply_is_reconciled_without_dispatch(journal, receipt):
    store, _, preview = journal

    class Client:
        runtime = RUNTIME

        def execute(self, *_args, **_kwargs):
            assert store.runs(run_id=RUN_ID)[0]["status"] == "launched"
            raise OSError("no reply")

        def receipt(self, run_id):
            assert run_id == RUN_ID
            return receipt

    client = Client()
    store.decide_run(RUN_ID, True)
    approval = LocalApproval(preview, preview.digest)
    assert dispatch(store, client, RUN_ID, preview, approval)["status"] == "uncertain"
    restarted = Store(store.directory)
    restarted.initialize()
    restarted.interrupt_runs()
    reconcile(restarted, client, RUN_ID)
    row = restarted.runs(run_id=RUN_ID)[0]
    if receipt is RECEIPT:
        assert row["status"] == "finished"
        result = json.loads(row["result"])
        assert "\x1b" not in result["stdout"]
        assert result["cpu_usec"] is None
        assert provider_result(result) == {"status": "success", "output_shared": False}
        assert provider_result(result, share=True)["untrusted_data"]["stderr"] == "private error"
    else:
        assert row["status"] == "uncertain" and row["result"] is None


def test_denial_and_mismatched_preview_cannot_launch(journal):
    store, _, preview = journal
    store.decide_run(RUN_ID, False)
    with pytest.raises(StorageError):
        store.launch_run(RUN_ID, preview.digest, RUNTIME)
    assert store.runs(run_id=RUN_ID)[0]["status"] == "denied"
    assert not store.record_run_receipt(RUN_ID, RUNTIME, RECEIPT)


def test_recovery_after_local_intent_cannot_invent_success(journal):
    store, _, preview = journal
    store.decide_run(RUN_ID, True)
    with pytest.raises(StorageError):
        store.launch_run(RUN_ID, "wrong", RUNTIME)
    store.launch_run(RUN_ID, preview.digest, RUNTIME)
    store.interrupt_runs()
    assert not store.record_run_receipt(RUN_ID, "different runtime", RECEIPT)
    assert store.record_run_receipt(RUN_ID, RUNTIME, {"status": "success", "exit_code": 0})
    row = store.runs(run_id=RUN_ID)[0]
    assert row["status"] == "uncertain" and row["result"] is None
