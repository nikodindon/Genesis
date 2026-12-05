import asyncio
import json
import os
import sqlite3

import httpx
import pytest
from textual.widgets import Input

from genesis.app import GenesisApp, Picker, ToolApproval
from genesis.memory.schema import MIGRATIONS
from genesis.memory.store import ObsoleteGeneration, Store
from genesis.preferences import Preferences
from genesis.providers.base import Completed, ModelInfo, ProviderError, Request, TextDelta, ToolCall
from genesis.providers.chat_completions import ChatCompletions
from genesis.providers.openai_oauth import OpenAIOAuth
from genesis.providers.setup import ProviderEntry, Providers
from genesis.runtime import Runtime
from genesis.tools.agent import Agent, Limits, ToolResult
from genesis.tools.executor import Executor
from genesis.tools.policy import Policy
from genesis.tools.workshop import Workshop, apply_change
from genesis.tools.workspace import Workspace


class Scripted:
    def __init__(self, *batches):
        self.batches, self.requests = batches, []

    async def list_models(self):
        return [ModelInfo("test", "Test", tools=True)]

    async def stream(self, request):
        self.requests.append(request)
        index = len(request.exchanges)
        if index < len(self.batches):
            yield Completed(self.batches[index])
        else:
            yield TextDelta("Done")
            yield Completed()


class Reader(Executor):
    def __init__(self, mode="success"):
        super().__init__()
        self.calls = []
        self.mode = mode
        self.started, self.stopped = asyncio.Event(), asyncio.Event()

    async def execute(self, name, args):
        self.calls.append((name, args))
        self.started.set()
        if self.mode == "slow":
            try:
                await asyncio.Future()
            finally:
                self.stopped.set()
        if self.mode == "error":
            raise OSError("private host details")
        return {"fixture": "fictitious"}


def call(id="a", name="system_info", args="{}"):
    return ToolCall(id, name, args)


def test_multiple_calls_and_untrusted_result():
    async def run():
        provider = Scripted((call(), call("b", "disk_info")))
        executor = Reader()
        runtime = Runtime(provider)
        assert (
            await runtime.generate("test", "inventory", agent=Agent(Policy(), executor)) == "Done"
        )
        assert [name for name, _ in executor.calls] == ["system_info", "disk_info"]
        (exchange,) = provider.requests[-1].exchanges
        assert [item.id for item in exchange.calls] == ["a", "b"]
        assert json.loads(exchange.outputs[0])["untrusted_data"] == {"fixture": "fictitious"}
        assert [message.text for message in runtime.history] == ["inventory", "Done"]

    asyncio.run(run())


@pytest.mark.parametrize(
    ("tool", "status"),
    [
        (call(args="{"), "invalid"),
        (call(args='{"extra":1}'), "invalid"),
        (call(name="bogus"), "denied"),
        (call(name="run_command"), "denied"),
        (call(name="network_info"), "denied"),
        (call(name="write_file"), "denied"),
        (call(name="read_file", args='{"path":"/etc/passwd"}'), "invalid"),
        (call(name="read_file", args='{"path":"access-token.txt"}'), "invalid"),
        (call(name="read_file", args='{"path":"a.txt","path":"b.txt"}'), "invalid"),
    ],
)
def test_rejected_calls_never_execute(tool, status):
    async def run():
        executor, provider = Reader(), Scripted((tool,))
        await Runtime(provider).generate("test", "x", agent=Agent(Policy(workspace=True), executor))
        assert not executor.calls
        assert json.loads(provider.requests[-1].exchanges[0].outputs[0])["status"] == status

    asyncio.run(run())


def test_share_denial_erases_observation():
    async def run():
        executor, provider = Reader(), Scripted((call(name="network_info"),))
        stages, records = [], []

        async def confirm(stage, name, data):
            stages.append(stage)
            return stage == "read"

        async def record(item):
            records.append(item)

        await Runtime(provider).generate(
            "test", "x", agent=Agent(Policy(), executor, confirm=confirm, record=record)
        )
        assert stages == ["read", "share"] and records[0].status == "denied"
        assert "fictitious" not in repr(records) + repr(provider.requests[-1])

    asyncio.run(run())


