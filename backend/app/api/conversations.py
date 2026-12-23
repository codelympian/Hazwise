"""HSE Assistant API: conversations, streamed answers (SSE) and feedback.

Streaming protocol for `POST /conversations/{id}/messages` (text/event-stream):

    event: sources   data: StreamStartOut   (evidence, before generation starts)
    event: delta     data: StreamDeltaOut   (raw model text, many times)
    event: done      data: MessageOut       (the validated, persisted answer)
    event: error     data: StreamErrorOut   (instead of `done` if something broke)

The `delta` text is the model's raw output. The `done` message is what validation
kept (invalid citations and uncited claims removed), so the UI replaces the
streamed text with it.
"""

import uuid
from collections.abc import AsyncIterator, Sequence
from itertools import pairwise
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.prompt import recent_turns
from app.assistant.service import (
    AnswerDone,
    AnswerOutcome,
    AssistantService,
    SourcesEvent,
)
from app.audit import record_audit
from app.config import Settings, get_settings
from app.core.deps import get_org_context
from app.core.rate_limit import limit_per_user
from app.db.models.conversation import AnswerStatus, Conversation, Message, MessageRole
from app.db.repositories.base import OrgContext
from app.db.repositories.conversations import ConversationRepository
from app.db.session import get_session, get_sessionmaker
from app.embeddings.base import ModelNotAvailableError
from app.embeddings.fastembed_provider import get_embedding_provider
from app.llm.base import ChatMessage, LLMConfigError, LLMProvider, TextDelta
from app.llm.factory import get_llm_provider
from app.logging_config import get_logger
from app.retrieval.neighbours import merge_one
from app.retrieval.rerank import get_reranker
from app.retrieval.search import PgVectorSearcher, scoped_chunks, to_chunk
from app.retrieval.service import Retriever, config_from_settings
from app.retrieval.types import RERANKED_MODES, RetrievalFilters, RetrievedChunk
from app.schemas.assistant import (
    CitationOut,
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    FeedbackIn,
    MessageCreate,
    MessageOut,
    SourceOut,
    StreamDeltaOut,
    StreamErrorOut,
    StreamStartOut,
)
from app.schemas.errors import error_responses

_AUTH_ERRORS = error_responses(401, 403)
router = APIRouter(prefix="/conversations", tags=["assistant"], responses=_AUTH_ERRORS)
feedback_router = APIRouter(prefix="/messages", tags=["assistant"], responses=_AUTH_ERRORS)
log = get_logger(__name__)

DEFAULT_TITLE = "New conversation"
TITLE_CHARS = 80
STREAM_FAILED = "Something went wrong. Please try again."


async def _conversation_or_404(
    repo: ConversationRepository, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await repo.get(conversation_id)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conversation


def _title_from(question: str) -> str:
    title = " ".join(question.split())
    return title if len(title) <= TITLE_CHARS else title[: TITLE_CHARS - 1].rstrip() + "…"


def message_out(
    message: Message, feedback: str | None = None, *, show_usage: bool = False
) -> MessageOut:
    """An assistant or user message. Model, tokens, cost and time only with show_usage,
    which is the caller's technical details (ADR-075, ADR-090)."""
    answer = message.role == MessageRole.ASSISTANT.value
    out = MessageOut(
        id=message.id,
        role=message.role,
        content=message.content,
        answer_status=message.answer_status,
        citations=[CitationOut(**c) for c in message.citations],
        flags=list(message.flags),
        search_query=message.search_query,
        provider=message.provider,
        model=message.model,
        input_tokens=message.input_tokens,
        output_tokens=message.output_tokens,
        cost_usd=float(message.cost_usd) if message.cost_usd is not None else None,
        latency_ms=message.latency_ms,
        created_at=message.created_at,
        feedback=feedback,
        excerpt_count=len(message.retrieved_chunk_ids) if answer else None,
        document_count=message.source_document_count if answer else None,
    )
    if show_usage:
        return out
    return out.model_copy(
        update=dict.fromkeys(("model", "input_tokens", "output_tokens", "cost_usd", "latency_ms"))
    )


def source_out(ref: str, chunk: RetrievedChunk, cited: bool) -> SourceOut:
    return SourceOut(
        ref=ref,
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        document_title=chunk.document_title,
        filename=chunk.filename,
        doc_type=chunk.doc_type,
        section=chunk.section_path,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        body=chunk.body,
        cited=cited,
    )


def _history(messages: Sequence[Message], limit: int) -> list[ChatMessage]:
    """Recent question/answer pairs for a follow-up, at most `limit` messages.

    Only complete pairs are kept: a question whose answer failed or never arrived
    (dropped connection) is left out with it. So the history always alternates and
    starts with a user turn, which providers require."""
    pairs: list[tuple[Message, Message]] = []
    for question, reply in pairwise(messages):
        if (
            question.role == MessageRole.USER
            and reply.role == MessageRole.ASSISTANT
            and reply.answer_status != AnswerStatus.ERROR
        ):
            pairs.append((question, reply))
    turns = [ChatMessage(m.role, m.content) for pair in pairs for m in pair]  # type: ignore[arg-type]
    return recent_turns(turns, limit)


def _sse(event: str, payload: BaseModel) -> str:
    return f"event: {event}\ndata: {payload.model_dump_json()}\n\n"


# ------------------------------------------------------------------ conversations


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    ctx: OrgContext = Depends(get_org_context), session: AsyncSession = Depends(get_session)
) -> list[ConversationOut]:
    """The caller's own conversations, most recent first."""
    rows = await ConversationRepository(session, ctx).list_recent()
    return [ConversationOut.model_validate(c, from_attributes=True) for c in rows]


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> ConversationOut:
    conversation = ConversationRepository(session, ctx).create(body.title or DEFAULT_TITLE)
    await session.commit()
    await session.refresh(conversation)
    return ConversationOut.model_validate(conversation, from_attributes=True)


