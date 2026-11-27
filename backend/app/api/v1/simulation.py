from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.websocket import broadcast_event
from app.models import (
    ImpairmentTypeEnum,
    NetworkImpairment,
    SimulationEngineEnum,
    SimulationStatusEnum,
    SimulationTopology,
)
from app.schemas import (
    ImpairmentCreate,
    ImpairmentResponse,
    SimulationTopologyCreate,
    SimulationTopologyListResponse,
    SimulationTopologyResponse,
)
from app.services.simulation import SimulationError, simulation_manager

router = APIRouter(prefix="/simulation", tags=["Simulation"])


async def _get_topology(db: AsyncSession, topology_id: UUID) -> SimulationTopology:
    result = await db.execute(
        select(SimulationTopology)
        .options(selectinload(SimulationTopology.impairments))
        .where(SimulationTopology.id == topology_id)
    )
    topology = result.scalar_one_or_none()
    if topology is None:
        raise NotFoundError("Simulation Topology", str(topology_id))
    return topology


def _validate_definition(definition: dict) -> None:
    nodes = definition.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValidationError("topology_definition.nodes must be a non-empty list")
    names = [str(node.get("name", "")) for node in nodes if isinstance(node, dict)]
    if len(names) != len(nodes) or any(not name for name in names):
        raise ValidationError("Every node needs a name")
    if len(set(names)) != len(names):
        raise ValidationError("Node names must be unique")
    for link in definition.get("links", []) or []:
        if not isinstance(link, dict) or link.get("source") not in names or link.get("target") not in names:
            raise ValidationError(f"Link {link!r} references an unknown node")


