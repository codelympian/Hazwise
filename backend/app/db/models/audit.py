"""Append-only audit trail (spec §6): who did what to which record, with before/after.

Rows are never updated, so there's no `updated_at`. `request_id` joins an entry to
the API request's JSON log lines.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgOwnedMixin, UUIDPrimaryKeyMixin


class AuditLog(UUIDPrimaryKeyMixin, OrgOwnedMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_org_entity", "org_id", "entity_type", "entity_id"),
        Index("ix_audit_log_org_created", "org_id", "created_at"),
    )

    actor_id: Mapped[uuid.UUID | None] = mapped_column(  # NULL for system actions
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)  # e.g. conversation.deleted
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column()
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
