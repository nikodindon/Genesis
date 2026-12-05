"""Initial Genesis terminal interface prototype.

This is intentionally only a UI shell. LLM providers, memory, and agent tools
will be added as separate modules in later milestones.
"""

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Header, Input, Label, RichLog, Static


class GenesisApp(App[None]):
    """Genesis welcome console."""

    TITLE = "GENESIS"
    SUB_TITLE = "An operating system that grows with you"

    CSS = """
    Screen {
        background: #10151b;
        color: #d7e0e8;
    }

    #topline {
        height: 3;
        padding: 1 2;
        color: #9bd6bd;
        text-style: bold;
    }

    #layout {
        height: 1fr;
        padding: 0 1;
    }

    #conversation {
        width: 3fr;
        border: round #426b62;
        padding: 1;
    }

    #sidebar {
        width: 1fr;
        border: round #344653;
        padding: 1;
        margin-left: 1;
    }

    #messages {
        height: 1fr;
        scrollbar-gutter: stable;
    }

    #prompt {
        dock: bottom;
        margin: 1 0 0 0;
    }

    .muted {
        color: #8495a5;
    }

    .accent {
        color: #9bd6bd;
        text-style: bold;
    }
    """

    BINDINGS = [
        ("ctrl+c", "quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("◆ GENESIS  /  THE SEED", id="topline")
        with Horizontal(id="layout"):
            with Vertical(id="conversation"):
                yield Label("Conversation", classes="accent")
                yield RichLog(id="messages", wrap=True, markup=True)
                yield Input(
                    placeholder="Tell Genesis what you want to build...",
                    id="prompt",
                )
            with Vertical(id="sidebar"):
                yield Label("SYSTEM", classes="accent")
                yield Static("● Runtime      [yellow]NOT CONNECTED[/]")
                yield Static("● LLM provider [yellow]NOT CONFIGURED[/]")
                yield Static("● Memory       [yellow]NOT INITIALIZED[/]")
                yield Static("")
                yield Label("FIRST STEPS", classes="accent")
                yield Static("1. Connect an LLM provider")
                yield Static("2. Initialize persistent memory")
                yield Static("3. Give Genesis its first tools")
                yield Static("")
                yield Label("STATUS", classes="accent")
                yield Static("Prototype 0.1.0")
                yield Static("Agent execution is not implemented.", classes="muted")
        yield Footer()

    def on_mount(self) -> None:
        log = self.query_one("#messages", RichLog)
        log.write("[bold #9bd6bd]Genesis[/bold #9bd6bd]")
        log.write("Welcome. This environment is still a seed.")
        log.write("")
        log.write(
            "[#8495a5]The console is ready, but no LLM or agent runtime is connected yet.[/#8495a5]"
        )
        self.query_one("#prompt", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        message = event.value.strip()
        if not message:
            return

        log = self.query_one("#messages", RichLog)
        log.write(f"[bold #d7e0e8]You[/bold #d7e0e8]: {message}")
        log.write(
            "[yellow]Genesis runtime is not connected yet. "
            "This input loop is a UI placeholder.[/yellow]"
        )
        log.write("")
        event.input.value = ""


def main() -> None:
    GenesisApp().run()
