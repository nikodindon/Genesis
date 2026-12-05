"""Textual-independent conversation and cancellation."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import replace

from genesis.providers.base import (
    Completed,
    ErrorKind,
    Message,
    ModelInfo,
    Provider,
    ProviderError,
    Request,
    TextDelta,
    ToolCall,
    ToolExchange,
)
from genesis.tools.agent import Agent, call_ids
from genesis.tools.executor import encoded


class Runtime:
    MAX_CONTEXT_CHARS = 24_000
    MAX_CONTEXT_TURNS = 12

    def __init__(self, provider: Provider | None):
        self._provider = provider
        self._history: list[Message] = []
        self._generation: asyncio.Task[str] | None = None

    @property
    def history(self) -> tuple[Message, ...]:
        return tuple(self._history)

    def select_provider(self, provider: Provider | None) -> None:
        if self._generation is not None:
            raise ProviderError(ErrorKind.BUSY, "Finish or cancel the current generation first.")
        self._provider = provider

    def new_conversation(self) -> None:
        self.restore(())

    def restore(self, history: tuple[Message, ...]) -> None:
        if self._generation is not None:
            raise ProviderError(ErrorKind.BUSY, "Finish or cancel the current generation first.")
        self._history = list(history)

    def context(self, prompt: str) -> tuple[Message, ...]:
        remaining = self.MAX_CONTEXT_CHARS - len(prompt)
        if remaining < 0:
            raise ProviderError(
                ErrorKind.UNSUPPORTED, "The prompt exceeds the context character limit."
            )
        start = len(self._history)
        for _ in range(self.MAX_CONTEXT_TURNS):
            if start < 2:
                break
            size = len(self._history[start - 2].text) + len(self._history[start - 1].text)
            if size > remaining:
                break
            remaining -= size
            start -= 2
        return tuple(self._history[start:])

    def _active_provider(self) -> Provider:
        if self._provider is None:
            raise ProviderError(ErrorKind.UNAVAILABLE, "The selected provider is not configured.")
        return self._provider

    async def list_models(self) -> list[ModelInfo]:
        return await self._active_provider().list_models()

    def cancel(self) -> None:
        if self._generation is not None:
            self._generation.cancel()

    async def generate(
        self,
        model: str,
        prompt: str,
        on_delta: Callable[[str], None] = lambda _: None,
        *,
        persist: Callable[[str], Awaitable[None]] | None = None,
        sanitize: Callable[[str], str] = lambda text: text,
        agent: Agent | None = None,
        on_round: Callable[[], None] = lambda: None,
    ) -> str:
        if self._generation is not None:
            raise ProviderError(ErrorKind.BUSY, "A generation is already running.")
        user = Message("user", prompt)
        request = Request(model, (*self.context(prompt), user))
        self._generation = asyncio.create_task(self._run(request, on_delta, agent, on_round))
        try:
            reply = sanitize(await self._generation)
            if persist:
                await persist(reply)
            self._history.extend((user, Message("assistant", reply)))
            return reply
        finally:
            self._generation = None

    async def _run(self, request, on_delta, agent: Agent | None, on_round) -> str:
        if agent is None:
            text, completion, _ = await self._collect(request, on_delta, None)
            if completion.calls:
                raise ProviderError(ErrorKind.PROTOCOL, "Unexpected tool calls.")
            return text

        definitions = agent.policy.definitions(coarse_only=agent.coarse_only)
        advertised = {definition["name"] for definition in definitions}
        seen: set[str] = set()
        remaining = agent.limits.output
        request = replace(request, tools=definitions)
        mutation_seen = False

        async def conclude():
            on_round()
            text, completion, _ = await self._collect(
                replace(request, tools=(), finalizing=True), on_delta, remaining
            )
            if completion.calls or not text.strip():
                raise ProviderError(
                    ErrorKind.INCOMPLETE, "No final text; inspect local tool results."
                )
            return text

        try:
            async with asyncio.timeout(agent.limits.seconds):
                for round_index in range(agent.limits.rounds + 1):
                    text, completion, remaining = await self._collect(request, on_delta, remaining)
                    if not completion.calls:
                        return text
                    ids = call_ids(completion.calls, seen)
                    if round_index == agent.limits.rounds or len(seen | ids) > agent.limits.calls:
                        if mutation_seen:
                            return await conclude()
                        raise ProviderError(
                            ErrorKind.INCOMPLETE, "Tool iteration or call limit reached."
                        )
                    # Bound provider replay (including opaque reasoning) before dispatch.
                    replay_size = len(encoded(list(completion.replay))) if completion.replay else 0
                    if replay_size + 256 * len(ids) >= remaining:
                        raise ProviderError(ErrorKind.INCOMPLETE, "Tool output budget exhausted.")
                    remaining -= replay_size
                    seen.update(ids)
                    await agent.propose_batch(completion.calls)
                    outputs, calls = [], []
                    for call in completion.calls:
                        await asyncio.sleep(
                            0
                        )  # Yield before any new action, including after approval.
                        reserve = 256 * (len(ids) - len(outputs) - 1)
                        result = await agent.handle(call, advertised, remaining - reserve)
                        mutation_seen |= agent.policy.builder and "applied" in result.result
                        output = encoded(result.result)
                        if len(output) + reserve > remaining:
                            raise ProviderError(
                                ErrorKind.INCOMPLETE, "Tool output budget exhausted."
                            )
                        remaining -= len(output)
                        outputs.append(output)
                        calls.append(ToolCall(call.id, result.name, encoded(result.arguments)))
                    safe_calls = {call.id: call for call in calls}
                    replay = tuple(
                        dict(
                            item,
                            name=safe_calls[item["call_id"]].name,
                            arguments=safe_calls[item["call_id"]].arguments,
                        )
                        if item.get("type") == "function_call"
                        else item
                        for item in completion.replay
                    )
                    exchange = ToolExchange(tuple(calls), tuple(outputs), text, replay)
                    request = replace(request, exchanges=(*request.exchanges, exchange))
                    if mutation_seen and (
                        agent.finish_mutations
                        or len(seen) == agent.limits.calls
                        or round_index + 1 == agent.limits.rounds
                    ):
                        return await conclude()
                    on_round()
        except TimeoutError:
            raise ProviderError(ErrorKind.INCOMPLETE, "Agent turn deadline exceeded.") from None
        raise AssertionError("Agent loop ended without a result")

    async def _collect(self, request, on_delta, remaining: int | None):
        parts: list[str] = []
        async with aclosing(self._active_provider().stream(request)) as events:
            async for event in events:
                if isinstance(event, Completed):
                    return "".join(parts), event, remaining
                if isinstance(event, TextDelta):
                    if remaining is not None:
                        remaining -= len(event.text)
                        if remaining < 0:
                            raise ProviderError(ErrorKind.INCOMPLETE, "Agent output limit reached.")
                    parts.append(event.text)
                    on_delta(event.text)
        raise ProviderError(ErrorKind.INCOMPLETE, "The stream ended without completion.")
