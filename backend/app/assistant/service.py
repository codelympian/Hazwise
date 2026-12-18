"""The grounded-answer pipeline, independent of HTTP and persistence so the API and
the evaluation run exactly the same code.

question (+ history)
  -> rewrite into a standalone search query (fast model, follow-ups only)
  -> hybrid retrieval, org-scoped in SQL
  -> numbered, delimited sources -> strong model, streamed
  -> org re-check of every retrieved chunk + deterministic citation validation
  -> answered | insufficient_evidence | error
"""

import re
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.citations import ValidatedAnswer, validate_answer
from app.assistant.prompt import (
    PROMPT_VERSION,
    REWRITE_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    SourceRef,
    answer_messages,
    number_sources,
    rewrite_messages,
)
from app.db.models.conversation import AnswerStatus
from app.db.models.document import DocumentChunk
from app.db.repositories.base import OrgContext
from app.llm.base import (
    ChatMessage,
    Completed,
    LLMError,
    LLMProvider,
    LLMRequest,
    LLMResult,
    StopReason,
    TextDelta,
    Usage,
    complete,
)
from app.logging_config import get_logger
from app.retrieval.service import Retriever
from app.retrieval.types import RetrievalFilters

log = get_logger(__name__)

NO_SOURCES_CONTENT = "No passages in your documents matched this question."
REFUSAL_CONTENT = (
    "The model declined to answer this request. Try rephrasing the question, "
    "or contact your administrator if this keeps happening."
)
MAX_QUERY_CHARS = 500
# A rewrite that starts "HSE document search query: ..." would search for those words too.
_QUERY_LABEL = re.compile(r"^(?:[\w-]+\s+){0,3}(?:search\s+)?query\s*:\s*", re.IGNORECASE)
# The model explaining its decision ("The question is general, so ...") instead of
# replying with a query: searching that text would match on the explanation's words.
_EXPLANATION = re.compile(
    r"^(?:the|this|that)\s+(?:latest\s+|follow-up\s+)?question\b|\bstandalone\b|\brefers back\b",
    re.IGNORECASE,
)


def rewrite_request(question: str, history: Sequence[ChatMessage]) -> LLMRequest:
    """The fast-model call that turns a follow-up into a standalone search query."""
    return LLMRequest(
        system=REWRITE_SYSTEM_PROMPT,
        messages=rewrite_messages(question, history),
        tier="fast",
        max_tokens=2000,
        purpose="rewrite",
    )


@dataclass(frozen=True)
class RewriteCheck:
    query: str | None  # None: the rewrite can't be used, search fallback_query instead
    reason: str | None  # why not, for the log


def check_rewrite(text: str, stop_reason: StopReason) -> RewriteCheck:
    """Whether the rewrite model's reply can be used as the search query, and why not."""
    query = _QUERY_LABEL.sub("", text.strip().strip('"').strip()).strip().strip('"').strip()
    if stop_reason != "end":
        return RewriteCheck(None, f"stop_reason:{stop_reason}")
    if not query:
        return RewriteCheck(None, "empty")
    if _EXPLANATION.search(query):
        return RewriteCheck(None, "explanation")
    if len(query) > MAX_QUERY_CHARS:
        return RewriteCheck(None, f"too_long:{len(query)}")
    return RewriteCheck(query, None)


@dataclass
class SourcesEvent:
    """Sent before generation starts, so the UI can show the evidence immediately."""

    search_query: str
    sources: list[SourceRef]


@dataclass
class AnswerOutcome:
    status: AnswerStatus
    content: str
    sources: list[SourceRef]
    cited_refs: list[str]
    search_query: str
    flags: list[str]
    provider: str
    model: str | None
    usage: Usage
    cost_usd: Decimal | None
    latency_ms: int
    prompt_version: str = PROMPT_VERSION
    raw_text: str = ""
    validation: ValidatedAnswer | None = None
    calls: list[LLMResult] = field(default_factory=list)

    @property
    def citations(self) -> list[dict[str, Any]]:
        """Citation records stored on the message: only refs that passed validation."""
        by_ref = {s.ref: s.chunk for s in self.sources}
        return [citation_record(ref, by_ref[ref]) for ref in self.cited_refs if ref in by_ref]

    @property
    def retrieved_chunk_ids(self) -> list[str]:
        return [str(s.chunk.chunk_id) for s in self.sources]

    @property
    def source_document_count(self) -> int:
        """Distinct documents among the sources the model was given (ADR-090)."""
        return len({s.chunk.document_id for s in self.sources})

    @property
    def neighbour_chunk_ids(self) -> dict[str, list[str]]:
        """Chunks merged into a source after its own chunk, keyed by that chunk (ADR-078)."""
        return {
            str(s.chunk.chunk_id): [str(n) for n in s.chunk.neighbour_ids]
            for s in self.sources
            if s.chunk.neighbour_ids
        }


@dataclass
class AnswerDone:
    outcome: AnswerOutcome


AssistantEvent = SourcesEvent | TextDelta | AnswerDone


def citation_record(ref: str, chunk: Any) -> dict[str, Any]:
    return {
        "ref": ref,
        "chunk_id": str(chunk.chunk_id),
        "document_id": str(chunk.document_id),
        "document_title": chunk.document_title,
        "filename": chunk.filename,
        "doc_type": chunk.doc_type,
        "section": chunk.section_path,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
    }


def _sum_cost(calls: Sequence[LLMResult]) -> Decimal | None:
    """Total cost, or None if any call's cost is unknown (never a partial total)."""
    total = Decimal(0)
    for call in calls:
        if call.cost_usd is None:
            return None
        total += call.cost_usd
    return total