@router.get(
    "/{conversation_id}", response_model=ConversationDetailOut, responses=error_responses(404)
)
async def get_conversation(
    conversation_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> ConversationDetailOut:
    repo = ConversationRepository(session, ctx)
    conversation = await _conversation_or_404(repo, conversation_id)
    messages = await repo.messages(conversation.id)
    ratings = await repo.get_feedback([m.id for m in messages])
    return ConversationDetailOut(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[
            message_out(m, ratings.get(m.id), show_usage=ctx.technical_details) for m in messages
        ],
    )


@router.delete(
    "/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(404)
)
async def delete_conversation(
    conversation_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> Response:
    repo = ConversationRepository(session, ctx)
    conversation = await _conversation_or_404(repo, conversation_id)
    record_audit(
        session,
        ctx,
        action="conversation.deleted",
        entity_type="conversation",
        entity_id=conversation.id,
        before={"title": conversation.title},
    )
    await repo.delete(conversation)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{conversation_id}/messages/{message_id}/sources",
    response_model=list[SourceOut],
    responses=error_responses(404),
)
async def message_sources(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> list[SourceOut]:
    """Every passage the model was given for an answer, in prompt order (S1 first)."""
    repo = ConversationRepository(session, ctx)
    message = await repo.get_message(message_id)
    if message is None or message.conversation_id != conversation_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Message not found")
    ids = [uuid.UUID(i) for i in message.retrieved_chunk_ids]
    merged = {
        uuid.UUID(k): [uuid.UUID(n) for n in v] for k, v in message.neighbour_chunk_ids.items()
    }
    wanted = (*ids, *(n for ns in merged.values() for n in ns))
    rows = await session.execute(scoped_chunks(ctx, RetrievalFilters(chunk_ids=wanted)))
    found = {c.chunk_id: c for c in map(to_chunk, rows)}
    for chunk_id, neighbours in merged.items():  # rebuild each source as the model saw it
        chunk = found.get(chunk_id)
        for n in neighbours:
            if chunk is not None and n in found:
                chunk = merge_one(chunk, found[n])
        if chunk is not None:
            found[chunk_id] = chunk
    cited = {c["chunk_id"]: c for c in message.citations}
    out = []
    for i, chunk_id in enumerate(ids, start=1):
        ref = f"S{i}"
        if chunk_id in found:
            out.append(source_out(ref, found[chunk_id], str(chunk_id) in cited))
        elif str(chunk_id) in cited:  # cited passage since removed: keep what we stored
            c = cited[str(chunk_id)]
            out.append(
                SourceOut(
                    **{**CitationOut(**c).model_dump(), "ref": ref},
                    body="",
                    cited=True,
                    available=False,
                )
            )
    return out


# ------------------------------------------------------------------ streamed answers


def _service_parts(settings: Settings) -> tuple[LLMProvider, Any]:
    """Resolve the provider and local models up front, so a misconfiguration is a clean
    503 before the stream starts instead of an error event halfway through."""
    try:
        provider = get_llm_provider()
    except LLMConfigError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from None
    config = config_from_settings(settings)
    try:
        reranker = get_reranker() if config.mode in RERANKED_MODES else None
        searcher = PgVectorSearcher(get_embedding_provider(), settings.hnsw_ef_search)
    except ModelNotAvailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from None
    return provider, (searcher, reranker, config)


@router.post(
    "/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={
        **error_responses(404, 429),
        200: {
            "content": {"text/event-stream": {}},
            "description": "Server-sent events: sources, delta (repeated), then done or error.",
        },
        503: {"description": "LLM provider or a local model isn't configured"},
    },
    dependencies=[Depends(limit_per_user("assistant-user", "rate_limit_assistant_user"))],
)
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageCreate,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Ask a question in a conversation. The answer streams back as server-sent events."""
    repo = ConversationRepository(session, ctx)
    conversation = await _conversation_or_404(repo, conversation_id)
    provider, (searcher, reranker, config) = _service_parts(settings)

    history = _history(await repo.messages(conversation.id), settings.assistant_history_messages)
    question = body.content.strip()
    user_message = repo.add_message(conversation, role=MessageRole.USER.value, content=question)
    if conversation.title == DEFAULT_TITLE:
        conversation.title = _title_from(question)
    conversation.updated_at = func.now()
    await session.commit()
    user_message_id, conv_id = user_message.id, conversation.id

    service = AssistantService(provider, max_answer_tokens=settings.llm_max_tokens_answer)

    async def events() -> AsyncIterator[str]:
        # The request's session belongs to the request; the stream outlives it, so it
        # gets its own session.
        async with get_sessionmaker()() as stream_session:
            retriever = Retriever(stream_session, ctx, searcher, reranker, config)
            try:
                async for event in service.answer(
                    question=question,
                    history=history,
                    retriever=retriever,
                    session=stream_session,
                    ctx=ctx,
                ):
                    if isinstance(event, SourcesEvent):
                        start = StreamStartOut(
                            user_message_id=user_message_id,
                            search_query=event.search_query,
                            sources=[source_out(s.ref, s.chunk, False) for s in event.sources],
                        )
                        yield _sse("sources", start)
                    elif isinstance(event, TextDelta):
                        yield _sse("delta", StreamDeltaOut(text=event.text))
                    elif isinstance(event, AnswerDone):
                        saved = await _save_answer(stream_session, ctx, conv_id, event.outcome)
                        yield _sse("done", message_out(saved, show_usage=ctx.technical_details))
            except Exception:
                log.exception("assistant.stream_failed", conversation_id=str(conv_id))
                await stream_session.rollback()
                yield _sse("error", StreamErrorOut(detail=STREAM_FAILED))

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _save_answer(
    session: AsyncSession, ctx: OrgContext, conversation_id: uuid.UUID, outcome: AnswerOutcome
) -> Message:
    message = Message(
        org_id=ctx.org_id,
        conversation_id=conversation_id,
        role=MessageRole.ASSISTANT.value,
        content=outcome.content,
        answer_status=outcome.status.value,
        citations=outcome.citations,
        flags=outcome.flags,
        retrieved_chunk_ids=outcome.retrieved_chunk_ids,
        neighbour_chunk_ids=outcome.neighbour_chunk_ids,
        source_document_count=outcome.source_document_count,
        search_query=outcome.search_query,
        prompt_version=outcome.prompt_version,
        provider=outcome.provider,
        model=outcome.model,
        input_tokens=outcome.usage.input_tokens,
        output_tokens=outcome.usage.output_tokens,
        cost_usd=outcome.cost_usd,
        latency_ms=outcome.latency_ms,
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)
    log.info(
        "assistant.answer",
        message_id=str(message.id),
        status=outcome.status.value,
        flags=outcome.flags,
        sources=len(outcome.sources),
        cited=len(outcome.cited_refs),
        input_tokens=outcome.usage.input_tokens,
        output_tokens=outcome.usage.output_tokens,
        cost_usd=str(outcome.cost_usd) if outcome.cost_usd is not None else None,
        latency_ms=outcome.latency_ms,
    )
    return message


# ------------------------------------------------------------------ feedback


@feedback_router.put(
    "/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(404)
)
async def set_feedback(
    message_id: uuid.UUID,
    body: FeedbackIn,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Rate an answer up or down (one rating per user per answer; re-rating replaces it)."""
    repo = ConversationRepository(session, ctx)
    message = await repo.get_message(message_id)
    if message is None or message.role != MessageRole.ASSISTANT:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Message not found")
    await repo.set_feedback(message, body.rating, body.comment)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
