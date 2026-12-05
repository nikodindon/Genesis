import asyncio
from urllib.parse import parse_qs, urlsplit

from textual.widgets import Input

from genesis.app import GenesisApp, HeadlessLogin, Picker
from genesis.auth.chatgpt import browser_authorization
from genesis.memory.store import Store
from genesis.preferences import Preferences
from genesis.providers.setup import Providers


def test_headless_modal_uses_loopback_and_cleans_up(tmp_path, monkeypatch):
    class OAuth:
        def status(self):
            return {"signed_in": False, "consent": False}

        async def login(self, callback, *, consent):
            await browser_authorization({"state": "fixture-state"}, callback)
            raise AssertionError("Expected login cancellation")

    def forbidden(*args):
        raise AssertionError("Headless mode tried to open a browser")

    monkeypatch.setattr("genesis.app.webbrowser.open", forbidden)
    monkeypatch.setattr("genesis.app.require_oauth_extra", lambda: None)

    async def run():
        store = Store(tmp_path / "store")
        app = GenesisApp(
            Providers({}, OAuth()), Preferences(tmp_path / "prefs"), store=store, headless=True
        )
        async with app.run_test(size=(80, 25)) as pilot:

            async def until(predicate):
                async with asyncio.timeout(5):
                    while not predicate():
                        await pilot.pause(0.02)

            await until(lambda: not app.operation)
            app.query_one(Input).value = "/login"
            await pilot.press("enter")
            await until(lambda: isinstance(app.screen, HeadlessLogin))
            assert isinstance(app.screen, HeadlessLogin)
            details = app.screen.details
            url = urlsplit(details.splitlines()[-1])
            assert url.netloc == "auth.openai.com"
            redirect = urlsplit(parse_qs(url.query)["redirect_uri"][0])
            port = redirect.port
            assert redirect.hostname == "127.0.0.1"
            assert f"-p 2222 -L 127.0.0.1:{port}:127.0.0.1:{port} genesis@127.0.0.1" in details
            assert app.screen.deadline
            await pilot.press("escape")
            await until(lambda: not app.operation and not isinstance(app.screen, HeadlessLogin))
            assert not app.operation and not isinstance(app.screen, HeadlessLogin)
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
            except ConnectionRefusedError:
                pass
            else:
                writer.close()
                raise AssertionError("Listener still active after cancellation")
            assert not store.resume()[1]
            assert b"fixture-state" not in store.path.read_bytes()

    asyncio.run(run())


def test_initial_setup_can_be_deferred_offline(tmp_path):
    async def run():
        prefs = Preferences(tmp_path / "prefs")
        app = GenesisApp(Providers({}), prefs, first_setup=True)
        async with app.run_test(size=(80, 25)) as pilot:
            await pilot.pause(0.1)
            assert isinstance(app.screen, Picker)
            assert [key for key, _ in app.screen.options] == [
                "later",
                "openai_oauth",
                "litellm",
                "llama_cpp",
            ]
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert Preferences.load(prefs.path).setup_seen and not app.operation
            app.query_one(Input).value = "/exit"
            await pilot.press("enter")
        assert not app.is_running

    asyncio.run(run())
