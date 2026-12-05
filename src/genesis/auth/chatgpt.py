"""Official Sign in with ChatGPT flow for the Linux diagnostic CLI."""

import asyncio
import base64
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx

from genesis.providers.base import ErrorKind, ProviderError, http_error, json_object
from genesis.providers.openai_oauth import RESOURCE

ISSUER = "https://auth.openai.com"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
OIDC = ISSUER + "/.well-known/openid-configuration"
JWKS = ISSUER + "/.well-known/jwks.json"
DYNAMIC = "dynamic_agent_client"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
CALLBACK = "/auth/callback"
TERMINAL_REFRESH_ERRORS = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}


class CredentialStore:
    """Owner-only files; one process can mutate or renew a session at a time."""

    def __init__(self, directory: Path, profile: str = "default"):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", profile):
            raise ValueError("Invalid profile label.")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = directory
        self.profile_file = f"profile-{profile}.json"
        self._check(directory.lstat(), stat.S_ISDIR)

    @staticmethod
    def _check(info: os.stat_result, is_type: Callable[[int], bool]) -> None:
        if not is_type(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ProviderError(
                ErrorKind.AUTH, "Credential storage must be private and owner-only."
            )

    def read(self, name: str) -> dict:
        try:
            fd = os.open(self.directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, encoding="utf-8") as file:
            self._check(os.fstat(file.fileno()), stat.S_ISREG)
            try:
                value = json.load(file)
            except ValueError:
                value = None
        if not isinstance(value, dict):
            raise ProviderError(ErrorKind.AUTH, "Invalid credential record.")
        return value

    def write(self, name: str, record: dict) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".credentials-", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(record, file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, self.directory / name)
            dir_fd = os.open(self.directory, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            Path(tmp).unlink(missing_ok=True)

    @contextmanager
    def locked(self) -> Iterator[None]:
        fd = os.open(
            self.directory / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600
        )
        try:
            self._check(os.fstat(fd), stat.S_ISREG)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProviderError(
                    ErrorKind.BUSY, "Another OAuth operation is in progress."
                ) from None
            yield
        finally:
            os.close(fd)

    def host_id(self) -> str:
        name = "host.json"
        record = self.read(name)
        if not record:
            record = {"id": uuid4().urn}
            self.write(name, record)
        host_id = record.get("id")
        if not isinstance(host_id, str) or not host_id.startswith("urn:uuid:"):
            raise ProviderError(ErrorKind.AUTH, "Invalid local host identifier.")
        return host_id


def _callback(target: str, state: str) -> dict[str, str] | None:
    url = urlsplit(target)
    if url.path != CALLBACK or url.netloc or url.scheme:
        return None
    values = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
    if any(len(value) != 1 for value in values.values()):
        return None
    query = {key: value[0] for key, value in values.items()}
    if not hmac.compare_digest(query.get("state", "").encode(), state.encode()):
        return None
    return query


AUTHORIZATION_TIMEOUT = 180


async def browser_authorization(
    parameters: dict[str, str],
    open_url: Callable[[str], None],
    *,
    timeout: float = AUTHORIZATION_TIMEOUT,
) -> tuple[dict[str, str], str]:
    result: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()
    connections: set[asyncio.StreamWriter] = set()

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connections.add(writer)
        try:
            headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            lines = headers.decode("ascii").split("\r\n")
            method, target, version = lines[0].split()
            hosts = [line[5:].strip() for line in lines[1:] if line.lower().startswith("host:")]
            query = None
            if method == "GET" and version == "HTTP/1.1" and hosts == [f"127.0.0.1:{port}"]:
                query = _callback(target, parameters["state"])
            valid = query is not None and not result.done()
            note = (
                b"Return to the Genesis terminal to see the result."
                if valid
                else b"Not a valid Genesis authorization callback."
            )
            status = b"200 OK" if valid else b"400 Bad Request"
            writer.write(
                b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain\r\n"
                b"Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                b"Connection: close\r\n\r\n" + note
            )
            if query is not None and valid:
                result.set_result(query)
            await writer.drain()
        except (
            ValueError,
            OSError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            pass
        finally:
            writer.close()
            connections.discard(writer)

    server = await asyncio.start_server(accept, "127.0.0.1", 0, limit=8192)
    port = server.sockets[0].getsockname()[1]
    redirect = f"http://127.0.0.1:{port}{CALLBACK}"
    try:
        async with server:
            await asyncio.to_thread(
                open_url, AUTHORIZE + "?" + urlencode(parameters | {"redirect_uri": redirect})
            )
            return await asyncio.wait_for(result, timeout), redirect
    except TimeoutError:
        raise ProviderError(
            ErrorKind.AUTH, "Timed out waiting for browser authorization."
        ) from None
    finally:
        for connection in connections:
            connection.close()


def _timestamp(value: object) -> float | None:
    if type(value) in (int, float):
        return float(value)
    if isinstance(value, str):
        with suppress(ValueError, OverflowError):
            date = datetime.fromisoformat(value)
            if date.tzinfo is not None:
                return date.timestamp()
    return None


class ChatGPTAuth:
    def __init__(self, client: httpx.AsyncClient, store: CredentialStore):
        self._client = client
        self._store = store

    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            return await self._client.request(
                method, url, auth=None, follow_redirects=False, **kwargs
            )
        except httpx.RequestError:
            raise ProviderError(
                ErrorKind.NETWORK, "Could not reach OpenAI authorization services."
            ) from None

    async def login(self, open_url: Callable[[str], None], *, consent: bool = False) -> bool:
        with self._store.locked():
            name = self._store.profile_file
            previous = self._store.read(name)
            registered = previous.get("client_id")
            if previous.get("access_token") and not consent:
                raise ProviderError(
                    ErrorKind.AUTH, "Profile already signed in; use renew or logout."
                )
            host = self._store.host_id()
            client_id = registered or DYNAMIC
            for attempt in range(2):
                verifier, state, nonce = (secrets.token_urlsafe(32) for _ in range(3))
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                params = {
                    "client_id": client_id,
                    "ext_agent_host_id": host,
                    "response_type": "code",
                    "scope": SCOPES,
                    "resource": RESOURCE,
                    "state": state,
                    "nonce": nonce,
                    "code_challenge_method": "S256",
                    "code_challenge": challenge.decode().rstrip("="),
                }
                if client_id == DYNAMIC:
                    params["agent_name_hint"] = "Genesis"
                if consent:
                    params["prompt"] = "consent"
                query, redirect = await browser_authorization(params, open_url)
                if "error" in query:
                    raise ProviderError(
                        ErrorKind.CONSENT, "Browser authorization was declined or failed."
                    )
                issued = query.get("client_id")
                if client_id == DYNAMIC:
                    if not issued or issued == DYNAMIC:
                        raise ProviderError(
                            ErrorKind.AUTH, "No issued OAuth client ID was returned."
                        )
                    client_id = issued
                elif issued is not None and issued != client_id:
                    raise ProviderError(ErrorKind.AUTH, "Unexpected OAuth client ID.")
                if not query.get("code"):
                    raise ProviderError(ErrorKind.AUTH, "No authorization code was returned.")
                response = await self._request(
                    "POST",
                    TOKEN,
                    data={
                        "grant_type": "authorization_code",
                        "client_id": client_id,
                        "code": query["code"],
                        "code_verifier": verifier,
                        "redirect_uri": redirect,
                        "resource": RESOURCE,
                    },
                )
                if response.is_success:
                    break
                if attempt or self._error_code(response) != "invalid_grant":
                    raise http_error(response.status_code)
            tokens = json_object(response)
            identity = await self._identity(tokens.get("id_token"), client_id, nonce)
            if previous and previous.get("subject") != identity["sub"]:
                raise ProviderError(
                    ErrorKind.AUTH, "The browser selected a different ChatGPT account."
                )
            record = self._tokens(
                tokens,
                {
                    "subject": identity["sub"],
                    "client_id": client_id,
                    "id_token": tokens["id_token"],
                    "issuer": ISSUER,
                },
            )
            self._store.write(name, record)
            return PLAN_SCOPE in record["scopes"]

    async def _identity(self, token: object, client_id: str, nonce: str) -> dict:
        import jwt

        if not isinstance(token, str):
            raise ProviderError(ErrorKind.AUTH, "OpenAI did not return an ID token.")
        response = await self._request("GET", JWKS)
        if not response.is_success:
            raise http_error(response.status_code)
        try:
            kid = jwt.get_unverified_header(token)["kid"]
            keys = jwt.PyJWKSet.from_dict(json_object(response)).keys
            key = next(
                key for key in keys if key.key_id == kid and key.public_key_use in ("sig", None)
            )
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=client_id,
                issuer=ISSUER,
                options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]},
            )
            audiences = claims["aud"]
            authorized_party = claims.get("azp")
            if (
                (isinstance(audiences, list) and len(audiences) > 1 and not authorized_party)
                or (authorized_party is not None and authorized_party != client_id)
                or not isinstance(claims["nonce"], str)
                or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode())
                or not claims["sub"]
            ):
                raise ValueError
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, StopIteration):
            raise ProviderError(ErrorKind.AUTH, "OpenAI ID token verification failed.") from None
        return claims

    @staticmethod
    def _tokens(body: dict, previous: dict) -> dict:
        access, refresh, expiry = (
            body.get(key) for key in ("access_token", "refresh_token", "expires_in")
        )
        scopes = body.get("scope")
        token_type = body.get("token_type")
        if (
            not isinstance(access, str)
            or not access
            or type(expiry) is not int
            or expiry <= 0
            or not isinstance(token_type, str)
            or token_type.lower() != "bearer"
            or (scopes is not None and not isinstance(scopes, str))
            or (scopes is None and "scopes" not in previous)
        ):
            raise ProviderError(ErrorKind.AUTH, "Invalid OpenAI token response.")
        granted = scopes.split() if scopes is not None else previous["scopes"]
        if "offline_access" in granted and (not isinstance(refresh, str) or not refresh):
            raise ProviderError(ErrorKind.AUTH, "OpenAI did not return a renewable token.")
        return previous | {
            "access_token": access,
            "refresh_token": refresh if isinstance(refresh, str) else None,
            "expires_at": time.time() + expiry,
            "scopes": granted,
            "earliest_refresh_at": _timestamp(body.get("earliest_refresh_at")),
        }

    def status(self) -> dict:
        record = self._store.read(self._store.profile_file)
        return {
            "signed_in": bool(record.get("access_token")),
            "consent": PLAN_SCOPE in record.get("scopes", []),
            "expires_at": record.get("expires_at"),
            "renewable": bool(record.get("refresh_token")),
        }

    async def access_token(self) -> str:
        return await self._access_token(force=False)

    async def renew(self) -> None:
        await self._access_token(force=True)

    async def _access_token(self, *, force: bool) -> str:
        name = self._store.profile_file
        with self._store.locked():
            record = self._store.read(name)
            if not record.get("access_token"):
                raise ProviderError(ErrorKind.AUTH, "Sign in with genesis-contact login first.")
            if PLAN_SCOPE not in record["scopes"]:
                raise ProviderError(
                    ErrorKind.CONSENT, "Enable plan usage with genesis-contact login --consent."
                )
            now = time.time()
            expires = record["expires_at"]
            earliest = record.get("earliest_refresh_at") or 0
            if not force and expires > now and (expires - 60 > now or earliest > now):
                return record["access_token"]
            if earliest > now:
                raise ProviderError(
                    ErrorKind.AUTH, "Renewal is not available yet; try again later."
                )
            refresh = record.get("refresh_token")
            if not refresh:
                raise ProviderError(
                    ErrorKind.AUTH, "No renewable token; log out and sign in again."
                )
            response = await self._request(
                "POST",
                TOKEN,
                data={
                    "grant_type": "refresh_token",
                    "client_id": record["client_id"],
                    "refresh_token": refresh,
                    "resource": RESOURCE,
                },
            )
            if not response.is_success:
                if self._error_code(response) in TERMINAL_REFRESH_ERRORS:
                    self._clear(record)
                    raise ProviderError(ErrorKind.AUTH, "Session expired; sign in again.")
                raise http_error(response.status_code)
            updated = self._tokens(json_object(response), record)
            self._store.write(name, updated)
            if PLAN_SCOPE not in updated["scopes"]:
                raise ProviderError(
                    ErrorKind.CONSENT, "ChatGPT plan usage is no longer authorized."
                )
            return updated["access_token"]

    @staticmethod
    def _error_code(response: httpx.Response) -> str | None:
        with suppress(ProviderError):
            error = json_object(response).get("error")
            if isinstance(error, str):
                return error
        return None

    def _clear(self, record: dict) -> None:
        kept = {key: record[key] for key in ("client_id", "subject", "issuer") if key in record}
        self._store.write(self._store.profile_file, kept)

    async def logout(self) -> bool | None:
        with self._store.locked():
            record = self._store.read(self._store.profile_file)
            if not record.get("access_token"):
                return None
            confirmed = False
            try:
                if record.get("refresh_token"):
                    metadata = await self._request("GET", OIDC)
                    if metadata.is_success:
                        endpoint = json_object(metadata).get("revocation_endpoint")
                        if endpoint == ISSUER + "/api/accounts/oauth/revoke":
                            for attempt in range(2):
                                try:
                                    response = await self._request(
                                        "POST",
                                        endpoint,
                                        data={
                                            "token": record["refresh_token"],
                                            "token_type_hint": "refresh_token",
                                            "client_id": record["client_id"],
                                        },
                                    )
                                    confirmed = response.status_code == 200
                                    if response.status_code < 500:
                                        break
                                except ProviderError:
                                    pass
                                if attempt == 0:
                                    await asyncio.sleep(0.5)
            except ProviderError:
                pass
            finally:
                self._clear(record)
            return confirmed
