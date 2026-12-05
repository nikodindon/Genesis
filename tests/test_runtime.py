import asyncio

import pytest

from genesis.providers.base import Completed, ErrorKind, ModelInfo, ProviderError, TextDelta
from genesis.runtime import Runtime


class FakeProvider:
    def __init__(self, *, complete=True, pause=False):
        self.complete = complete
        self.pause = pause
        self.requests = []
        self.started = asyncio.Event()
        self.closed = False

    async def list_models(self):
        return [ModelInfo("fake", "Fake")]

    async def stream(self, request):
        self.requests.append(request)
        try:
            yield TextDelta("Hel")
            self.started.set()
            if self.pause:
                await asyncio.Future()
            yield TextDelta("lo")
            if self.complete:
                yield Completed()
        finally:
            self.closed = True


def test_stream_and_explicit_provider_switch_preserve_history():
    async def run():
        first, second = FakeProvider(), FakeProvider()
        runtime = Runtime(first)
        deltas = []
        assert await runtime.generate("fake", "One", deltas.append) == "Hello"
        assert deltas == ["Hel", "lo"] and first.closed
        history = runtime.history
        runtime.select_provider(second)
        await runtime.generate("fake", "Two")
        assert second.requests[0].messages[:-1] == history

    asyncio.run(run())


def test_incomplete_stream_is_not_committed_to_history():
    async def run():
        provider = FakeProvider(complete=False)
        runtime = Runtime(provider)
        with pytest.raises(ProviderError) as error:
            await runtime.generate("fake", "One")
        assert error.value.kind == ErrorKind.INCOMPLETE
        assert not runtime.history and provider.closed

    asyncio.run(run())


def test_cancel_closes_stream_and_runtime_is_reusable():
    async def run():
        provider = FakeProvider(pause=True)
        runtime = Runtime(provider)
        task = asyncio.create_task(runtime.generate("fake", "One"))
        await asyncio.wait_for(provider.started.wait(), 1)
        with pytest.raises(ProviderError) as error:
            runtime.select_provider(FakeProvider())
        assert error.value.kind == ErrorKind.BUSY
        runtime.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not runtime.history and provider.closed
        runtime.select_provider(FakeProvider())
        assert await runtime.generate("fake", "Two") == "Hello"

    asyncio.run(run())
