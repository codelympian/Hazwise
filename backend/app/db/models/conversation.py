"""HSE Assistant conversations, messages and feedback (ERD §4, migration 0004).

Conversations are private to the user who started them (not shared org-wide).
Child rows carry `org_id` too, and composite foreign keys make Postgres enforce
that a message belongs to a conversation in the same org (the ADR-025 pattern).
"""

import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, OrgOwnedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    ERROR = "error"


class Rating(StrEnum):
    UP = "up"
    DOWN = "down"


def _in(values: type[StrEnum]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


class Conversation(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("id", "org_id", name="uq_conversations_id_org_id"),
        # The conversation list: one user's conversations, most recent first.
        Index("ix_conversations_org_user_updated", "org_id", "user_id", "updated_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Message.created_at",
    )


class Message(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("id", "org_id", name="uq_messages_id_org_id"),
        ForeignKeyConstraint(
            ["conversation_id", "org_id"],
            ["conversations.id", "conversations.org_id"],
            name="fk_messages_conversation_same_org",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"role IN ({_in(MessageRole)})", name="role_valid"),
        # Only assistant messages have an answer status.
        CheckConstraint(
            f"(role = 'user' AND answer_status IS NULL) OR "
            f"(role = 'assistant' AND answer_status IN ({_in(AnswerStatus)}))",
            name="answer_status_valid",
        ),
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0", name="tokens_non_negative"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    answer_status: Mapped[str | None] = mapped_column(String(30))
    # Validated citations: [{ref, chunk_id, document_id, document_title, filename, ...}].
    citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    # What validation changed: removed citation refs, removed uncited claims, downgrade, ...
    flags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    # Chunk IDs the model was given, in prompt order (S1 = first). Lets a bad answer be
    # traced to exactly what the model saw; the grounding eval uses it too.
    retrieved_chunk_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    # {source chunk id: [ids of the chunks merged in after it]}: with retrieved_chunk_ids,
    # what each numbered source showed the model, so a reload shows the same (ADR-078).
    neighbour_chunk_ids: Mapped[dict[str, list[str]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    # Distinct documents among the sources the model was given, counted when the answer is
    # saved (a later reprocess deletes the chunks). Null for answers saved before ADR-090.
    source_document_count: Mapped[int | None] = mapped_column(Integer)
    search_query: Mapped[str | None] = mapped_column(Text)  # after follow-up rewriting
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    provider: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(100))
    # Totals over every LLM call made for this answer (rewrite + answer).
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int | None] = mapped_column(Integer)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Feedback(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "feedback"
    __table_args__ = (
        ForeignKeyConstraint(
            ["message_id", "org_id"],
            ["messages.id", "messages.org_id"],
            name="fk_feedback_message_same_org",
            ondelete="CASCADE",
        ),
        # One rating per user per message; changing your mind updates it.
        UniqueConstraint("message_id", "user_id", name="uq_feedback_message_user"),
        CheckConstraint(f"rating IN ({_in(Rating)})", name="rating_valid"),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[str] = mapped_column(String(10), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
