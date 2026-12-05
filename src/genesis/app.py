"""Genesis Awakening: asynchronous terminal client for the runtime."""

import asyncio
import os
import platform
import webbrowser
from collections.abc import Awaitable, Callable
from time import perf_counter

import httpx
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, LoadingIndicator, OptionList, Static
from textual.widgets.option_list import Option
from textual.worker import Worker

from genesis.preferences import DEFAULT_PROVIDER, Preferences, preferences_path
from genesis.presentation import terminal_label, terminal_text
from genesis.providers.base import ErrorKind, ModelInfo, ProviderError
from genesis.providers.setup import Providers, build_providers, require_oauth_extra
from genesis.runtime import Runtime


class Picker(ModalScreen[str | None]):
    BINDINGS = [("escape", "dismiss_picker", "Back")]
    CSS = """
    Picker { align: center middle; background: #070d15 80%; }
    #picker { width: 70; max-width: 95%; height: auto; max-height: 85%;
              padding: 1 2; border: round #35bfc0; background: #101f2a; }
    #choices { height: auto; max-height: 18; }
    """

    def __init__(self, title: str, choices: list[tuple[str, str]], current: str = "") -> None:
        super().__init__()
        self.title_text = title
        self.options = choices
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(id="picker"):
            yield Static(Text(self.title_text, style="bold #60ded3"))
            yield OptionList(
                *(
                    Option(Text(terminal_label(label)), id=str(i))
                    for i, (_, label) in enumerate(self.options)
                ),
                id="choices",
            )

    def on_mount(self) -> None:
        options = self.query_one(OptionList)
        options.highlighted = next(
            (i for i, (key, _) in enumerate(self.options) if key == self.current), 0
        )
        options.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.options[event.option_index][0])

    def action_dismiss_picker(self) -> None:
        self.dismiss(None)


