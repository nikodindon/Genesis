"""Ledger ordering for an approved local dispatch and read-only recovery."""

from genesis.forge.link import Client
from genesis.forge.prepared import LocalApproval, Prepared
from genesis.memory.store import Store


def dispatch(
    store: Store,
    client: Client,
    run_id: str,
    preview: Prepared,
    approval: LocalApproval,
    *,
    cancel=lambda: False,
) -> dict:
    store.launch_run(run_id, preview.digest, client.runtime)
    try:
        receipt = client.execute(preview, approval, run_id, cancel=cancel)
    except (OSError, ValueError):
        receipt = {"status": "uncertain"}
    store.record_run_receipt(run_id, client.runtime, receipt)
    return store.runs(run_id=run_id)[0]


def reconcile(store: Store, client: Client, run_id: str) -> None:
    rows = store.runs(run_id=run_id)
    if not rows or rows[0]["status"] != "uncertain" or rows[0]["runtime"] != client.runtime:
        return
    try:
        receipt = client.receipt(run_id)
    except (OSError, ValueError):
        return
    store.record_run_receipt(run_id, client.runtime, receipt)
