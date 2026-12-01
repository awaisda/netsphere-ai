from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError, ConflictError, ValidationError
from app.models import DeviceMetric, NetworkNode, NetworkConnection, NodeStatusHistory
from app.services.polling import discover_links, get_snmp_config, poll_node, set_snmp_config
from app.schemas import (
    NodeCreate, NodeUpdate, NodeResponse, NodeDetailResponse,
    ConnectionCreate, ConnectionResponse, TopologyGraph, PathResponse,
    NodeStatusResponse, TopologyFilters, PaginatedResponse, NodeType, NodeStatus,
    SnmpConfigIn, SnmpStatusResponse, PollResultResponse,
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