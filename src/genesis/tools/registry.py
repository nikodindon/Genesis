"""Fixed tool registry. Disabled entries are never dispatched or advertised."""

from genesis.tools.schema import ToolSpec

_OUTCOME = (
    " Use the returned outcome as authoritative. Do not repeat a proposal when retryable is false."
)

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
        ToolSpec(
            "create_directory",
            "Propose a new workspace directory. No parents are created." + _OUTCOME,
            ("path",),
        ),
        ToolSpec(
            "write_file",
            "Propose a new workspace file. Never overwrites." + _OUTCOME,
            ("path", "text"),
        ),
        ToolSpec(
            "edit_file",
            "Propose full replacement of an existing text file, with local diff "
            "and a snapshot precondition checked after approval." + _OUTCOME,
            ("path", "text"),
        ),
        ToolSpec("run_command", "Reserved: structured program execution (disabled)."),
        ToolSpec(
            "check_python",
            "Check Python syntax with Forge. Requires local approval.",
            ("path", "dependencies"),
        ),
        ToolSpec(
            "run_python",
            "Run a frozen Python entry with Forge. Requires local approval.",
            ("path", "dependencies"),
        ),
        ToolSpec(
            "run_tests",
            "Run unittest tests from one entry with Forge. Requires local approval.",
            ("path", "dependencies"),
        ),
    )
}
WORKSPACE_TOOLS = frozenset({"list_files", "read_file"})
MUTATIONS = frozenset({"create_directory", "write_file", "edit_file"})
FORGE = frozenset({"check_python", "run_python", "run_tests"})
DISABLED = frozenset({"run_command"})
