"""Local display helpers; observations here never go to a model."""

import os
import shutil
from pathlib import Path

from markdown_it import MarkdownIt
from rich.text import Text

from genesis.presentation import terminal_label, terminal_text


def gib(value: int) -> str:
    return f"{value / 1024**3:.1f} GiB"


def local_stats(proc: Path = Path("/proc"), root: Path = Path("/")) -> str:
    cpu = ram = disk = uptime = "Unavailable"
    count = os.cpu_count()
    try:
        with (proc / "cpuinfo").open(encoding="utf-8", errors="replace") as stream:
            cpu = next(
                (
                    terminal_label(line.split(":", 1)[1])[:100]
                    for line in stream.read(8192).splitlines()
                    if line.startswith("model name") and ":" in line
                ),
                cpu,
            )
    except OSError:
        pass
    try:
        fields = {}
        with (proc / "meminfo").open(encoding="utf-8") as stream:
            for line in stream.read(8192).splitlines():
                key, _, value = line.partition(":")
                if key in {"MemTotal", "MemAvailable"}:
                    fields[key] = int(value.split()[0]) * 1024
        total, available = fields["MemTotal"], fields["MemAvailable"]
        if 0 <= available <= total:
            ram = f"{gib(total - available)} / {gib(total)} used"
    except (OSError, ValueError, IndexError, KeyError):
        pass
    try:
        usage = shutil.disk_usage(root)
        disk = f"{gib(usage.free)} / {gib(usage.total)} free"
    except OSError:
        pass
    try:
        with (proc / "uptime").open(encoding="utf-8") as stream:
            minutes = int(float(stream.read(128).split()[0])) // 60
        days, minutes = divmod(minutes, 1440)
        hours, minutes = divmod(minutes, 60)
        uptime = f"{days}d {hours}h {minutes}m"
    except (OSError, ValueError, IndexError, OverflowError):
        pass
    return (
        f"CPU: {cpu}\nLogical CPUs: {count if count is not None else 'Unavailable'}\n"
        f"RAM: {ram}\nRoot disk: {disk}\nUptime: {uptime}"
    )


def reply_text(header: str, raw: str) -> Text:
    """Render a safe subset: no link targets, files, raw HTML or terminal escapes."""
    body = terminal_text(raw)
    out = Text(terminal_text(header) + "\n", style="")
    if len(body) > 48_000:
        return out.append(body)
    parser = MarkdownIt("commonmark", {"html": False, "maxNesting": 12})
    blocks = []
    for token in parser.parse(body):
        if token.type.endswith("_open"):
            blocks.append(token.type)
            if token.type == "list_item_open":
                out.append("- ")
        elif token.type.endswith("_close"):
            if blocks:
                blocks.pop()
            if token.type in {"heading_close", "paragraph_close", "blockquote_close"}:
                out.append("\n")
        elif token.type in {"fence", "code_block"}:
            out.append(token.content.rstrip("\n") + "\n", "cyan")
        elif token.type == "hr":
            out.append("---\n")
        elif token.type == "inline":
            styles = ["bold"] if "heading_open" in blocks else []
            for child in token.children or ():
                kind = child.type
                if kind in {"strong_open", "em_open"}:
                    styles.append("bold" if kind == "strong_open" else "italic")
                elif kind in {"strong_close", "em_close"} and styles:
                    styles.pop()
                elif kind in {"softbreak", "hardbreak"}:
                    out.append("\n")
                elif kind in {"text", "code_inline", "image"}:
                    out.append(
                        terminal_text(child.content),
                        "cyan" if kind == "code_inline" else " ".join(styles),
                    )
    out.rstrip()
    return out


def tool_summary(result: dict) -> str:
    data = result.get("untrusted_data")
    if not isinstance(data, dict):
        return ""
    facts = []
    for key in (
        "os",
        "architecture",
        "logical_cpus",
        "ram_bytes",
        "total_bytes",
        "free_bytes",
        "entries",
        "interfaces",
        "packages",
        "text",
        "error",
    ):
        value = data.get(key)
        if key.endswith("_bytes") and type(value) is int:
            facts.append(f"{key.removesuffix('_bytes')}: {gib(value)}")
        elif isinstance(value, list):
            facts.append(f"{len(value)} {key}")
        elif key == "text" and isinstance(value, str):
            facts.append(f"{len(value)} chars")
        elif isinstance(value, (str, int)):
            facts.append(terminal_label(str(value))[:80])
    return " · ".join(facts + (["truncated"] if data.get("truncated") else []))
