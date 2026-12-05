"""Fixed tool registry. Disabled entries are never dispatched or advertised."""

from genesis.tools.schema import ToolSpec

SPECS = {
    tool.name: tool
    for tool in (
        ToolSpec("system_info", "Read OS, CPU architecture, logical CPU count, and RAM."),
        ToolSpec("disk_info", "Read total and available bytes of the Linux root filesystem."),
        ToolSpec("network_info", "Read local interface names and link states without addresses."),
        ToolSpec("list_packages", "Read a bounded sample of installed Debian package names."),
        ToolSpec(
            "list_files",
            "List files in a relative workspace directory; use '.' for its root.",
            ("path",),
        ),
        ToolSpec("read_file", "Read a bounded UTF-8 text file inside the workspace.", ("path",)),
        ToolSpec("write_file", "Reserved: workspace writes (disabled).", ("path", "text")),
        ToolSpec("run_command", "Reserved: structured program execution (disabled)."),
    )
}
WORKSPACE_TOOLS = frozenset({"list_files", "read_file"})
DISABLED = frozenset({"write_file", "run_command"})
