"""Import every model here so Alembic's autogenerate sees the full metadata."""

from app.db.models.assessment import FindingEvidence, JobActivity, JobAssessment, RiskFinding
from app.db.models.audit import AuditLog
from app.db.models.conversation import Conversation, Feedback, Message
from app.db.models.document import ChunkWindow, Document, DocumentChunk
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
    "ChunkWindow",
    "Conversation",
    "CorrectiveAction",
    "Document",
    "DocumentChunk",
    "Feedback",
    "FindingEvidence",
    "Hazard",
    "Incident",
    "IncidentExtraction",
    "IncidentSource",
    "JobActivity",
    "JobAssessment",
    "Message",
    "Organization",
    "RiskFinding",
    "RiskMatrixConfig",
    "RiskRule",
    "SafetyControl",
    "Site",
    "User",
]