class GenesisApp(App[None]):
    TITLE = "GENESIS"
    CSS = """
    Screen { background: #09121b; color: #d7e8ef; }
    #brand { height: 2; padding: 0 2; background: #10232d; color: #60ded3; text-style: bold; }
    #layout { height: 1fr; padding: 0 1; }
    #conversation { width: 1fr; border: round #329c9d; padding: 0 1; }
    #sidebar { width: 30; border: round #345365; padding: 0 1; margin-left: 1; }
    #messages { height: 1fr; scrollbar-gutter: stable; }
    #activity { height: 1; color: #60ded3; }
    #spinner { height: 1; width: 8; display: none; color: #60ded3; }
    #activity-row { height: 1; }
    #prompt { border: tall #345365; }
    #prompt:focus { border: tall #60ded3; }
    .entry { height: auto; margin: 0 0 1 0; }
    .accent { color: #60ded3; text-style: bold; }
    """
    BINDINGS = [
        Binding("f2", "models", "Models"),
        Binding("f3", "providers", "Providers"),
        Binding("ctrl+c", "interrupt", "Cancel / Exit", priority=True),
    ]

    def __init__(
        self,
        providers: Providers,
        preferences: Preferences,
        *,
        initial: str | None = None,
        warning: str = "",
    ) -> None:
        super().__init__()
        self.providers = providers
        self.preferences = preferences
        self.selected = initial or preferences.provider or DEFAULT_PROVIDER
        self.entry = providers.entries.get(self.selected)
        self.runtime = Runtime(self.entry.adapter if self.entry else None)
        self.model: ModelInfo | None = None
        self.connection = "Not checked"
        self.operation = ""
        self.metrics = ""
        self.warning = warning
        self._job: Worker | None = None
        self._active: Static | None = None
        self._parts: list[str] = []
        self._dirty = False
        self._leaving_genesis = False

    def compose(self) -> ComposeResult:
        yield Static("◆  GENESIS   /   AWAKENING", id="brand")
        with Horizontal(id="layout"):
            with Vertical(id="conversation"):
                yield Static("CONVERSATION", classes="accent")
                yield VerticalScroll(id="messages")
                with Horizontal(id="activity-row"):
                    yield LoadingIndicator(id="spinner")
                    yield Static(id="activity")
                yield Input(placeholder="Message Genesis · /help", id="prompt")
            with VerticalScroll(id="sidebar"):
                yield Static("SYSTEM LINK", classes="accent")
                yield Static(id="status-panel")
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(1 / 24, self._flush)
        self._display_status()
        self.query_one(Input).focus()
        self._log("Welcome to Genesis. /help lists commands; F2 switches models.")
        if self.warning:
            self._log(self.warning, "yellow")
        self._start("Checking provider", self._probe)

    def on_resize(self, event: events.Resize) -> None:
        for panel in self.query("#sidebar"):
            panel.display = event.size.width >= 78

    def _status(self) -> str:
        provider = self.entry.label if self.entry else terminal_label(self.selected)
        model = terminal_label(self.model.id) if self.model else "—"
        return (
            f"\nProvider: {provider}\nModel: {model}\nLink: {self.connection}\n"
            f"Runtime: {self.operation or 'Idle'}\n"
            f"Turns: {len(self.runtime.history) // 2} · memory only\n\n"
            f"{platform.system()} · {os.cpu_count() or '?'} logical CPUs"
            + (f"\n\nLAST RESPONSE\n{self.metrics}" if self.metrics else "")
        )

    def _display_status(self) -> None:
        self.query_one("#status-panel", Static).update(Text(self._status()))
        self.query_one("#activity", Static).update(Text(self.operation or self.metrics))
        self.query_one("#spinner").display = bool(self.operation)

    def _log(self, message: str, style: str = "") -> None:
        messages = self.query_one("#messages", VerticalScroll)
        messages.mount(Static(Text(terminal_text(message), style=style), classes="entry"))
        messages.scroll_end(animate=False)

    def _flush(self) -> None:
        if self._active is not None and self._dirty:
            self._active.update(
                Text("Genesis\n", style="bold #60ded3").append("".join(self._parts))
            )
            self.query_one("#messages", VerticalScroll).scroll_end(animate=False)
            self._dirty = False

    def _start(self, label: str, operation: Callable[[], Awaitable[None]]) -> None:
        if self.operation:
            self._log("Finish or cancel the current operation first (Ctrl+C).", "yellow")
            return
        self.operation = label
        self._display_status()
        self._job = self.run_worker(self._run(operation), name=label, exit_on_error=False)

    async def _run(self, operation: Callable[[], Awaitable[None]]) -> None:
        try:
            await operation()
        except asyncio.CancelledError:
            if not self._leaving_genesis:
                self._log(
                    "Cancelled. Any partial response was not added to the conversation.", "yellow"
                )
        except ProviderError as error:
            self.connection = error.kind.value.capitalize()
            self._log(f"{error.kind}: {error}", "bold #ff9a99")
        except (OSError, ValueError, ImportError):
            self.connection = "Local setup error"
            self._log("Could not use the local browser, settings, or credentials.", "bold #ff9a99")
        except Exception:
            self.connection = "Unexpected error"
            self._log(
                "The operation failed unexpectedly. Use /status or genesis-contact to diagnose it.",
                "bold #ff9a99",
            )
        finally:
            if not self._leaving_genesis:
                self.operation = ""
                self._display_status()

    async def _catalog(self) -> list[ModelInfo]:
        if not self.entry or self.entry.adapter is None:
            reason = (
                self.entry.problem if self.entry else "Unknown configured provider; use /providers"
            )
            raise ProviderError(ErrorKind.UNAVAILABLE, reason)
        if self.selected == DEFAULT_PROVIDER and self.providers.oauth:
            state = self.providers.oauth.status()
            if not state["signed_in"]:
                raise ProviderError(ErrorKind.AUTH, "Use /login to connect your ChatGPT account.")
            if not state["consent"]:
                raise ProviderError(ErrorKind.CONSENT, "Use /login to grant ChatGPT plan usage.")
        models = [model for model in await self.runtime.list_models() if model.streaming]
        self.connection = "Catalog reachable"
        return models

    async def _probe(self, *, picker: bool = False) -> None:
        models = await self._catalog()
        if not models:
            self.model = None
            raise ProviderError(
                ErrorKind.UNSUPPORTED, "No streaming models in the provider catalog."
            )
        requested = self.preferences.models.get(self.selected) or self.entry.configured_model
        current = self.model.id if self.model else requested
        self.model = next((model for model in models if model.id == current), None)
        if not current:
            preferred = "gpt-6-luna" if self.selected == DEFAULT_PROVIDER else None
            self.model = next((model for model in models if model.id == preferred), models[0])
        if self.model is None and not picker:
            self._log(
                "The requested model is not in this catalog. Choose another with /models.", "yellow"
            )
        if picker:
            self.push_screen(
                Picker(
                    "Select a model",
                    [(str(i), f"{model.name}  ·  {model.id}") for i, model in enumerate(models)],
                    next((str(i) for i, model in enumerate(models) if model == self.model), ""),
                ),
                lambda answer: (
                    self._choose_model(models[int(answer)]) if answer is not None else None
                ),
            )

    def _save(self) -> None:
        try:
            self.preferences.save()
        except OSError:
            self._log("Selection is active but could not be saved locally.", "yellow")

    def _choose_model(self, model: ModelInfo) -> None:
        self.model = model
        self.preferences.provider = self.selected
        self.preferences.models[self.selected] = model.id
        self._save()
        self._display_status()

    def action_models(self) -> None:
        self._start("Loading models", lambda: self._probe(picker=True))

    def action_providers(self) -> None:
        if self.operation:
            self._log("Finish or cancel the current operation first (Ctrl+C).", "yellow")
            return
        choices = [
            (key, entry.label + ("" if entry.adapter else f" · {entry.problem}"))
            for key, entry in self.providers.entries.items()
        ]
        self.push_screen(Picker("Select a provider", choices, self.selected), self._choose_provider)

    def _choose_provider(self, choice: str | None) -> None:
        if choice is None or choice == self.selected:
            return
        if self.runtime.history:
            self.push_screen(
                Picker(
                    "Switch provider? Your next prompt will send this conversation "
                    "to the selected provider.",
                    [("no", "Keep current provider"), ("yes", "Switch and keep conversation")],
                ),
                lambda answer: self._switch(choice) if answer == "yes" else None,
            )
        else:
            self._switch(choice)

    def _switch(self, choice: str) -> None:
        self.selected = choice
        self.entry = self.providers.entries[choice]
        self.runtime.select_provider(self.entry.adapter)
        self.model = None
        self.metrics = ""
        self.connection = "Not checked"
        self.preferences.provider = choice
        self._save()
        self._start("Checking provider", self._probe)

    async def _login(self) -> None:
        auth = self.providers.oauth
        if auth is None:
            raise ProviderError(
                ErrorKind.UNAVAILABLE, "ChatGPT OAuth is unavailable on this installation."
            )
        state = auth.status()
        if not (state["signed_in"] and state["consent"]):
            require_oauth_extra()
            loop = asyncio.get_running_loop()

            def open_browser(url: str) -> None:
                if not webbrowser.open(url):
                    loop.call_soon_threadsafe(self._show_browser_link, url)

            self._log("Continue with ChatGPT in the browser on this machine. Ctrl+C cancels.")
            if not await auth.login(open_browser, consent=state["signed_in"]):
                raise ProviderError(
                    ErrorKind.CONSENT, "Plan usage not granted. Use /login to try again."
                )
        self._log("ChatGPT plan authorized. Use /providers if ChatGPT is not selected.")
        if self.selected == DEFAULT_PROVIDER:
            await self._probe()

    def _show_browser_link(self, url: str) -> None:
        if not self._leaving_genesis and self.operation == "Signing in":
            self._log(f"Open on this machine before the login attempt expires:\n{url}")

    async def _logout(self) -> None:
        auth = self.providers.oauth
        if auth is None:
            raise ProviderError(ErrorKind.UNAVAILABLE, "ChatGPT OAuth is unavailable.")
        revoked = await auth.logout()
        if self.selected == DEFAULT_PROVIDER:
            self.model = None
            self.connection = "Signed out"
        self._log(
            {
                True: "ChatGPT session revoked. Local tokens cleared.",
                False: "Local tokens cleared; revocation not confirmed. Check ChatGPT settings.",
                None: "No local ChatGPT tokens.",
            }[revoked]
        )

    async def _generate(self, prompt: str) -> None:
        self._log(f"You\n{prompt}", "bold")
        self._active = Static(
            Text("Genesis · streaming\nWaiting for the first text…"), classes="entry"
        )
        await self.query_one("#messages", VerticalScroll).mount(self._active)
        self._parts = []
        self.metrics = ""
        start = perf_counter()
        first: float | None = None

        def append(text: str) -> None:
            nonlocal first
            plain = terminal_text(text)
            if plain:
                if first is None:
                    first = perf_counter() - start
                self._parts.append(plain)
                self._dirty = True

        assert self.model is not None
        try:
            await self.runtime.generate(self.model.id, prompt, append)
        except (Exception, asyncio.CancelledError):
            if not self._leaving_genesis:
                visible = "".join(self._parts)
                self._active.update(
                    Text("Genesis · INCOMPLETE\n", style="bold #ffd285").append(visible)
                )
            raise
        else:
            self._dirty = True
            self._flush()
            duration = perf_counter() - start
            self.metrics = f"Total {duration:.2f} s"
            if first is not None:
                self.metrics = f"First text {first:.2f} s · {self.metrics}"
            self.connection = "Response completed"
        finally:
            self._active = None
            self._dirty = False

    def _new(self, answer: str | None = "yes") -> None:
        if answer == "yes":
            self.runtime.new_conversation()
            self.query_one("#messages", VerticalScroll).remove_children()
            self.metrics = ""
            self._display_status()
            self._log("New conversation. Provider and model unchanged.")

    def _leave(self) -> None:
        self._leaving_genesis = True
        if self._job:
            self._job.cancel()
        self.exit()

    def action_interrupt(self) -> None:
        if self.operation and self._job:
            self._job.cancel()
        else:
            self._leave()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        message = event.value.strip()
        if not message:
            return
        event.input.value = ""
        if message == "/exit":
            self._leave()
        elif message == "/help":
            self._log(
                "/help  /login  /logout  /models (F2)  /providers (F3)  /status  /new  /exit\n"
                "Ctrl+C cancels the active operation or exits when idle."
            )
        elif message == "/status":
            self._log(self._status().strip())
        elif self.operation:
            self._log("An operation is running. Use Ctrl+C to cancel it.", "yellow")
        elif message == "/models":
            self.action_models()
        elif message == "/providers":
            self.action_providers()
        elif message == "/login":
            self._start("Signing in", self._login)
        elif message == "/logout":
            self._start("Signing out", self._logout)
        elif message == "/new":
            if self.runtime.history:
                self.push_screen(
                    Picker(
                        "Discard this in-memory conversation?",
                        [("no", "Keep conversation"), ("yes", "Start over")],
                    ),
                    self._new,
                )
            else:
                self._new()
        elif message.startswith("/"):
            self._log("Unknown command. See /help.", "yellow")
        elif self.model is None:
            self._log("No active model. Try /login, /models or /providers.", "yellow")
        else:
            self._start("Generating", lambda: self._generate(message))


async def _main() -> None:
    path = preferences_path()
    warning = ""
    try:
        preferences = Preferences.load(path)
    except (OSError, ValueError):
        preferences = Preferences(path)
        warning = "Could not read the previous selection; existing settings were not changed."
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), trust_env=False) as client:
        await GenesisApp(
            build_providers(client),
            preferences,
            initial=os.environ.get("GENESIS_PROVIDER"),
            warning=warning,
        ).run_async()


def main() -> None:
    asyncio.run(_main())
