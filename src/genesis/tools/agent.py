"""Bind deterministic tool policy to one bounded runtime turn."""

import asyncio
import hashlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from time import perf_counter

from genesis.providers.base import ErrorKind, ProviderError, ToolCall
from genesis.tools.executor import Executor, encoded, scrub
from genesis.tools.policy import Policy
from genesis.tools.registry import FORGE, MUTATIONS, SPECS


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
    confirmation_ms: int | None = None
    execution_ms: int | None = None


Confirm = Callable[[str, str, dict], Awaitable[bool]]

_MUTATION_MESSAGE = {
    "success": "Mutation confirmed. Do not repeat it.",
    "denied": "Not authorized. Do not request it again this turn.",
    "exists": "Target already exists; nothing overwritten. Do not retry.",
    "conflict": "Preview is stale or target is unsafe. Do not repeat this proposal.",
    "limit": "Mutation quota reached. Summarize known outcomes.",
    "confinement": "Workspace isolation unavailable. Nothing applied; do not retry.",
    "uncertain": "No commit confirmation. Do not retry; user must inspect locally.",
    "duplicate": "Repeated proposal blocked. See the prior result; summarize instead.",
    "invalid": "Invalid mutation arguments. Nothing applied.",
}


@dataclass
class Agent:
    policy: Policy
    executor: Executor
    limits: Limits = Limits()
    coarse_only: bool = False
    confirm: Confirm | None = None
    event: Callable[[str, str, dict], None] = lambda *_: None
    record: Callable[[ToolResult], Awaitable[None]] | None = None
    propose: Callable[[tuple[ToolResult, ...]], Awaitable[None]] | None = None
    mutation: Callable[[str, dict], Awaitable[str]] | None = None
    execution: Callable[[str, dict, int], Awaitable[dict]] | None = None
    _mutations: int = 0
    _mutation_bytes: int = 0
    _attempts: dict[bytes, str] = field(default_factory=dict, init=False)
    _executions: set[str] = field(default_factory=set, init=False)
    _blocked: int = 0
    mutation_limit: bool = False

    @property
    def finish_mutations(self) -> bool:
        return self.mutation_limit or self._blocked >= 2

    async def propose_batch(self, calls: tuple[ToolCall, ...]) -> None:
        if self.propose:
            items = tuple(
                ToolResult(call.id, safe_name(call), {}, "proposed", {}, 0) for call in calls
            )
            journal = asyncio.create_task(self.propose(items))
            try:
                await asyncio.shield(journal)
            except asyncio.CancelledError:
                await journal
                raise

    async def handle(self, call: ToolCall, advertised: set[str], budget: int) -> ToolResult:
        start = perf_counter()
        timing: dict[str, int] = {}
        try:
            item = await self._handle(call, advertised, budget, start, timing)
        except asyncio.CancelledError:
            if self.record:
                await self.record(
                    ToolResult(
                        call.id,
                        safe_name(call),
                        {},
                        "cancelled",
                        {},
                        round((perf_counter() - start) * 1000),
                        **timing,
                    )
                )
            raise
        if self.record:
            await self.record(item)
        return item

    async def _handle(self, call, advertised, budget, start, timing) -> ToolResult:
        args: dict = {}
        name = safe_name(call)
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
                if name in FORGE:
                    outcome = {"status": "denied", "retryable": False}
                    if self.execution and self.policy.forge and self.policy.builder:
                        key = encoded([name, raw["path"], sorted(raw["dependencies"])])
                        if key in self._executions:
                            outcome = {"status": "duplicate", "retryable": False}
                        elif len(self._executions) >= 2:
                            outcome = {"status": "limit", "retryable": False}
                        else:
                            self._executions.add(key)
                            outcome = await self.execution(name, raw, budget)
                            outcome["retryable"] = False
                    return ToolResult(
                        call.id,
                        name,
                        {},
                        outcome["status"],
                        outcome,
                        round((perf_counter() - start) * 1000),
                    )
                if name in MUTATIONS:
                    status, prior = await self._mutate(name, raw, budget)
                    outcome = self._mutation_result(name, status)
                    if prior is not None:
                        outcome["prior_status"] = prior
                    return ToolResult(
                        call.id,
                        name,
                        {},
                        status,
                        outcome,
                        round((perf_counter() - start) * 1000),
                    )
                self.event("waiting", name, args)
                needs_confirmation = self.policy.availability(name).startswith("confirmation")
                if not needs_confirmation or await self._approve("read", name, args, timing):
                    await asyncio.sleep(0)
                    self.event("running", name, args)
                    try:
                        execution = perf_counter()
                        try:
                            async with asyncio.timeout(self.limits.tool_seconds):
                                observation = await self.executor.execute(name, raw)
                        finally:
                            timing["execution_ms"] = round((perf_counter() - execution) * 1000)
                        result = scrub(observation)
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
                        and not await self._approve("share", name, result, timing)
                    ):
                        status, result = "denied", {"error": "Result not approved for sharing"}
        result = (
            self._mutation_result(name, status)
            if name in MUTATIONS
            else {"status": status, "untrusted_data": result}
        )
        return ToolResult(
            call.id,
            name,
            args if status == "success" else {},
            status,
            result,
            round((perf_counter() - start) * 1000),
            **timing,
        )

    @staticmethod
    def _mutation_result(name: str, status: str) -> dict:
        return {
            "status": status,
            "operation": name,
            "applied": None if status == "uncertain" else status == "success",
            "retryable": False,
            "message": _MUTATION_MESSAGE[status],
        }

    async def _mutate(self, name: str, args: dict, budget: int) -> tuple[str, str | None]:
        if not self.policy.builder or not self.policy.workspace or not self.mutation:
            return "denied", None
        key = hashlib.sha256(encoded([name, args.get("path"), args.get("text")]).encode()).digest()
        if key in self._attempts:
            self._blocked += 1
            return "duplicate", self._attempts[key]
        size = len(args.get("text", "").encode())
        if (
            self.finish_mutations
            or budget < 256
            or self._mutations >= 3
            or self._mutation_bytes + size > 4096
        ):
            self.mutation_limit = True
            return "limit", None
        self._mutations += 1
        self._mutation_bytes += size
        self.event("awaiting local approval", name, {})
        status = await self.mutation(name, args)
        self._attempts[key] = status
        if status == "uncertain":
            self.mutation_limit = True
        return status, None

    async def _approve(self, stage: str, name: str, data: dict, timing: dict) -> bool:
        self.event(f"confirm {stage}", name, {})
        start = perf_counter()
        try:
            return bool(self.confirm and await self.confirm(stage, name, data))
        finally:
            timing["confirmation_ms"] = timing.get("confirmation_ms", 0) + round(
                (perf_counter() - start) * 1000
            )


def safe_name(call: ToolCall) -> str:
    return call.name if call.name in SPECS else "unknown_tool"


def call_ids(calls: tuple[ToolCall, ...], seen: set[str]) -> set[str]:
    ids = {call.id for call in calls}
    if (
        len(ids) != len(calls)
        or ids & seen
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", i) for i in ids)
    ):
        raise ProviderError(ErrorKind.PROTOCOL, "Invalid or repeated tool call identity.")
    return ids
