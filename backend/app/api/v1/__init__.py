from app.api.v1.auth import router as auth_router
from app.api.v1.users import router as users_router
from app.api.v1.topology import router as topology_router
from app.api.v1.ipam import router as ipam_router
from app.api.v1.monitoring import router as monitoring_router
from app.api.v1.security import router as security_router
from app.api.v1.diagnostics import router as diagnostics_router
from app.api.v1.ai import router as ai_router
from app.api.v1.automation import router as automation_router
from app.api.v1.simulation import router as simulation_router
from app.api.v1.cloud import router as cloud_router
from app.api.v1.audit import router as audit_router
from app.api.v1.realtime import router as realtime_router

__all__ = [
    "auth_router",
    "users_router",
    "topology_router",
    "ipam_router",
    "monitoring_router",
    "security_router",
    "diagnostics_router",
    "ai_router",
    "automation_router",
    "simulation_router",
    "cloud_router",
    "audit_router",
    "realtime_router",
]