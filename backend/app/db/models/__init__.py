"""Import every model here so Alembic's autogenerate sees the full metadata."""

from app.db.models.audit import AuditLog
from app.db.models.conversation import Conversation, Feedback, Message
from app.db.models.document import Document, DocumentChunk
from app.db.models.incident import (
    CorrectiveAction,
    Incident,
    IncidentExtraction,
    IncidentSource,
    Site,
)
from app.db.models.organization import Organization
from app.db.models.risk import (
    Activity,
    ActivityHazard,
    Hazard,
    RiskMatrixConfig,
    RiskRule,
    SafetyControl,
)
from app.db.models.user import User

__all__ = [
    "Activity",
    "ActivityHazard",
    "AuditLog",
    "Conversation",
    "CorrectiveAction",
    "Document",
    "DocumentChunk",
    "Feedback",
    "Hazard",
    "Incident",
    "IncidentExtraction",
    "IncidentSource",
    "Message",
    "Organization",
    "RiskMatrixConfig",
    "RiskRule",
    "SafetyControl",
    "Site",
    "User",
]
