"""Bind deterministic tool policy to one bounded runtime turn."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import perf_counter

from genesis.providers.base import ErrorKind, ProviderError, ToolCall
from genesis.tools.executor import Executor, encoded, scrub
from genesis.tools.policy import Policy
from genesis.tools.registry import SPECS


@dataclass(frozen=True)
class Limits:
    rounds: int = 4
    calls: int = 6
    seconds: float = 90
    tool_seconds: float = 5
    output: int = 24_000

    def __post_init__(self):
        if not (
            1 <= self.rounds <= 10
            and 1 <= self.calls <= 16
            and 1 <= self.seconds <= 180
            and 0 < self.tool_seconds <= 15
            and 1024 <= self.output <= 48_000
        ):
            raise ValueError("Unsafe agent limits")


@dataclass(frozen=True)
class ToolResult:
    id: str
    name: str
    arguments: dict
    status: str
    result: dict
    duration_ms: int


Confirm = Callable[[str, str, dict], Awaitable[bool]]


@dataclass
class Agent:
    policy: Policy
    executor: Executor
    limits: Limits = Limits()
    coarse_only: bool = False
    confirm: Confirm | None = None
    event: Callable[[str, str, dict], None] = lambda *_: None
    record: Callable[[ToolResult], Awaitable[None]] | None = None

    async def handle(self, call: ToolCall, advertised: set[str], budget: int) -> ToolResult:
        start = perf_counter()
        args: dict = {}
        name = call.name if call.name in SPECS else "unknown_tool"
        spec = SPECS.get(call.name)
        status, result = "denied", {"error": "Tool unavailable or not authorized"}
        if spec and call.name in advertised:
            try:
                raw = spec.validate(call.arguments)
                args = scrub(raw)
                if args != raw:
                    args = {}
                    raise ValueError
            except (ValueError, RecursionError):
                status, result = "invalid", {"error": "Invalid tool arguments"}
            else:
                self.event("waiting", name, args)
                needs_confirmation = self.policy.availability(name).startswith("confirmation")
                if not needs_confirmation or await self._approve("read", name, args):
                    await asyncio.sleep(0)
                    self.event("running", name, args)
                    try:
                        async with asyncio.timeout(self.limits.tool_seconds):
                            result = scrub(await self.executor.execute(name, raw))
                        status = "success"
                    except TimeoutError:
                        status, result = "timeout", {"error": "Tool deadline exceeded"}
                    except (OSError, ValueError, RuntimeError):
                        status, result = "error", {"error": "Local read unavailable or denied"}
                    if len(encoded(result)) + 96 > budget:
                        status, result = "error", {"error": "Tool output limit exceeded"}
                    if (
                        status == "success"
                        and needs_confirmation
                        and not await self._approve("share", name, result)
                    ):
                        status, result = "denied", {"error": "Result not approved for sharing"}
        result = {"status": status, "untrusted_data": result}
        item = ToolResult(
            call.id, name, args, status, result, round((perf_counter() - start) * 1000)
        )
        if self.record:
            await self.record(item)
        return item

    async def _approve(self, stage: str, name: str, data: dict) -> bool:
        self.event("confirmation", name, {})
        return bool(self.confirm and await self.confirm(stage, name, data))


def call_ids(calls: tuple[ToolCall, ...], seen: set[str]) -> set[str]:
    ids = {call.id for call in calls}
    if (
        len(ids) != len(calls)
        or ids & seen
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", i) for i in ids)
    ):
        raise ProviderError(ErrorKind.PROTOCOL, "Invalid or repeated tool call identity.")
    return ids
