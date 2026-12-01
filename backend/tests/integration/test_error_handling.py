"""Unexpected exceptions must become clean JSON 500s (no leaked internals, no dropped connection)."""
import pytest
from httpx import ASGITransport, AsyncClient

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_unhandled_error_returns_json_500_without_internals(client, admin):
    from app.main import app

    @app.get("/api/v1/_boom")
    async def boom():
        raise RuntimeError("secret internal detail /srv/app/secret.py")

    try:
        async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as raw:
            response = await raw.get("/api/v1/_boom")
        assert response.status_code == 500
        assert response.headers["content-type"].startswith("application/json")
        assert "secret" not in response.text and "RuntimeError" not in response.text
        assert response.headers.get("x-request-id")
        follow_up = await client.get("/topology/summary", headers=admin)  # the app is still healthy afterwards
        assert follow_up.status_code == 200
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/api/v1/_boom"]
