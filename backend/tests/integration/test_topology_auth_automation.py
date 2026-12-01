"""Topology graph/path/connections, MFA + sessions, automation job CRUD and execution."""
import uuid

import pyotp
import pytest

from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _u():
    return uuid.uuid4().hex[:8]


async def _node(client, admin, name, node_type="switch", **extra):
    response = await client.post("/topology", json={"name": name, "node_type": node_type, **extra}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


async def test_topology_filters_links_and_shortest_path(client, admin):
    tag = _u()
    a = await _node(client, admin, f"{tag}-a", "router")
    b = await _node(client, admin, f"{tag}-b", "switch")
    c = await _node(client, admin, f"{tag}-c", "firewall")
    island = await _node(client, admin, f"{tag}-island", "server")

    ab = await client.post("/topology/connections", json={"source_node_id": a["id"], "target_node_id": b["id"], "connection_type": "fiber", "bandwidth_mbps": 1000}, headers=admin)
    bc = await client.post("/topology/connections", json={"source_node_id": b["id"], "target_node_id": c["id"], "connection_type": "ethernet"}, headers=admin)
    assert ab.status_code == 201 and bc.status_code == 201, (ab.text, bc.text)
    dup = await client.post("/topology/connections", json={"source_node_id": a["id"], "target_node_id": b["id"], "connection_type": "fiber"}, headers=admin)
    assert dup.status_code in (400, 409)
    self_link = await client.post("/topology/connections", json={"source_node_id": a["id"], "target_node_id": a["id"], "connection_type": "fiber"}, headers=admin)
    assert self_link.status_code in (400, 422)

    routers = (await client.get("/topology", params={"node_types": "router"}, headers=admin)).json()
    assert {n["node_type"] for n in routers["nodes"]} == {"router"} and any(n["id"] == a["id"] for n in routers["nodes"])
    assert (await client.get("/topology", params={"include_connections": "false"}, headers=admin)).json()["edges"] == []
    assert (await client.get("/topology", params={"status": "unknown"}, headers=admin)).status_code == 200

    detail = (await client.get(f"/topology/nodes/{b['id']}", headers=admin)).json()
    assert len(detail["connections"]) == 2
    path = await client.get("/topology/path", params={"source": a["id"], "target": c["id"]}, headers=admin)
    assert path.status_code == 200 and path.json()["path"] == [a["id"], b["id"], c["id"]] and path.json()["hops"] == 2
    assert (await client.get("/topology/path", params={"source": a["id"], "target": island["id"]}, headers=admin)).status_code == 404

    updated = await client.patch(f"/topology/nodes/{a['id']}", json={"location": "DC1", "labels": ["core"]}, headers=admin)
    assert updated.json()["location"] == "DC1" and updated.json()["labels"] == ["core"]
    assert (await client.get(f"/topology/nodes/{a['id']}/status", headers=admin)).status_code == 200
    assert (await client.get("/topology/summary", headers=admin)).json()["total_connections"] >= 2
    assert (await client.delete(f"/topology/connections/{ab.json()['id']}", headers=admin)).status_code == 204
    assert (await client.get("/topology/path", params={"source": a["id"], "target": c["id"]}, headers=admin)).status_code == 404
    assert (await client.delete(f"/topology/nodes/{island['id']}", headers=admin)).status_code == 204
    assert (await client.get(f"/topology/nodes/{island['id']}", headers=admin)).status_code == 404
    assert (await client.patch(f"/topology/nodes/{uuid.uuid4()}", json={"rack": "r1"}, headers=admin)).status_code == 404


async def test_mfa_enrolment_sessions_and_backup_codes(client, admin):
    name = f"mfa{_u()}"
    await client.post("/users", json={"email": f"{name}@example.com", "username": name, "password": "Mfa-Password-123!"}, headers=admin)
    me = bearer(await login(client, name, "Mfa-Password-123!"))

    assert (await client.post("/auth/mfa/verify", json={"code": "123456"}, headers=me)).status_code == 400  # not initialised
    enabled = await client.post("/auth/mfa/enable", headers=me)
    assert enabled.status_code == 200
    secret, backups = enabled.json()["secret"], enabled.json()["backup_codes"]
    assert (await client.post("/auth/mfa/verify", json={"code": "000000"}, headers=me)).status_code == 400
    assert (await client.post("/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers=me)).status_code == 200
    assert (await client.post("/auth/mfa/enable", headers=me)).status_code == 409

    # Password alone no longer yields tokens.
    step1 = (await client.post("/auth/login", data={"username": name, "password": "Mfa-Password-123!"})).json()
    assert step1["mfa_required"] is True and not step1.get("access_token")
    wrong = await client.post("/auth/mfa/login", json={"mfa_token": step1["mfa_token"], "code": "000000"})
    assert wrong.status_code in (400, 401)
    ok = await client.post("/auth/mfa/login", json={"mfa_token": step1["mfa_token"], "code": pyotp.TOTP(secret).now()})
    assert ok.status_code == 200, ok.text
    full = bearer(ok.json())

    sessions = (await client.get("/auth/sessions", headers=full)).json()["sessions"]
    assert len(sessions) >= 1
    assert (await client.delete(f"/auth/sessions/{sessions[0]['id']}", headers=full)).status_code in (200, 204)
    assert (await client.delete(f"/auth/sessions/{uuid.uuid4()}", headers=full)).status_code == 404

    # A backup code works for disabling MFA.
    assert (await client.post("/auth/mfa/disable", json={"code": "999999"}, headers=full)).status_code == 400
    assert (await client.post("/auth/mfa/disable", json={"code": backups[0]}, headers=full)).status_code == 200
    assert (await client.post("/auth/mfa/disable", json={"code": backups[1]}, headers=full)).status_code == 409  # already off
    assert not (await client.post("/auth/login", data={"username": name, "password": "Mfa-Password-123!"})).json().get("mfa_required")


async def test_automation_job_crud_and_every_job_type_runs(client, admin):
    node = await _node(client, admin, f"auto-{_u()}", "router", management_ip="127.0.0.1")
    created_ids = []
    for job_type in ("validation", "alert_generation", "report_generation", "connectivity_test", "diagnostic"):
        params = {"target_ip": "127.0.0.1"} if job_type in ("connectivity_test", "diagnostic") else {}
        if job_type == "diagnostic":
            params["checks"] = ["dns"]
        job = await client.post("/automation/jobs", json={"name": f"{job_type}-{_u()}", "job_type": job_type, "parameters": params, "target_nodes": [node["id"]]}, headers=admin)
        assert job.status_code == 201, (job_type, job.text)
        created_ids.append(job.json()["id"])
        run = await client.post(f"/automation/jobs/{job.json()['id']}/run", json={"dry_run": True}, headers=admin)
        assert run.status_code == 201, run.text

    listed = (await client.get("/automation/jobs", headers=admin)).json()
    assert len(listed["jobs"]) >= 5
    assert (await client.get(f"/automation/jobs/{created_ids[0]}", headers=admin)).status_code == 200
    patched = await client.patch(f"/automation/jobs/{created_ids[0]}", json={"description": "edited", "is_enabled": False}, headers=admin)
    assert patched.status_code == 200, patched.text
    assert (await client.post(f"/automation/jobs/{created_ids[0]}/run", json={}, headers=admin)).status_code in (400, 422)
    assert (await client.get("/automation/runs", params={"job_id": created_ids[1]}, headers=admin)).status_code == 200
    assert (await client.get(f"/automation/runs/{uuid.uuid4()}", headers=admin)).status_code == 404
    assert (await client.delete(f"/automation/jobs/{created_ids[0]}", headers=admin)).status_code == 204
    assert (await client.get(f"/automation/jobs/{created_ids[0]}", headers=admin)).status_code == 404
