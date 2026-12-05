import asyncio
import json
import os
from types import SimpleNamespace

from genesis.first_contact import _connect_login


def test_ssh_json_uses_actual_port_and_cancels_on_disconnect(monkeypatch, capsys):
    read_fd, write_fd = os.pipe()

    async def run():
        sent = asyncio.Event()
        stopped = asyncio.Event()

        class Fake:
            async def login(self, present, *, consent):
                try:
                    present(
                        "https://auth.openai.com/api/accounts/authorize?"
                        "redirect_uri=http%3A%2F%2F127.0.0.1%3A43210%2Fauth%2Fcallback"
                    )
                    sent.set()
                    await asyncio.Future()
                finally:
                    stopped.set()

        task = asyncio.create_task(_connect_login(Fake(), consent=False))
        await asyncio.wait_for(sent.wait(), 2)
        record = json.loads(capsys.readouterr().out)
        assert record["version"] == 1 and record["event"] == "authorize"
        assert record["port"] == 43210 and record["expires_in"] == 180
        os.close(write_fd)
        assert await asyncio.wait_for(task, 2) == 130 and stopped.is_set()

    with os.fdopen(read_fd, "rb") as stream:
        monkeypatch.setattr("sys.stdin", SimpleNamespace(buffer=stream))
        asyncio.run(run())
