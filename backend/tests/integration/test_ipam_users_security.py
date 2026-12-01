"""Behaviour tests for IPAM, user/role management and security endpoints."""
import uuid

import pytest

from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _u():
    return uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- IPAM
async def test_ipam_network_subnet_address_lifecycle(client, admin):
    cidr_octet = int(_u()[:2], 16) % 200 + 20
    network = await client.post("/ipam/networks", json={"name": f"net-{_u()}", "cidr": f"10.{cidr_octet}.0.0/16", "vlan_id": 10}, headers=admin)
    assert network.status_code == 201, network.text
    network = network.json()
    assert network["version"] == 4

    overlap = await client.post("/ipam/networks", json={"name": "overlap", "cidr": f"10.{cidr_octet}.1.0/24"}, headers=admin)
    assert overlap.status_code in (400, 409, 422), overlap.text
    bad = await client.post("/ipam/networks", json={"name": "bad", "cidr": "not-a-cidr"}, headers=admin)
    assert bad.status_code in (400, 422)

    listed = await client.get("/ipam/networks", headers=admin)
    assert any(item["id"] == network["id"] for item in listed.json()["items"])
    detail = await client.get(f"/ipam/networks/{network['id']}", headers=admin)
    assert detail.status_code == 200
    patched = await client.patch(f"/ipam/networks/{network['id']}", json={"description": "edited"}, headers=admin)
    assert patched.status_code == 200 and patched.json()["description"] == "edited"

    subnet = await client.post("/ipam/subnets", json={"network_id": network["id"], "name": "lan", "cidr": f"10.{cidr_octet}.5.0/24", "gateway_ip": f"10.{cidr_octet}.5.1"}, headers=admin)
    assert subnet.status_code == 201, subnet.text
    subnet = subnet.json()
    outside = await client.post("/ipam/subnets", json={"network_id": network["id"], "name": "out", "cidr": "192.168.77.0/24"}, headers=admin)
    assert outside.status_code in (400, 409, 422)
    assert (await client.get(f"/ipam/subnets/{subnet['id']}", headers=admin)).status_code == 200
    assert any(s["id"] == subnet["id"] for s in (await client.get("/ipam/subnets", params={"network_id": network["id"]}, headers=admin)).json()["subnets"])

    address = await client.post(f"/ipam/subnets/{subnet['id']}/addresses", json={"ip_address": f"10.{cidr_octet}.5.10", "hostname": "srv1", "status": "allocated"}, headers=admin)
    assert address.status_code == 201, address.text
    address = address.json()
    duplicate = await client.post(f"/ipam/subnets/{subnet['id']}/addresses", json={"ip_address": f"10.{cidr_octet}.5.10"}, headers=admin)
    assert duplicate.status_code in (400, 409)
    outside_addr = await client.post(f"/ipam/subnets/{subnet['id']}/addresses", json={"ip_address": "172.16.0.9"}, headers=admin)
    assert outside_addr.status_code in (400, 422)

    util = await client.get(f"/ipam/subnets/{subnet['id']}/utilization", headers=admin)
    assert util.status_code == 200 and util.json()["total_hosts"] == 254 and util.json()["allocated_count"] + util.json()["reserved_count"] >= 1
    addresses = await client.get(f"/ipam/subnets/{subnet['id']}/addresses", headers=admin)
    assert addresses.status_code == 200
    assert (await client.get(f"/ipam/addresses/{address['id']}", headers=admin)).json()["hostname"] == "srv1"
    updated = await client.patch(f"/ipam/addresses/{address['id']}", json={"status": "reserved", "hostname": "srv1b"}, headers=admin)
    assert updated.status_code == 200 and updated.json()["status"] == "reserved"
    assert (await client.delete(f"/ipam/addresses/{address['id']}", headers=admin)).status_code == 204
    released = (await client.get(f"/ipam/addresses/{address['id']}", headers=admin)).json()  # DELETE releases the address
    assert released["status"] == "available" and released["hostname"] is None
    assert (await client.delete(f"/ipam/networks/{network['id']}", headers=admin)).status_code in (204, 400, 409)


async def test_cidr_calculator(client, admin):
    result = await client.post("/ipam/calculate", json={"cidr": "192.168.10.0/24", "subnet_count": 4}, headers=admin)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["network_address"] == "192.168.10.0" and body["usable_hosts"] == 254 and body["subnets"]
    assert (await client.post("/ipam/calculate", json={"cidr": "bogus"}, headers=admin)).status_code in (400, 422)


