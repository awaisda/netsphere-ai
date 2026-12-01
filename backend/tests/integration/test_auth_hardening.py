"""Registration switch, account lockout, refresh-token rotation and replay detection."""
import uuid

import pyotp
import pytest

from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _user(client, admin, prefix):
    name = f"{prefix}{uuid.uuid4().hex[:6]}"
    created = await client.post("/users", json={"email": f"{name}@example.com", "username": name, "password": "Strong-Pass-1234!"}, headers=admin)
    assert created.status_code == 201
    return name


async def test_self_registration_can_be_disabled(client, monkeypatch):
    from app.core.config import settings

    body = {"email": "closed@example.com", "username": "closed1", "password": "Strong-Pass-1234!"}
    monkeypatch.setattr(settings, "ALLOW_SELF_REGISTRATION", False)
    blocked = await client.post("/auth/register", json=body)
    assert blocked.status_code == 403 and blocked.json()["code"] == "REGISTRATION_DISABLED"
    monkeypatch.setattr(settings, "ALLOW_SELF_REGISTRATION", True)
    assert (await client.post("/auth/register", json=body)).status_code == 201


async def test_lockout_after_repeated_failures_then_recovers(client, admin, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.core.database import db_manager
    from app.core.config import settings
    from app.models import User
    from sqlalchemy import select

    name = await _user(client, admin, "lock")
    monkeypatch.setattr(settings, "MAX_FAILED_LOGINS", 3)
    for _ in range(3):
        assert (await client.post("/auth/login", data={"username": name, "password": "wrong-password"})).status_code == 401
    locked = await client.post("/auth/login", data={"username": name, "password": "Strong-Pass-1234!"})  # even the right password
    assert locked.status_code == 429 and "Retry-After" in locked.headers

    async with db_manager.session() as db:  # lock expires
        user = (await db.execute(select(User).where(User.username == name))).scalars().one()
        user.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert (await client.post("/auth/login", data={"username": name, "password": "Strong-Pass-1234!"})).status_code == 200
    async with db_manager.session() as db:
        assert (await db.execute(select(User.failed_login_count).where(User.username == name))).scalar_one() == 0


async def test_unknown_users_do_not_reveal_themselves_and_success_resets_counter(client, admin, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "MAX_FAILED_LOGINS", 3)
    for _ in range(5):  # no lockout state exists for unknown names: same plain 401 every time
        assert (await client.post("/auth/login", data={"username": "nobody-here", "password": "x"})).status_code == 401
    name = await _user(client, admin, "reset")
    for _ in range(2):
        await client.post("/auth/login", data={"username": name, "password": "bad"})
    assert (await client.post("/auth/login", data={"username": name, "password": "Strong-Pass-1234!"})).status_code == 200
    for _ in range(2):  # counter restarted, so two more failures still do not lock
        await client.post("/auth/login", data={"username": name, "password": "bad"})
    assert (await client.post("/auth/login", data={"username": name, "password": "Strong-Pass-1234!"})).status_code == 200


async def test_mfa_code_guessing_locks_the_account(client, admin, monkeypatch):
    from app.core.config import settings

    name = await _user(client, admin, "mfalock")
    me = bearer(await login(client, name, "Strong-Pass-1234!"))
    secret = (await client.post("/auth/mfa/enable", headers=me)).json()["secret"]
    await client.post("/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers=me)
    monkeypatch.setattr(settings, "MAX_FAILED_LOGINS", 3)
    token = (await client.post("/auth/login", data={"username": name, "password": "Strong-Pass-1234!"})).json()["mfa_token"]
    for _ in range(3):
        assert (await client.post("/auth/mfa/login", json={"mfa_token": token, "code": "000000"})).status_code == 401
    assert (await client.post("/auth/mfa/login", json={"mfa_token": token, "code": pyotp.TOTP(secret).now()})).status_code == 429


async def test_refresh_rotation_and_replay_revokes_everything(client, admin):
    name = await _user(client, admin, "rot")
    first = await login(client, name, "Strong-Pass-1234!")
    other_device = await login(client, name, "Strong-Pass-1234!")
    second = (await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})).json()
    assert second["refresh_token"] and second["refresh_token"] != first["refresh_token"]
    third = (await client.post("/auth/refresh", json={"refresh_token": second["refresh_token"]})).json()
    assert third["refresh_token"] != second["refresh_token"]

    # The first token was already used: replaying it is treated as theft and ends ALL sessions.
    assert (await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})).status_code == 401
    assert (await client.post("/auth/refresh", json={"refresh_token": third["refresh_token"]})).status_code == 401
    assert (await client.post("/auth/refresh", json={"refresh_token": other_device["refresh_token"]})).status_code == 401
    assert (await client.post("/auth/refresh", json={"refresh_token": "not.a.token"})).status_code == 401
