import asyncio
import json
from types import MappingProxyType

import httpx
import pytest
from textual.widgets import Input

from genesis.app import GenesisApp
from genesis.forge.bridge import dispatch, reconcile
from genesis.forge.intake import Snapshot
from genesis.forge.plan import Operation, manifest
from genesis.forge.prepared import LocalApproval, Prepared
from genesis.forge.results import provider_result
from genesis.forge.sandbox import DEVELOPMENT
from genesis.memory.store import StorageError, Store
from genesis.preferences import Preferences
from genesis.providers.base import Message, Request, ToolCall, ToolExchange
from genesis.providers.chat_completions import ChatCompletions
from genesis.providers.openai_oauth import OpenAIOAuth
from genesis.providers.setup import Providers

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


@pytest.mark.parametrize("oauth", [False, True])
@pytest.mark.parametrize("share", [False, True])
def test_result_projection_serialized_by_provider_adapters(oauth, share):
    async def run():
        posts = []

        def capture(request):
            posts.append(json.loads(request.content))
            event = (
                {"type": "response.completed", "response": {"output": []}}
                if oauth
                else {"choices": [{"delta": {"content": "Done"}, "finish_reason": "stop"}]}
            )
            tail = "" if oauth else "data: [DONE]\n\n"
            return httpx.Response(200, text=f"data: {json.dumps(event)}\n\n{tail}")

        async def token():
            return "mock"

        async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as http:
            provider = (
                OpenAIOAuth(http, token) if oauth else ChatCompletions(http, "http://test/v1")
            )
            projected = provider_result(RECEIPT, share=share)
            call = ToolCall("call_a", "run_python", '{"entry":"main.py"}')
            request = Request(
                "mock",
                (Message("user", "fixture"),),
                exchanges=(ToolExchange((call,), (json.dumps(projected),)),),
                finalizing=True,
            )
            async for _ in provider.stream(request):
                pass
        (wire,) = posts
        output = wire["input"][-1]["output"] if oauth else wire["messages"][-1]["content"]
        assert json.loads(output) == projected
        text = json.dumps(wire)
        assert ("local-only" in text) == share
        assert ("private error" in text) == share
        assert "\\u001b" not in text
        if not share:
            assert projected == {"status": "success", "output_shared": False}

    asyncio.run(run())


@pytest.mark.parametrize("term", ["linux", "xterm-256color"])
@pytest.mark.parametrize("size", [(80, 25), (160, 45)])
def test_journal_output_visible_only_on_explicit_detail(journal, tmp_path, monkeypatch, term, size):
    monkeypatch.setenv("TERM", term)
    store, turn, preview = journal
    store.decide_run(RUN_ID, True)
    store.launch_run(RUN_ID, preview.digest, RUNTIME)
    store.record_run_receipt(RUN_ID, RUNTIME, RECEIPT)
    store.finish(turn, "archived old reply " * 150, "completed")

    async def run():
        app = GenesisApp(Providers({}), Preferences(tmp_path / "prefs"), store=store)

        def visible():
            return "\n".join(strip.text for strip in app.screen._compositor.render_strips())

        async with app.run_test(size=size) as pilot:

            async def until(predicate):
                async with asyncio.timeout(5):
                    while not predicate():
                        await pilot.pause(0.02)

            async def submit(command):
                app.query_one(Input).value = command
                await pilot.press("enter")

            await until(lambda: app.session and not app.operation)
            await submit("/runs")
            await until(lambda: RUN_ID in visible())
            assert "local-only" not in visible()
            await submit(f"/run {RUN_ID}")
            await until(lambda: "local-only" in visible())
            assert "[bold]local-only" in visible() and "private error" in visible()
            assert "Observer" in visible() and not app.policy.builder
            assert all("local-only" not in message.text for message in app.runtime.history)
            await submit("/exit")

    asyncio.run(run())
