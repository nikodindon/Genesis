"""Bounded dispatch for fixed collectors and the isolated workspace worker."""

import asyncio
import json

from genesis.memory.privacy import redact
from genesis.presentation import terminal_text
from genesis.tools.collectors import COLLECTORS
from genesis.tools.workspace import Workspace


def scrub(value):
    if isinstance(value, str):
        return redact(terminal_text(value))
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()}
    return value


class Executor:
    def __init__(self, workspace: Workspace | None = None):
        self.workspace = workspace

    async def execute(self, name: str, args: dict) -> dict:
        if name in COLLECTORS:
            return await asyncio.to_thread(COLLECTORS[name])
        if self.workspace is not None and name in {"read_file", "list_files"}:
            return await self.workspace.execute(name, args["path"])
        raise ValueError("Tool disabled")


def encoded(value: dict | list) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))
