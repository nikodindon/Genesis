"""One Chat Completions adapter for both LiteLLM and llama-server."""

import json
from collections.abc import AsyncGenerator

import httpx

from genesis.providers.base import (
    FINAL_TOOL_INSTRUCTIONS,
    TOOL_INSTRUCTIONS,
    Completed,
    ErrorKind,
    ModelInfo,
    ProviderError,
    Request,
    StreamEvent,
    TextDelta,
    ToolCall,
    http_error,
    json_object,
    sse_data,
)
from genesis.tools.schema import MAX_ARGUMENTS


class ChatCompletions:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        *,
        key: str = "",
        alias: str = "",
        tool_models: frozenset[str] = frozenset(),
    ):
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
        self._tool_models = tool_models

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
            return [ModelInfo(self._alias, self._alias, tools=self._alias in self._tool_models)]
        if not result.is_success:
            raise http_error(result.status_code)
        models = json_object(result).get("data")
        if not isinstance(models, list):
            raise ProviderError(ErrorKind.PROTOCOL, "Invalid model catalog.")
        return [
            ModelInfo(
                item["id"],
                item["id"],
                tools=item["id"] in self._tool_models
                or item.get("supports_function_calling") is True,
            )
            for item in models
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]
        ]

    async def stream(self, request: Request) -> AsyncGenerator[StreamEvent, None]:
        body = {
            "model": request.model,
            "messages": [{"role": msg.role, "content": msg.text} for msg in request.messages],
            "stream": True,
        }
        if request.tools:
            body["tools"] = [{"type": "function", "function": tool} for tool in request.tools]
        if request.tools or request.finalizing:
            instructions = TOOL_INSTRUCTIONS
            if request.finalizing:
                instructions += " " + FINAL_TOOL_INSTRUCTIONS
            body["messages"].insert(0, {"role": "system", "content": instructions})
            for exchange in request.exchanges:
                body["messages"].append(
                    {
                        "role": "assistant",
                        "content": exchange.text or None,
                        "tool_calls": [
                            {
                                "id": call.id,
                                "type": "function",
                                "function": {"name": call.name, "arguments": call.arguments},
                            }
                            for call in exchange.calls
                        ],
                    }
                )
                body["messages"].extend(
                    {"role": "tool", "tool_call_id": call.id, "content": output}
                    for call, output in zip(exchange.calls, exchange.outputs, strict=True)
                )
        finish_reason = None
        fragments: dict[int, list[str]] = {}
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
                        if finish_reason == "stop" and not fragments:
                            yield Completed()
                            return
                        if (
                            finish_reason == "tool_calls"
                            and fragments
                            and all(all(v) for v in fragments.values())
                        ):
                            yield Completed(
                                tuple(ToolCall(*fragments[i]) for i in sorted(fragments))
                            )
                            return
                        break
                    try:
                        event = json.loads(data)
                        if not isinstance(event, dict) or "error" in event:
                            raise ValueError
                        for choice in event.get("choices", []):
                            if choice.get("index", 0) != 0:
                                raise ValueError
                            delta = choice.get("delta", {})
                            text = delta.get("content")
                            if isinstance(text, str) and text:
                                yield TextDelta(text)
                            for item in delta.get("tool_calls") or []:
                                index = item.get("index")
                                if (
                                    not request.tools
                                    or finish_reason is not None
                                    or type(index) is not int
                                    or not 0 <= index < 16
                                    or item.get("type", "function") != "function"
                                ):
                                    raise ValueError
                                fields = fragments.setdefault(index, ["", "", ""])
                                function = item.get("function") or {}
                                for i, value in enumerate(
                                    (
                                        item.get("id"),
                                        function.get("name"),
                                        function.get("arguments"),
                                    )
                                ):
                                    if value is not None:
                                        if not isinstance(value, str):
                                            raise ValueError
                                        fields[i] += value
                                        if len(fields[i]) > (MAX_ARGUMENTS if i == 2 else 128):
                                            raise ValueError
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
