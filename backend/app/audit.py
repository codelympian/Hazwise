"""Write audit-log entries. The request ID comes from the logging context the request
middleware binds, so an entry can be joined to the API request's log lines."""

import uuid
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audit import AuditLog
from app.db.repositories.base import OrgContext


def record_audit(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage an audit entry in the caller's transaction, so it commits (or rolls back)
    together with the change it describes."""
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    entry = AuditLog(
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        request_id=request_id,
    )
    session.add(entry)
    return entry
