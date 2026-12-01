"""Shared helpers for integration tests."""
import pyotp
from sqlalchemy import select


async def create_mfa_approver(client, username: str, password: str = "Approver-Pass-123!", superuser: bool = True):
    """Create an MFA-enabled admin (directly in the DB) and return (headers, user_id, totp).

    The headers carry an access token issued by /auth/mfa/login, i.e. with the
    "otp" authentication method that approvals require.
    """
    from app.core.database import db_manager
    from app.core.security import get_password_hash
    from app.models import Role, User, UserRole

    secret = pyotp.random_base32()
    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == username))).scalars().first()
        if user is None:
            user = User(
                email=f"{username}@example.com",
                username=username,
                password_hash=get_password_hash(password),
                is_superuser=superuser,
                is_active=True,
            )
            db.add(user)
            await db.flush()
            admin_role = (await db.execute(select(Role).where(Role.name == "admin"))).scalars().first()
            if admin_role is not None:
                db.add(UserRole(user_id=user.id, role_id=admin_role.id))
        user.mfa_enabled = True
        user.mfa_secret = secret
        user_id = user.id
    totp = pyotp.TOTP(secret)
    challenge = (await client.post("/auth/login", data={"username": username, "password": password})).json()
    assert challenge.get("mfa_required"), challenge
    tokens = (await client.post("/auth/mfa/login", json={"mfa_token": challenge["mfa_token"], "code": totp.now()})).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}, user_id, totp


def fresh_mcp_session_manager():
    """StreamableHTTPSessionManager.run() works once per instance; give each test its own."""
    import app.mcp_server as mcp_server
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    mcp_server.session_manager = StreamableHTTPSessionManager(app=mcp_server.server, stateless=True, json_response=True)
    return mcp_server.session_manager
