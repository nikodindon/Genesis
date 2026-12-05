"""Linux diagnostic CLI for the first real Genesis conversation."""

import argparse
import asyncio
import re
import sys
import webbrowser
from datetime import UTC, datetime
from pathlib import Path

import httpx

from genesis.providers.base import ErrorKind, ModelInfo, ProviderError
from genesis.providers.openai_oauth import OpenAIOAuth
from genesis.runtime import Runtime

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _terminal(text: str) -> str:
    return _CONTROL.sub("", text)


def _open_browser(url: str) -> None:
    print("Continue with ChatGPT in your browser.", file=sys.stderr, flush=True)
    if not webbrowser.open(url):
        print("Open this authorization link on this same machine:", url, file=sys.stderr)


def _select(models: list[ModelInfo], requested: str | None) -> str:
    if requested is not None:
        if any(model.id == requested for model in models):
            return requested
        raise ProviderError(ErrorKind.UNSUPPORTED, "Model not in the signed-in account catalog.")
    if not models:
        raise ProviderError(ErrorKind.UNSUPPORTED, "No selectable models for this account.")
    if not sys.stdin.isatty():
        raise ProviderError(ErrorKind.UNSUPPORTED, "Use models, then ask --model with a listed ID.")
    default = next(
        (i for i, model in enumerate(models, 1) if re.search(r"\bluna\b", model.name, re.I)), 1
    )
    for i, model in enumerate(models, 1):
        print(f"{i:>3}. {_terminal(model.name)} [{_terminal(model.id)}]", file=sys.stderr)
    print(f"Select a model [{default}]: ", end="", file=sys.stderr, flush=True)
    selection = sys.stdin.readline().strip()
    try:
        index = int(selection) if selection else default
        if 1 <= index <= len(models):
            return models[index - 1].id
    except ValueError:
        pass
    raise ProviderError(ErrorKind.UNSUPPORTED, "Invalid model selection.")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Genesis — First Contact (Linux diagnostic)")
    parser.add_argument("--profile", default="default", help="local ChatGPT registration label")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="Continue with ChatGPT in the system browser")
    login.add_argument("--consent", action="store_true", help="explicitly request consent again")
    commands.add_parser("status", help="show local session state without revealing secrets")
    commands.add_parser("renew", help="manually verify token rotation when allowed")
    commands.add_parser("models", help="list models available to the signed-in account")
    ask = commands.add_parser("ask", help="stream one response from a catalog model")
    ask.add_argument("--model", help="exact model ID from the catalog; otherwise show a picker")
    ask.add_argument("--prompt", default="Say exactly: Hello, Genesis!")
    commands.add_parser("logout", help="attempt remote revocation and clear local tokens")
    return parser


async def _run(args: argparse.Namespace) -> int:
    from genesis.auth.chatgpt import ChatGPTAuth, CredentialStore

    store = CredentialStore(Path.home() / ".config" / "genesis" / "auth", args.profile)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=10.0), trust_env=False, follow_redirects=False
    ) as client:
        auth = ChatGPTAuth(client, store)
        provider = OpenAIOAuth(client, auth.access_token)
        if args.command == "login":
            if auth.status()["signed_in"] and not args.consent:
                print("Profile already signed in. Use status or renew.")
                return 0
            if await auth.login(_open_browser, consent=args.consent):
                print("Signed in. Using ChatGPT plan for eligible requests.")
            else:
                print("Signed in, but ChatGPT plan usage was not granted.", file=sys.stderr)
                print("Run genesis-contact login --consent to request it again.", file=sys.stderr)
                return 1
        elif args.command == "status":
            status = auth.status()
            print(f"Signed in: {'yes' if status['signed_in'] else 'no'}")
            print(f"ChatGPT plan permission: {'yes' if status['consent'] else 'no'}")
            print(f"Renewable: {'yes' if status['renewable'] else 'no'}")
            expiry = status["expires_at"]
            if expiry is not None:
                print("Access token expires:", datetime.fromtimestamp(expiry, UTC).isoformat())
        elif args.command == "renew":
            await auth.renew()
            print("ChatGPT session renewed and saved.")
        elif args.command == "logout":
            confirmed = await auth.logout()
            if confirmed is None:
                print("No local tokens for this profile.")
            elif confirmed:
                print("ChatGPT session revoked. Local tokens cleared.")
            else:
                print("Local tokens cleared; remote revocation was not confirmed.", file=sys.stderr)
                print("You can disconnect Genesis in ChatGPT Settings.", file=sys.stderr)
                return 1
        elif args.command == "models":
            models = await provider.list_models()
            if not models:
                print("No selectable models for this account.", file=sys.stderr)
                return 1
            for model in models:
                print(f"{_terminal(model.id)}\t{_terminal(model.name)}")
        elif args.command == "ask":
            model_id = _select(await provider.list_models(), args.model)
            print(f"Using ChatGPT plan · {_terminal(model_id)}", file=sys.stderr)
            try:
                await Runtime(provider).generate(
                    model_id, args.prompt, lambda delta: print(_terminal(delta), end="", flush=True)
                )
            finally:
                print(flush=True)
        return 0


def main() -> None:
    args = _parser().parse_args()
    if not sys.platform.startswith("linux"):
        sys.exit("First Contact's credential store currently supports Linux only.")
    if args.command == "login":
        try:
            import jwt  # noqa: F401
        except ImportError:
            sys.exit('Install the OAuth extra: python -m pip install -e ".[oauth]"')
    try:
        code = asyncio.run(_run(args))
    except ProviderError as error:
        suffix = f" (HTTP {error.status})" if error.status is not None else ""
        print(f"{error.kind}: {error}{suffix}", file=sys.stderr)
        code = 1
    except (OSError, ValueError):
        print(
            "Could not use the local browser or credential store. Check its permissions.",
            file=sys.stderr,
        )
        code = 1
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        code = 130
    raise SystemExit(code)
