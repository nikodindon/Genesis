import asyncio
import json

import httpx
import pytest

from genesis.providers.base import Completed, ErrorKind, Message, ProviderError, Request, TextDelta
from genesis.providers.chat_completions import ChatCompletions
from genesis.providers.openai_oauth import OpenAIOAuth, _tool_capability


def test_exact_verified_tools_and_catalog_precedence():
    sol = {"slug": "gpt-6.2-sol"}
    assert _tool_capability(sol)["tools"] is True
    assert "2026-12-05" in _tool_capability(sol)["tool_evidence"]
    assert _tool_capability(dict(sol, supports_function_calling=False))["tools"] is False
    assert _tool_capability({"slug": "gpt-6.2-other"}) == {}
    assert _tool_capability({"slug": "other", "supports_function_calling": True}) == {
        "tools": True,
        "tool_evidence": "provider catalog",
    }


REQUEST = Request("listed", (Message("user", "Hello"),))


async def token():
    return "mock-oauth-value"


def test_catalog_and_fixed_openai_endpoint_with_no_redirect():
    def send(request):
        assert str(request.url) == "https://api.openai.com/v1/models"
        assert request.headers["authorization"] == "Bearer mock-oauth-value"
        return httpx.Response(
            200,
            json={
                "models": [
                    {"visibility": "hidden", "slug": "hidden"},
                    {"visibility": "list", "slug": "listed", "display_name": "Listed"},
                ]
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            models = await OpenAIOAuth(client, token).list_models()
            assert [(model.id, model.name, model.tools) for model in models] == [
                ("listed", "Listed", None)
            ]

    asyncio.run(run())


def test_tokens_do_not_follow_redirects():
    contacted = []

    def send(request):
        contacted.append(request.url.host)
        return httpx.Response(307, headers={"Location": "https://example.org/"})

    async def run():
        transport = httpx.MockTransport(send)
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            with pytest.raises(ProviderError):
                await OpenAIOAuth(client, token).list_models()

    asyncio.run(run())
    assert contacted == ["api.openai.com"]


@pytest.mark.parametrize(
    ("tail", "kind"),
    [
        ('data: {"type":"response.completed"}\n\n', None),
        ('data: {"type":"response.completed"}\n', ErrorKind.INCOMPLETE),
        ('data: {"type":"response.incomplete"}\n\n', ErrorKind.INCOMPLETE),
        (
            'data: {"type":"response.failed","response":{"error":'
            '{"code":"subscription_sharing_usage_limit_exceeded"}}}\n\n',
            ErrorKind.QUOTA,
        ),
        ("data: not json\n\n", ErrorKind.PROTOCOL),
    ],
)
def test_openai_responses_stream(tail, kind):
    def send(request):
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["authorization"] == "Bearer mock-oauth-value"
        assert json.loads(request.content) == {
            "input": [{"role": "user", "content": "Hello"}],
            "model": "listed",
            "store": False,
            "stream": True,
        }
        return httpx.Response(
            200,
            text='data: {"type":"response.output_text.delta",\ndata: "delta":"Hello"}\n\n' + tail,
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            events = []
            try:
                async for event in OpenAIOAuth(client, token).stream(REQUEST):
                    events.append(event)
            except ProviderError as error:
                assert error.kind == kind
                assert events == [TextDelta("Hello")]
            else:
                assert kind is None and events == [TextDelta("Hello"), Completed()]

    asyncio.run(run())


def test_two_chat_completions_configurations_are_independent():
    def send(request):
        if request.url.host == "lite.test":
            assert request.headers["authorization"] == "Bearer mock-lan-key"
        else:
            assert "authorization" not in request.headers
        if request.url.path == "/v1/models":
            return httpx.Response(404)
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["model"] == "listed"
        return httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"content":"Hello"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(send),
            headers={"Authorization": "Bearer unrelated-mock-header"},
            auth=("unused", "unused"),
        ) as client:
            for name, key in (("lite", "mock-lan-key"), ("llama", "")):
                provider = ChatCompletions(
                    client, f"http://{name}.test/v1", key=key, alias="listed"
                )
                assert (await provider.list_models())[0].id == "listed"
                assert [event async for event in provider.stream(REQUEST)] == [
                    TextDelta("Hello"),
                    Completed(),
                ]

    asyncio.run(run())