@pytest.mark.parametrize(("mode", "status"), [("slow", "timeout"), ("error", "error")])
def test_errors_and_deadline(mode, status):
    async def run():
        executor, provider = Reader(mode), Scripted((call(),))
        await Runtime(provider).generate(
            "test", "x", agent=Agent(Policy(), executor, limits=Limits(tool_seconds=0.01))
        )
        output = provider.requests[-1].exchanges[0].outputs[0]
        assert json.loads(output)["status"] == status and "private host details" not in output

    asyncio.run(run())


@pytest.mark.parametrize(
    ("batches", "limits", "executions"),
    [
        ([(call(), call("b"))], Limits(calls=1), 0),
        ([(call(), call())], Limits(), 0),
        ([(call(),), (call("b"),)], Limits(rounds=1), 1),
    ],
)
def test_loop_limits_and_duplicate_ids(batches, limits, executions):
    async def run():
        executor = Reader()
        runtime = Runtime(Scripted(*batches))
        with pytest.raises(ProviderError):
            await runtime.generate("test", "x", agent=Agent(Policy(), executor, limits=limits))
        assert len(executor.calls) == executions and not runtime.history

    asyncio.run(run())


def test_cancel_in_flight_never_launches_next_call():
    async def run():
        executor = Reader("slow")
        provider = Scripted((call(), call("b")))
        runtime = Runtime(provider)
        task = asyncio.create_task(runtime.generate("test", "x", agent=Agent(Policy(), executor)))
        await executor.started.wait()
        runtime.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert executor.stopped.is_set() and len(executor.calls) == len(provider.requests) == 1
        assert not runtime.history

    asyncio.run(run())


def test_output_and_turn_deadline_never_dispatch_after_limit():
    class Oversized(Scripted):
        async def stream(self, request):
            yield TextDelta("x" * 1025)
            yield Completed((call(),))

    async def run():
        executor = Reader()
        with pytest.raises(ProviderError, match="output limit"):
            await Runtime(Oversized()).generate(
                "test", "x", agent=Agent(Policy(), executor, limits=Limits(output=1024))
            )
        assert not executor.calls
        provider, slow = Scripted((call(), call("b"))), Reader("slow")
        with pytest.raises(ProviderError, match="turn deadline"):
            await Runtime(provider).generate(
                "test", "x", agent=Agent(Policy(), slow, limits=Limits(seconds=1))
            )
        assert slow.stopped.is_set() and len(slow.calls) == len(provider.requests) == 1

    asyncio.run(run())


def sse(*items):
    return "".join(
        f"data: {json.dumps(item) if isinstance(item, dict) else item}\n\n" for item in items
    )


@pytest.mark.parametrize("oauth", [False, True])
@pytest.mark.parametrize("complete", [False, True])
@pytest.mark.parametrize("builder", [False, True])
def test_native_fragmented_stream_and_continuation(oauth, complete, builder):
    async def run():
        posts = []
        name = "write_file" if builder else "system_info"
        arguments = '{"path":"synthetic.py","text":"synthetic body"}' if builder else "{}"
        if oauth:
            item = {
                "type": "function_call",
                "id": "fc_1",
                "call_id": "call_a",
                "namespace": "genesis",
                "name": name,
                "status": "completed",
                "arguments": arguments,
            }
            part = {"type": "response.function_call_arguments.delta", "item_id": "fc_1"}
            first = sse(
                dict(part, delta="{"),
                dict(part, delta=arguments[1:]),
                {"type": "response.completed", "response": {"output": [item] if complete else []}},
            )
            final = sse(
                {"type": "response.output_text.delta", "delta": "Done"},
                {"type": "response.completed", "response": {"output": []}},
            )
        else:

            def chunk(frag, reason=None):
                return {
                    "choices": [
                        {"delta": {"tool_calls": [dict(frag, index=0)]}, "finish_reason": reason}
                    ]
                }

            first = sse(
                chunk(
                    {
                        "id": "call_a",
                        "type": "function",
                        "function": {"name": name, "arguments": "{"},
                    }
                ),
                chunk({"function": {"arguments": arguments[1:]}}, "tool_calls"),
                *(["[DONE]"] if complete else []),
            )
            final = sse(
                {"choices": [{"delta": {"content": "Done"}, "finish_reason": "stop"}]}, "[DONE]"
            )

        def handler(request):
            posts.append(json.loads(request.content))
            return httpx.Response(200, text=first if len(posts) == 1 else final)

        async def token():
            return "mock"

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = (
                OpenAIOAuth(client, token) if oauth else ChatCompletions(client, "http://test/v1")
            )
            executor = Reader()
            mutations = []

            async def mutate(name, args):
                mutations.append((name, args))
                return "success"

            agent = Agent(
                Policy(workspace=builder, builder=builder),
                executor,
                Limits(rounds=1),
                mutation=mutate,
            )
            generation = Runtime(provider).generate("test", "x", agent=agent)
            if not complete:
                with pytest.raises(ProviderError):
                    await generation
                assert not executor.calls
                assert not mutations
                return
            assert await generation == "Done" and len(executor.calls) == int(not builder)
            assert len(mutations) == int(builder)
            if oauth:
                sent = posts[1]["input"][-1]
                assert posts[0]["tools"][0]["type"] == "namespace" and posts[0]["store"] is False
                assert sent["type"] == "function_call_output" and sent["call_id"] == "call_a"
            else:
                sent = posts[1]["messages"][-1]
                assert sent["role"] == "tool" and sent["tool_call_id"] == "call_a"
            if builder:
                assert "tools" not in posts[1] and "synthetic" not in json.dumps(posts[1])
                outcome = json.loads(sent["output" if oauth else "content"])
                assert outcome["applied"] is True and outcome["retryable"] is False

    asyncio.run(run())


