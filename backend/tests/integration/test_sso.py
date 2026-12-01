"""OIDC single sign-on against a simulated identity provider (no network)."""
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from tests.integration.test_api_flows import admin, bearer, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")

ISSUER = "https://idp.test/realms/msp"
CLIENT_ID = "netsphere"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWKS = {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k1", "alg": "RS256", "use": "sig"}]}


class FakeIdp:
    """Mimics discovery, token and JWKS endpoints; each test sets what the token endpoint will return."""

    def __init__(self):
        self.claims, self.signing_key, self.reject_code = {}, KEY, False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/auth",
                                             "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/certs"})
        if path.endswith("/certs"):
            return httpx.Response(200, json=JWKS)
        if path.endswith("/token"):
            if self.reject_code:
                return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            claims = {"iss": ISSUER, "aud": CLIENT_ID, "sub": "idp-user-1", "iat": now, "exp": now + 300, "email_verified": True, **self.claims}
            return httpx.Response(200, json={"id_token": jwt.encode(claims, self.signing_key, algorithm="RS256", headers={"kid": "k1"})})
        return httpx.Response(404)


@pytest.fixture
def idp(monkeypatch):
    from app.core.config import settings
    from app.services import oidc

    fake = FakeIdp()
    real = httpx.AsyncClient
    monkeypatch.setattr(oidc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(fake.handler), **kw))
    for name, value in (("OIDC_ENABLED", True), ("OIDC_ISSUER", ISSUER), ("OIDC_CLIENT_ID", CLIENT_ID), ("OIDC_CLIENT_SECRET", "s3cret"),
                        ("OIDC_REDIRECT_URI", "http://app.test/cb"), ("OIDC_FRONTEND_URL", "http://ui.test"), ("OIDC_AUTO_PROVISION", False)):
        monkeypatch.setattr(settings, name, value)
    return fake


async def _start(client):
    redirect = await client.get("/auth/sso/login", follow_redirects=False)
    assert redirect.status_code == 302
    query = parse_qs(urlparse(redirect.headers["location"]).query)
    return query["state"][0], query["nonce"][0], query


async def test_login_redirects_to_the_idp_with_state_and_nonce(client, idp):
    state, nonce, query = await _start(client)
    assert query["client_id"] == [CLIENT_ID] and query["response_type"] == ["code"] and "openid" in query["scope"][0]
    assert state and nonce and query["redirect_uri"] == ["http://app.test/cb"]


async def test_successful_sign_in_issues_a_session_without_mfa_privileges(client, idp, admin):
    state, nonce, _ = await _start(client)
    idp.claims = {"nonce": nonce, "email": "Admin@Example.com"}  # case-insensitive match with the seeded admin
    callback = await client.get("/auth/sso/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    assert callback.status_code == 302, callback.text
    location = urlparse(callback.headers["location"])
    assert location.netloc == "ui.test" and location.path == "/login" and location.query == ""  # tokens only in the fragment
    tokens = {k: v[0] for k, v in parse_qs(location.fragment).items()}
    assert (await client.get("/auth/me", headers=bearer(tokens))).json()["email"] == "admin@example.com"
    payload = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    assert payload["amr"] == ["sso"]  # approvals still demand an in-app MFA step-up
    approve = await client.post("/ai/actions/00000000-0000-0000-0000-000000000000/approve", headers=bearer(tokens))
    assert approve.status_code == 403 and approve.json()["code"] in ("MFA_STEP_UP_REQUIRED", "MFA_NOT_ENABLED")


@pytest.mark.parametrize("tamper,expected", [
    ({"nonce": "wrong"}, "does not belong"),
    ({"aud": "someone-else"}, "verified"),
    ({"iss": "https://evil.test"}, "verified"),
    ({"exp": 1}, "verified"),
    ({"email_verified": False}, "verified e-mail"),
])
async def test_bad_identity_tokens_are_rejected(client, idp, tamper, expected):
    state, nonce, _ = await _start(client)
    idp.claims = {"nonce": nonce, "email": "admin@example.com", **tamper}
    response = await client.get("/auth/sso/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    assert response.status_code == 401 and expected in response.json()["detail"], response.text


async def test_forged_signature_expired_state_and_idp_rejection(client, idp):
    state, nonce, _ = await _start(client)
    idp.claims, idp.signing_key = {"nonce": nonce, "email": "admin@example.com"}, OTHER_KEY  # signed by a key the IdP never published
    forged = await client.get("/auth/sso/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    assert forged.status_code == 401 and "verified" in forged.json()["detail"]

    idp.signing_key, idp.reject_code = KEY, True
    assert (await client.get("/auth/sso/callback", params={"code": "bad", "state": state}, follow_redirects=False)).status_code == 401
    garbage = await client.get("/auth/sso/callback", params={"code": "x", "state": "not-a-state"}, follow_redirects=False)
    assert garbage.status_code == 401 and "state" in garbage.json()["detail"]
    # A normal access token is not a valid sign-in state.
    from app.core.security import create_access_token
    from uuid import uuid4

    wrong_kind = await client.get("/auth/sso/callback", params={"code": "x", "state": create_access_token(uuid4())}, follow_redirects=False)
    assert wrong_kind.status_code == 401


async def test_unknown_identities_need_provisioning_and_sso_can_be_off(client, idp, monkeypatch):
    from app.core.config import settings

    state, nonce, _ = await _start(client)
    idp.claims = {"nonce": nonce, "email": "stranger@corp.test"}
    assert (await client.get("/auth/sso/callback", params={"code": "a", "state": state}, follow_redirects=False)).status_code == 403

    monkeypatch.setattr(settings, "OIDC_AUTO_PROVISION", True)
    state, nonce, _ = await _start(client)
    idp.claims = {"nonce": nonce, "email": "stranger@corp.test"}
    created = await client.get("/auth/sso/callback", params={"code": "a", "state": state}, follow_redirects=False)
    assert created.status_code == 302
    tokens = {k: v[0] for k, v in parse_qs(urlparse(created.headers["location"]).fragment).items()}
    permissions = (await client.get("/auth/me/permissions", headers=bearer(tokens))).json()
    assert "write" not in json.dumps(permissions)  # provisioned as a read-only viewer

    monkeypatch.setattr(settings, "OIDC_ENABLED", False)
    assert (await client.get("/auth/sso/login", follow_redirects=False)).status_code == 400
    assert (await client.get("/auth/sso/config")).json() == {"enabled": False}
