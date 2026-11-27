"""Cloud provider adapters.

Adapters return a normalised list of cloud resources. Real SDK calls are used
only when the relevant optional dependency and credentials are present;
otherwise the adapter produces a deterministic simulated inventory so the
dashboard, sync flow, and AI tooling work offline.
"""
from __future__ import annotations

import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import CloudProvider, CloudProviderTypeEnum, CloudResource

logger = logging.getLogger(__name__)


class CloudAdapterError(RuntimeError):
    pass


@dataclass
class CloudResourceRecord:
    resource_type: str
    resource_id: str
    name: Optional[str] = None
    region: Optional[str] = None
    properties: Dict[str, Any] = field(default_factory=dict)
    tags: Dict[str, Any] = field(default_factory=dict)


class BaseCloudAdapter(ABC):
    def __init__(self, provider: CloudProvider) -> None:
        self.provider = provider

    @abstractmethod
    async def list_resources(self) -> List[CloudResourceRecord]:
        raise NotImplementedError

    async def test_connection(self) -> bool:
        return True

    def _seed(self, value: str) -> str:
        return hashlib.sha256(f"{self.provider.id}:{value}".encode()).hexdigest()[:12]


class SimulatedAdapter(BaseCloudAdapter):
    """Deterministic inventory based on the provider configuration."""

    async def list_resources(self) -> List[CloudResourceRecord]:
        config = self.provider.config or {}
        configured = config.get("resources")
        if isinstance(configured, list) and configured:
            records: List[CloudResourceRecord] = []
            for index, item in enumerate(configured):
                if not isinstance(item, dict):
                    continue
                records.append(
                    CloudResourceRecord(
                        resource_type=str(item.get("type") or item.get("resource_type") or "resource"),
                        resource_id=str(item.get("id") or item.get("resource_id") or f"{self._seed(str(index))}"),
                        name=item.get("name"),
                        region=item.get("region") or self.provider.region,
                        properties=item.get("properties") or {},
                        tags=item.get("tags") or {},
                    )
                )
            return records

        region = self.provider.region or "us-east-1"
        provider_type = self.provider.provider_type.value
        seed = self._seed(provider_type)
        return [
            CloudResourceRecord(
                resource_type="vpc",
                resource_id=f"vpc-{seed}",
                name=f"{self.provider.name}-vpc",
                region=region,
                properties={"cidr_block": "10.0.0.0/16", "is_default": False, "state": "available"},
                tags={"Environment": "simulated", "ManagedBy": "NetSphere AI"},
            ),
            CloudResourceRecord(
                resource_type="subnet",
                resource_id=f"subnet-{seed}",
                name=f"{self.provider.name}-public-subnet",
                region=region,
                properties={"cidr_block": "10.0.1.0/24", "available_ips": 251, "state": "available"},
                tags={"Tier": "public"},
            ),
            CloudResourceRecord(
                resource_type="instance",
                resource_id=f"i-{seed}",
                name=f"{self.provider.name}-web-01",
                region=region,
                properties={
                    "instance_type": "t3.medium",
                    "state": "running",
                    "private_ip": "10.0.1.10",
                    "public_ip": "203.0.113.10",
                },
                tags={"Role": "web"},
            ),
            CloudResourceRecord(
                resource_type="security_group",
                resource_id=f"sg-{seed}",
                name=f"{self.provider.name}-default-sg",
                region=region,
                properties={"ingress_rules": 2, "egress_rules": 1},
                tags={},
            ),
            CloudResourceRecord(
                resource_type="load_balancer",
                resource_id=f"lb-{seed}",
                name=f"{self.provider.name}-alb",
                region=region,
                properties={"scheme": "internet-facing", "state": "active", "dns_name": f"{seed}.example.com"},
                tags={},
            ),
        ]


class AWSAdapter(BaseCloudAdapter):
    async def list_resources(self) -> List[CloudResourceRecord]:
        if not (settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY):
            logger.info("AWS credentials not configured; using simulated inventory")
            return await SimulatedAdapter(self.provider).list_resources()
        try:
            import boto3  # type: ignore
        except ImportError:
            logger.info("boto3 not installed; using simulated AWS inventory")
            return await SimulatedAdapter(self.provider).list_resources()

        region = self.provider.region or settings.AWS_DEFAULT_REGION

        def fetch() -> List[CloudResourceRecord]:
            client = boto3.client(
                "ec2",
                region_name=region,
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            )
            records: List[CloudResourceRecord] = []
            for vpc in client.describe_vpcs().get("Vpcs", []):
                records.append(
                    CloudResourceRecord(
                        resource_type="vpc",
                        resource_id=vpc["VpcId"],
                        name=next((tag["Value"] for tag in vpc.get("Tags", []) if tag["Key"] == "Name"), None),
                        region=region,
                        properties={"cidr_block": vpc.get("CidrBlock"), "is_default": vpc.get("IsDefault", False), "state": vpc.get("State")},
                        tags={tag["Key"]: tag["Value"] for tag in vpc.get("Tags", [])},
                    )
                )
            for subnet in client.describe_subnets().get("Subnets", []):
                records.append(
                    CloudResourceRecord(
                        resource_type="subnet",
                        resource_id=subnet["SubnetId"],
                        name=next((tag["Value"] for tag in subnet.get("Tags", []) if tag["Key"] == "Name"), None),
                        region=region,
                        properties={
                            "cidr_block": subnet.get("CidrBlock"),
                            "available_ips": subnet.get("AvailableIpAddressCount"),
                            "state": subnet.get("State"),
                            "vpc_id": subnet.get("VpcId"),
                        },
                        tags={tag["Key"]: tag["Value"] for tag in subnet.get("Tags", [])},
                    )
                )
            for reservation in client.describe_instances().get("Reservations", []):
                for instance in reservation.get("Instances", []):
                    records.append(
                        CloudResourceRecord(
                            resource_type="instance",
                            resource_id=instance["InstanceId"],
                            name=next((tag["Value"] for tag in instance.get("Tags", []) if tag["Key"] == "Name"), None),
                            region=region,
                            properties={
                                "instance_type": instance.get("InstanceType"),
                                "state": instance.get("State", {}).get("Name"),
                                "private_ip": instance.get("PrivateIpAddress"),
                                "public_ip": instance.get("PublicIpAddress"),
                            },
                            tags={tag["Key"]: tag["Value"] for tag in instance.get("Tags", [])},
                        )
                    )
            return records

        import asyncio

        try:
            return await asyncio.to_thread(fetch)
        except Exception as exc:
            raise CloudAdapterError(f"AWS API error: {exc}") from exc