@router.get("/topologies", response_model=SimulationTopologyListResponse)
async def list_simulation_topologies(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List simulation topologies."""
    query = select(SimulationTopology).order_by(SimulationTopology.created_at.desc())
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    result = await db.execute(query.offset((page - 1) * page_size).limit(page_size))
    return SimulationTopologyListResponse(topologies=list(result.scalars().all()), total=total or 0)


@router.post("/topologies", response_model=SimulationTopologyResponse, status_code=status.HTTP_201_CREATED)
async def create_simulation_topology(
    topo_data: SimulationTopologyCreate,
    current_user=Depends(require_permission("simulation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create (define) a simulation topology."""
    _validate_definition(topo_data.topology_definition)
    topology = SimulationTopology(
        name=topo_data.name,
        description=topo_data.description,
        engine=SimulationEngineEnum(topo_data.engine),
        status=SimulationStatusEnum.DEFINED,
        topology_definition=topo_data.topology_definition,
        deploy_details={},
        created_by=current_user.id,
    )
    db.add(topology)
    await db.commit()
    await db.refresh(topology)
    return topology


@router.get("/topologies/{topology_id}", response_model=SimulationTopologyResponse)
async def get_simulation_topology(
    topology_id: UUID,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a simulation topology, including deployment details."""
    return await _get_topology(db, topology_id)


@router.delete("/topologies/{topology_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_simulation_topology(
    topology_id: UUID,
    current_user=Depends(require_permission("simulation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete a topology definition (must not be running)."""
    topology = await _get_topology(db, topology_id)
    if topology.status in (SimulationStatusEnum.RUNNING, SimulationStatusEnum.DEPLOYING):
        raise ConflictError("Destroy the running simulation before deleting it")
    await db.delete(topology)
    await db.commit()


@router.post("/topologies/{topology_id}/deploy", response_model=SimulationTopologyResponse)
async def deploy_simulation(
    topology_id: UUID,
    current_user=Depends(require_permission("simulation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Deploy a topology (Docker when available, otherwise recorded in simulated mode)."""
    if not settings.SIMULATION_ENABLED:
        raise ValidationError("Simulation lab is disabled (SIMULATION_ENABLED=false)")
    topology = await _get_topology(db, topology_id)
    if topology.status in (SimulationStatusEnum.RUNNING, SimulationStatusEnum.DEPLOYING):
        raise ConflictError("Simulation is already deployed")

    topology.status = SimulationStatusEnum.DEPLOYING
    topology.error_message = None
    await db.commit()

    try:
        details = await simulation_manager.deploy(topology)
        failed = [node for node in details.get("nodes", []) if node.get("status") == "error"]
        topology.deploy_details = details
        topology.deployed_at = datetime.now(timezone.utc)
        if failed:
            topology.status = SimulationStatusEnum.ERROR
            topology.error_message = f"{len(failed)} node(s) failed to start"
        else:
            topology.status = SimulationStatusEnum.RUNNING
    except SimulationError as exc:
        topology.status = SimulationStatusEnum.ERROR
        topology.error_message = str(exc)
    await db.commit()
    await db.refresh(topology)
    await broadcast_event(
        "simulation.status",
        {"topology_id": str(topology.id), "status": topology.status.value, "error": topology.error_message},
    )
    return topology


@router.delete("/topologies/{topology_id}/destroy", response_model=SimulationTopologyResponse)
async def destroy_simulation(
    topology_id: UUID,
    current_user=Depends(require_permission("simulation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Tear down a deployed simulation and deactivate its impairments."""
    topology = await _get_topology(db, topology_id)
    if topology.status not in (SimulationStatusEnum.RUNNING, SimulationStatusEnum.ERROR):
        raise ValidationError("Simulation is not deployed")

    outcome = await simulation_manager.destroy(topology)
    now = datetime.now(timezone.utc)
    for impairment in topology.impairments:
        if impairment.active:
            impairment.active = False
            impairment.removed_at = now
    topology.status = SimulationStatusEnum.STOPPED
    topology.deploy_details = {**(topology.deploy_details or {}), "teardown": outcome}
    await db.commit()
    await db.refresh(topology)
    await broadcast_event("simulation.status", {"topology_id": str(topology.id), "status": topology.status.value})
    return topology


@router.get("/topologies/{topology_id}/impairments", response_model=list[ImpairmentResponse])
async def list_impairments(
    topology_id: UUID,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List impairments (active and removed) for a topology."""
    topology = await _get_topology(db, topology_id)
    return sorted(topology.impairments, key=lambda impairment: impairment.created_at, reverse=True)


@router.post(
    "/topologies/{topology_id}/impairments",
    response_model=ImpairmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def inject_impairment(
    topology_id: UUID,
    impairment_data: ImpairmentCreate,
    current_user=Depends(require_permission("simulation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Inject a network impairment (latency, loss, bandwidth limit, partition)."""
    topology = await _get_topology(db, topology_id)
    if topology.status != SimulationStatusEnum.RUNNING:
        raise ValidationError("Deploy the simulation before injecting impairments")

    node_names = {str(node.get("name")) for node in (topology.topology_definition or {}).get("nodes", [])}
    target_node = impairment_data.target.get("node") or impairment_data.target.get("container")
    if target_node and str(target_node) not in node_names:
        raise ValidationError(f"Unknown target node '{target_node}'")

    impairment = NetworkImpairment(
        topology_id=topology.id,
        type=ImpairmentTypeEnum(impairment_data.type),
        target=impairment_data.target,
        parameters=impairment_data.parameters,
        active=True,
    )
    db.add(impairment)
    await db.flush()
    outcome = await simulation_manager.apply_impairment(topology, impairment)
    impairment.parameters = {**impairment.parameters, "_applied": outcome}
    await db.commit()
    await db.refresh(impairment)
    return impairment


@router.delete("/topologies/{topology_id}/impairments/{impairment_id}", response_model=ImpairmentResponse)
async def remove_impairment(
    topology_id: UUID,
    impairment_id: UUID,
    current_user=Depends(require_permission("simulation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Mark an impairment as removed."""
    impairment = await db.get(NetworkImpairment, impairment_id)
    if impairment is None or impairment.topology_id != topology_id:
        raise NotFoundError("Impairment", str(impairment_id))
    impairment.active = False
    impairment.removed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(impairment)
    return impairment
