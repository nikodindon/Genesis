"""Genesis Awakening: asynchronous terminal client for the runtime."""

import asyncio
import json
import os
import re
import sys
import threading
import webbrowser
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from time import perf_counter
from urllib.parse import parse_qs, urlsplit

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

from genesis.console import local_stats, reply_text, tool_summary
from genesis.forge import DISABLED_MESSAGE
from genesis.forge.bridge import dispatch as dispatch_forge_run
from genesis.forge.bridge import reconcile as reconcile_forge_run
from genesis.forge.link import Client as ForgeClient
from genesis.forge.link import valid_id as valid_forge_id
from genesis.forge.plan import Operation
from genesis.forge.prepared import LocalApproval
from genesis.forge.prepared import prepare as prepare_forge
from genesis.forge.results import provider_result
from genesis.forge.sandbox import DEVELOPMENT, OUTPUT_CAP
from genesis.memory.store import StorageError, Store, clean, data_path
from genesis.preferences import DEFAULT_PROVIDER, Preferences, preferences_path
from genesis.presentation import terminal_label, terminal_text
from genesis.providers.base import ErrorKind, Message, ModelInfo, ProviderError
from genesis.providers.setup import Providers, build_providers, require_oauth_extra
from genesis.runtime import Runtime
from genesis.tools.agent import Agent, Limits, ToolResult
from genesis.tools.executor import Executor, encoded
from genesis.tools.policy import Policy
from genesis.tools.registry import SPECS
from genesis.tools.workshop import ProposalRejected, Workshop, apply_change
from genesis.tools.workspace import Workspace


