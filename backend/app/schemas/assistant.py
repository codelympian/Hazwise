"""API schemas for the HSE Assistant."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class CitationOut(BaseModel):
    ref: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    doc_type: str
    section: str
    page_start: int | None
    page_end: int | None


class MessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    answer_status: Literal["answered", "insufficient_evidence", "error"] | None
    citations: list[CitationOut]
    flags: list[str]
    search_query: str | None
    provider: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None
    created_at: datetime
    feedback: Literal["up", "down"] | None = None
    # How much was searched, shown to everyone under an answer (ADR-090): the sources
    # the model was given (a merged neighbour is part of its source, so it counts once)
    # and the distinct documents among them. Null on a user's message; document_count is
    # also null on answers saved before it was recorded.
    excerpt_count: int | None = None
    document_count: int | None = None


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut]


class MessageCreate(BaseModel):
    # Trimmed before the length checks, so a blank question is a 422, not an empty search.
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class SourceOut(BaseModel):
    """A passage the model was given for an answer (cited or not)."""

    ref: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID | None
    document_title: str
    filename: str
    doc_type: str
    section: str
    page_start: int | None
    page_end: int | None
    body: str
    cited: bool
    # False if the passage no longer exists (e.g. its document was reprocessed).
    available: bool = True


class StreamStartOut(BaseModel):
    """Payload of the first SSE event (`sources`)."""

    user_message_id: uuid.UUID
    search_query: str
    sources: list[SourceOut]


class StreamDeltaOut(BaseModel):
    text: str


class StreamErrorOut(BaseModel):
    detail: str


class FeedbackIn(BaseModel):
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=2000)