async def chunks_in_org(
    session: AsyncSession, ctx: OrgContext, chunk_ids: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
    """Defence in depth: re-check in SQL that every chunk shown to the model belongs to
    the caller's org, independently of the retrieval code."""
    if not chunk_ids:
        return set()
    rows = await session.execute(
        select(DocumentChunk.id).where(
            DocumentChunk.id.in_(chunk_ids), DocumentChunk.org_id == ctx.org_id
        )
    )
    return set(rows.scalars().all())


def fallback_query(question: str, history: Sequence[ChatMessage]) -> str:
    """What to search when the rewrite can't be used: the new question plus the user's
    previous one (ADR-085). A follow-up such as "what was the wind speed?" means little
    alone; the previous question usually names the incident, site or document. The new
    question goes first so it survives if the embedder cuts a long query."""
    previous = next((m.content for m in reversed(history) if m.role == "user"), "")
    previous = previous[:MAX_QUERY_CHARS].strip()
    return f"{question} {previous}" if previous else question


class AssistantService:
    def __init__(self, provider: LLMProvider, *, max_answer_tokens: int = 16000) -> None:
        self.provider = provider
        self.max_answer_tokens = max_answer_tokens

    async def rewrite_query(
        self, question: str, history: Sequence[ChatMessage], calls: list[LLMResult]
    ) -> tuple[str, list[str]]:
        if not history:
            return question, []
        request = rewrite_request(question, history)
        # The query text itself isn't logged: it is stored on the message
        # (messages.search_query), where the org's access rules apply.
        try:
            result = await complete(self.provider, request)
        except LLMError as exc:
            log.warning(
                "assistant.rewrite_failed",
                reason=f"provider_error:{type(exc).__name__}",
                fallback="previous_question",
            )
            return fallback_query(question, history), ["rewrite_failed"]
        calls.append(result)
        check = check_rewrite(result.text, result.stop_reason)
        if check.query is None:
            log.warning(
                "assistant.rewrite_failed",
                reason=check.reason,
                reply_chars=len(result.text),
                fallback="previous_question",
            )
            return fallback_query(question, history), ["rewrite_failed"]
        log.info("assistant.rewrite", question_chars=len(question), query_chars=len(check.query))
        return check.query, []

    async def answer(
        self,
        *,
        question: str,
        history: Sequence[ChatMessage],
        retriever: Retriever,
        session: AsyncSession,
        ctx: OrgContext,
        filters: RetrievalFilters | None = None,
    ) -> AsyncIterator[AssistantEvent]:
        started = time.perf_counter()
        calls: list[LLMResult] = []
        search_query, flags = await self.rewrite_query(question, history, calls)

        retrieval = await retriever.retrieve(search_query, filters or RetrievalFilters())
        sources = number_sources(await retriever.add_neighbours(retrieval.chunks))
        yield SourcesEvent(search_query=search_query, sources=sources)

        def outcome(status: AnswerStatus, content: str, **extra: Any) -> AnswerDone:
            last = calls[-1] if calls else None
            return AnswerDone(
                AnswerOutcome(
                    status=status,
                    content=content,
                    sources=sources,
                    search_query=search_query,
                    flags=flags + extra.pop("flags", []),
                    provider=self.provider.name,
                    model=last.model if last else None,
                    usage=sum((c.usage for c in calls), Usage()),
                    cost_usd=_sum_cost(calls),
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    calls=calls,
                    cited_refs=extra.pop("cited_refs", []),
                    **extra,
                )
            )

        if not sources:
            # Nothing to ground an answer in: say so without spending an LLM call.
            insufficient = AnswerStatus.INSUFFICIENT_EVIDENCE
            yield outcome(insufficient, NO_SOURCES_CONTENT, flags=["no_sources"])
            return

        request = LLMRequest(
            system=SYSTEM_PROMPT,
            messages=answer_messages(question, sources, history),
            tier="strong",
            max_tokens=self.max_answer_tokens,
            purpose="answer",
        )
        result: LLMResult | None = None
        try:
            async for event in self.provider.stream(request):
                if isinstance(event, TextDelta):
                    yield event
                elif isinstance(event, Completed):
                    result = event.result
        except LLMError as exc:
            yield outcome(AnswerStatus.ERROR, str(exc), flags=["provider_error"])
            return
        if result is None:  # pragma: no cover - adapters always complete
            yield outcome(AnswerStatus.ERROR, "The model returned no answer.", flags=["no_result"])
            return
        calls.append(result)
        flags.extend(result.flags)

        if result.stop_reason == "refusal":
            refused = AnswerStatus.ERROR
            yield outcome(refused, REFUSAL_CONTENT, flags=["refusal"], raw_text=result.text)
            return
        if result.stop_reason == "max_tokens":
            flags.append("truncated")

        shown = [i for s in sources for i in (s.chunk.chunk_id, *s.chunk.neighbour_ids)]
        in_org = await chunks_in_org(session, ctx, shown)
        allowed = {
            s.ref
            for s in sources
            if s.chunk.chunk_id in in_org and all(n in in_org for n in s.chunk.neighbour_ids)
        }
        if len(allowed) < len(sources):  # would mean a retrieval scoping bug: shout about it
            log.error("assistant.cross_org_chunk_blocked", count=len(sources) - len(allowed))
            flags.append("cross_org_source_blocked")
        validated = validate_answer(result.text, allowed)
        yield outcome(
            validated.status,
            validated.content,
            flags=validated.flags,
            cited_refs=validated.cited_refs,
            raw_text=result.text,
            validation=validated,
        )
