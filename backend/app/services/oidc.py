"""OpenID Connect single sign-on (authorization-code flow).

NetSphere never sees the user's IdP password. After the IdP redirects back with a `code`, we exchange it
for an ID token, verify signature/issuer/audience/expiry/nonce against the IdP's published keys, and map the
verified e-mail to a NetSphere user. Verified against a locally simulated IdP in tests; NOT VERIFIED against
a real provider (Entra ID, Okta, Keycloak, Google).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import settings
from app.core.security import decode_claims, sign_claims


class SsoError(Exception):
    pass


async def _discovery() -> Dict[str, Any]:
    url = settings.OIDC_ISSUER.rstrip("/") + "/.well-known/openid-configuration"
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.get(url)
    if response.status_code != 200:
        raise SsoError("Cannot reach the identity provider")
    return response.json()


def _new_state(nonce: str) -> str:
    now = datetime.now(timezone.utc)
    return sign_claims({"sub": "sso", "type": "sso_state", "nonce": nonce, "iat": int(now.timestamp()),
                        "exp": int((now + timedelta(minutes=10)).timestamp())})


async def login_url() -> str:
    if not settings.OIDC_ENABLED:
        raise SsoError("Single sign-on is not enabled")
    config = await _discovery()
    nonce = secrets.token_urlsafe(16)
    query = urlencode({
        "response_type": "code", "client_id": settings.OIDC_CLIENT_ID, "redirect_uri": settings.OIDC_REDIRECT_URI,
        "scope": "openid email profile", "state": _new_state(nonce), "nonce": nonce,
    })
    return f"{config['authorization_endpoint']}?{query}"


async def verified_email(code: str, state: str) -> str:
    """Exchange the code and return the e-mail of the authenticated user, or raise SsoError."""
    if not settings.OIDC_ENABLED:
        raise SsoError("Single sign-on is not enabled")
    try:
        claims = decode_claims(state)
    except ValueError as exc:
        raise SsoError("Invalid or expired sign-in state") from exc
    if claims.get("type") != "sso_state":
        raise SsoError("Invalid sign-in state")

    config = await _discovery()
    async with httpx.AsyncClient(timeout=10) as http:
        token_response = await http.post(config["token_endpoint"], data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": settings.OIDC_REDIRECT_URI,
            "client_id": settings.OIDC_CLIENT_ID, "client_secret": settings.OIDC_CLIENT_SECRET,
        })
        if token_response.status_code != 200 or "id_token" not in token_response.json():
            raise SsoError("The identity provider rejected the sign-in")
        keys = (await http.get(config["jwks_uri"])).json()
    id_token = token_response.json()["id_token"]
    try:
        header = jwt.get_unverified_header(id_token)
        jwk = next(k for k in keys["keys"] if k.get("kid") == header.get("kid"))
        signing_key = jwt.PyJWK(jwk).key
        identity = jwt.decode(
            id_token, signing_key, algorithms=["RS256", "ES256"], audience=settings.OIDC_CLIENT_ID,
            issuer=config["issuer"], options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except (jwt.PyJWTError, StopIteration, KeyError) as exc:
        raise SsoError("The identity token could not be verified") from exc
    if identity.get("nonce") != claims.get("nonce"):
        raise SsoError("The identity token does not belong to this sign-in attempt")
    email = str(identity.get("email") or "").lower()
    if not email or identity.get("email_verified") is False:
        raise SsoError("The identity provider did not supply a verified e-mail address")
    return email
