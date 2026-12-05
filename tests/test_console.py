import asyncio

from textual.widgets import Input, Static

from genesis.app import DetailView, GenesisApp, Transcript
from genesis.console import local_stats, reply_text, tool_summary
from genesis.preferences import Preferences
from genesis.providers.base import Completed, ModelInfo, TextDelta, ToolCall
from genesis.providers.setup import ProviderEntry, Providers
from genesis.tools.executor import Executor


def test_console_stats_and_safe_markdown(tmp_path):
    (tmp_path / "meminfo").write_text("MemTotal: 4194304 kB\nMemAvailable: 3145728 kB\n")
    (tmp_path / "cpuinfo").write_text("model name : Fixture CPU\n")
    (tmp_path / "uptime").write_text("3660.2 0")
    stats = local_stats(tmp_path, tmp_path)
    assert "Fixture CPU" in stats and "1.0 GiB / 4.0 GiB" in stats and "1h 1m" in stats
    assert "Uptime: Unavailable" in local_stats(tmp_path / "absent", tmp_path)
    result = reply_text(
        "Genesis",
        "# Heading\n\n**bold** [label](https://example.invalid)"
        "\n\n![fixture](https://example.invalid/image)\n\n\x1b[31m<script>",
    )
    assert "Heading" in result.plain and "**" not in result.plain
    assert "label" in result.plain and "https://" not in result.plain
    assert "\x1b" not in result.plain and "<script>" in result.plain
    assert "2 packages" in tool_summary({"untrusted_data": {"packages": ["a", "b"]}})


def test_compact_tool_and_dashboard_at_80_columns(tmp_path):
    class Scripted:
        async def list_models(self):
            return [ModelInfo("fixture", "Fixture", tools=True)]

        async def stream(self, request):
            if not request.exchanges:
                yield Completed((ToolCall("a", "system_info", "{}"),))
            else:
                yield TextDelta("**OK**")
                yield Completed()

    class Reader(Executor):
        async def execute(self, name, args):
            return {"os": "Fixture OS", "extra": "details only"}

    async def run():
        app = GenesisApp(
            Providers({"openai_oauth": ProviderEntry("Fixture", Scripted())}),
            Preferences(tmp_path / "prefs"),
            executor=Reader(),
            ascii_console=True,
        )
        async with app.run_test(size=(80, 25)) as pilot:
            await pilot.pause(0.15)
            assert app.screen.has_class("ascii") and not app.query_one("#sidebar").display
            app.query_one(Input).value = "fixture"
            await pilot.press("enter")
            await pilot.pause(0.2)
            lines = [w.renderable.plain for w in app.query("#messages Static").results(Static)]
            rows = [line for line in lines if line.startswith("Tool")]
            assert len(rows) == 1 and "Fixture OS" in rows[0] and "details only" not in rows[0]
            assert "Genesis\nOK" in lines
            app.query_one(Input).value = "/tool 1"
            await pilot.press("enter")
            assert isinstance(app.screen, DetailView) and "details only" in app.screen.details
            await pilot.press("escape", "f4")
            assert isinstance(app.screen, DetailView) and "Uptime:" in app.screen.details

    asyncio.run(run())


def test_transcript_follows_unless_browsing_and_recovers_after_modal(tmp_path):
    async def run():
        app = GenesisApp(Providers({}), Preferences(tmp_path / "prefs"), ascii_console=True)
        async with app.run_test(size=(80, 25)) as pilot:
            await pilot.pause()
            transcript = app.query_one(Transcript)
            for i in range(25):
                app._append_transcript(f"synthetic line {i}")
            await pilot.pause()
            assert transcript.is_vertical_scroll_end and transcript.following
            await pilot.press("pageup")
            await pilot.pause()
            assert not transcript.following
            old_y = transcript.scroll_y
            app._append_transcript("new tool result")
            await pilot.pause()
            assert transcript.scroll_y == old_y
            assert "Ctrl+End" in str(app.query_one("#new-entries", Static).renderable)
            await pilot.press("ctrl+end")
            await pilot.pause()
            assert transcript.is_vertical_scroll_end
            decision = asyncio.create_task(
                app._confirm_tool(
                    "mutation",
                    "edit_file",
                    {
                        "workspace": "/synthetic",
                        "path": "demo.txt",
                        "preview": "-old\n+[bold]new",
                    },
                )
            )
            await pilot.pause()
            review = app.screen.query_one("#observation Static", Static).renderable
            assert "+[bold]new" in review.plain and {"red", "green"} <= {
                s.style for s in review.spans
            }
            await pilot.press("escape")
            assert await decision is False
            app._append_transcript("after confirmation")
            await pilot.pause()
            assert transcript.is_vertical_scroll_end and transcript.following

    asyncio.run(run())
