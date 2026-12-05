"""Official Responses transport for ChatGPT plan usage (no API-key fallback)."""

import json
from collections.abc import AsyncGenerator, Awaitable, Callable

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


# Exact model IDs; evidence from the official plan Responses round-trip recipe.
VERIFIED_TOOLS = {
    "gpt-6-luna": "live Responses recipe, 2026-12-05, Genesis 501ced8",
    "gpt-6.2-sol": "live Responses recipe, 2026-12-05, Genesis 501ced8",
}


def _tool_capability(item: dict) -> dict:
    advertised = item.get("supports_function_calling")
    if isinstance(advertised, bool):
        return {"tools": advertised, "tool_evidence": "provider catalog"}
    if evidence := VERIFIED_TOOLS.get(item["slug"]):
        return {"tools": True, "tool_evidence": evidence}
    return {}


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
                **_tool_capability(item),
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
        if request.tools:
            body.update(
                instructions=TOOL_INSTRUCTIONS,
                include=["reasoning.encrypted_content"],
                tools=[
                    {
                        "type": "namespace",
                        "name": "genesis",
                        "description": "Controlled local tools with explicit permission policy",
                        "tools": [
                            dict(tool, type="function", strict=True) for tool in request.tools
                        ],
                    }
                ],
            )
        if request.finalizing:
            body["instructions"] = f"{TOOL_INSTRUCTIONS} {FINAL_TOOL_INSTRUCTIONS}"
        for exchange in request.exchanges:
            body["input"].extend(exchange.replay)
            body["input"].extend(
                {"type": "function_call_output", "call_id": call.id, "output": output}
                for call, output in zip(exchange.calls, exchange.outputs, strict=True)
            )
        fragments: dict[str, str] = {}
        announced: set[str] = set()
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
                        details = event.get("response")
                        output = details.get("output") if isinstance(details, dict) else None
                        if not isinstance(output, list) and (request.tools or output is not None):
                            raise ProviderError(
                                ErrorKind.PROTOCOL, "Missing completed Responses output."
                            )
                        calls, replay = [], []
                        confirmed = set()
                        for item in output or []:
                            if not isinstance(item, dict):
                                raise ProviderError(
                                    ErrorKind.PROTOCOL, "Invalid Responses output item."
                                )
                            if item.get("type") == "function_call":
                                item_id, call_id, name, args = (
                                    item.get(k) for k in ("id", "call_id", "name", "arguments")
                                )
                                if (
                                    not request.tools
                                    or item.get("status") != "completed"
                                    or item.get("namespace") != "genesis"
                                    or not all(
                                        isinstance(v, str) and v
                                        for v in (item_id, call_id, name, args)
                                    )
                                    or len(args) > MAX_ARGUMENTS
                                    or item_id in confirmed
                                    or (item_id in fragments and fragments[item_id] != args)
                                ):
                                    raise ProviderError(
                                        ErrorKind.PROTOCOL, "Invalid or incomplete function call."
                                    )
                                calls.append(ToolCall(call_id, name, args))
                                confirmed.add(item_id)
                            if item.get("type") in {"function_call", "reasoning", "message"}:
                                replay.append(item)
                        if (announced | fragments.keys()) - confirmed or len(calls) > 16:
                            raise ProviderError(
                                ErrorKind.PROTOCOL, "Incomplete function call batch."
                            )
                        yield Completed(tuple(calls), tuple(replay) if calls else ())
                        return
                    elif (
                        kind == "response.output_item.added"
                        and isinstance(item := event.get("item"), dict)
                        and item.get("type") == "function_call"
                    ):
                        if not isinstance(item.get("id"), str) or len(announced) >= 16:
                            raise ProviderError(ErrorKind.PROTOCOL, "Invalid function call item.")
                        announced.add(item["id"])
                    elif kind == "response.function_call_arguments.delta":
                        key, delta = event.get("item_id"), event.get("delta")
                        if (
                            not isinstance(key, str)
                            or not isinstance(delta, str)
                            or (key not in fragments and len(fragments) >= 16)
                        ):
                            raise ProviderError(
                                ErrorKind.PROTOCOL, "Invalid function argument fragment."
                            )
                        fragments[key] = fragments.get(key, "") + delta
                        if len(fragments[key]) > MAX_ARGUMENTS:
                            raise ProviderError(ErrorKind.PROTOCOL, "Function arguments too large.")
                    elif kind in {"error", "response.failed", "response.incomplete"}:
                        details = event.get("response")
                        raise _failure(details if isinstance(details, dict) else event)
        except httpx.RequestError:
            raise ProviderError(ErrorKind.NETWORK, "OpenAI connection interrupted.") from None
        raise ProviderError(ErrorKind.INCOMPLETE, "OpenAI stream ended without response.completed.")
