"""Textual-independent conversation and cancellation."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import aclosing

from genesis.providers.base import (
    Completed,
    ErrorKind,
    Message,
    ModelInfo,
    Provider,
    ProviderError,
    Request,
    TextDelta,
)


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
    ) -> str:
        if self._generation is not None:
            raise ProviderError(ErrorKind.BUSY, "A generation is already running.")
        user = Message("user", prompt)
        request = Request(model, (*self.context(prompt), user))
        self._generation = asyncio.create_task(self._collect(request, on_delta))
        try:
            reply = sanitize(await self._generation)
            if persist:
                await persist(reply)
            self._history.extend((user, Message("assistant", reply)))
            return reply
        finally:
            self._generation = None

    async def _collect(self, request: Request, on_delta: Callable[[str], None]) -> str:
        parts: list[str] = []
        async with aclosing(self._active_provider().stream(request)) as events:
            async for event in events:
                if isinstance(event, Completed):
                    return "".join(parts)
                if isinstance(event, TextDelta):
                    parts.append(event.text)
                    on_delta(event.text)
        raise ProviderError(ErrorKind.INCOMPLETE, "The stream ended without completion.")