def test_workspace_isolation(tmp_path):
    async def run():
        root = tmp_path / "workspace"
        root.mkdir(mode=0o700)
        sensitive = tmp_path / "outside.txt"
        sensitive.write_text("fake credential outside workspace")
        (root / "ok.txt").write_text("hello")
        (root / "link.txt").symlink_to(sensitive)
        (root / "subdir").symlink_to(tmp_path, target_is_directory=True)
        os.link(sensitive, root / "hard.txt")
        os.mkfifo(root / "pipe.txt")
        (root / "credentials.txt").write_text("fake secret inside workspace")
        with pytest.raises(ValueError):
            Workspace(root, (root / "protected",))
        try:
            workspace = Workspace(root, (tmp_path / "protected",))
            result = await workspace.execute("list_files", ".")
        except (OSError, ValueError):
            pytest.skip("Bubblewrap unavailable or disabled on this host")
        assert result["entries"] == ["ok.txt"]
        assert (await workspace.execute("read_file", "ok.txt"))["text"] == "hello"
        for path in (
            "../outside.txt",
            str(sensitive),
            "link.txt",
            "subdir/outside.txt",
            "hard.txt",
            "pipe.txt",
            "credentials.txt",
            ".env",
        ):
            with pytest.raises(ValueError):
                await asyncio.wait_for(workspace.execute("read_file", path), 2)
        root.rename(tmp_path / "previous")
        root.mkdir(mode=0o700)
        with pytest.raises(ValueError):
            await workspace.execute("list_files", ".")

    asyncio.run(run())


def test_v3_migration_and_linked_tool_persistence(tmp_path):
    store = Store(tmp_path)
    with sqlite3.connect(store.path) as db:
        for migration in MIGRATIONS[:3]:
            for statement in migration:
                db.execute(statement)
        db.execute("PRAGMA user_version=3")
        db.execute("INSERT INTO sessions VALUES ('prior','Prior','t','t')")
        db.execute(
            "INSERT INTO turns VALUES (1,'prior','p','r','test','m','t','t','completed',?)",
            ("a" * 32,),
        )
    store.path.chmod(0o600)
    store.initialize()
    _, turns = store.resume("prior")
    assert turns[0]["reply"] == "r"
    generation = store.begin("prior", "inventory", "test", "m")
    item = ToolResult("a", "system_info", {}, "success", {"untrusted_data": {"sample": 1}}, 1)
    store.record_tool(generation, item)
    store.finish(generation, "Final", "completed")
    with pytest.raises(ObsoleteGeneration):
        store.record_tool(generation, item)
    assert store.inventory()[0]["recorded_at"]
    assert sum(row["kind"] == "first_inventory" for row in store.chronicle()) == 1
    output = json.loads(store.export("prior", "json").read_text())
    assert output["turns"][0]["tool_calls"] == []
    assert output["turns"][1]["tool_calls"][0]["result"] == item.result
    store.delete("prior")
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM tool_calls").fetchone() == (0,)


