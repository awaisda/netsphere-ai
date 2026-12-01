from contextlib import asynccontextmanager
from datetime import datetime, timezone
from fastapi import FastAPI
from sqlalchemy import select, text
from fastapi.openapi.utils import get_openapi
import redis.asyncio as redis
from app.core.config import settings
from app.core.database import init_db, close_db
from app.core.logging import setup_logging
from app.core.exceptions import register_exception_handlers
from app.core.middleware import setup_middleware
from app.api.v1 import (
    auth_router, users_router, topology_router, ipam_router,
    monitoring_router, security_router, diagnostics_router,
    ai_router, automation_router, simulation_router,
    cloud_router, audit_router, realtime_router
)
import logging

logger = logging.getLogger(__name__)

# Initialize Redis at module level for middleware
redis_client = redis.from_url(
    settings.REDIS_URL,
    max_connections=settings.REDIS_MAX_CONNECTIONS,
    decode_responses=True,
    # Fail fast when Redis is not running (local dev) so the rate limiter's
    # fail-open path doesn't add seconds of latency to every request.
    socket_connect_timeout=0.5,
    socket_timeout=1.0,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    setup_logging()
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION} in {settings.APP_ENV} mode")
    
    app.state.redis = redis_client
    logger.info("Redis connected")
    
    await init_db()
    logger.info("Database initialized")
    
    # Seed roles, default diagnostic checks, AI tools and the first superuser.
    from app.core.database import db_manager
    from app.core.seed import seed_all

    async with db_manager.session() as db:
        await seed_all(db)
    logger.info("Default data initialized")

    syslog_server = None
    if settings.SYSLOG_ENABLED:
        from app.services.syslog import SyslogServer

        syslog_server = SyslogServer(settings.SYSLOG_HOST, settings.SYSLOG_PORT)
        logger.info("Syslog receiver listening on UDP %s", await syslog_server.start())

    if settings.MCP_ENABLED:
        from app.mcp_server import session_manager

        async with session_manager.run():
            logger.info("MCP server enabled at /mcp")
            yield
    else:
        yield
    
    # Shutdown
    logger.info("Shutting down...")
    if syslog_server:
        await syslog_server.stop()
    await redis_client.aclose()
    await close_db()
    logger.info("Database connections closed")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Intelligent Cloud Networking & Security Platform API",
        docs_url="/docs" if settings.is_development else None,
        redoc_url="/redoc" if settings.is_development else None,
        openapi_url="/openapi.json" if settings.is_development else None,
        lifespan=lifespan,
    )
    
    # Setup middleware
    setup_middleware(app, redis_client=redis_client)
    
    # Register exception handlers
    register_exception_handlers(app)
    
    # Include routers
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(users_router, prefix="/api/v1")
    app.include_router(topology_router, prefix="/api/v1")
    app.include_router(ipam_router, prefix="/api/v1")
    app.include_router(monitoring_router, prefix="/api/v1")
    app.include_router(security_router, prefix="/api/v1")
    app.include_router(diagnostics_router, prefix="/api/v1")
    app.include_router(ai_router, prefix="/api/v1")
    app.include_router(automation_router, prefix="/api/v1")
    app.include_router(simulation_router, prefix="/api/v1")
    app.include_router(cloud_router, prefix="/api/v1")
    app.include_router(audit_router, prefix="/api/v1")
    app.include_router(realtime_router, prefix="/api/v1")
    
    # MCP endpoint for external AI clients (Claude, Copilot, Cursor, ...)
    if settings.MCP_ENABLED:
        from starlette.routing import Route
        from app.mcp_server import MCPEndpoint

        app.router.routes.append(Route("/mcp", endpoint=MCPEndpoint(), methods=["GET", "POST", "DELETE"]))

    # Health check endpoints
    @app.get("/health", tags=["Health"])
    async def health_check():
        return {
            "status": "healthy",
            "version": settings.APP_VERSION,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    
    @app.get("/health/ready", tags=["Health"])
    async def readiness_check():
        # Check database connectivity
        try:
            from app.core.database import db_manager
            async with db_manager.session() as db:
                await db.execute(text("SELECT 1"))
            db_healthy = True
        except Exception:
            db_healthy = False
        
        return {
            "ready": db_healthy,
            "checks": {
                "database": "healthy" if db_healthy else "unhealthy",
            }
        }
    
    # Prometheus metrics endpoint
    if settings.PROMETHEUS_METRICS_ENABLED:
        @app.get("/metrics", tags=["Metrics"])
        async def metrics():
            from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
            from fastapi.responses import Response
            from app.core.database import db_manager
            from app.core.metrics import refresh_domain_metrics

            try:
                async with db_manager.session() as db:
                    await refresh_domain_metrics(db)
            except Exception:
                # Still expose process/HTTP metrics if the database is unavailable.
                logger.exception("Failed to refresh domain metrics")
            return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
    
    return app


app = create_app()


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    
    openapi_schema = get_openapi(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Intelligent Cloud Networking & Security Platform API",
        routes=app.routes,
    )
    
    # Add security schemes
    openapi_schema["components"]["securitySchemes"] = {
        "BearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        },
        "ApiKeyAuth": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
        },
    }
    
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        workers=settings.WORKERS if not settings.DEBUG else 1,
        reload=settings.DEBUG,
        log_level=settings.LOG_LEVEL.lower(),
    )
