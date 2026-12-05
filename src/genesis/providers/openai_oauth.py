"""Official Responses transport for ChatGPT plan usage (no API-key fallback)."""

import json
from collections.abc import AsyncGenerator, Awaitable, Callable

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

RESOURCE = "https://api.openai.com/v1"


def _failure(body: dict, status: int | None = None) -> ProviderError:
    error = body.get("error")
    code = error.get("code") if isinstance(error, dict) else body.get("code")
    if code == "subscription_sharing_usage_limit_exceeded" or status == 429:
        return ProviderError(
            ErrorKind.QUOTA,
            "ChatGPT usage limit reached. See https://chatgpt.com/settings/usage",
            status=status,
        )
    if code == "subscription_sharing_user_not_eligible":
        return ProviderError(
            ErrorKind.FORBIDDEN, "ChatGPT plan usage is not eligible.", status=status
        )
    if code in ("subscription_sharing_usage_unavailable", "subscription_sharing_user_unavailable"):
        return ProviderError(
            ErrorKind.UNAVAILABLE, "ChatGPT plan usage is unavailable.", status=status
        )
    if code in ("subscription_sharing_unsupported_capability", "model_not_found"):
        return ProviderError(
            ErrorKind.UNSUPPORTED, "The model or capability is unsupported.", status=status
        )
    if code in ("chatpass_v2_scope_not_authorized", "chatpass_v2_invalid_authorization_context"):
        return ProviderError(
            ErrorKind.CONSENT, "ChatGPT plan usage was not authorized.", status=status
        )
    if code == "subscription_sharing_invalid_user":
        return ProviderError(
            ErrorKind.AUTH, "The selected ChatGPT account could not be validated.", status=status
        )
    return (
        http_error(status)
        if status is not None
        else ProviderError(ErrorKind.INCOMPLETE, "OpenAI reported a failed stream.")
    )


class OpenAIOAuth:
    def __init__(self, client: httpx.AsyncClient, access_token: Callable[[], Awaitable[str]]):
        self._client = client
        self._access_token = access_token

    async def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self._access_token()}"}

    async def list_models(self) -> list[ModelInfo]:
        try:
            response = await self._client.get(
                RESOURCE + "/models",
                headers=await self._headers(),
                auth=None,
                follow_redirects=False,
            )
        except httpx.RequestError:
            raise ProviderError(
                ErrorKind.NETWORK, "Could not reach the OpenAI model catalog."
            ) from None
        if not response.is_success:
            raise self._http_failure(response)
        catalog = json_object(response).get("models")
        if not isinstance(catalog, list):
            raise ProviderError(ErrorKind.PROTOCOL, "Invalid ChatGPT model catalog.")
        return [
            ModelInfo(
                item["slug"],
                name
                if isinstance(name := item.get("display_name"), str) and name
                else item["slug"],
            )
            for item in catalog
            if isinstance(item, dict)
            and item.get("visibility") == "list"
            and isinstance(item.get("slug"), str)
            and item["slug"]
        ]

    @staticmethod
    def _http_failure(response: httpx.Response) -> ProviderError:
        try:
            body = json_object(response)
        except ProviderError:
            body = {}
        return _failure(body, response.status_code)

    async def stream(self, request: Request) -> AsyncGenerator[StreamEvent, None]:
        body = {
            "model": request.model,
            "input": [{"role": msg.role, "content": msg.text} for msg in request.messages],
            "store": False,
            "stream": True,
        }
        try:
            async with self._client.stream(
                "POST",
                RESOURCE + "/responses",
                headers=await self._headers(),
                auth=None,
                follow_redirects=False,
                json=body,
            ) as response:
                if not response.is_success:
                    await response.aread()
                    raise self._http_failure(response)
                async for data in sse_data(response):
                    try:
                        event = json.loads(data)
                    except ValueError:
                        event = None
                    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                        raise ProviderError(ErrorKind.PROTOCOL, "Invalid Responses event.")
                    kind = event["type"]
                    if kind == "response.output_text.delta":
                        delta = event.get("delta")
                        if not isinstance(delta, str):
                            raise ProviderError(ErrorKind.PROTOCOL, "Invalid text delta.")
                        yield TextDelta(delta)
                    elif kind == "response.completed":
                        yield Completed()
                        return
                    elif kind in {"error", "response.failed", "response.incomplete"}:
                        details = event.get("response")
                        raise _failure(details if isinstance(details, dict) else event)
        except httpx.RequestError:
            raise ProviderError(ErrorKind.NETWORK, "OpenAI connection interrupted.") from None
        raise ProviderError(ErrorKind.INCOMPLETE, "OpenAI stream ended without response.completed.")
