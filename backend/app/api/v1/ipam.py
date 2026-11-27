from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError, ConflictError, ValidationError
from app.models import IPNetwork, Subnet, IPAddress, IPReservation
from app.schemas import (
    NetworkCreate, NetworkResponse, NetworkDetailResponse,
    SubnetCreate, SubnetResponse, SubnetListResponse, SubnetUtilizationResponse,
    IPAllocateRequest, IPAddressResponse, IPAddressListResponse, IPAddressUpdate,
    CIDRCalculationRequest, CIDRCalculationResponse,
    PaginatedResponse,
)
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ipam", tags=["IPAM"])


# Network endpoints
@router.get("/networks", response_model=PaginatedResponse[NetworkResponse])
async def list_networks(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    version: Optional[int] = Query(None, ge=4, le=6),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List IP networks."""
    query = select(IPNetwork)
    if version:
        query = query.where(IPNetwork.version == version)
    query = query.order_by(IPNetwork.created_at.desc())
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    networks = result.scalars().all()
    
    return PaginatedResponse(
        items=networks,
        total=total,
        page=page,
        page_size=page_size,
        pages=(total + page_size - 1) // page_size,
    )


@router.post("/networks", response_model=NetworkResponse, status_code=status.HTTP_201_CREATED)
async def create_network(
    network_data: NetworkCreate,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create IP network."""
    # Validate CIDR
    try:
        network = ipaddress.ip_network(network_data.cidr, strict=False)
    except ValueError as e:
        raise ValidationError(f"Invalid CIDR: {str(e)}")
    
    # Check for overlap
    existing = await db.execute(select(IPNetwork))
    for net in existing.scalars().all():
        try:
            existing_net = ipaddress.ip_network(net.cidr)
            if network.overlaps(existing_net):
                raise ConflictError(f"CIDR overlaps with existing network: {net.cidr}")
        except ValueError:
            pass
    
    network = IPNetwork(
        **network_data.model_dump(),
        version=network.version,
        created_by=current_user.id,
    )
    db.add(network)
    await db.commit()
    await db.refresh(network)
    return network


@router.get("/networks/{network_id}", response_model=NetworkDetailResponse)
async def get_network(
    network_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get network with subnets."""
    result = await db.execute(
        select(IPNetwork)
        .options(selectinload(IPNetwork.subnets))
        .where(IPNetwork.id == network_id)
    )
    network = result.scalar_one_or_none()
    if not network:
        raise NotFoundError("Network", str(network_id))
    return network


@router.patch("/networks/{network_id}", response_model=NetworkResponse)
async def update_network(
    network_id: UUID,
    name: Optional[str] = None,
    description: Optional[str] = None,
    vlan_id: Optional[int] = None,
    vrf_name: Optional[str] = None,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update network."""
    network = await db.get(IPNetwork, network_id)
    if not network:
        raise NotFoundError("Network", str(network_id))
    
    if name is not None:
        network.name = name
    if description is not None:
        network.description = description
    if vlan_id is not None:
        network.vlan_id = vlan_id
    if vrf_name is not None:
        network.vrf_name = vrf_name
    
    await db.commit()
    await db.refresh(network)
    return network


@router.delete("/networks/{network_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_network(
    network_id: UUID,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete network."""
    network = await db.get(IPNetwork, network_id)
    if not network:
        raise NotFoundError("Network", str(network_id))
    
    await db.delete(network)
    await db.commit()
    return


# Subnet endpoints
@router.get("/subnets", response_model=SubnetListResponse)
async def list_subnets(
    network_id: Optional[UUID] = Query(None),
    parent_subnet_id: Optional[UUID] = Query(None),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List subnets."""
    query = select(Subnet)
    if network_id:
        query = query.where(Subnet.network_id == network_id)
    if parent_subnet_id:
        query = query.where(Subnet.parent_subnet_id == parent_subnet_id)
    query = query.order_by(Subnet.created_at.desc())
    
    result = await db.execute(query)
    subnets = result.scalars().all()
    return SubnetListResponse(subnets=subnets)


@router.post("/subnets", response_model=SubnetResponse, status_code=status.HTTP_201_CREATED)
async def create_subnet(
    subnet_data: SubnetCreate,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create subnet."""
    # Validate CIDR
    try:
        subnet = ipaddress.ip_network(subnet_data.cidr, strict=False)
    except ValueError as e:
        raise ValidationError(f"Invalid CIDR: {str(e)}")
    
    # Verify parent network exists
    parent_network = await db.get(IPNetwork, subnet_data.network_id)
    if not parent_network:
        raise NotFoundError("Network", str(subnet_data.network_id))
    
    # Check if subnet is within parent network
    parent_net = ipaddress.ip_network(parent_network.cidr)
    if not subnet.subnet_of(parent_net):
        raise ValidationError("Subnet must be within parent network")
    
    # Check parent subnet if specified
    if subnet_data.parent_subnet_id:
        parent_subnet = await db.get(Subnet, subnet_data.parent_subnet_id)
        if not parent_subnet:
            raise NotFoundError("Subnet", str(subnet_data.parent_subnet_id))
        parent_subnet_net = ipaddress.ip_network(parent_subnet.cidr)
        if not subnet.subnet_of(parent_subnet_net):
            raise ValidationError("Subnet must be within parent subnet")
    
    # Check for overlap with siblings
    siblings = await db.execute(
        select(Subnet).where(Subnet.network_id == subnet_data.network_id)
    )
    for sib in siblings.scalars().all():
        sib_net = ipaddress.ip_network(sib.cidr)
        if subnet.overlaps(sib_net):
            raise ConflictError(f"Subnet overlaps with existing subnet: {sib.cidr}")
    
    subnet = Subnet(
        **subnet_data.model_dump(),
        version=subnet.version,
        created_by=current_user.id,
    )
    db.add(subnet)
    await db.commit()
    await db.refresh(subnet)
    return subnet


@router.get("/subnets/{subnet_id}", response_model=SubnetResponse)
async def get_subnet(
    subnet_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get subnet details."""
    subnet = await db.get(Subnet, subnet_id)
    if not subnet:
        raise NotFoundError("Subnet", str(subnet_id))
    return subnet


@router.get("/subnets/{subnet_id}/utilization", response_model=SubnetUtilizationResponse)
async def get_subnet_utilization(
    subnet_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get subnet utilization statistics."""
    subnet = await db.get(Subnet, subnet_id)
    if not subnet:
        raise NotFoundError("Subnet", str(subnet_id))
    
    # Count IPs by status
    result = await db.execute(
        select(IPAddress.status, func.count(IPAddress.id))
        .where(IPAddress.subnet_id == subnet_id)
        .group_by(IPAddress.status)
    )
    counts = {row[0]: row[1] for row in result.all()}
    
    # Calculate total hosts
    subnet_net = ipaddress.ip_network(subnet.cidr)
    total_hosts = subnet_net.num_addresses - 2 if subnet.version == 4 else subnet_net.num_addresses
    
    allocated = counts.get("allocated", 0)
    reserved = counts.get("reserved", 0)
    available = counts.get("available", 0)
    
    utilization_pct = ((allocated + reserved) / total_hosts * 100) if total_hosts > 0 else 0
    
    return SubnetUtilizationResponse(
        subnet_id=subnet_id,
        name=subnet.name,
        cidr=subnet.cidr,
        total_hosts=total_hosts,
        allocated_count=allocated,
        reserved_count=reserved,
        available_count=available,
        utilization_pct=round(utilization_pct, 2),
    )


@router.get("/subnets/{subnet_id}/addresses", response_model=IPAddressListResponse)
async def list_ip_addresses(
    subnet_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    status: Optional[List[str]] = Query(None),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List IP addresses in subnet."""
    subnet = await db.get(Subnet, subnet_id)
    if not subnet:
        raise NotFoundError("Subnet", str(subnet_id))
    
    query = select(IPAddress).where(IPAddress.subnet_id == subnet_id)
    if status:
        query = query.where(IPAddress.status.in_(status))
    query = query.order_by(IPAddress.ip_address)
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    addresses = result.scalars().all()
    
    return IPAddressListResponse(addresses=addresses)


@router.post("/subnets/{subnet_id}/addresses", response_model=IPAddressResponse, status_code=status.HTTP_201_CREATED)
async def allocate_ip(
    subnet_id: UUID,
    alloc_data: IPAllocateRequest,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Allocate IP address in subnet."""
    subnet = await db.get(Subnet, subnet_id)
    if not subnet:
        raise NotFoundError("Subnet", str(subnet_id))
    
    # Determine IP to allocate
    if alloc_data.ip_address:
        ip_str = alloc_data.ip_address
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            raise ValidationError("Invalid IP address")
        
        # Check if IP is in subnet
        subnet_net = ipaddress.ip_network(subnet.cidr)
        if ip not in subnet_net:
            raise ValidationError("IP address not in subnet")
        
        # Check for conflict
        existing = await db.execute(
            select(IPAddress).where(
                IPAddress.subnet_id == subnet_id,
                IPAddress.ip_address == ip_str,
                IPAddress.status != "available"
            )
        )
        if existing.scalar_one_or_none():
            raise ConflictError("IP address already allocated or reserved")
    else:
        # Auto-assign next available IP
        result = await db.execute(
            select(IPAddress.ip_address)
            .where(IPAddress.subnet_id == subnet_id)
            .order_by(IPAddress.ip_address)
        )
        allocated_ips = {row[0] for row in result.all()}
        
        subnet_net = ipaddress.ip_network(subnet.cidr)
        ip_str = None
        for ip in subnet_net.hosts():
            if str(ip) not in allocated_ips:
                ip_str = str(ip)
                break
        
        if not ip_str:
            raise ValidationError("No available IP addresses in subnet")
    
    # Check for reservation
    reservation = await db.execute(
        select(IPReservation).where(
            IPReservation.subnet_id == subnet_id,
            IPReservation.ip_address == ip_str
        )
    )
    reservation = reservation.scalar_one_or_none()
    if reservation:
        # Use reservation details
        if reservation.mac_address:
            alloc_data.mac_address = str(reservation.mac_address)
        if reservation.hostname:
            alloc_data.hostname = reservation.hostname
        
        # Delete reservation
        await db.delete(reservation)
    
    ip_address = IPAddress(
        subnet_id=subnet_id,
        ip_address=ip_str,
        version=subnet.version,
        status="allocated",
        allocation_type=alloc_data.allocation_type or "static",
        hostname=alloc_data.hostname,
        mac_address=alloc_data.mac_address,
        node_id=alloc_data.node_id,
        description=alloc_data.description,
        allocated_by=current_user.id,
        allocated_at=datetime.now(timezone.utc),
    )
    db.add(ip_address)
    await db.commit()
    await db.refresh(ip_address)
    return ip_address


@router.get("/addresses/{address_id}", response_model=IPAddressResponse)
async def get_ip_address(
    address_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get IP address details."""
    ip = await db.get(IPAddress, address_id)
    if not ip:
        raise NotFoundError("IP Address", str(address_id))
    return ip


@router.patch("/addresses/{address_id}", response_model=IPAddressResponse)
async def update_ip_address(
    address_id: UUID,
    update_data: IPAddressUpdate,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update IP address."""
    ip = await db.get(IPAddress, address_id)
    if not ip:
        raise NotFoundError("IP Address", str(address_id))
    
    if update_data.status is not None:
        ip.status = update_data.status
    if update_data.hostname is not None:
        ip.hostname = update_data.hostname
    if update_data.description is not None:
        ip.description = update_data.description
    
    await db.commit()
    await db.refresh(ip)
    return ip


@router.delete("/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
async def release_ip(
    address_id: UUID,
    current_user = Depends(require_permission("ipam", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Release IP address."""
    ip = await db.get(IPAddress, address_id)
    if not ip:
        raise NotFoundError("IP Address", str(address_id))
    
    ip.status = "available"
    ip.hostname = None
    ip.mac_address = None
    ip.node_id = None
    ip.allocated_by = None
    ip.allocated_at = None
    
    await db.commit()
    return


@router.post("/calculate", response_model=CIDRCalculationResponse)
async def calculate_cidr(
    calc_request: CIDRCalculationRequest,
    current_user = Depends(get_current_active_user),
):
    """Perform CIDR calculations."""
    try:
        network = ipaddress.ip_network(calc_request.cidr, strict=False)
    except ValueError as e:
        raise ValidationError(f"Invalid CIDR: {str(e)}")
    
    if network.version == 4:
        netmask = str(network.netmask)
        wildcard = str(ipaddress.IPv4Address(int(ipaddress.IPv4Address('255.255.255.255')) - int(network.netmask)))
    else:
        netmask = str(network.netmask)
        wildcard = "::"
    
    subnets_list = []
    if calc_request.subnet_count:
        try:
            new_prefix = network.prefixlen + (calc_request.subnet_count - 1).bit_length()
            for subnet in network.subnets(new_prefix=new_prefix):
                subnets_list.append({
                    "cidr": str(subnet),
                    "network_address": str(subnet.network_address),
                    "broadcast_address": str(subnet.broadcast_address) if subnet.version == 4 else "",
                    "usable_hosts": subnet.num_addresses - 2 if subnet.version == 4 else subnet.num_addresses,
                })
        except ValueError:
            pass
    
    return CIDRCalculationResponse(
        network_address=str(network.network_address),
        broadcast_address=str(network.broadcast_address) if network.version == 4 else "",
        first_host=str(ipaddress.IPv4Address(int(network.network_address) + 1)) if network.version == 4 else "",
        last_host=str(ipaddress.IPv4Address(int(network.broadcast_address) - 1)) if network.version == 4 else "",
        total_hosts=network.num_addresses,
        usable_hosts=network.num_addresses - 2 if network.version == 4 else network.num_addresses,
        subnet_mask=netmask,
        wildcard_mask=wildcard,
        subnets=subnets_list,
    )


# Import at the end
import ipaddress
from datetime import datetime, timezone