def test_unstarted_batch_member_is_cancelled_without_data(tmp_path):
    store = Store(tmp_path)
    store.initialize()
    session, _ = store.resume()
    turn = store.begin(session["id"], "fixture", "test", "m")
    store.propose_tools(turn, (ToolResult("next", "read_file", {}, "proposed", {}, 0),))
    store.finish(turn, "", "cancelled")
    (item,) = store.resume()[1][0]["tool_calls"]
    assert item["status"] == "cancelled" and item["proposed_at"]
    assert item["arguments"] == item["result"] == {}
    assert item["confirmation_ms"] is item["execution_ms"] is None


def test_tui_confirmation_cancel_and_restore_without_reexecution(tmp_path):
    async def run():
        provider, executor = Scripted((call(name="network_info"),)), Reader()
        store = Store(tmp_path / "data")

        def app_for(adapter, reader):
            return GenesisApp(
                Providers({"openai_oauth": ProviderEntry("Mock", adapter)}),
                Preferences(tmp_path / "prefs"),
                store=store,
                executor=reader,
            )

        async def until(pilot, predicate):
            async with asyncio.timeout(5):
                while not predicate():
                    await pilot.pause(0.02)

        async def send(app, pilot, value):
            app.query_one(Input).value = value
            await pilot.press("enter")

        app = app_for(provider, executor)
        async with app.run_test(size=(110, 30)) as pilot:
            await until(pilot, lambda: not app.operation)
            await send(app, pilot, "Cancel this")
            await until(pilot, lambda: isinstance(app.screen, ToolApproval))
            assert isinstance(app.screen, ToolApproval)
            await pilot.press("ctrl+c")
            await until(pilot, lambda: not app.operation)
            assert not app.operation and not executor.calls
            cancelled = store.resume()[1][-1]["tool_calls"][0]
            assert cancelled["status"] == "cancelled" and cancelled["proposed_at"]
            assert cancelled["confirmation_ms"] is not None and cancelled["execution_ms"] is None
            assert cancelled["arguments"] == cancelled["result"] == {}
            await send(app, pilot, "Observe")
            await until(pilot, lambda: isinstance(app.screen, ToolApproval))
            await pilot.press("down", "enter")
            await until(pilot, lambda: isinstance(app.screen, ToolApproval) and executor.calls)
            assert isinstance(app.screen, ToolApproval) and len(executor.calls) == 1
            await pilot.press("down", "enter")
            await until(pilot, lambda: not app.operation)
            assert not app.operation and len(app.runtime.history) == 2
        next_provider, next_executor = Scripted(), Reader()
        restored = app_for(next_provider, next_executor)
        async with restored.run_test(size=(110, 30)) as pilot:
            await until(pilot, lambda: not restored.operation)
            assert not next_provider.requests and not next_executor.calls
            await send(restored, pilot, "Follow up")
            await until(pilot, lambda: isinstance(restored.screen, Picker))
            assert isinstance(restored.screen, Picker) and not next_provider.requests
            await pilot.press("down", "enter")
            await until(pilot, lambda: next_provider.requests)
            request: Request = next_provider.requests[0]
            assert not request.exchanges and "fictitious" not in repr(request)

    asyncio.run(run())


