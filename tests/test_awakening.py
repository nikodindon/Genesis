import asyncio

from rich.text import Text
from textual.widgets import Input, OptionList, Static

from genesis.app import GenesisApp, Picker
from genesis.memory.store import Store
from genesis.preferences import Preferences
from genesis.providers.base import Completed, ErrorKind, ModelInfo, ProviderError, TextDelta
from genesis.providers.setup import ProviderEntry, Providers


class Fake:
    def __init__(self, models=("sol", "gpt-6-luna"), *, blocked=False, error=False):
        self.models = models
        self.blocked = blocked
        self.error = error
        self.release = asyncio.Event()
        self.requests = []

    async def list_models(self):
        return [ModelInfo(model, model) for model in self.models]

    async def stream(self, request):
        self.requests.append(request)
        yield TextDelta("[red]first\x1b[31m")
        if self.blocked:
            await self.release.wait()
        if self.error:
            raise ProviderError(ErrorKind.QUOTA, "Limit reached")
        yield TextDelta(" second")
        yield Completed()


def build(tmp_path, fake, other=None):
    entries = {"openai_oauth": ProviderEntry("ChatGPT plan", fake)}
    if other:
        entries["litellm"] = ProviderEntry("LiteLLM", other)
    return GenesisApp(Providers(entries), Preferences(tmp_path / "selection.json"))


def transcript(app):
    return "\n".join(
        result.plain
        for widget in app.query("#messages Static")
        if isinstance(result := widget.renderable, Text)
    )


async def submit(app, pilot, value):
    app.query_one(Input).value = value
    await pilot.press("enter")
    await pilot.pause()


def test_stream_picker_history_and_preferences(tmp_path):
    async def run():
        fake = Fake(blocked=True)
        app = build(tmp_path, fake)
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            assert app.model.id == "gpt-6-luna"
            await submit(app, pilot, "First question")
            await pilot.pause(0.1)
            assert app.operation == "Generating" and not app.runtime.history
            assert "[red]first" in transcript(app) and "\x1b" not in transcript(app)
            fake.release.set()
            await pilot.pause(0.1)
            assert " second" in transcript(app) and "First text" in app.metrics
            await pilot.press("f2")
            await pilot.pause()
            assert isinstance(app.screen, Picker)
            await pilot.press("up", "enter")
            await pilot.pause()
            assert app.model.id == "sol" and app.operation == ""
            assert Preferences.load(app.preferences.path).models == {"openai_oauth": "sol"}
            await submit(app, pilot, "Second question")
            assert fake.requests[-1].model == "sol"
            assert fake.requests[-1].messages[0].text == "First question"
            assert len(app.runtime.history) == 4
            await submit(app, pilot, "/new")
            await pilot.press("down", "enter")
            await pilot.pause()
            assert not app.runtime.history and "New conversation" in transcript(app)
            await submit(app, pilot, "/exit")
        assert not app.is_running

    asyncio.run(run())


def test_cancellation_and_error_not_marked_complete(tmp_path):
    async def run():
        fake = Fake(blocked=True)
        app = build(tmp_path, fake)
        async with app.run_test() as pilot:
            await pilot.pause()
            await submit(app, pilot, "Cancel me")
            await pilot.press("ctrl+c")
            await pilot.pause()
            assert "INCOMPLETE" in transcript(app) and "Cancelled" in transcript(app)
            assert not app.runtime.history and not app.operation
            fake.release.set()
            fake.error = True
            await submit(app, pilot, "Try again")
            assert transcript(app).count("INCOMPLETE") == 2
            assert "Limit reached" in transcript(app) and app.connection == "Quota"
            assert not app.runtime.history
            assert app.query_one("#activity", Static) is not None

    asyncio.run(run())


def test_provider_change_requires_confirmation_and_keeps_context(tmp_path):
    async def run():
        other = Fake(("lan-alias",))
        app = build(tmp_path, Fake(), other)
        async with app.run_test() as pilot:
            await pilot.pause()
            await submit(app, pilot, "Start here")
            await submit(app, pilot, "/providers")
            await pilot.press("down", "enter")
            await pilot.pause()
            assert app.selected == "openai_oauth" and isinstance(app.screen, Picker)
            await pilot.press("down", "enter")
            await pilot.pause()
            assert app.selected == "litellm"
            assert Preferences.load(app.preferences.path).provider == "litellm"
            await submit(app, pilot, "Continue")
            assert other.requests[0].messages[0].text == "Start here"
            assert other.requests[0].model == "lan-alias"

    asyncio.run(run())


