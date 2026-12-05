import asyncio
import json

import pytest
from textual.widgets import Input, Static

from genesis.app import DetailView, GenesisApp, Picker, ToolApproval, Transcript
from genesis.memory.store import Store
from genesis.preferences import Preferences
from genesis.providers.base import Completed, ModelInfo, TextDelta, ToolCall
from genesis.providers.setup import ProviderEntry, Providers
from genesis.tools.agent import ToolResult
from genesis.tools.workshop import Workshop
from genesis.tools.workspace import Workspace


def visible(app, widget=None):
    strips = app.screen._compositor.render_strips()
    if widget is None:
        return "\n".join(strip.text for strip in strips)
    x, y, width, height = widget.region
    return "\n".join(strip.crop(x, x + width).text for strip in strips[y : y + height])


@pytest.mark.parametrize(
    "term,size",
    [
        ("linux", (160, 45)),
        ("linux", (80, 25)),
        ("xterm-256color", (160, 45)),
        ("xterm-256color", (80, 25)),
    ],
)
def test_long_session_and_workshop_visible(tmp_path, monkeypatch, term, size):
    monkeypatch.setenv("TERM", term)

    class Scripted:
        def __init__(self):
            self.requests = []
            self.streaming = asyncio.Event()
            self.finish = asyncio.Event()

        async def list_models(self):
            return [ModelInfo("fixture", "Fixture", tools=True)]

        async def stream(self, request):
            self.requests.append(request)
            prompt = request.messages[-1].text
            if prompt in {"Make fixture", "Observer attempt"} and not request.exchanges:
                names = {tool["name"] for tool in request.tools}
                assert ("write_file" in names) == (prompt == "Make fixture")
                assert "run_command" not in names
                path = "fixture.txt" if prompt == "Make fixture" else "denied.txt"
                yield Completed(
                    (
                        ToolCall(
                            "fixture",
                            "write_file",
                            json.dumps(
                                {
                                    "path": path,
                                    "text": "synthetic file\n",
                                }
                            ),
                        ),
                    )
                )
            else:
                yield TextDelta("VISIBLE STREAMING")
                self.streaming.set()
                await self.finish.wait()
                yield TextDelta(" AND FINAL")
                yield Completed()

    async def run():
        root = tmp_path / "workshop"
        root.mkdir(mode=0o700)
        store = Store(tmp_path / "data")
        store.initialize()
        session, _ = store.resume()
        for i in range(14):
            turn = store.begin(session["id"], f"Archived prompt {i}", "fixture", "fixture")
            store.record_tool(
                turn,
                ToolResult("fixture", "system_info", {}, "success", {"untrusted_data": {}}, 12),
            )
            store.finish(turn, "\n\n".join([f"Archived long reply {i}. " * 6] * 24), "completed")
        unfinished = store.begin(session["id"], "LOCAL INCOMPLETE PROMPT", "fixture", "fixture")
        store.finish(unfinished, "VISIBLE INCOMPLETE TAIL", "interrupted")
        try:
            async with asyncio.timeout(5):
                await Workspace(root, ()).execute("list_files", ".")
        except (ValueError, OSError, TimeoutError):
            pytest.skip("Bubblewrap unavailable")

        provider = Scripted()
        app = GenesisApp(
            Providers({"openai_oauth": ProviderEntry("Mock", provider)}),
            Preferences(tmp_path / "prefs"),
            store=store,
            workshop=Workshop(root, (store.directory,)),
        )

        async def until(pilot, condition):
            async with asyncio.timeout(6):
                while not condition():
                    await pilot.pause(0.02)
            await pilot.pause()

        async with app.run_test(size=size) as pilot:

            async def submit(command):
                app.query_one(Input).value = command
                await pilot.press("enter")

            await until(pilot, lambda: not app.operation)
            transcript = app.query_one(Transcript)
            assert "VISIBLE INCOMPLETE TAIL" in visible(app, transcript)
            assert not app.policy.builder and len(app.runtime.history) == 28
            end = transcript.scroll_y
            await pilot.press("pageup")
            await pilot.pause()
            earlier = transcript.scroll_y
            assert earlier < end
            assert "Archived long reply" in visible(app, transcript)
            await pilot.press("pagedown")
            await pilot.pause()
            assert transcript.scroll_y > earlier
            await pilot.press("ctrl+end")
            await pilot.pause()
            assert "VISIBLE INCOMPLETE TAIL" in visible(app, transcript)

            await submit("/builder on")
            await until(pilot, lambda: isinstance(app.screen, Picker))
            assert "BUILDER ACTIVATION" in visible(app)
            assert not app.policy.builder
            await pilot.press("down", "enter")
            await until(pilot, lambda: app.policy.builder and not app.operation)
            assert "Mode: Builder" in app.query_one("#status-panel", Static).renderable.plain
            await submit("Make fixture")
            await until(pilot, lambda: isinstance(app.screen, Picker))
            assert not isinstance(app.screen, ToolApproval) and "CONTEXT SHARING" in visible(app)
            await pilot.press("down", "enter")
            await until(pilot, lambda: isinstance(app.screen, ToolApproval))
            assert "WORKSPACE WRITE APPROVAL" in visible(app)
            assert "fixture.txt" in app.screen.title_text and not (root / "fixture.txt").exists()
            assert app.policy.builder
            await pilot.press("down", "enter")
            await until(pilot, provider.streaming.is_set)
            await until(pilot, lambda: "VISIBLE STREAMING" in visible(app, transcript))
            provider.finish.set()
            await until(pilot, lambda: not app.operation)
            assert "VISIBLE STREAMING AND FINAL" in visible(app, transcript)
            assert "write_file" in visible(app, transcript) and "success" in visible(
                app, transcript
            )
            assert (root / "fixture.txt").read_text() == "synthetic file\n"
            assert "LOCAL INCOMPLETE PROMPT" not in repr(provider.requests)
            await submit("Second prompt")
            await until(pilot, lambda: not app.operation)
            assert "Second prompt" in visible(app, transcript)
            await submit("/changes")
            await until(pilot, lambda: isinstance(app.screen, DetailView))
            assert "write_file fixture.txt" in visible(app)
            await pilot.press("escape", "ctrl+end")
            assert "VISIBLE STREAMING AND FINAL" in visible(app, transcript)
            assert app.policy.builder
            await submit("/builder off")
            await submit("Observer attempt")
            await until(pilot, lambda: not app.operation)
            result = json.loads(provider.requests[-1].exchanges[0].outputs[0])
            assert result["status"] == "denied" and result["applied"] is False
            assert not (root / "denied.txt").exists()
            await submit("/exit")

    asyncio.run(run())
