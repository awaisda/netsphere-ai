"""Audit trail: every authenticated mutation, login attempt and AI proposal is recorded.

Request bodies are never stored (they carry passwords/keys); only who, which route,
which resource and the outcome.
"""
import logging
from uuid import UUID

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.database import db_manager

logger = logging.getLogger(__name__)

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

# One statement each (asyncpg cannot run several in one execute). Used by the Alembic
# migration and by the tests, so both exercise the same SQL.
APPEND_ONLY_SQL = [
    """
    CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'UPDATE' THEN
            -- Allowed: the FK's ON DELETE SET NULL when a user is removed.
            IF OLD.user_id IS NOT NULL AND NEW.user_id IS NULL
               AND (to_jsonb(NEW) - 'user_id') = (to_jsonb(OLD) - 'user_id') THEN
                RETURN NEW;
            END IF;
        ELSIF TG_OP = 'DELETE' THEN
            -- Allowed only for the retention job, which sets this per transaction.
            IF current_setting('app.audit_retention', true) = 'on' THEN
                RETURN OLD;
            END IF;
        END IF;
        RAISE EXCEPTION 'audit_logs is append-only';
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS audit_logs_no_change ON audit_logs",
    """CREATE TRIGGER audit_logs_no_change BEFORE UPDATE OR DELETE ON audit_logs
       FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()""",
    "DROP TRIGGER IF EXISTS audit_logs_no_truncate ON audit_logs",
    """CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
       FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only()""",
]


def _first_uuid(values) -> UUID | None:
    for value in values:
        try:
            return UUID(str(value))
        except ValueError:
            continue
    return None


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if request.method not in MUTATING or not request.url.path.startswith("/api/v1/"):
            return response
        state = request.state
        user_id = getattr(state, "user_id", None)
        # Anonymous login/register/refresh attempts matter; other unauthenticated 401s are noise.
        if user_id is None and not request.url.path.startswith("/api/v1/auth/"):
            return response
        route = request.scope.get("route")
        segments = [part for part in request.url.path.split("/") if part]
        try:
            from app.models import AuditLog

            async with db_manager.session() as db:
                db.add(AuditLog(
                    user_id=user_id,
                    action=f"{request.method} {getattr(route, 'path', request.url.path)}"[:100],
                    resource_type=segments[2][:50] if len(segments) > 2 else None,
                    resource_id=_first_uuid(request.path_params.values()),
                    new_values=getattr(state, "audit_detail", None),
                    ip_address=request.client.host if request.client else None,
                    user_agent=(request.headers.get("user-agent") or "")[:500],
                    request_id=_first_uuid([getattr(state, "request_id", None)]),
                    status="success" if response.status_code < 400 else f"failed:{response.status_code}",
                ))
        except Exception:
            # shortcut: an audit-write failure is logged, not fatal; make it fail-closed if compliance requires it.
            logger.exception("Could not write audit log")
        return response
