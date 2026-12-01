from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError, ConflictError, ValidationError
from app.models import ConfigSnapshot, DeviceMetric, NetworkNode, NetworkConnection, NodeStatusHistory
from app.core.crypto import decrypt
from app.core.websocket import broadcast_event
from app.services.config_backup import BackupError, backup_node, get_ssh_config, set_ssh_config, unified_diff
from app.services.discovery import DiscoveryError, discover
from app.services.snmp_collector import PySnmpClient
from app.services.polling import discover_links, get_snmp_config, poll_node, set_snmp_config
from app.schemas import (
    NodeCreate, NodeUpdate, NodeResponse, NodeDetailResponse,
    ConnectionCreate, ConnectionResponse, TopologyGraph, PathResponse,
    NodeStatusResponse, TopologyFilters, PaginatedResponse, NodeType, NodeStatus,
    SnmpConfigIn, SnmpStatusResponse, PollResultResponse, SshConfigIn, DiscoverRequest,
)
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/topology", tags=["Topology"])


@router.get("", response_model=TopologyGraph)
async def get_topology(
    node_types: Optional[List[NodeType]] = Query(None),
    status: Optional[List[NodeStatus]] = Query(None),
    include_connections: bool = Query(True),
    depth: int = Query(3, ge=1, le=10),
    limit: Optional[int] = Query(None, ge=1, le=10000, description="Page size for very large estates (default: all nodes)"),
    offset: int = Query(0, ge=0),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get network topology graph. List filters use repeated params (?node_types=router&node_types=switch)."""
    filters = TopologyFilters(node_types=node_types, status=status, include_connections=include_connections, depth=depth)
    query = select(NetworkNode).options(selectinload(NetworkNode.source_connections).selectinload(NetworkConnection.target_node))
    
    if filters.node_types:
        query = query.where(NetworkNode.node_type.in_(filters.node_types))
    if filters.status:
        query = query.where(NetworkNode.status.in_(filters.status))
    
    query = query.order_by(NetworkNode.name, NetworkNode.id)
    if limit is not None:
        query = query.offset(offset).limit(limit)
    result = await db.execute(query)
    nodes = result.scalars().all()
    
    edges = []
    if filters.include_connections:
        for node in nodes:
            for conn in node.source_connections:
                edges.append(conn)
    
    return TopologyGraph(nodes=nodes, edges=edges)


@router.get("/summary")
async def get_topology_summary(
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get topology summary statistics."""
    total_nodes = await db.scalar(select(func.count(NetworkNode.id)))
    online_nodes = await db.scalar(select(func.count(NetworkNode.id)).where(NetworkNode.status == "online"))
    offline_nodes = await db.scalar(select(func.count(NetworkNode.id)).where(NetworkNode.status == "offline"))
    degraded_nodes = await db.scalar(select(func.count(NetworkNode.id)).where(NetworkNode.status == "degraded"))
    
    total_connections = await db.scalar(select(func.count(NetworkConnection.id)))
    up_connections = await db.scalar(select(func.count(NetworkConnection.id)).where(NetworkConnection.status == "up"))
    down_connections = await db.scalar(select(func.count(NetworkConnection.id)).where(NetworkConnection.status == "down"))
    
    return {
        "total_nodes": total_nodes,
        "online_nodes": online_nodes,
        "offline_nodes": offline_nodes,
        "degraded_nodes": degraded_nodes,
        "total_connections": total_connections,
        "up_connections": up_connections,
        "down_connections": down_connections,
    }


@router.post("", response_model=NodeResponse, status_code=status.HTTP_201_CREATED)
async def create_node(
    node_data: NodeCreate,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create a network node."""
    node = NetworkNode(
        **node_data.model_dump(),
        created_by=current_user.id,
        tenant_id=current_user.tenant_id,
    )
    db.add(node)
    await db.commit()
    await db.refresh(node)
    return node


@router.get("/nodes/{node_id}", response_model=NodeDetailResponse)
async def get_node(
    node_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get node details."""
    result = await db.execute(
        select(NetworkNode)
        .options(
            selectinload(NetworkNode.source_connections).selectinload(NetworkConnection.target_node),
            selectinload(NetworkNode.target_connections).selectinload(NetworkConnection.source_node),
        )
        .where(NetworkNode.id == node_id)
    )
    node = result.scalar_one_or_none()
    if not node:
        raise NotFoundError("Node", str(node_id))
    detail = NodeDetailResponse.model_validate(node)
    detail.connections = [
        ConnectionResponse.model_validate(connection)
        for connection in [*node.source_connections, *node.target_connections]
    ]
    return detail


async def _node_or_404(db: AsyncSession, node_id: UUID) -> NetworkNode:
    node = await db.get(NetworkNode, node_id)
    if not node:
        raise NotFoundError("Node", str(node_id))
    return node


@router.post("/discover")
async def discover_devices(
    request: DiscoverRequest,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Sweep a private subnet over SNMP and add devices that answer (existing management IPs are skipped)."""
    try:
        result = await discover(db, request.cidr, request.snmp.model_dump(exclude_none=True), PySnmpClient(timeout=1.0, retries=0), created_by=current_user.id, tenant_id=current_user.tenant_id)
    except DiscoveryError as exc:
        raise ValidationError(str(exc))
    await db.commit()
    return result


@router.put("/nodes/{node_id}/snmp", response_model=SnmpStatusResponse)
async def set_node_snmp(
    node_id: UUID,
    config: SnmpConfigIn,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Store SNMP credentials for a node (encrypted; write-only)."""
    node = await _node_or_404(db, node_id)
    set_snmp_config(node, config.model_dump(exclude_none=True))
    await db.commit()
    return SnmpStatusResponse(configured=True, version=config.version)


@router.get("/nodes/{node_id}/snmp", response_model=SnmpStatusResponse)
async def get_node_snmp(
    node_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    node = await _node_or_404(db, node_id)
    config = get_snmp_config(node)
    return SnmpStatusResponse(configured=bool(config), version=config["version"] if config else None)


@router.post("/nodes/{node_id}/poll", response_model=PollResultResponse)
async def poll_node_now(
    node_id: UUID,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Poll the node over SNMP right now and discover LLDP neighbours."""
    node = await _node_or_404(db, node_id)
    before = await db.scalar(select(func.count()).select_from(DeviceMetric).where(DeviceMetric.node_id == node.id))
    result = await poll_node(db, node)
    links = await discover_links(db, node) if result.reachable else 0
    await db.commit()
    after = await db.scalar(select(func.count()).select_from(DeviceMetric).where(DeviceMetric.node_id == node.id))
    return PollResultResponse(reachable=result.reachable, metrics_recorded=after - before, links_discovered=links, error=result.error)


@router.put("/nodes/{node_id}/ssh", response_model=SnmpStatusResponse)
async def set_node_ssh(
    node_id: UUID,
    config: SshConfigIn,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Store the SSH login used for config backup (encrypted; write-only)."""
    node = await _node_or_404(db, node_id)
    new = config.model_dump(exclude_none=True)
    old = get_ssh_config(node)
    if old and old.get("host_key") and old.get("port", 22) == new.get("port", 22):
        new["host_key"] = old["host_key"]  # changing the login must not silently drop the pinned key
    set_ssh_config(node, new)
    await db.commit()
    return SnmpStatusResponse(configured=True, version="ssh")


@router.delete("/nodes/{node_id}/ssh/host-key", status_code=status.HTTP_204_NO_CONTENT)
async def unpin_ssh_host_key(
    node_id: UUID,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Forget the pinned SSH host key (use after a device was legitimately replaced); the next backup pins the new one."""
    node = await _node_or_404(db, node_id)
    config = get_ssh_config(node)
    if config and "host_key" in config:
        config.pop("host_key")
        set_ssh_config(node, config)
        await db.commit()


@router.post("/nodes/{node_id}/backup")
async def backup_node_config(
    node_id: UUID,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Fetch the running config now (read-only command) and store a snapshot if it changed."""
    node = await _node_or_404(db, node_id)
    try:
        outcome = await backup_node(db, node)
    except BackupError as exc:
        raise ValidationError(str(exc))
    await db.commit()
    if outcome.get("changed"):
        await broadcast_event("config.changed", {"node_id": str(node.id), "snapshot_id": outcome["snapshot_id"]})
    return outcome


# Configs contain secrets: reading them needs topology:write, not just read.
@router.get("/nodes/{node_id}/configs")
async def list_node_configs(
    node_id: UUID,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    await _node_or_404(db, node_id)
    rows = (await db.execute(
        select(ConfigSnapshot).where(ConfigSnapshot.node_id == node_id).order_by(ConfigSnapshot.taken_at.desc(), ConfigSnapshot.id.desc()).limit(100)
    )).scalars().all()
    return {"snapshots": [{"id": r.id, "taken_at": r.taken_at, "sha256": r.sha256, "size_bytes": r.size_bytes} for r in rows]}


@router.get("/configs/{snapshot_id}")
async def get_config_snapshot(
    snapshot_id: int,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    snapshot = await db.get(ConfigSnapshot, snapshot_id)
    if not snapshot:
        raise NotFoundError("Config snapshot", str(snapshot_id))
    return {"id": snapshot.id, "node_id": snapshot.node_id, "taken_at": snapshot.taken_at, "content": decrypt(snapshot.content_encrypted)}


@router.get("/nodes/{node_id}/configs/diff")
async def diff_node_configs(
    node_id: UUID,
    from_id: Optional[int] = Query(None, alias="from"),
    to_id: Optional[int] = Query(None, alias="to"),
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Unified diff between two snapshots (default: the latest two)."""
    await _node_or_404(db, node_id)
    if from_id is None or to_id is None:
        latest = (await db.execute(
            select(ConfigSnapshot).where(ConfigSnapshot.node_id == node_id).order_by(ConfigSnapshot.taken_at.desc(), ConfigSnapshot.id.desc()).limit(2)
        )).scalars().all()
        if len(latest) < 2:
            raise ValidationError("Need at least two snapshots to diff")
        to_snap, from_snap = latest
    else:
        from_snap, to_snap = await db.get(ConfigSnapshot, from_id), await db.get(ConfigSnapshot, to_id)
        if not from_snap or not to_snap or from_snap.node_id != node_id or to_snap.node_id != node_id:
            raise NotFoundError("Config snapshot", f"{from_id}/{to_id}")
    diff = unified_diff(decrypt(from_snap.content_encrypted), decrypt(to_snap.content_encrypted), f"snapshot {from_snap.id}", f"snapshot {to_snap.id}")
    return {"from": from_snap.id, "to": to_snap.id, "identical": not diff, "diff": diff}


@router.patch("/nodes/{node_id}", response_model=NodeResponse)
async def update_node(
    node_id: UUID,
    node_update: NodeUpdate,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update node."""
    node = await db.get(NetworkNode, node_id)
    if not node:
        raise NotFoundError("Node", str(node_id))
    
    update_data = node_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(node, field, value)
    
    await db.commit()
    await db.refresh(node)
    return node


@router.delete("/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_node(
    node_id: UUID,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete node."""
    node = await db.get(NetworkNode, node_id)
    if not node:
        raise NotFoundError("Node", str(node_id))
    
    await db.delete(node)
    await db.commit()
    return


@router.get("/nodes/{node_id}/status", response_model=NodeStatusResponse)
async def get_node_status(
    node_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get node status."""
    node = await db.get(NetworkNode, node_id)
    if not node:
        raise NotFoundError("Node", str(node_id))
    
    # Get latest status history
    result = await db.execute(
        select(NodeStatusHistory)
        .where(NodeStatusHistory.node_id == node_id)
        .order_by(NodeStatusHistory.checked_at.desc())
        .limit(1)
    )
    latest = result.scalar_one_or_none()
    
    return NodeStatusResponse(
        node_id=node_id,
        status=node.status,
        last_check=latest.checked_at if latest else node.updated_at,
        response_time_ms=latest.response_time_ms if latest else None,
        uptime_percentage=None,  # Calculate from history
    )


@router.post("/connections", response_model=ConnectionResponse, status_code=status.HTTP_201_CREATED)
async def create_connection(
    conn_data: ConnectionCreate,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create connection between nodes."""
    if conn_data.source_node_id == conn_data.target_node_id:
        raise ValidationError("A node cannot be connected to itself")
    # Verify nodes exist
    source = await db.get(NetworkNode, conn_data.source_node_id)
    target = await db.get(NetworkNode, conn_data.target_node_id)
    if not source or not target:
        raise NotFoundError("Node", "source or target")
    
    # Check for duplicate
    existing = await db.execute(
        select(NetworkConnection).where(
            NetworkConnection.source_node_id == conn_data.source_node_id,
            NetworkConnection.target_node_id == conn_data.target_node_id,
            NetworkConnection.source_interface == conn_data.source_interface,
            NetworkConnection.target_interface == conn_data.target_interface,
        )
    )
    if existing.scalar_one_or_none():
        raise ConflictError("Connection already exists")
    
    connection = NetworkConnection(**conn_data.model_dump())
    db.add(connection)
    await db.commit()
    await db.refresh(connection)
    return connection


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    connection_id: UUID,
    current_user = Depends(require_permission("topology", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete connection."""
    connection = await db.get(NetworkConnection, connection_id)
    if not connection:
        raise NotFoundError("Connection", str(connection_id))
    
    await db.delete(connection)
    await db.commit()
    return


@router.get("/path", response_model=PathResponse)
async def compute_path(
    source: UUID = Query(...),
    target: UUID = Query(...),
    algorithm: str = Query("dijkstra"),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Compute path between two nodes."""
    # Simple BFS path finding
    # In production, use networkx or similar
    from collections import deque
    
    # Build adjacency list
    result = await db.execute(
        select(NetworkConnection).where(NetworkConnection.status == "up")
    )
    connections = result.scalars().all()
    
    adj = {}
    for conn in connections:
        if conn.source_node_id not in adj:
            adj[conn.source_node_id] = []
        if conn.target_node_id not in adj:
            adj[conn.target_node_id] = []
        adj[conn.source_node_id].append(conn.target_node_id)
        adj[conn.target_node_id].append(conn.source_node_id)
    
    # BFS
    queue = deque([(source, [source])])
    visited = {source}
    
    while queue:
        current, path = queue.popleft()
        if current == target:
            return PathResponse(
                path=path,
                total_latency_ms=0,
                total_bandwidth_mbps=0,
                hops=len(path) - 1,
            )
        for neighbor in adj.get(current, []):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append((neighbor, path + [neighbor]))
    
    raise NotFoundError("Path", f"{source} -> {target}")