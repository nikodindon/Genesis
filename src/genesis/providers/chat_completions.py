"""One Chat Completions adapter for both LiteLLM and llama-server."""

import json
from collections.abc import AsyncGenerator

import httpx

from genesis.providers.base import (
    Completed,
    ErrorKind,
    ModelInfo,
    ProviderError,
    Request,
    StreamEvent,
    TextDelta,
    http_error,
    json_object,
    sse_data,
)


class ChatCompletions:
    def __init__(self, client: httpx.AsyncClient, base_url: str, *, key: str = "", alias: str = ""):
        url = httpx.URL(base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ValueError("Expected an HTTP(S) API base URL without credentials or query.")
        self._client = client
        self._base_url = str(url).rstrip("/")
        self._key = key
        self._alias = alias

    def _request(self, method: str, path: str, **kwargs) -> httpx.Request:
        request = self._client.build_request(method, self._base_url + path, **kwargs)
        request.headers.pop("authorization", None)
        if self._key:
            request.headers["authorization"] = f"Bearer {self._key}"
        return request

    async def list_models(self) -> list[ModelInfo]:
        try:
            result = await self._client.send(
                self._request("GET", "/models"), auth=None, follow_redirects=False
            )
        except httpx.RequestError:
            raise ProviderError(ErrorKind.NETWORK, "Could not reach the model endpoint.") from None
        if result.status_code in {404, 405, 501} and self._alias:
            return [ModelInfo(self._alias, self._alias)]
        if not result.is_success:
            raise http_error(result.status_code)
        models = json_object(result).get("data")
        if not isinstance(models, list):
            raise ProviderError(ErrorKind.PROTOCOL, "Invalid model catalog.")
        return [
            ModelInfo(item["id"], item["id"])
            for item in models
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]
        ]

    async def stream(self, request: Request) -> AsyncGenerator[StreamEvent, None]:
        body = {
            "model": request.model,
            "messages": [{"role": msg.role, "content": msg.text} for msg in request.messages],
            "stream": True,
        }
        finish_reason = None
        try:
            response = await self._client.send(
                self._request("POST", "/chat/completions", json=body),
                auth=None,
                follow_redirects=False,
                stream=True,
            )
            try:
                if not response.is_success:
                    raise http_error(response.status_code)
                async for data in sse_data(response):
                    if data == "[DONE]":
                        if finish_reason == "stop":
                            yield Completed()
                            return
                        break
                    try:
                        event = json.loads(data)
                        if not isinstance(event, dict) or "error" in event:
                            raise ValueError
                        for choice in event.get("choices", []):
                            text = choice.get("delta", {}).get("content")
                            if isinstance(text, str) and text:
                                yield TextDelta(text)
                            finish_reason = choice.get("finish_reason") or finish_reason
                    except (ValueError, TypeError, AttributeError):
                        raise ProviderError(
                            ErrorKind.PROTOCOL, "Invalid Chat Completions event."
                        ) from None
            finally:
                await response.aclose()
        except httpx.RequestError:
            raise ProviderError(
                ErrorKind.NETWORK, "Chat Completions connection interrupted."
            ) from None
        raise ProviderError(ErrorKind.INCOMPLETE, "Chat Completions did not finish normally.")
