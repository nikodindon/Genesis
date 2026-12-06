"""Exercise the actual Genesis TUI and both serializers against offline fake SSE."""

import asyncio
import json
import os
from pathlib import Path

import httpx
from textual.widgets import Input, OptionList, Static

from genesis.app import GenesisApp, Picker
from genesis.forge.link import Client
from genesis.memory.store import Store
from genesis.preferences import Preferences
from genesis.providers.chat_completions import ChatCompletions
from genesis.providers.openai_oauth import OpenAIOAuth
from genesis.providers.setup import ProviderEntry, Providers
from genesis.tools.workshop import Workshop


def event_stream(oauth, calls, serial):
    records = []
    if oauth:
        if not calls:
            records.append({"type": "response.output_text.delta", "delta": "Fixture complete."})
        output = [
            {
                "type": "function_call",
                "id": f"item{serial}_{i}",
                "call_id": f"call{serial}_{i}",
                "namespace": "genesis",
                "name": name,
                "status": "completed",
                "arguments": json.dumps(args),
            }
            for i, (name, args) in enumerate(calls)
        ]
        records.append({"type": "response.completed", "response": {"output": output}})
    else:
        fragments = [
            {
                "index": i,
                "id": f"call{serial}_{i}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            for i, (name, args) in enumerate(calls)
        ]
        delta = {"tool_calls": fragments} if calls else {"content": "Fixture complete."}
        records += [
            {"choices": [{"delta": delta, "finish_reason": "tool_calls" if calls else "stop"}]},
            "[DONE]",
        ]
    return "".join(
        f"data: {json.dumps(item) if isinstance(item, dict) else item}\n\n" for item in records
    )


def outcomes(body, oauth):
    if oauth:
        return [
            json.loads(item["output"])
            for item in body["input"]
            if item.get("type") == "function_call_output"
        ]
    return [json.loads(item["content"]) for item in body["messages"] if item.get("role") == "tool"]


def write(path, text):
    return "write_file", {"path": path, "text": text}


def python(name, path, *deps):
    return name, {"path": path, "dependencies": list(deps)}


async def scenario(
    client, root, *, oauth, size, term, share, deny=False, correction=False, cancel_run=False
):
    os.environ["TERM"] = term
    root.mkdir(mode=0o700)
    work = root / "work"
    work.mkdir(mode=0o700)
    store = Store(root / "memory")
    prefs = Preferences(root / "prefs")
    workshop = Workshop(work, (store.directory,))
    if correction:
        test = (
            "import unittest\nfrom value import answer\n"
            "class Check(unittest.TestCase):\n"
            " def test_answer(self): self.assertEqual(answer(),42)\n"
        )
        rounds = [
            [write("value.py", "def answer(): return 40\n"), write("test_value.py", test)],
            [python("run_tests", "test_value.py", "value.py")],
            [("edit_file", {"path": "value.py", "text": "def answer(): return 42\n"})],
            [],
            [python("run_tests", "test_value.py", "value.py")],
            [],
        ]
    else:
        body = (
            "import time\nprint('private cancellation fixture', flush=True)\ntime.sleep(10)\n"
            if cancel_run
            else "print('Hello, Genesis Forge!')\n"
        )
        rounds = [
            [write("hello_forge.py", body)],
            [python("run_python", "hello_forge.py")],
        ]
        if not cancel_run:
            rounds.append([])
    private = not share and not deny and not cancel_run
    expected_posts = len(rounds)
    if private:
        rounds.append([])
    wire = []

    def handle(request):
        body = json.loads(request.content)
        wire.append(body)
        assert len(wire) <= len(rounds)
        return httpx.Response(200, text=event_stream(oauth, rounds[len(wire) - 1], len(wire)))

    async def token():
        return "mock-only"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        adapter = OpenAIOAuth(http, token) if oauth else ChatCompletions(http, "http://mock/v1")
        # Discovery is a fixed fixture; inference still uses the real adapter's HTTP serializer.
        from genesis.providers.base import ModelInfo

        async def models():
            return [ModelInfo("mock", "Fixture", tools=True)]

        adapter.list_models = models
        providers = Providers({"openai_oauth": ProviderEntry("Mock", adapter)})
        app = GenesisApp(providers, prefs, store=store, workshop=workshop, forge_client=client)
        prompts = []
        cancelled_receipt = None

        def visible():
            return "\n".join(s.text for s in app.screen._compositor.render_strips())

        async with app.run_test(size=size) as pilot:

            async def submit(command):
                app.query_one(Input).value = command
                await pilot.press("enter")

            async def until(predicate):
                async with asyncio.timeout(7):
                    while not predicate():
                        await pilot.pause(0.015)

            await until(lambda: app.model is not None and not app.operation)
            await submit("/builder on")
            await until(lambda: isinstance(app.screen, Picker))
            await pilot.press("down", "enter")
            await until(lambda: app.policy.builder and not app.operation)
            if deny and isinstance(client, Client):
                app.forge_client = Client(client.path, "0" * 64)
                await submit("/forge on")
                await until(lambda: not app.operation)
                assert not app.policy.forge
                app.forge_client = client
            await submit("/forge on")
            await until(lambda: app.policy.forge and not app.operation)
            assert "CONVERSATION | Forge" in visible()

            async def turn(number, target):
                cancelled = False
                await submit(f"Synthetic fixture turn {number}")
                async with asyncio.timeout(13):
                    while app.operation or len(wire) < target or isinstance(app.screen, Picker):
                        screen = app.screen
                        if isinstance(screen, Picker) and screen.query(OptionList):
                            title = screen.title_text.splitlines()[0]
                            await pilot.pause(0.025)
                            assert title.split(" (")[0] in visible(), title
                            allowed = True
                            if title in {"FORGE EXECUTION APPROVAL", "FORGE OUTPUT SHARING"}:
                                assert screen.query_one(OptionList).highlighted == 0
                                prompts.append(title)
                                allowed = not deny if title == "FORGE EXECUTION APPROVAL" else share
                            await pilot.press(*(["down", "enter"] if allowed else ["enter"]))
                        if (
                            cancel_run
                            and not cancelled
                            and any(row["status"] == "launched" for row in store.runs())
                        ):
                            await pilot.pause(0.65)
                            await pilot.press("ctrl+c")
                            cancelled = True
                        await pilot.pause(0.01)
                if cancel_run:
                    assert cancelled and not app.runtime.history
                else:
                    assert app.runtime.history[-1].text == "Fixture complete."

            await turn(1, 4 if correction else 2 if cancel_run else 3)
            if correction:
                await turn(2, 6)
            await submit("/runs")
            await until(lambda: not app.operation and "FORGE RUN JOURNAL" in visible())
            rows = store.runs()
            count = 2 if correction else 1
            assert len(rows) == count
            await submit(f"/run {rows[0]['id']}")
            await until(
                lambda: (
                    not app.operation
                    and any(
                        "Manifest:" in row.renderable.plain
                        for row in app.query("#messages Static").results(Static)
                    )
                )
            )
            for _ in range(6):
                if "Manifest:" in visible():
                    break
                await pilot.press("pageup")
                await pilot.pause(0.05)
            assert "Manifest:" in visible(), visible()
            await pilot.press("ctrl+end")
            if cancel_run:
                cancelled_receipt = json.loads(store.runs(run_id=rows[0]["id"])[0]["result"])
                assert cancelled_receipt["status"] == "cancelled"
                assert cancelled_receipt["stdout"] == "private cancellation fixture\n"
                assert cancelled_receipt["cleanup"] == "cgroup_removed"
            await submit("/forge off")
            await until(lambda: not app.policy.forge and app.policy.builder)
            await submit("/exit")

        restored = GenesisApp(
            providers, prefs, store=Store(store.directory), workshop=workshop, forge_client=client
        )
        async with restored.run_test(size=size) as pilot:
            async with asyncio.timeout(5):
                while restored.operation or restored.model is None:
                    await pilot.pause(0.02)
            assert not restored.policy.forge and not restored.policy.builder
            assert len(restored.store.runs()) == count and len(wire) == expected_posts
            if private:
                restored.query_one(Input).value = "Continue this synthetic conversation."
                await pilot.press("enter")
                async with asyncio.timeout(5):
                    while not isinstance(restored.screen, Picker):
                        await pilot.pause(0.02)
                    await pilot.press("down", "enter")
                    while len(wire) != len(rounds) or restored.operation:
                        await pilot.pause(0.02)
                assert "Hello, Genesis Forge!" not in json.dumps(wire)
                assert len(restored.store.runs()) == count

    results = [item for post in wire for item in outcomes(post, oauth)]
    executions = [
        item
        for item in results
        if "output_shared" in item or "cleanup" in item.get("untrusted_data", {})
    ]
    assert prompts.count("FORGE EXECUTION APPROVAL") == count
    assert prompts.count("FORGE OUTPUT SHARING") == (0 if deny or cancel_run else count)
    if correction:
        assert any("40 != 42" in item["untrusted_data"]["stderr"] for item in executions)
        assert executions[-1]["status"] == "success"
        assert (work / "value.py").read_text() == "def answer(): return 42\n"
    elif cancel_run:
        assert not executions and "private cancellation fixture" not in json.dumps(wire)
    elif deny:
        assert rows[0]["status"] == "denied" and not executions
    else:
        assert rows[0]["status"] == "finished"
        assert ("Hello, Genesis Forge!" in json.dumps(executions)) == share
        if not share:
            assert executions[-1] == {
                "status": "success",
                "output_shared": False,
                "retryable": False,
            }
    return {
        "pass": True,
        "term": term,
        "size": size,
        "journal_entries": len(rows),
        "approvals": prompts,
        "execution_outputs": executions,
        "posts": len(wire),
        "http_bodies": wire,
        **({"cancelled_receipt": cancelled_receipt} if cancelled_receipt else {}),
    }


def campaign(client, root: Path):
    async def run():
        result = {}
        for label, oauth, term, size, share, options in (
            ("responses_hello", True, "linux", (80, 25), True, {}),
            ("chat_hello", False, "xterm-256color", (160, 45), True, {}),
            ("chat_private", False, "linux", (160, 45), False, {}),
            ("responses_denial", True, "xterm-256color", (80, 25), False, {"deny": True}),
            ("chat_correction", False, "linux", (80, 25), True, {"correction": True}),
            ("chat_cancellation", False, "xterm-256color", (80, 25), False, {"cancel_run": True}),
        ):
            result[label] = await scenario(
                client,
                root / label,
                oauth=oauth,
                size=size,
                term=term,
                share=share,
                **options,
            )
        return {"pass": True, **result}

    return asyncio.run(run())
