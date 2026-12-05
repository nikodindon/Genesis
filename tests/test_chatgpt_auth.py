import asyncio
import base64
import hashlib
import os
import sys
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux diagnostic")


def test_official_oauth_lifecycle(tmp_path, monkeypatch):
    jwt = pytest.importorskip("jwt")
    from cryptography.hazmat.primitives.asymmetric import rsa

    from genesis.auth import chatgpt as oauth
    from genesis.providers.base import ErrorKind, ProviderError

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid="test-key", use="sig", alg="RS256")
    current = {}
    flags = {"consent": True, "nonce_ok": True, "refresh_error": None}
    grant = "oaiapp_mock_genesis"
    revocation = oauth.ISSUER + "/api/accounts/oauth/revoke"

    async def browser(params, _open_url):
        assert params["client_id"] == oauth.DYNAMIC
        assert params["agent_name_hint"] == "Genesis"
        assert params["ext_agent_host_id"].startswith("urn:uuid:")
        assert params["code_challenge_method"] == "S256"
        assert params["scope"] == oauth.SCOPES
        current.update(params)
        return {"client_id": grant, "code": "mock-code"}, "http://127.0.0.1:12345/auth/callback"

    monkeypatch.setattr(oauth, "browser_authorization", browser)

    def send(request):
        url = str(request.url)
        if url == oauth.JWKS:
            return httpx.Response(200, json={"keys": [jwk]})
        if url == oauth.OIDC:
            return httpx.Response(200, json={"revocation_endpoint": revocation})
        data = {field: values[0] for field, values in parse_qs(request.content.decode()).items()}
        assert data["client_id"] == grant
        if url == revocation:
            assert data["token"] == "mock-refresh-2"
            return httpx.Response(200)
        assert url == oauth.TOKEN and data["resource"] == oauth.RESOURCE
        if data["grant_type"] == "authorization_code":
            assert data["code"] == "mock-code"
            assert data["redirect_uri"] == "http://127.0.0.1:12345/auth/callback"
            digest = hashlib.sha256(data["code_verifier"].encode()).digest()
            assert (
                base64.urlsafe_b64encode(digest).decode().rstrip("=") == current["code_challenge"]
            )
            identity = jwt.encode(
                {
                    "iss": oauth.ISSUER,
                    "aud": grant,
                    "sub": "test-subject",
                    "iat": int(time.time()),
                    "exp": int(time.time()) + 600,
                    "nonce": current["nonce"] if flags["nonce_ok"] else "bad",
                },
                key,
                algorithm="RS256",
                headers={"kid": "test-key"},
            )
            scopes = oauth.SCOPES if flags["consent"] else "openid profile email offline_access"
            return httpx.Response(
                200,
                json={
                    "access_token": "mock-access-1",
                    "refresh_token": "mock-refresh-1",
                    "id_token": identity,
                    "scope": scopes,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                },
            )
        assert data == {
            "grant_type": "refresh_token",
            "client_id": grant,
            "refresh_token": "mock-refresh-1",
            "resource": oauth.RESOURCE,
        }
        if flags["refresh_error"] == "temporary":
            return httpx.Response(503)
        if flags["refresh_error"] == "terminal":
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(
            200,
            json={
                "access_token": "mock-access-2",
                "refresh_token": "mock-refresh-2",
                "scope": oauth.SCOPES,
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )

    async def run():
        directory = tmp_path / "private"
        store = oauth.CredentialStore(directory)
        async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
            auth = oauth.ChatGPTAuth(client, store)
            flags["nonce_ok"] = False
            with pytest.raises(ProviderError, match="verification failed"):
                await auth.login(lambda _: None)
            assert not auth.status()["signed_in"]
            flags["nonce_ok"] = True
            flags["consent"] = False
            other = oauth.ChatGPTAuth(client, oauth.CredentialStore(directory, "no-consent"))
            assert not await other.login(lambda _: None)
            with pytest.raises(ProviderError) as denied:
                await other.access_token()
            assert denied.value.kind == ErrorKind.CONSENT
            flags["consent"] = True
            assert await auth.login(lambda _: None)
            assert os.stat(directory).st_mode & 0o777 == 0o700
            assert os.stat(directory / store.profile_file).st_mode & 0o777 == 0o600
            reloaded = oauth.ChatGPTAuth(client, oauth.CredentialStore(directory))
            assert await reloaded.access_token() == "mock-access-1"
            with store.locked(), pytest.raises(ProviderError) as busy:
                await reloaded.renew()
            assert busy.value.kind == ErrorKind.BUSY
            flags["refresh_error"] = "temporary"
            with pytest.raises(ProviderError):
                await reloaded.renew()
            assert await reloaded.access_token() == "mock-access-1"
            flags["refresh_error"] = None
            record = store.read(store.profile_file)
            record["expires_at"] = time.time() - 1
            store.write(store.profile_file, record)
            assert await reloaded.access_token() == "mock-access-2"
            assert await reloaded.logout() is True
            assert set(store.read(store.profile_file)) == {"client_id", "issuer", "subject"}
            assert other.status()["signed_in"]
            assert store.host_id() == current["ext_agent_host_id"]
            terminal_store = oauth.CredentialStore(directory, "terminal")
            terminal_store.write(terminal_store.profile_file, record)
            flags["refresh_error"] = "terminal"
            terminal = oauth.ChatGPTAuth(client, terminal_store)
            with pytest.raises(ProviderError, match="sign in again"):
                await terminal.access_token()
            assert not terminal.status()["signed_in"]

    asyncio.run(run())


def test_callback_rejects_bad_state_and_accepts_loopback():
    from genesis.auth.chatgpt import browser_authorization

    async def run():
        loop = asyncio.get_running_loop()
        url = loop.create_future()
        auth = asyncio.create_task(
            browser_authorization(
                {"state": "expected"},
                lambda value: loop.call_soon_threadsafe(url.set_result, value),
                timeout=3,
            )
        )
        params = parse_qs(urlsplit(await asyncio.wait_for(url, 2)).query)
        callback = params["redirect_uri"][0]
        assert urlsplit(callback).hostname == "127.0.0.1"
        async with httpx.AsyncClient(trust_env=False) as client:
            wrong = await client.get(callback + "?state=wrong&code=mock-code")
            assert wrong.status_code == 400
            right = await client.get(
                callback + "?" + urlencode({"state": "expected", "code": "mock-code"})
            )
            assert right.status_code == 200 and "mock-code" not in right.text
        assert (await auth) == ({"state": "expected", "code": "mock-code"}, callback)

    asyncio.run(run())


def test_store_rejects_public_credentials(tmp_path):
    from genesis.auth.chatgpt import CredentialStore
    from genesis.providers.base import ProviderError

    store = CredentialStore(tmp_path / "private")
    store.write(store.profile_file, {"access_token": "mock-value"})
    (store.directory / store.profile_file).chmod(0o644)
    with pytest.raises(ProviderError, match="owner-only"):
        store.read(store.profile_file)