def test_reuse_oauth_session_and_logout_never_falls_back(tmp_path):
    class SavedSession:
        signed_in = True

        def status(self):
            return {"signed_in": self.signed_in, "consent": self.signed_in}

        async def logout(self):
            self.signed_in = False
            return True

    async def run():
        lan = Fake(("lan-alias",))
        app = build(tmp_path, Fake(("only-live-model",)), lan)
        app.providers.oauth = SavedSession()
        async with app.run_test(size=(70, 24)) as pilot:
            await pilot.pause()
            assert app.model.id == "only-live-model"
            await submit(app, pilot, "/logout")
            assert app.connection == "Signed out" and app.model is None
            await submit(app, pilot, "/models")
            assert "Use /login" in transcript(app)
            await submit(app, pilot, "Do not send")
            assert not lan.requests and app.selected == "openai_oauth"

    asyncio.run(run())


def test_textual_captured_stdout_can_flush(tmp_path):
    async def run():
        app = build(tmp_path, Fake())
        private_overrides = {
            name
            for name in vars(GenesisApp)
            if name.startswith("_")
            and not name.startswith("__")
            and callable(getattr(GenesisApp, name))
            and any(name in vars(base) for base in GenesisApp.__mro__[1:])
        }
        assert not private_overrides
        async with app.run_test() as pilot:
            print("test", flush=True)
            await pilot.pause()
            assert app.is_running

    asyncio.run(run())


def test_persistent_session_requires_consent_before_replaying_context(tmp_path):
    async def until(pilot, predicate):
        async with asyncio.timeout(5):
            while not predicate():
                await pilot.pause(0.02)

    async def run():
        path = tmp_path / "private"
        app = build(tmp_path, Fake())
        app.store = Store(path)
        async with app.run_test() as pilot:
            await until(pilot, lambda: app.session and not app.operation)
            await submit(app, pilot, "/rename Long-running project")
            await until(pilot, lambda: app.session["title"] == "Long-running project")
            original_id = app.session["id"]
            await submit(app, pilot, "/remember Local preference")
            await until(pilot, lambda: not app.operation)
            await submit(app, pilot, "Persist this turn")
            await until(pilot, lambda: len(app.runtime.history) == 2 and not app.operation)
            assert len(app.runtime.history) == 2
            await submit(app, pilot, "/new Side project")
            await until(pilot, lambda: app.session["id"] != original_id and not app.operation)
            assert not app.runtime.history and app.session_count == 2
            await submit(app, pilot, "/sessions")
            await until(
                pilot, lambda: isinstance(app.screen, Picker) and app.screen.query(OptionList)
            )
            picker = app.screen
            picker.query_one(OptionList).highlighted = next(
                index for index, (key, _) in enumerate(picker.options) if key == original_id
            )
            await pilot.press("enter")
            await until(pilot, lambda: app.session["id"] == original_id and not app.operation)
            assert app.session["title"] == "Long-running project"
            await submit(app, pilot, "/exit")

        fake = Fake(blocked=True)
        restarted = build(tmp_path, fake)
        restarted.store = Store(path)
        async with restarted.run_test() as pilot:
            await until(pilot, lambda: restarted.session and not restarted.operation)
            assert restarted.session["title"] == "Long-running project"
            assert "Persist this turn" in transcript(restarted)
            await submit(restarted, pilot, "Continue")
            await until(pilot, lambda: isinstance(restarted.screen, Picker))
            assert not fake.requests and isinstance(restarted.screen, Picker)
            await pilot.press("down", "enter")
            await until(pilot, lambda: fake.requests)
            assert [message.text for message in fake.requests[0].messages][0] == "Persist this turn"
            assert all(
                "Local preference" not in message.text for message in fake.requests[0].messages
            )
            await pilot.press("ctrl+c")
            await until(pilot, lambda: not restarted.operation)
            assert len(restarted.runtime.history) == 2
            await submit(restarted, pilot, "/exit")
        store = Store(path)
        store.initialize()
        assert [turn["status"] for turn in store.resume()[1]] == ["completed", "cancelled"]

    asyncio.run(run())