# ---------------------------------------------------------------- Users / roles
async def test_user_admin_flows(client, admin):
    name = f"u{_u()}"
    created = await client.post("/users", json={"email": f"{name}@example.com", "username": name, "password": "Strong-Pass-1234!", "full_name": "Test U"}, headers=admin)
    assert created.status_code == 201, created.text
    user = created.json()
    assert "password" not in created.text
    assert (await client.post("/users", json={"email": f"{name}@example.com", "username": name + "x", "password": "Strong-Pass-1234!"}, headers=admin)).status_code in (400, 409)
    assert (await client.post("/users", json={"email": "short@example.com", "username": "shorty", "password": "short"}, headers=admin)).status_code == 422

    assert any(item["id"] == user["id"] for item in (await client.get("/users", params={"search": name}, headers=admin)).json()["items"])
    assert (await client.get(f"/users/{user['id']}", headers=admin)).json()["username"] == name
    assert (await client.patch(f"/users/{user['id']}", json={"full_name": "Renamed"}, headers=admin)).json()["full_name"] == "Renamed"

    role = await client.post("/users/roles/", json={"name": f"role-{_u()}", "description": "d", "permissions": {"topology": ["read"]}}, headers=admin)
    assert role.status_code == 201, role.text
    role = role.json()
    assert any(r["id"] == role["id"] for r in (await client.get("/users/roles/", headers=admin)).json())
    assert (await client.patch(f"/users/roles/{role['id']}", json={"description": "changed"}, headers=admin)).json()["description"] == "changed"

    assert (await client.post(f"/users/{user['id']}/roles", params={"role_id": role["id"]}, headers=admin)).status_code == 200
    tokens = await login(client, name, "Strong-Pass-1234!")
    assert (await client.get("/topology", headers=bearer(tokens))).status_code == 200
    assert (await client.post("/topology", json={"name": "nope", "node_type": "router"}, headers=bearer(tokens))).status_code == 403
    assert (await client.delete(f"/users/{user['id']}/roles/{role['id']}", headers=admin)).status_code == 204
    assert (await client.get(f"/users/{user['id']}/api-keys", headers=admin)).status_code == 200

    # Deactivated users cannot log in.
    await client.patch(f"/users/{user['id']}", json={"is_active": False}, headers=admin)
    denied = await client.post("/auth/login", data={"username": name, "password": "Strong-Pass-1234!"})
    assert denied.status_code in (401, 403)
    assert (await client.delete(f"/users/{user['id']}", headers=admin)).status_code == 204
    assert (await client.delete(f"/users/roles/{role['id']}", headers=admin)).status_code == 204


async def test_self_service_profile_password_and_keys(client, admin):
    name = f"s{_u()}"
    await client.post("/users", json={"email": f"{name}@example.com", "username": name, "password": "Old-Password-123!"}, headers=admin)
    me = bearer(await login(client, name, "Old-Password-123!"))
    assert (await client.get("/users/me", headers=me)).json()["username"] == name
    assert (await client.patch("/users/me", json={"full_name": "Me Myself"}, headers=me)).json()["full_name"] == "Me Myself"

    wrong = await client.post("/users/me/change-password", json={"current_password": "nope", "new_password": "New-Password-456!"}, headers=me)
    assert wrong.status_code in (400, 401, 403)
    weak = await client.post("/users/me/change-password", json={"current_password": "Old-Password-123!", "new_password": "weak"}, headers=me)
    assert weak.status_code in (400, 422)
    ok = await client.post("/users/me/change-password", json={"current_password": "Old-Password-123!", "new_password": "New-Password-456!"}, headers=me)
    assert ok.status_code == 200, ok.text
    assert (await client.post("/auth/login", data={"username": name, "password": "Old-Password-123!"})).status_code == 401
    me = bearer(await login(client, name, "New-Password-456!"))

    key = await client.post("/users/me/api-keys", json={"name": "k", "scopes": ["*:read"]}, headers=me)
    assert key.status_code == 201
    assert "key_hash" not in key.text
    keys = (await client.get("/users/me/api-keys", headers=me)).json()
    assert len(keys) == 1 and "key" not in keys[0]
    assert (await client.delete(f"/users/me/api-keys/{keys[0]['id']}", headers=me)).status_code == 204
    assert (await client.get("/topology", headers={"X-API-Key": key.json()["key"]})).status_code == 401  # revoked


# ---------------------------------------------------------------- Security
async def test_detection_rules_and_alert_triage(client, admin):
    from app.core.database import db_manager
    from app.models import SecurityAlert

    rule = await client.post("/security/rules", json={"name": f"rule-{_u()}", "rule_type": "threshold", "query": "failed_logins > 5", "severity": "high"}, headers=admin)
    assert rule.status_code == 201, rule.text
    rule = rule.json()
    assert (await client.post("/security/rules", json={"name": "bad", "rule_type": "magic", "query": "x"}, headers=admin)).status_code == 422
    assert any(r["id"] == rule["id"] for r in (await client.get("/security/rules", headers=admin)).json()["rules"])
    patched = await client.patch(f"/security/rules/{rule['id']}", json={"severity": "critical"}, headers=admin)
    assert patched.status_code == 200 and patched.json()["severity"] == "critical"

    async with db_manager.session() as db:
        alert = SecurityAlert(title="Port scan", severity="high", status="open", description="seen")
        db.add(alert)
        await db.flush()
        alert_id = str(alert.id)
    listed = await client.get("/security/alerts", params={"status": "open"}, headers=admin)
    assert listed.status_code == 200 and any(a["id"] == alert_id for a in listed.json()["items"])
    assert (await client.get(f"/security/alerts/{alert_id}", headers=admin)).json()["title"] == "Port scan"
    resolved = await client.patch(f"/security/alerts/{alert_id}", json={"status": "resolved"}, headers=admin)
    assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"
    assert (await client.get("/security/events", headers=admin)).status_code == 200
    assert (await client.get(f"/security/alerts/{uuid.uuid4()}", headers=admin)).status_code == 404
    assert (await client.delete(f"/security/rules/{rule['id']}", headers=admin)).status_code == 204
