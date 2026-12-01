import time
import uuid
from typing import Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Prometheus metrics
REQUEST_COUNT = Counter(
    'http_requests_total',
    'Total HTTP requests',
    ['method', 'path', 'status']
)
REQUEST_DURATION = Histogram(
    'http_request_duration_seconds',
    'HTTP request duration in seconds',
    ['method', 'path'],
    buckets=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
)
ACTIVE_CONNECTIONS = Gauge(
    'http_active_connections',
    'Active HTTP connections'
)


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id
        
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start_time = time.time()
        request_id = getattr(request.state, "request_id", "unknown")
        
        logger.info(
            f"Request started: {request.method} {request.url.path}",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "query_params": dict(request.query_params),
                "client_ip": request.client.host if request.client else "unknown",
            }
        )
        
        ACTIVE_CONNECTIONS.inc()
        try:
            response = await call_next(request)
            process_time = time.time() - start_time

            # Label by route template (/api/v1/topology/nodes/{node_id}), not the raw
            # path, so each UUID doesn't create a new Prometheus series.
            route = request.scope.get("route")
            path_label = getattr(route, "path", None) or "unmatched"
            REQUEST_COUNT.labels(
                method=request.method,
                path=path_label,
                status=response.status_code
            ).inc()
            REQUEST_DURATION.labels(
                method=request.method,
                path=path_label
            ).observe(process_time)
            
            logger.info(
                f"Request completed: {request.method} {request.url.path} - {response.status_code}",
                extra={
                    "request_id": request_id,
                    "status_code": response.status_code,
                    "process_time_ms": round(process_time * 1000, 2),
                }
            )
            
            response.headers["X-Process-Time"] = str(process_time)
            return response
        except Exception as e:
            process_time = time.time() - start_time
            route = request.scope.get("route")
            path_label = getattr(route, "path", None) or "unmatched"
            REQUEST_COUNT.labels(method=request.method, path=path_label, status=500).inc()
            REQUEST_DURATION.labels(method=request.method, path=path_label).observe(process_time)
            logger.error(
                f"Request failed: {request.method} {request.url.path} - {type(e).__name__}: {str(e)}",
                extra={
                    "request_id": request_id,
                    "process_time_ms": round(process_time * 1000, 2),
                },
                exc_info=True
            )
            raise
        finally:
            ACTIVE_CONNECTIONS.dec()


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, redis_client=None):
        super().__init__(app)
        self.redis_client = redis_client
        self.enabled = settings.RATE_LIMIT_ENABLED
        self.requests = settings.RATE_LIMIT_REQUESTS
        self.window = settings.RATE_LIMIT_WINDOW_SECONDS
        self._redis_retry_at = 0.0  # circuit breaker: skip Redis until this time

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if not self.enabled or not self.redis_client or time.monotonic() < self._redis_retry_at:
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        key = f"rate_limit:{client_ip}:{request.url.path}"
        
        try:
            current = await self.redis_client.incr(key)
            if current == 1:
                await self.redis_client.expire(key, self.window)
        except Exception:
            self._redis_retry_at = time.monotonic() + 30
            # Redis unavailable: fail open. Only the Redis calls are guarded here so
            # an exception raised by the route itself is never retried.
            return await call_next(request)

        if current > self.requests:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Rate limit exceeded",
                    "code": "RATE_LIMIT_EXCEEDED",
                    "params": {"retry_after": self.window}
                },
                headers={
                    "X-RateLimit-Limit": str(self.requests),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(self.window),
                    "Retry-After": str(self.window),
                }
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.requests)
        response.headers["X-RateLimit-Remaining"] = str(max(0, self.requests - current))
        response.headers["X-RateLimit-Reset"] = str(self.window)
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: https:; "
                "font-src 'self' data:; "
                "connect-src 'self' wss: https:; "
                "frame-ancestors 'none';"
            )
        
        return response


class CORSMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        origin = request.headers.get("origin")
        
        if origin and (origin in settings.CORS_ORIGINS or "*" in settings.CORS_ORIGINS):
            if request.method == "OPTIONS" and request.headers.get("access-control-request-method"):
                # Answer CORS preflight directly; routes don't define OPTIONS handlers,
                # so passing it through would return 405 and the browser would block.
                response = Response(status_code=204)
                response.headers["Access-Control-Max-Age"] = "600"
            else:
                response = await call_next(request)
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = ", ".join(settings.CORS_ALLOW_METHODS)
            response.headers["Access-Control-Allow-Headers"] = ", ".join(settings.CORS_ALLOW_HEADERS)
            response.headers["Access-Control-Expose-Headers"] = "X-Request-ID, X-Process-Time, X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset"
            return response
        
        if origin and request.method == "OPTIONS":
            return JSONResponse(
                status_code=403,
                content={"detail": "CORS origin not allowed", "code": "CORS_FORBIDDEN"}
            )
        
        return await call_next(request)


def setup_middleware(app, redis_client=None) -> None:
    from app.core.audit import AuditMiddleware

    app.add_middleware(AuditMiddleware)  # innermost: sees request.state set by the auth deps
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(CORSMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    if redis_client:
        app.add_middleware(RateLimitMiddleware, redis_client=redis_client)