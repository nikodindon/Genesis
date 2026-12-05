"""Exercise the CLI and Textual's real terminal driver, not the headless driver."""

import errno
import os
import select
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest

from genesis.memory.store import Store

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux PTY and Textual driver")


@pytest.mark.parametrize("terminal", ["linux", "xterm-256color"])
@pytest.mark.parametrize("width,height", [(80, 25), (160, 45)])
def test_exit_restores_terminal_before_returning_to_bash(tmp_path, terminal, width, height):
    import pty
    import termios

    bash = shutil.which("bash")
    if not bash or os.geteuid() == 0:
        pytest.skip("Requires Bash and an unprivileged user")
    store = Store(tmp_path / "data")
    store.initialize()
    session, _ = store.resume()
    for i in range(14):
        turn = store.begin(session["id"], f"Archived prompt {i}", "fixture", "fixture")
        store.finish(turn, "\n\n".join(["Long local reply. " * 8] * 24), "completed")
    pending = store.begin(session["id"], "Partial local prompt", "fixture", "fixture")
    store.finish(pending, "VISIBLE LOCAL TAIL", "interrupted")
    master, slave = pty.openpty()
    process = None
    try:
        termios.tcsetwinsize(slave, (height, width))
        before = termios.tcgetattr(slave)
        env = {
            "PATH": os.defpath,
            "HOME": str(tmp_path),
            "TERM": terminal,
            "LANG": "C.UTF-8",
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "GENESIS_DATA_DIR": str(tmp_path / "data"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "GENESIS_PROVIDER": "litellm",  # Unconfigured: no external calls or credentials.
        }
        process = subprocess.Popen(
            [
                bash,
                "--noprofile",
                "--norc",
                "-c",
                '"$1" -m genesis && printf "GENESIS-RETURNED-TO-BASH\\n"',
                "bash",
                sys.executable,
            ],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
        )
        output = bytearray()
        sent = False
        deadline = monotonic() + 10
        while monotonic() < deadline:
            if not select.select([master], [], [], 0.1)[0]:
                continue
            try:
                output.extend(os.read(master, 65536))
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                break
            if not sent and b"VISIBLE LOCAL TAIL" in output:
                os.write(master, b"/exit\r")
                sent = True
            if b"GENESIS-RETURNED-TO-BASH" in output:
                break

        assert sent and b"GENESIS-RETURNED-TO-BASH" in output, bytes(output[-2000:])
        assert process.wait(timeout=2) == 0
        assert termios.tcgetattr(slave) == before
        assert b"Unmount() >>>" not in output
        assert b"focus was removed" not in output
        _, restored, tail = output.rpartition(b"\x1b[?1049l")
        assert restored and b"\x1b[?25h" in tail
        if terminal == "linux":
            assert b"\x1b[0m\x1b[H\x1b[2JGENESIS-RETURNED-TO-BASH" in tail
        else:
            assert b"\x1b[2J" not in tail
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        os.close(slave)
        os.close(master)
