"""Import every model here so Alembic's autogenerate sees the full metadata."""

from app.db.models.audit import AuditLog
from app.db.models.conversation import Conversation, Feedback, Message
from app.db.models.document import Document, DocumentChunk
from app.db.models.organization import Organization
from app.db.models.user import User

__all__ = [
    "AuditLog",
    "Conversation",
    "Document",
    "DocumentChunk",
    "Feedback",
    "Message",
    "Organization",
    "User",
]