class Picker(ModalScreen[str | None]):
    BINDINGS = [("escape", "dismiss_picker", "Back")]
    CSS = """
    Picker { align: center middle; background: #070d15 80%; }
    #picker { width: 70; max-width: 95%; height: auto; max-height: 85%;
              padding: 1 2; border: round #60ded3; background: #09121b; color: #f0f8ff; }
    Picker.ascii #picker, Picker.ascii #observation { border: ascii #60ded3; }
    Picker.ascii #choices, Picker.ascii #choices:focus { border: ascii #60ded3; }
    Picker.ascii VerticalScroll, Picker.ascii #choices { scrollbar-size: 0 0; }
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
        self.set_class(self.app.ascii_console, "ascii")
        options = self.query_one(OptionList)
        options.highlighted = next(
            (i for i, (key, _) in enumerate(self.options) if key == self.current), 0
        )
        options.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.options[event.option_index][0])

    def action_dismiss_picker(self) -> None:
        self.dismiss(None)


class ToolApproval(Picker):
    CSS = """
    ToolApproval { align: center middle; background: #070d15 80%; }
    ToolApproval #picker { height: 80%; }
    ToolApproval #observation { height: 1fr; border: solid #345365; }
    ToolApproval.ascii #observation { border: ascii #345365; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="picker"):
            with VerticalScroll(id="observation", can_focus=True):
                text = Text()
                for line in terminal_text(self.title_text).split("\n"):
                    color = ""
                    if getattr(self, "show_diff", False):
                        if line.startswith(("--- ", "+++ ", "@@")):
                            color = "bold cyan"
                        elif line.startswith("-"):
                            color = "red"
                        elif line.startswith("+"):
                            color = "green"
                    text.append(line + "\n", style=color)
                yield Static(text)
            yield OptionList(*(Option(Text(label)) for _, label in self.options), id="choices")


class HeadlessLogin(ModalScreen[None]):
    BINDINGS = [("escape", "cancel_login", "Cancel")]
    CSS = """
    HeadlessLogin { align: center middle; background: #070d15 80%; }
    HeadlessLogin Vertical { width: 95%; height: 85%; border: round #35bfc0; padding: 1; }
    HeadlessLogin.ascii Vertical { border: ascii #60ded3; }
    HeadlessLogin.ascii VerticalScroll { scrollbar-size: 0 0; }
    HeadlessLogin VerticalScroll { height: 1fr; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.details = "Starting the loopback listener…"
        self.deadline: float | None = None

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("Continue with ChatGPT · Windows browser", style="bold #60ded3"))
            yield Static(id="oauth-progress")
            with VerticalScroll(can_focus=True):
                yield Static(id="oauth-details")

    def on_mount(self) -> None:
        self.set_class(self.app.ascii_console, "ascii")
        self.query_one(VerticalScroll).focus()
        self.set_interval(1, self.update_display)
        self.update_display()

    def update_display(self) -> None:
        seconds = max(0, int(self.deadline - perf_counter() + 0.999)) if self.deadline else None
        progress = (
            "Preparing authorization"
            if seconds is None
            else f"Authorization in progress · callback window: {seconds} s remaining"
        )
        self.query_one("#oauth-progress", Static).update(Text(progress + " · Esc / Ctrl+C cancels"))
        self.query_one("#oauth-details", Static).update(Text(self.details))

    def action_cancel_login(self) -> None:
        self.app.action_interrupt()


class DetailView(ModalScreen[None]):
    BINDINGS = [("escape", "close_detail", "Close")]
    CSS = """
    DetailView { align: center middle; background: #070d15 80%; }
    DetailView Vertical { width: 95%; height: 85%; border: round #60ded3;
                          background: #09121b; color: #f0f8ff; padding: 1; }
    DetailView.ascii Vertical { border: ascii #60ded3; }
    DetailView.ascii VerticalScroll { scrollbar-size: 0 0; }
    DetailView VerticalScroll { height: 1fr; }
    """

    def __init__(self, title: str, details: str) -> None:
        super().__init__()
        self.details = details
        self.heading = title

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self.heading + " | Esc: close", style="bold #60ded3"))
            with VerticalScroll(can_focus=True):
                yield Static(Text(terminal_text(self.details)), id="detail-body")

    def on_mount(self) -> None:
        self.set_class(self.app.ascii_console, "ascii")
        self.query_one(VerticalScroll).focus()

    def action_close_detail(self) -> None:
        self.dismiss()


class Transcript(VerticalScroll):
    following = True

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        super().watch_scroll_y(old_value, new_value)
        if self.is_mounted and round(old_value) != round(new_value):
            self.following = new_value >= self.max_scroll_y
            if self.following:
                self.screen.query_one("#new-entries", Static).update("")

    def changed(self) -> None:
        if self.following:
            self.call_after_refresh(self.follow_if_enabled)
        else:
            self.screen.query_one("#new-entries", Static).update(
                "New activity - Ctrl+End for latest"
            )

    def follow_if_enabled(self) -> None:
        if self.following:
            self.scroll_end(animate=False, immediate=True)


class GenesisApp(App[None]):
    TITLE = "GENESIS"
    CSS = """
    Screen { background: #09121b; color: #d7e8ef; }
    #brand { height: 2; padding: 0 2; background: #10232d; color: #60ded3; text-style: bold; }
    #layout { height: 1fr; padding: 0 1; }
    #conversation { width: 1fr; border: round #329c9d; padding: 0 1; }
    #sidebar { width: 30; border: round #345365; padding: 0 1; margin-left: 1; }
    .ascii #conversation, .ascii #sidebar, .ascii #prompt { border: ascii #60ded3; }
    .ascii #spinner { visibility: hidden; width: 0; }
    .ascii VerticalScroll { scrollbar-size: 0 0; }
    #ascii-footer { height: 1; background: #10232d; color: #d7e8ef; }
    #new-entries { width: auto; color: #60ded3; }
    #messages { height: 1fr; scrollbar-gutter: stable; }
    /* Textual 1.0 splits the viewport at column zero with a stable, zero-width gutter. */
    .ascii #messages { scrollbar-gutter: auto; }
    #activity { height: 1; width: 1fr; color: #60ded3; }
    #spinner { height: 1; width: 8; display: none; color: #60ded3; }
    #activity-row { height: 1; }
    #prompt { border: tall #345365; }
    #prompt:focus { border: tall #60ded3; }
    .ascii #prompt:focus { border: ascii #60ded3; }
    .entry { height: auto; margin: 0 0 1 0; }
    .accent { color: #60ded3; text-style: bold; }
    """
    BINDINGS = [
        Binding("f2", "models", "Models"),
        Binding("f3", "providers", "Providers"),
        Binding("f4", "dashboard", "System"),
        Binding("pageup", "history_page(-1)", "History up", show=False),
        Binding("pagedown", "history_page(1)", "History down", show=False),
        Binding("ctrl+end", "follow_history", "Latest", show=False),
        Binding("ctrl+c", "interrupt", "Cancel / Exit", priority=True),
    ]

    def __init__(
        self,
        providers: Providers,
        preferences: Preferences,
        *,
        initial: str | None = None,
        warning: str = "",
        store: Store | None = None,
        executor: Executor | None = None,
        limits: Limits = Limits(),
        coarse_only: bool = False,
        headless: bool = False,
        first_setup: bool = False,
        ssh_user: str = "genesis",
        ssh_port: int = 2222,
        ascii_console: bool | None = None,
        workshop: Workshop | None = None,
        forge_client: ForgeClient | None = None,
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
        self.store = store
        self.executor = executor or Executor()
        self.observer_executor = self.executor
        self.workshop = workshop
        self.forge_client = forge_client
        self.policy = Policy(workspace=self.executor.workspace is not None)
        self.tool_limits = limits
        self.coarse_only = coarse_only
        self.headless = headless
        self.first_setup = first_setup
        self.ssh_user = ssh_user
        self.ssh_port = ssh_port
        self.ascii_console = (
            os.environ.get("TERM") == "linux" if ascii_console is None else ascii_console
        )
        self.stats = "Sampling local system…"
        self._stats_worker: Worker | None = None
        self._tool_details: list[dict] = []
        self.session: dict | None = None
        self.session_count = 0
        self.memory_status = "Opening" if store else "Disabled"
        self._shared_context: tuple[str, str] | None = None
        self._shared_turns: set[int] = set()
        self._job: Worker | None = None
        self._active: Static | None = None
        self._parts: list[str] = []
        self._dirty = False
        self._leaving_genesis = False
        self._cancel_generation = False

    def compose(self) -> ComposeResult:
        yield Static("GENESIS  /  CONSOLE", id="brand")
        with Horizontal(id="layout"):
            with Vertical(id="conversation"):
                yield Static("CONVERSATION | Observer", id="conversation-heading", classes="accent")
                yield Transcript(id="messages")
                with Horizontal(id="activity-row"):
                    yield LoadingIndicator(id="spinner")
                    yield Static(id="activity")
                    yield Static(id="new-entries")
                yield Input(placeholder="Message Genesis · /help", id="prompt")
            with VerticalScroll(id="sidebar"):
                yield Static("SYSTEM LINK", classes="accent")
                yield Static(id="status-panel")
        if self.ascii_console:
            yield Static(
                "F2 Models | F3 Providers | F4 System | Ctrl+C Cancel / Exit", id="ascii-footer"
            )
        else:
            yield Footer()

    def on_mount(self) -> None:
        self.screen.add_class("ascii" if self.ascii_console else "modern")
        self._status_panel = self.query_one("#status-panel", Static)
        self._sample_stats()
        self.set_interval(2, self._sample_stats)
        self.set_interval(1 / 24, self._flush_stream_preview)
        self._display_status()
        self.query_one(Input).focus()
        self._append_transcript("Welcome to Genesis. /help lists commands; F2 switches models.")
        if self.warning:
            self._append_transcript(self.warning, "yellow")
        self._start("Opening memory" if self.store else "Checking provider", self._initialize)

    async def _initialize(self) -> None:
        if self.store:
            try:
                await asyncio.to_thread(self.store.initialize)
                await asyncio.to_thread(self.store.interrupt_runs)
                await self._resume()
            except StorageError as error:
                self.memory_status = "Unavailable"
                self._append_transcript(str(error), "bold #ff9a99")
        if not self._leaving_genesis:
            if self.first_setup:
                self._show_setup()
                return
            await self._probe()

    def _show_setup(self) -> None:
        self.push_screen(
            Picker(
                "First Boot · choose an inference provider",
                [
                    ("later", "Configure later · keep Genesis offline for now"),
                    (DEFAULT_PROVIDER, "OpenAI OAuth · Continue with ChatGPT via /login"),
                    ("litellm", "LiteLLM · requires a configured endpoint"),
                    ("llama_cpp", "llama-server · requires a configured endpoint"),
                ],
            ),
            self._finish_setup,
        )

    def _finish_setup(self, choice: str | None) -> None:
        if choice is None:
            return
        self.preferences.setup_seen = True
        if choice == "later":
            self._save()
            self._append_transcript(
                "Configure later with /setup or /providers; /exit returns to Bash."
            )
        elif choice != self.selected:
            self._switch(choice)
        else:
            self.preferences.provider = choice
            self._save()
            self._start("Checking provider", self._probe)

    def on_resize(self, event: events.Resize) -> None:
        for panel in self.screen_stack[0].query("#sidebar"):
            panel.display = event.size.width >= 96

    def _sample_stats(self) -> None:
        if self._stats_worker is None or self._stats_worker.is_finished:
            self._stats_worker = self.run_worker(self._refresh_stats(), exit_on_error=False)

    async def _refresh_stats(self) -> None:
        self.stats = await asyncio.to_thread(local_stats)
        self._status_panel.update(Text(self._status()))
        if isinstance(self.screen, DetailView) and self.screen.heading == "System dashboard":
            self.screen.details = self._status()
            for body in self.screen.query("#detail-body").results(Static):
                body.update(Text(terminal_text(self.screen.details)))

    def action_dashboard(self) -> None:
        if len(self.screen_stack) == 1:
            self.push_screen(DetailView("System dashboard", self._status()))

    def action_history_page(self, direction: int) -> None:
        if len(self.screen_stack) == 1:
            messages = self.query_one("#messages", VerticalScroll)
            messages.scroll_relative(y=direction * messages.size.height, animate=False)

    def action_follow_history(self) -> None:
        if len(self.screen_stack) == 1:
            messages = self.query_one(Transcript)
            messages.following = True
            self.query_one("#new-entries", Static).update("")
            messages.changed()

    def _status(self) -> str:
        provider = self.entry.label if self.entry else terminal_label(self.selected)
        model = terminal_label(self.model.id) if self.model else "—"
        return (
            f"\nProvider: {provider}\nModel: {model}\nLink: {self.connection}\n"
            f"Runtime: {self.operation or 'Idle'}\n"
            f"Mode: {self._mode()}\n"
            f"Turns in context history: {len(self.runtime.history) // 2}\n"
            f"Memory: {self.memory_status}\n"
            f"Session: {terminal_label(self.session['title']) if self.session else '—'}\n"
            f"Saved sessions: {self.session_count if self.session else '—'}\n\n"
            f"{self.stats}" + (f"\n\nLAST RESPONSE\n{self.metrics}" if self.metrics else "")
        )

    def _mode(self) -> str:
        return "Forge" if self.policy.forge else "Builder" if self.policy.builder else "Observer"

    def _display_status(self) -> None:
        self.query_one("#status-panel", Static).update(Text(self._status()))
        mode = self._mode()
        self.query_one("#conversation-heading", Static).update(Text(f"CONVERSATION | {mode}"))
        self.query_one("#activity", Static).update(Text(self.operation or self.metrics))
        self.query_one("#spinner").display = bool(self.operation)

    def _append_transcript(self, message: str | Text, style: str = "", *, before=None) -> Static:
        messages = self.query_one(Transcript)
        row = Static(
            message if isinstance(message, Text) else Text(terminal_text(message), style=style),
            classes="entry",
        )
        messages.mount(row, before=before)
        messages.changed()
        return row

    def _flush_stream_preview(self) -> None:
        if self._active is not None and self._dirty:
            self._active.update(
                Text("Genesis\n", style="bold #60ded3").append("".join(self._parts))
            )
            self.query_one(Transcript).changed()
            self._dirty = False

    def _tool_row(self, item: dict, row: Static | None = None) -> None:
        self._tool_details.append(item)
        number = len(self._tool_details)
        summary = tool_summary(item["result"])
        text = f"Tool #{number} · {item['name']} · {item['status']} · {item['duration_ms']} ms"
        if summary:
            text += " · " + summary
        if row is not None:
            row.update(Text(terminal_text(text), style="#60ded3"))
            self.query_one(Transcript).changed()
        else:
            self._append_transcript(text, "#60ded3", before=self._active)

    def _open_tool(self, argument: str) -> None:
        index = (
            int(argument)
            if re.fullmatch(r"[0-9]{1,6}", argument)
            else len(self._tool_details)
            if not argument
            else 0
        )
        if not 1 <= index <= len(self._tool_details):
            self._append_transcript("No such tool result. Use /tool [number] for a visible tool.")
            return
        detail = self._tool_details[index - 1]
        self.push_screen(
            DetailView(
                f"Tool #{index}: {detail['name']}", json.dumps(detail, indent=2, ensure_ascii=True)
            )
        )

    def _start(self, label: str, operation: Callable[[], Awaitable[None]]) -> None:
        if self.operation:
            self._append_transcript(
                "Finish or cancel the current operation first (Ctrl+C).", "yellow"
            )
            return
        self.operation = label
        self._display_status()
        self._job = self.run_worker(self._run(operation), name=label, exit_on_error=False)

    async def _run(self, operation: Callable[[], Awaitable[None]]) -> None:
        try:
            await operation()
        except asyncio.CancelledError:
            if not self._leaving_genesis:
                self._append_transcript(
                    "Cancelled. Any partial response was not added to the conversation.", "yellow"
                )
        except StorageError as error:
            self.memory_status = "Storage error"
            self._append_transcript(str(error), "bold #ff9a99")
        except ProviderError as error:
            self.connection = error.kind.value.capitalize()
            self._append_transcript(f"{error.kind}: {error}", "bold #ff9a99")
        except (OSError, ValueError, ImportError):
            self.connection = "Local setup error"
            self._append_transcript(
                "Could not use the local browser, settings, or credentials.", "bold #ff9a99"
            )
        except Exception:
            self.connection = "Unexpected error"
            self._append_transcript(
                "The operation failed unexpectedly. Use /status or genesis-contact to diagnose it.",
                "bold #ff9a99",
            )
        finally:
            if self._leaving_genesis:
                self.exit()
            else:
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
            self._append_transcript(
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
            self._append_transcript("Selection is active but could not be saved locally.", "yellow")

    def _choose_model(self, model: ModelInfo) -> None:
        previous = self.model.id if self.model else None
        self.model = model
        self.preferences.provider = self.selected
        self.preferences.models[self.selected] = model.id
        self._save()
        self._display_status()
        if self.store and self.session and previous != model.id:
            self._configuration_event(f"Selected model: {self.selected} / {model.id}.")

    def _configuration_event(self, detail: str) -> None:
        self._start("Updating memory", lambda: self._write_configuration_event(detail))

    async def _write_configuration_event(self, detail: str) -> None:
        await asyncio.to_thread(self.store.event, detail, kind="configuration")

    def action_models(self) -> None:
        self._start("Loading models", lambda: self._probe(picker=True))

    def action_providers(self) -> None:
        if self.operation:
            self._append_transcript(
                "Finish or cancel the current operation first (Ctrl+C).", "yellow"
            )
            return
        choices = [
            (key, entry.label + ("" if entry.adapter else f" · {entry.problem}"))
            for key, entry in self.providers.entries.items()
        ]
        self.push_screen(Picker("Select a provider", choices, self.selected), self._choose_provider)

    def _choose_provider(self, choice: str | None) -> None:
        if choice is None or choice == self.selected:
            return
        if self.runtime.history and not self.store:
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
        self._shared_context = None
        self.model = None
        self.metrics = ""
        self.connection = "Not checked"
        self.preferences.provider = choice
        self._save()
        self._start("Checking provider", self._after_provider_switch)

    async def _after_provider_switch(self) -> None:
        if self.store and self.session:
            try:
                await self._write_configuration_event(f"Selected provider: {self.selected}.")
            except StorageError as error:
                self.memory_status = "Storage error"
                self._append_transcript(str(error), "yellow")
        await self._probe()

    async def _login(self) -> None:
        auth = self.providers.oauth
        if auth is None:
            raise ProviderError(
                ErrorKind.UNAVAILABLE, "ChatGPT OAuth is unavailable on this installation."
            )
        state = auth.status()
        if not (state["signed_in"] and state["consent"]):
            self._shared_context = None
            require_oauth_extra()
            loop = asyncio.get_running_loop()

            if self.headless:
                authorized = await self._headless_login(auth, loop, consent=state["signed_in"])
            else:

                def open_browser(url: str) -> None:
                    if not webbrowser.open(url):
                        loop.call_soon_threadsafe(self._show_browser_link, url)

                self._append_transcript(
                    "Continue with ChatGPT in the browser on this machine. Ctrl+C cancels."
                )
                authorized = await auth.login(open_browser, consent=state["signed_in"])
            if not authorized:
                raise ProviderError(
                    ErrorKind.CONSENT, "Plan usage not granted. Use /login to try again."
                )
        self._append_transcript(
            "ChatGPT plan authorized. Use /providers if ChatGPT is not selected."
        )
        if self.selected == DEFAULT_PROVIDER:
            await self._probe()

    async def _headless_login(self, auth, loop, *, consent: bool) -> bool:
        from genesis.auth.chatgpt import AUTHORIZATION_TIMEOUT

        screen = HeadlessLogin()
        await self.push_screen(screen)

        def display(url: str) -> None:
            if self.screen is not screen:
                return
            redirect = urlsplit(parse_qs(urlsplit(url).query)["redirect_uri"][0])
            port = redirect.port
            screen.details = (
                f"Callback port: {port}\n\nIn Windows PowerShell, leave this running:\n"
                f"ssh -N -o ExitOnForwardFailure=yes -p {self.ssh_port} "
                f"-L 127.0.0.1:{port}:127.0.0.1:{port} {self.ssh_user}@127.0.0.1\n\n"
                f"Then open this exact URL in the Windows browser:\n{url}"
            )
            screen.deadline = perf_counter() + AUTHORIZATION_TIMEOUT
            screen.update_display()

        try:
            return await auth.login(
                lambda url: loop.call_soon_threadsafe(display, url), consent=consent
            )
        finally:
            if self.screen is screen:
                screen.dismiss()

    def _show_browser_link(self, url: str) -> None:
        if not self._leaving_genesis and self.operation == "Signing in":
            self._append_transcript(
                f"Open on this machine before the login attempt expires:\n{url}"
            )

    async def _logout(self) -> None:
        auth = self.providers.oauth
        if auth is None:
            raise ProviderError(ErrorKind.UNAVAILABLE, "ChatGPT OAuth is unavailable.")
        revoked = await auth.logout()
        self._shared_context = None
        if self.selected == DEFAULT_PROVIDER:
            self.model = None
            self.connection = "Signed out"
        self._append_transcript(
            {
                True: "ChatGPT session revoked. Local tokens cleared.",
                False: "Local tokens cleared; revocation not confirmed. Check ChatGPT settings.",
                None: "No local ChatGPT tokens.",
            }[revoked]
        )

    async def _generate(self, prompt: str) -> None:
        assert self.model is not None
        if self.policy.forge:
            await self._check_forge()
        prior_count = len(self.runtime.history) // 2
        sent_count = len(self.runtime.context(prompt)) // 2
        turn = None
        if self.store:
            if not self.session:
                raise StorageError(
                    "No local session is available. Use /resume before sending a prompt."
                )
            turn = await asyncio.to_thread(
                self.store.begin, self.session["id"], prompt, self.selected, self.model.id
            )
        self._append_transcript(f"You\n{prompt}", "bold")
        self._active = Static(
            Text("Genesis · streaming\nWaiting for the first text…"), classes="entry"
        )
        await self.query_one("#messages", VerticalScroll).mount(self._active)
        self.query_one(Transcript).changed()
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

        async def persist(reply: str) -> None:
            if turn is not None:
                await asyncio.to_thread(self.store.finish, turn, reply, "completed")

        tool_row: Static | None = None

        async def record(item: ToolResult) -> None:
            nonlocal tool_row
            if turn is not None:
                await asyncio.to_thread(self.store.record_tool, turn, item)
            self._tool_row(vars(item), tool_row)
            tool_row = None

        async def propose(items: tuple[ToolResult, ...]) -> None:
            if turn is not None:
                await asyncio.to_thread(self.store.propose_tools, turn, items)

        def state(status: str, name: str, args: dict) -> None:
            nonlocal tool_row
            label = f"Tool · {name} · {status}"
            if tool_row is None:
                tool_row = self._append_transcript(label, "#60ded3", before=self._active)
            else:
                tool_row.update(Text(label, style="#60ded3"))

        def reset_preview() -> None:
            self._parts.clear()
            self._active.update(Text("Genesis · waiting for next response…"))
            self.query_one(Transcript).changed()
            self._dirty = False

        async def mutate(name: str, args: dict) -> str:
            if not self.policy.builder or not self.workshop or not self.store or turn is None:
                return "denied"
            try:
                proposal = await self.workshop.prepare(name, **args)
            except ProposalRejected as error:
                return error.status
            except (ValueError, OSError, TimeoutError):
                return "conflict"
            return await apply_change(
                self.workshop, self.store, proposal, self._confirm_tool, turn=turn
            )

        async def execute(name: str, args: dict, budget: int) -> dict:
            return await self._forge_execution(turn, name, args, budget)

        try:
            if self._cancel_generation or self._leaving_genesis:
                raise asyncio.CancelledError
            reply = await self.runtime.generate(
                self.model.id,
                prompt,
                append,
                persist=persist if self.store else None,
                sanitize=clean if self.store else terminal_text,
                agent=Agent(
                    self.policy,
                    self.executor,
                    limits=self.tool_limits,
                    coarse_only=self.coarse_only,
                    confirm=self._confirm_tool,
                    event=state,
                    record=record,
                    propose=propose,
                    mutation=mutate,
                    execution=execute,
                )
                if self.model.tools is True
                else None,
                on_round=reset_preview,
            )
        except (Exception, asyncio.CancelledError) as error:
            visible = clean("".join(self._parts))
            if not self._leaving_genesis:
                self._active.update(
                    Text("Genesis · INCOMPLETE\n", style="bold #ffd285").append(visible)
                )
            if turn is not None and not isinstance(error, StorageError):
                status = (
                    "cancelled"
                    if isinstance(error, asyncio.CancelledError)
                    else "interrupted"
                    if isinstance(error, ProviderError)
                    and error.kind in {ErrorKind.INCOMPLETE, ErrorKind.NETWORK}
                    else "failed"
                )
                await asyncio.to_thread(self.store.finish, turn, visible, status)
            raise
        else:
            if self.session:
                destination = (self.session["id"], self.selected)
                if self._shared_context != destination:
                    self._shared_turns.clear()
                    self._shared_context = destination
                self._shared_turns.update(range(prior_count - sent_count, prior_count + 1))
                self.memory_status = "SQLite · saved"
            self._active.update(reply_text("Genesis", reply))
            self.query_one(Transcript).changed()
            duration = perf_counter() - start
            self.metrics = f"Total {duration:.2f} s"
            if first is not None:
                self.metrics = f"First text {first:.2f} s · {self.metrics}"
            self.connection = "Response completed"
        finally:
            self._active = None
            self._dirty = False
            self._cancel_generation = False

    async def _confirm_tool(self, stage: str, name: str, data: dict) -> bool:
        answer = asyncio.get_running_loop().create_future()
        provider = self.entry.label if self.entry else self.selected
        title = (
            f"Allow this local read? Nothing is sent yet.\n{name}: {encoded(data)}"
            if stage == "read"
            else f"Send this observation to {provider}"
            + (" and save it in this transcript" if self.store else "")
            + "?\n"
            f"{name}: {encoded(data)}"
        )
        if stage == "mutation":
            title = (
                f"WORKSPACE WRITE APPROVAL\nApply {name} once?\n"
                f"Workspace: {data['workspace']}\nPath: {data['path']}\n\n"
                f"{data['preview']}\n\nTab / arrows scroll the preview; default is Deny."
            )
        elif stage == "forge_execute":
            title = f"FORGE EXECUTION APPROVAL\n{data['preview']}"
        elif stage == "forge_share":
            title = (
                f"FORGE OUTPUT SHARING\nSend this exact result to {provider}?\n{data['preview']}"
            )
        screen = ToolApproval(title, [("no", "Deny"), ("yes", "Approve this once")])
        screen.show_diff = stage == "mutation" and name in {"edit_file", "restore"}

        def done(value: str | None) -> None:
            if not answer.done():
                answer.set_result(value == "yes")

        self.push_screen(screen, done)
        try:
            return await answer
        finally:
            if self.screen is screen:
                screen.dismiss(None)
            self.query_one(Transcript).changed()

    def _send(self, raw: str) -> None:
        prompt = clean(raw) if self.store else raw
        if raw != prompt:
            self._append_transcript(
                "Recognizable credential patterns were redacted before sending or saving.", "yellow"
            )
        try:
            count = len(self.runtime.context(prompt)) // 2
        except ProviderError as error:
            self._append_transcript(str(error), "yellow")
            return

        def send(answer: str | None = "yes") -> None:
            if answer == "yes":
                kept = len(self.runtime.history) // 2
                if count < kept:
                    self._append_transcript(
                        f"Sending {count} of {kept} completed prior turns; history is unchanged."
                    )
                self._cancel_generation = False
                self._start("Generating", lambda: self._generate(prompt))

        prior = len(self.runtime.history) // 2
        if (
            self.session
            and count
            and (
                self._shared_context != (self.session["id"], self.selected)
                or not self._shared_turns.issuperset(range(prior - count, prior))
            )
        ):
            self.push_screen(
                Picker(
                    "CONTEXT SHARING (not write approval)\n"
                    f"Send to {self.entry.label}: this prompt and {count} completed prior turn(s)? "
                    "Replies may summarize tools; raw tool results and saved user memories "
                    "are not replayed.",
                    [("no", "Keep this conversation local"), ("yes", "Send this context")],
                ),
                send,
            )
        else:
            send()

    async def _resume(self, session_id: str | None = None) -> None:
        session, turns = await asyncio.to_thread(self.store.resume, session_id)
        self.session_count = len(await asyncio.to_thread(self.store.sessions))
        self.session = session
        self._shared_context = None
        self.metrics = ""
        self.runtime.restore(
            tuple(
                message
                for turn in turns
                if turn["status"] == "completed"
                for message in (
                    Message("user", turn["prompt"]),
                    Message("assistant", turn["reply"]),
                )
            )
        )
        self.memory_status = "SQLite · saved"
        self._tool_details.clear()
        await self.query_one("#messages", VerticalScroll).remove_children()
        self._append_transcript(f"Session: {session['title']}\nID: {session['id']}")
        if len(turns) > 40:
            self._append_transcript(
                "Showing the latest 40 turns. Use /export for the complete transcript.", "yellow"
            )
        for turn in turns[-40:]:
            self._append_transcript(f"You\n{turn['prompt']}", "bold")
            for item in turn["tool_calls"]:
                self._tool_row(item)
            label = "" if turn["status"] == "completed" else f" · {turn['status'].upper()}"
            header = f"Genesis · {turn['provider']} / {turn['model']}{label}"
            self._append_transcript(
                reply_text(header, turn["reply"]) if not label else f"{header}\n{turn['reply']}",
                "#60ded3",
            )

    async def _sessions(self) -> None:
        sessions = await asyncio.to_thread(self.store.sessions)
        self.session_count = len(sessions)
        if not sessions:
            self._append_transcript("No saved sessions. Use /new.")
            return
        self.push_screen(
            Picker(
                "Saved sessions · select to resume",
                [
                    (item["id"], f"{item['title']} · {item['updated_at'][:10]} · {item['id'][:8]}")
                    for item in sessions
                ],
                self.session["id"] if self.session else "",
            ),
            lambda answer: self._storage_command("/resume", answer) if answer else None,
        )

    async def _forge_status(self) -> None:
        if self.forge_client is None:
            return
        reachable = await self._check_forge()
        status = (
            "Forge lab supervisor reachable with the configured runtime."
            if reachable
            else "Forge lab supervisor unavailable or runtime incompatible."
        )
        mode = "Forge active for this process." if self.policy.forge else DISABLED_MESSAGE
        self._append_transcript(f"{status}\n{mode}", "yellow")

    async def _check_forge(self) -> bool:
        ready = self.forge_client is not None and await asyncio.to_thread(
            self.forge_client.available
        )
        if not ready and self.policy.forge:
            self.policy = replace(self.policy, forge=False)
            self._display_status()
            self._append_transcript(
                "Forge suspended: supervisor or reviewed runtime unavailable.", "yellow"
            )
        return ready

    async def _enable_forge(self) -> None:
        if (
            not self.policy.builder
            or not self.workshop
            or not self.store
            or self.coarse_only
            or not await self._check_forge()
        ):
            self._append_transcript(DISABLED_MESSAGE, "yellow")
            self._append_transcript(
                "Requires active Builder, private memory and a reviewed lab supervisor.",
                "yellow",
            )
            return
        self.policy = replace(self.policy, forge=True)
        self._display_status()
        self._append_transcript("Forge active for this process; every execution requires approval.")

    async def _forge_execution(self, turn, name: str, args: dict, budget: int) -> dict:
        client, store, workshop = self.forge_client, self.store, self.workshop
        if not self.policy.forge or not client or not store or not workshop or turn is None:
            return {"status": "denied"}
        if not await self._check_forge():
            return {"status": "sandbox_unavailable"}
        try:
            path = args["path"]
            prepared = await asyncio.to_thread(
                prepare_forge,
                workshop.workspace,
                Operation(name),
                path,
                (path, *args["dependencies"]),
                reviewed_runtime=client.runtime,
                resources=DEVELOPMENT,
            )
        except (OSError, ValueError):
            return {"status": "invalid"}
        plan = prepared.snapshot.manifest
        digest = prepared.digest
        run_id = client.new_id()
        await asyncio.to_thread(store.propose_run, run_id, turn, plan, digest, client.runtime)
        sources = "\n\n".join(
            f"{file.path} ({file.size} bytes)\n"
            f"{json.dumps(prepared.snapshot.sources[file.path].decode())}"
            for file in plan.files
        )
        details = (
            f"{name} · entry: {path}\nManifest: {plan.sha256}\nRuntime: {client.runtime}\n"
            f"Preview: {digest}\nDevelopment profile: No network; no arguments.\n"
            f"CPU: {DEVELOPMENT.cpu_quota_usec // 1000} ms / 100 ms; sampled budget "
            f"{DEVELOPMENT.cpu_budget_usec // 1000} ms. "
            f"Wall: {DEVELOPMENT.wall_seconds} s; "
            f"memory: {DEVELOPMENT.memory_bytes // 1024**2} MiB.\n"
            f"8 tasks; zero swap; 32 descriptors; 1 MiB scratch; {OUTPUT_CAP} bytes per stream.\n\n"
            f"Exact UTF-8 sources (JSON-escaped):\n{sources}"
        )
        approved = await self._confirm_tool("forge_execute", name, {"preview": details})
        await asyncio.to_thread(store.decide_run, run_id, approved)
        if not approved:
            return {"status": "denied"}
        cancel = threading.Event()
        task = asyncio.create_task(
            asyncio.to_thread(
                dispatch_forge_run,
                store,
                client,
                run_id,
                prepared,
                LocalApproval(prepared, digest),
                cancel=cancel.is_set,
            )
        )
        try:
            row = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancel.set()
            await task
            raise
        if row["result"] is None:
            await self._check_forge()
            self._append_transcript(f"Forge {run_id}: outcome uncertain. Inspect with /run.")
            return {"status": "uncertain"}
        local = json.loads(row["result"])
        self._append_transcript(
            f"Forge {run_id} · {local['status']} · {local['cleanup']}\n"
            f"stdout:\n{local['stdout']}\nstderr:\n{local['stderr']}"
        )
        shared = provider_result(local, share=True)
        shared["retryable"] = False
        wire = encoded(shared)
        if len(wire) <= budget and await self._confirm_tool("forge_share", name, {"preview": wire}):
            return shared
        return provider_result(local)

    async def _forge_history(self, run_id: str | None) -> None:
        if self.store is None:
            self._append_transcript("Forge journal unavailable: local memory required.", "yellow")
            return
        if run_id is not None and self.forge_client is not None:
            await asyncio.to_thread(reconcile_forge_run, self.store, self.forge_client, run_id)
        rows = await asyncio.to_thread(self.store.runs, run_id=run_id)
        if not rows:
            self._append_transcript(
                "No matching Forge runs." if run_id else "No Forge runs recorded."
            )
            return
        parts = ["FORGE RUN JOURNAL"]
        for row in rows:
            parts.append(f"{row['id']}  {row['operation']}  {row['entry']}  {row['status']}")
            if run_id is not None:
                parts.append(f"Manifest: {row['manifest']}\nRuntime: {row['runtime']}")
                if row["result"]:
                    result = json.loads(row["result"])
                    for key in (
                        "exit_code",
                        "wall_ms",
                        "cpu_usec",
                        "memory_peak_bytes",
                        "cleanup",
                        "status",
                        "truncated",
                    ):
                        parts.append(
                            f"{key}: {result[key] if result[key] is not None else 'unavailable'}"
                        )
                    parts.extend((f"stdout:\n{result['stdout']}", f"stderr:\n{result['stderr']}"))
        self._append_transcript("\n".join(parts))

    def _storage_command(self, command: str, argument: str = "") -> None:
        if not self.store:
            self._append_transcript("Persistent memory is disabled.", "yellow")
            return
        if command == "/delete":
            if not self.session:
                self._append_transcript("No active session to delete.", "yellow")
                return
            session_id = self.session["id"]
            self.push_screen(
                Picker(
                    "Delete this session and its messages from the live database?",
                    [("no", "Keep session"), ("yes", "Delete session")],
                ),
                lambda answer: (
                    self._start("Updating memory", lambda: self._delete(session_id))
                    if answer == "yes"
                    else None
                ),
            )
            return
        self._start("Updating memory", lambda: self._storage_action(command, argument))

    async def _delete(self, session_id: str) -> None:
        await asyncio.to_thread(self.store.delete, session_id)
        await self._resume()
        self._append_transcript(
            "Session deleted from the live database. Existing exports or backups are unchanged."
        )

    async def _storage_action(self, command: str, argument: str) -> None:
        store = self.store
        if command == "/sessions" or (command == "/resume" and not argument and self.session):
            await self._sessions()
        elif command == "/resume":
            if argument and len(argument) < 32:
                choices = [
                    item["id"]
                    for item in await asyncio.to_thread(store.sessions)
                    if item["id"].startswith(argument)
                ]
                if len(choices) != 1:
                    raise StorageError("Session prefix is unknown or ambiguous. Use /sessions.")
                argument = choices[0]
            await self._resume(argument or None)
        elif command == "/new":
            session = await asyncio.to_thread(store.new, argument or "Untitled conversation")
            await self._resume(session["id"])
        elif command in {"/rename", "/export"}:
            if not self.session:
                raise StorageError("No active session. Use /resume.")
            if command == "/rename":
                if not argument:
                    self._append_transcript("Usage: /rename NEW TITLE", "yellow")
                    return
                await asyncio.to_thread(store.rename, self.session["id"], argument)
                self.session["title"] = clean(argument)
                self._append_transcript(f"Renamed: {self.session['title']}")
            else:
                path = await asyncio.to_thread(store.export, self.session["id"], argument or "md")
                self._append_transcript(f"Exported: {path}")
        elif command == "/memory":
            records = await asyncio.to_thread(store.memories)
            self._append_transcript(
                "User memories · local only\n"
                + (
                    "\n".join(f"#{item['id']}  {item['text']}" for item in records)
                    or "No saved memories."
                )
            )
        elif command == "/remember":
            memory_id = None
            if argument.startswith("#"):
                key, _, argument = argument.partition(" ")
                if not key[1:].isascii() or not key[1:].isdigit() or len(key) > 19:
                    raise StorageError("Use /remember #ID NEW TEXT to edit a memory.")
                memory_id = int(key[1:])
            if not argument.strip():
                self._append_transcript("Usage: /remember TEXT or /remember #ID NEW TEXT", "yellow")
                return
            memory_id = await asyncio.to_thread(store.remember, argument, memory_id)
            self._append_transcript(f"Saved local memory #{memory_id}.")
        elif command == "/forget":
            key = argument.removeprefix("#")
            if not key.isascii() or not key.isdigit() or len(key) > 18:
                self._append_transcript("Usage: /forget ID", "yellow")
                return
            await asyncio.to_thread(store.forget, int(key))
            self._append_transcript(f"Forgot memory #{key}.")
        elif command == "/chronicle":
            if argument == "export":
                path = await asyncio.to_thread(store.export_chronicle)
                self._append_transcript(f"Chronicle exported: {path}")
            elif argument.startswith("add ") and argument[4:].strip():
                await asyncio.to_thread(store.event, argument[4:])
                self._append_transcript("Manual event added.")
            elif not argument:
                events = await asyncio.to_thread(store.chronicle)
                self._append_transcript(
                    "GENESIS CHRONICLE\n"
                    + "\n\n".join(
                        f"{item['at']} · {item['kind']}\n{item['detail']}\nSource: {item['source']}"
                        for item in events
                    )
                )
            else:
                self._append_transcript("Usage: /chronicle [add TEXT | export]", "yellow")
        elif command == "/backup":
            path = await asyncio.to_thread(store.backup)
            self._append_transcript(f"SQLite snapshot: {path}")

    def _new(self, answer: str | None = "yes") -> None:
        if answer == "yes":
            self.runtime.new_conversation()
            self._tool_details.clear()
            self.query_one("#messages", VerticalScroll).remove_children()
            self.metrics = ""
            self._display_status()
            self._append_transcript("New conversation. Provider and model unchanged.")

    def _leave(self) -> None:
        self._leaving_genesis = True
        if self.operation == "Generating":
            self._cancel_generation = True
            self.runtime.cancel()
            return  # The worker finalizes the turn before exiting.
        if self.store and self.operation in {"Opening memory", "Updating memory"}:
            return
        if self.operation == "Restoring file" and self._job:
            self._job.cancel()
            return
        if self._job and self.operation:
            self._job.cancel()
        self.exit()

    def action_interrupt(self) -> None:
        if self.operation == "Generating":
            self._cancel_generation = True
            self.runtime.cancel()
        elif self.store and self.operation in {"Opening memory", "Updating memory"}:
            self._append_transcript("Waiting for SQLite to finish the current operation.", "yellow")
        elif self.operation and self._job:
            self._job.cancel()
        else:
            self._leave()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        message = event.value.strip()
        if not message:
            return
        event.input.value = ""
        command, _, argument = message.partition(" ")
        if message == "/exit":
            self._leave()
        elif message == "/help":
            self._append_transcript(
                "/help  /setup  /login  /logout  /models (F2)  /providers (F3)  /status\n"
                "/new  /exit\n"
                "/sessions  /resume [ID]  /rename TITLE  /new [TITLE]  /delete  /export [md|json]\n"
                "/memory  /remember TEXT  /remember #ID TEXT  /forget ID\n"
                "/chronicle [add TEXT|export]  /backup\n"
                "/tools  /tool [number]  /permissions  /inventory  F4 System\n"
                "/workspace  /builder on|off  /changes  /restore ID\n"
                "/forge (availability only)  /runs  /run ID\n"
                "Page Up/Down browses history; Ctrl+End jumps to the latest entry.\n"
                "Ctrl+C cancels the active operation or exits when idle."
            )
        elif message == "/status":
            self._append_transcript(self._status().strip())
        elif self.operation:
            self._append_transcript("An operation is running. Use Ctrl+C to cancel it.", "yellow")
        elif command == "/tool":
            self._open_tool(argument.strip())
        elif message == "/workspace":
            active = self.executor.workspace
            candidate = self.workshop.workspace.path if self.workshop else "Unavailable / unset"
            self._append_transcript(
                f"Mode: {'Builder (approved writes only)' if self.policy.builder else 'Observer'}\n"
                f"Active: {active.path if active else 'None'}\nWorkshop candidate: {candidate}"
            )
        elif message == "/forge off":
            self.policy = replace(self.policy, forge=False)
            self._display_status()
            self._append_transcript("Forge disabled.")
        elif message == "/forge on":
            self._start("Checking Forge lab", self._enable_forge)
        elif command == "/forge":
            if not argument and self.forge_client is not None:
                self._start("Checking Forge lab", self._forge_status)
            else:
                self._append_transcript(DISABLED_MESSAGE, "yellow")
        elif message == "/runs":
            self._start("Reading Forge journal", lambda: self._forge_history(None))
        elif command == "/run":
            if valid_forge_id(argument):
                self._start("Reading Forge receipt", lambda: self._forge_history(argument))
            else:
                self._append_transcript("Usage: /run ID (full ID from /runs)", "yellow")
        elif message == "/builder off":
            self.executor = self.observer_executor
            self.policy = Policy(workspace=self.executor.workspace is not None)
            self._display_status()
            self._append_transcript("Observer mode. Mutations disabled.")
        elif message == "/builder on":
            if self.workshop and self.store and self.session and not self.coarse_only:
                self.push_screen(
                    Picker(
                        "BUILDER ACTIVATION (no write)\n"
                        f"Enable Builder for this process only?\n{self.workshop.workspace.path}",
                        [
                            ("no", "Keep Observer"),
                            ("yes", "Enable Builder"),
                        ],
                    ),
                    lambda answer: (
                        self._start("Checking Workshop", self._enable_builder)
                        if answer == "yes"
                        else None
                    ),
                )
            else:
                self._append_transcript(
                    "Builder needs a valid dedicated workspace and local memory."
                )
        elif message == "/changes" and self.workshop and self.store:
            self._start("Reading changes", self._changes)
        elif (
            command == "/restore"
            and self.policy.builder
            and re.fullmatch(r"[1-9][0-9]{0,8}", argument)
        ):
            self._start("Restoring file", lambda: self._restore_change(int(argument)))
        elif message == "/tools":
            advertised = (
                {item["name"] for item in self.policy.definitions(coarse_only=self.coarse_only)}
                if self.model and self.model.tools is True
                else set()
            )
            self._append_transcript(
                "Native tool availability\n"
                + "\n".join(
                    f"{name}: {self.policy.availability(name)}"
                    + ("" if name in advertised else " · not advertised")
                    for name in SPECS
                )
            )
        elif message == "/permissions":
            self._append_transcript(
                "Only coarse OS and root disk facts can be sent automatically. "
                "Other reads and their exact outgoing results need separate "
                "approval. "
                + (
                    "Builder: one approval per exact workspace mutation. No commands. "
                    if self.policy.builder
                    else "Observer: no writes or commands. "
                )
                + "Limits: "
                + str(self.tool_limits)
            )
        elif message == "/inventory" and self.store:
            self._start("Reading inventory", self._inventory)
        elif message == "/models":
            self.action_models()
        elif message == "/setup":
            self._show_setup()
        elif message == "/providers":
            self.action_providers()
        elif message == "/login":
            self._start("Signing in", self._login)
        elif message == "/logout":
            self._start("Signing out", self._logout)
        elif self.store and command in {
            "/sessions",
            "/resume",
            "/rename",
            "/new",
            "/delete",
            "/export",
            "/memory",
            "/remember",
            "/forget",
            "/chronicle",
            "/backup",
        }:
            self._storage_command(command, argument.strip())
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
            self._append_transcript("Unknown command. See /help.", "yellow")
        elif self.model is None:
            self._append_transcript("No active model. Try /login, /models or /providers.", "yellow")
        else:
            self._send(message)

    async def _inventory(self) -> None:
        rows = await asyncio.to_thread(self.store.inventory)
        self._append_transcript(
            "Recorded observations (not live)\n"
            + (
                "\n".join(f"{row['recorded_at']} · {row['title']}: {row['body']}" for row in rows)
                or "No recorded inventory."
            )
        )

    async def _enable_builder(self) -> None:
        try:
            await self.workshop.probe()
        except (ValueError, OSError, TimeoutError):
            self.executor = self.observer_executor
            self.policy = Policy(workspace=self.executor.workspace is not None)
            self._append_transcript(
                "Workshop rejected by the Bubblewrap probe. Observer only.", "yellow"
            )
            return
        self.executor = Executor(self.workshop.workspace)
        self.policy = Policy(workspace=True, builder=True)
        self._display_status()
        self._append_transcript("Builder enabled for this process. Forge remains unavailable.")

    async def _changes(self) -> None:
        rows = await asyncio.to_thread(self.store.workshop_changes, self.workshop.key)
        lines = []
        for row in rows:
            details = []
            start = datetime.fromisoformat(row["proposed_at"])
            if row["approved_at"]:
                approval = (datetime.fromisoformat(row["approved_at"]) - start).total_seconds()
                details.append(f"approved after {max(0, approval):.2f}s")
            if row["execution_ms"] is not None:
                details.append(f"execution {row['execution_ms']} ms")
            if row["finished_at"]:
                end = datetime.fromisoformat(row["finished_at"])
                details.append(f"{max(0, (end - start).total_seconds()):.2f}s total")
            if row["status"] in {"executing", "uncertain"}:
                details.append("verify disk manually; do not retry blindly")
            if row["recoverable"]:
                details.append(f"/restore {row['id']}")
            suffix = " · " + " · ".join(details) if details else ""
            lines.append(f"#{row['id']} {row['action']} {row['path']} · {row['status']}{suffix}")
        self.push_screen(
            DetailView("Local Workshop journal", "\n".join(lines) or "No changes yet.")
        )

    async def _restore_change(self, change: int) -> None:
        try:
            proposal = await self.workshop.prepare_restore(self.store, change)
        except (ValueError, OSError, TimeoutError):
            self._append_transcript(
                "Restore refused: the file changed or is unavailable.", "yellow"
            )
            return
        status = await apply_change(
            self.workshop, self.store, proposal, self._confirm_tool, restore=True
        )
        self._append_transcript(f"Restore: {status}. See /changes.")


async def _main(store: Store) -> None:
    path = preferences_path()
    warning = ""
    try:
        preferences = Preferences.load(path)
    except (OSError, ValueError):
        preferences = Preferences(path)
        warning = "Could not read the previous selection; existing settings were not changed."
    workspace = None
    workshop = None
    if root := os.environ.get("GENESIS_BUILDER_WORKSPACE"):
        try:
            workshop = Workshop(
                Path(root),
                (
                    store.directory,
                    path.parent,
                    Path.home() / ".config",
                    Path.home() / ".ssh",
                    Path.home() / ".local",
                    Path(__file__).parents[2],
                ),
            )
        except (ValueError, OSError):
            warning += "\nWorkshop unavailable: select an independent private directory."
    if root := os.environ.get("GENESIS_WORKSPACE"):
        try:
            workspace = Workspace(
                Path(root),
                (
                    store.directory,
                    path.parent,
                    Path.home() / ".config",
                    Path.home() / ".ssh",
                    Path.home() / ".local",
                ),
            )
            async with asyncio.timeout(5):
                await workspace.execute("list_files", ".")
        except (OSError, ValueError, TimeoutError):
            workspace = None
            warning += (
                "\nWorkspace unavailable: private dedicated directory and Bubblewrap required."
            )
    try:
        limits = Limits(
            rounds=int(os.getenv("GENESIS_TOOL_ROUNDS", "4")),
            calls=int(os.getenv("GENESIS_TOOL_CALLS", "6")),
            seconds=float(os.getenv("GENESIS_TOOL_SECONDS", "90")),
            tool_seconds=float(os.getenv("GENESIS_TOOL_CALL_SECONDS", "5")),
            output=int(os.getenv("GENESIS_TOOL_OUTPUT", "24000")),
        )
    except ValueError:
        raise SystemExit("Genesis: invalid tool limits.") from None
    forge_client = None
    forge_socket = os.getenv("GENESIS_FORGE_LAB_SOCKET")
    if forge_socket:
        try:
            forge_client = ForgeClient(
                Path(forge_socket).absolute(), os.getenv("GENESIS_FORGE_LAB_RUNTIME", "")
            )
        except ValueError:
            warning += "\nForge lab diagnostic unavailable: missing reviewed runtime fingerprint."
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), trust_env=False) as client:
        initial = os.getenv("GENESIS_PROVIDER") or None
        ssh_user = os.getenv("GENESIS_OAUTH_SSH_USER", "genesis")
        ssh_port = os.getenv("GENESIS_OAUTH_SSH_PORT", "2222")
        headless = os.getenv("GENESIS_OAUTH_HEADLESS") == "1"
        if headless and (
            not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", ssh_user)
            or not re.fullmatch(r"[0-9]{1,5}", ssh_port)
            or not 1 <= int(ssh_port) <= 65535
        ):
            raise SystemExit("Genesis: invalid headless SSH username or port.")
        app = GenesisApp(
            build_providers(client),
            preferences,
            initial=initial,
            first_setup=not (initial or preferences.provider or preferences.setup_seen),
            headless=headless,
            ssh_user=ssh_user,
            ssh_port=int(ssh_port) if headless else 2222,
            ascii_console={"ascii": True, "unicode": False}.get(os.getenv("GENESIS_CONSOLE", "")),
            warning=warning,
            store=store,
            executor=Executor(workspace),
            workshop=workshop,
            forge_client=forge_client,
            limits=limits,
            coarse_only=os.getenv("GENESIS_TOOL_COARSE_ONLY") == "1",
        )
        # Match Textual App.run(): keep its logging context active through run_async's
        # shutdown, not just the message loop. Without it, Textual prints teardown logs.
        with app._context():
            await app.run_async()

        # The Linux virtual console ignores alternate-screen switching. Once Textual
        # has restored terminal modes and drained its writer, erase the remaining UI.
        # Preserve scrollback, SSH's restored primary screen, and startup error output.
        if app.return_code == 0 and os.environ.get("TERM") == "linux" and sys.stderr.isatty():
            sys.stderr.write("\x1b[0m\x1b[H\x1b[2J")
            sys.stderr.flush()


def main() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise SystemExit("Genesis: run as a normal user, not root.")
    store = Store(data_path())
    try:
        with store.exclusive_instance():
            asyncio.run(_main(store))
    except StorageError as error:
        raise SystemExit(f"Genesis: {error}") from None