class AzureAdapter(BaseCloudAdapter):
    async def list_resources(self) -> List[CloudResourceRecord]:
        if not (settings.AZURE_SUBSCRIPTION_ID and settings.AZURE_CLIENT_ID and settings.AZURE_CLIENT_SECRET):
            return await SimulatedAdapter(self.provider).list_resources()
        try:
            from azure.identity import ClientSecretCredential  # type: ignore
            from azure.mgmt.resource import ResourceManagementClient  # type: ignore
        except ImportError:
            logger.info("Azure SDK not installed; using simulated inventory")
            return await SimulatedAdapter(self.provider).list_resources()

        def fetch() -> List[CloudResourceRecord]:
            credential = ClientSecretCredential(
                tenant_id=settings.AZURE_TENANT_ID,
                client_id=settings.AZURE_CLIENT_ID,
                client_secret=settings.AZURE_CLIENT_SECRET,
            )
            client = ResourceManagementClient(credential, settings.AZURE_SUBSCRIPTION_ID)
            records: List[CloudResourceRecord] = []
            for resource in client.resources.list():
                records.append(
                    CloudResourceRecord(
                        resource_type=str(resource.type or "resource").split("/")[-1],
                        resource_id=str(resource.id),
                        name=resource.name,
                        region=resource.location,
                        properties={"type": resource.type},
                        tags=resource.tags or {},
                    )
                )
            return records

        import asyncio

        try:
            return await asyncio.to_thread(fetch)
        except Exception as exc:
            raise CloudAdapterError(f"Azure API error: {exc}") from exc


class GCPAdapter(BaseCloudAdapter):
    async def list_resources(self) -> List[CloudResourceRecord]:
        if not settings.GCP_PROJECT_ID:
            return await SimulatedAdapter(self.provider).list_resources()
        try:
            from google.cloud import compute_v1  # type: ignore
        except ImportError:
            logger.info("Google Cloud SDK not installed; using simulated inventory")
            return await SimulatedAdapter(self.provider).list_resources()

        def fetch() -> List[CloudResourceRecord]:
            client = compute_v1.InstancesClient()
            records: List[CloudResourceRecord] = []
            for zone, response in client.aggregated_list(project=settings.GCP_PROJECT_ID):
                for instance in getattr(response, "instances", []) or []:
                    records.append(
                        CloudResourceRecord(
                            resource_type="instance",
                            resource_id=str(instance.id),
                            name=instance.name,
                            region=zone,
                            properties={
                                "machine_type": instance.machine_type.split("/")[-1],
                                "state": instance.status,
                            },
                            tags=dict(instance.labels or {}),
                        )
                    )
            return records

        import asyncio

        try:
            return await asyncio.to_thread(fetch)
        except Exception as exc:
            raise CloudAdapterError(f"GCP API error: {exc}") from exc


def get_adapter(provider: CloudProvider) -> BaseCloudAdapter:
    if provider.is_simulated:
        return SimulatedAdapter(provider)
    mapping = {
        CloudProviderTypeEnum.AWS: AWSAdapter,
        CloudProviderTypeEnum.AZURE: AzureAdapter,
        CloudProviderTypeEnum.GCP: GCPAdapter,
        CloudProviderTypeEnum.SIMULATED: SimulatedAdapter,
    }
    adapter_class = mapping.get(provider.provider_type, SimulatedAdapter)
    return adapter_class(provider)


async def sync_provider(db: AsyncSession, provider: CloudProvider) -> Dict[str, Any]:
    """Synchronise provider inventory into `cloud_resources`."""
    adapter = get_adapter(provider)
    records = await adapter.list_resources()

    existing_result = await db.execute(
        select(CloudResource).where(CloudResource.provider_id == provider.id)
    )
    existing = {
        (resource.resource_type, resource.resource_id): resource
        for resource in existing_result.scalars().all()
    }

    created = updated = 0
    now = datetime.now(timezone.utc)
    seen: set[tuple[str, str]] = set()
    for record in records:
        key = (record.resource_type, record.resource_id)
        seen.add(key)
        resource = existing.get(key)
        if resource is None:
            resource = CloudResource(
                provider_id=provider.id,
                resource_type=record.resource_type,
                resource_id=record.resource_id,
                name=record.name,
                region=record.region or provider.region,
                properties=record.properties,
                tags=record.tags,
                last_synced_at=now,
            )
            db.add(resource)
            created += 1
        else:
            resource.name = record.name
            resource.region = record.region or provider.region
            resource.properties = record.properties
            resource.tags = record.tags
            resource.last_synced_at = now
            updated += 1

    removed = 0
    for key, resource in existing.items():
        if key not in seen:
            await db.delete(resource)
            removed += 1

    await db.flush()
    return {
        "provider_id": str(provider.id),
        "total": len(records),
        "created": created,
        "updated": updated,
        "removed": removed,
        "synced_at": now.isoformat(),
    }