def test_tui_builder_opt_in_and_one_shot_approval(tmp_path):
    async def run():
        root = tmp_path / "workshop"
        root.mkdir(mode=0o700)
        try:
            async with asyncio.timeout(5):
                await Workspace(root, ()).execute("list_files", ".")
        except (ValueError, OSError, TimeoutError):
            pytest.skip("Bubblewrap unavailable")
        store = Store(tmp_path / "data")
        workshop = Workshop(root, (store.directory,))
        proposed = 'print("Hello, Genesis Builder!")\n'
        provider = Scripted(
            (
                call(
                    name="write_file",
                    args=json.dumps(
                        {
                            "path": "hello_genesis.py",
                            "text": proposed,
                        }
                    ),
                ),
            )
        )
        app = GenesisApp(
            Providers({"openai_oauth": ProviderEntry("Mock", provider)}),
            Preferences(tmp_path / "prefs"),
            store=store,
            workshop=workshop,
            ascii_console=True,
        )

        async def submit(pilot, command):
            app.query_one(Input).value = command
            await pilot.press("enter")

        async def until(pilot, predicate):
            async with asyncio.timeout(6):
                while not predicate():
                    await pilot.pause(0.02)

        target = root / "hello_genesis.py"
        async with app.run_test(size=(80, 25)) as pilot:
            await until(pilot, lambda: not app.operation)
            assert not app.policy.builder
            await submit(pilot, "/builder on")
            await until(pilot, lambda: isinstance(app.screen, Picker))
            assert isinstance(app.screen, Picker) and not app.policy.builder
            await pilot.press("enter")  # Keep Observer is the default.
            assert not app.policy.builder
            await submit(pilot, "/builder on")
            await until(pilot, lambda: isinstance(app.screen, Picker))
            await pilot.press("down", "enter")
            await until(pilot, lambda: app.policy.builder and not app.operation)
            assert app.policy.builder
            await submit(pilot, "Create the example.")
            await until(pilot, lambda: isinstance(app.screen, ToolApproval))
            assert isinstance(app.screen, ToolApproval) and proposed in app.screen.title_text
            assert not target.exists()
            await pilot.press("down", "enter")
            await until(pilot, lambda: not app.operation)
            assert not app.operation and target.read_text() == proposed
            exchange = provider.requests[-1].exchanges[0]
            assert json.loads(exchange.outputs[0])["applied"] is True
            assert json.loads(exchange.calls[0].arguments) == {}
            await submit(pilot, "/builder off")
            assert not app.policy.builder and app.executor.workspace is None
        assert store.workshop_changes(workshop.key)[0]["status"] == "success"
        restarted = GenesisApp(
            Providers({"openai_oauth": ProviderEntry("Mock", Scripted())}),
            Preferences(tmp_path / "prefs"),
            store=Store(store.directory),
            workshop=workshop,
        )
        identity = target.stat()
        async with restarted.run_test(size=(80, 25)) as pilot:
            await pilot.pause()
            assert not restarted.policy.builder
            assert target.stat().st_ino == identity.st_ino
            assert len(store.workshop_changes(workshop.key)) == 1

    asyncio.run(run())


@pytest.mark.parametrize("approve", [True, False])
def test_workshop_repeated_batch_has_one_decision_and_finalizes(tmp_path, approve):
    async def run():
        root = tmp_path / "workshop"
        root.mkdir(mode=0o700)
        try:
            async with asyncio.timeout(5):
                await Workspace(root, ()).execute("list_files", ".")
        except (ValueError, OSError, TimeoutError):
            pytest.skip("Bubblewrap unavailable")
        store = Store(tmp_path / "data")
        store.initialize()
        workshop = Workshop(root, (store.directory,))
        session, _ = store.resume()
        turn = store.begin(session["id"], "fixture", "mock", "test")
        seen = []
        items = []
        args = '{"path":"synthetic.py","text":"fixture"}'
        provider = Scripted(
            (call("a", "write_file", args), call("b", "write_file", args)),
            (call("c", "write_file", args),),
        )

        async def confirm(*_):
            seen.append(True)
            return approve

        async def mutate(name, args):
            plan = await workshop.prepare(name, **args)
            return await apply_change(workshop, store, plan, confirm, turn=turn)

        async def record(item):
            items.append(item)
            store.record_tool(turn, item)

        async def propose(batch):
            store.propose_tools(turn, batch)

        agent = Agent(
            Policy(workspace=True, builder=True),
            Executor(),
            record=record,
            propose=propose,
            mutation=mutate,
        )
        assert await Runtime(provider).generate("test", "x", agent=agent) == "Done"
        status = "success" if approve else "denied"
        assert seen == [True] and [item.status for item in items] == [
            status,
            "duplicate",
            "duplicate",
        ]
        assert len(provider.requests) == 3
        final = provider.requests[-1]
        assert final.finalizing and not final.tools
        assert json.loads(final.exchanges[-1].outputs[0])["prior_status"] == status
        assert [row["status"] for row in store.workshop_changes(workshop.key)] == [status]
        assert (root / "synthetic.py").exists() is approve
        store.finish(turn, "Done", "completed")
        persisted = store.resume()[1][-1]["tool_calls"]
        assert [item["status"] for item in persisted] == [status, "duplicate", "duplicate"]

    asyncio.run(run())
