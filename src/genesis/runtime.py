"""Textual-independent conversation and cancellation."""

import asyncio
from collections.abc import Callable
from contextlib import aclosing

from genesis.providers.base import (
    Completed,
    ErrorKind,
    Message,
    Provider,
    ProviderError,
    Request,
    TextDelta,
)


class Runtime:
    def __init__(self, provider: Provider):
        self._provider = provider
        self._history: list[Message] = []
        self._generation: asyncio.Task[str] | None = None

    @property
    def history(self) -> tuple[Message, ...]:
        return tuple(self._history)

    def select_provider(self, provider: Provider) -> None:
        if self._generation is not None:
            raise ProviderError(ErrorKind.BUSY, "Finish or cancel the current generation first.")
        self._provider = provider

    def cancel(self) -> None:
        if self._generation is not None:
            self._generation.cancel()

    async def generate(
        self, model: str, prompt: str, on_delta: Callable[[str], None] = lambda _: None
    ) -> str:
        if self._generation is not None:
            raise ProviderError(ErrorKind.BUSY, "A generation is already running.")
        user = Message("user", prompt)
        request = Request(model, (*self.history, user))
        self._generation = asyncio.create_task(self._collect(request, on_delta))
        try:
            reply = await self._generation
            self._history.extend((user, Message("assistant", reply)))
            return reply
        finally:
            self._generation = None

    async def _collect(self, request: Request, on_delta: Callable[[str], None]) -> str:
        parts: list[str] = []
        async with aclosing(self._provider.stream(request)) as events:
            async for event in events:
                if isinstance(event, Completed):
                    return "".join(parts)
                if isinstance(event, TextDelta):
                    parts.append(event.text)
                    on_delta(event.text)
        raise ProviderError(ErrorKind.INCOMPLETE, "The stream ended without completion.")
