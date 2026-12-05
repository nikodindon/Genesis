"""Build isolated providers from local configuration; never fall back."""

import importlib.util
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import httpx

from genesis.providers.base import ErrorKind, Provider, ProviderError
from genesis.providers.chat_completions import ChatCompletions
from genesis.providers.openai_oauth import OpenAIOAuth


class OAuthSession(Protocol):
    def status(self) -> dict: ...
    async def login(self, open_url: Callable[[str], None], *, consent: bool = False) -> bool: ...
    async def logout(self) -> bool | None: ...


@dataclass
class ProviderEntry:
    label: str
    adapter: Provider | None = field(default=None, repr=False)
    configured_model: str = ""
    problem: str = "Not configured"


@dataclass
class Providers:
    entries: dict[str, ProviderEntry]
    oauth: OAuthSession | None = field(default=None, repr=False)


def build_providers(client: httpx.AsyncClient, env: Mapping[str, str] = os.environ) -> Providers:
    oauth = None
    oauth_entry = ProviderEntry(
        "ChatGPT plan", configured_model=env.get("GENESIS_OPENAI_MODEL", "")
    )
    if sys.platform.startswith("linux"):
        from genesis.auth.chatgpt import ChatGPTAuth, CredentialStore

        try:
            store = CredentialStore(
                Path.home() / ".config" / "genesis" / "auth",
                env.get("GENESIS_OPENAI_PROFILE", "default"),
            )
            oauth = ChatGPTAuth(client, store)
            oauth_entry.adapter = OpenAIOAuth(client, oauth.access_token)
        except (OSError, ValueError, ProviderError):
            oauth_entry.problem = "OAuth credentials directory or profile is unavailable"
    else:
        oauth_entry.problem = "OAuth credential storage currently requires Linux"

    entries = {"openai_oauth": oauth_entry}
    for key, label in (("litellm", "LiteLLM"), ("llama_cpp", "llama-server")):
        prefix = f"GENESIS_{key.upper()}_"
        base = env.get(prefix + "BASE_URL", "").strip()
        model = env.get(prefix + "MODEL", "").strip()
        entry = ProviderEntry(label, configured_model=model, problem=f"Set {prefix}BASE_URL")
        if base:
            try:
                entry.adapter = ChatCompletions(
                    client,
                    base,
                    key=env.get(prefix + "API_KEY", ""),
                    alias=model,
                    tool_models=frozenset(
                        v.strip()
                        for v in env.get(prefix + "TOOL_MODELS", "").split(",")
                        if v.strip()
                    ),
                )
            except (ValueError, httpx.InvalidURL):
                entry.problem = f"Invalid {prefix}BASE_URL"
        entries[key] = entry
    return Providers(entries, oauth)


def require_oauth_extra() -> None:
    if any(importlib.util.find_spec(module) is None for module in ("jwt", "cryptography")):
        raise ProviderError(ErrorKind.AUTH, 'Install the OAuth extra: pip install -e ".[oauth]"')
