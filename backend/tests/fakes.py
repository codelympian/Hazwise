"""Fake LLM providers for tests: scripted replies, or a provider that always fails."""

from collections.abc import AsyncIterator
from decimal import Decimal

from app.llm.base import (
    Completed,
    LLMError,
    LLMRequest,
    LLMResult,
    StopReason,
    StreamEvent,
    Tier,
    Usage,
)


class Scripted:
    """Replies with the scripted texts in order and records each request."""

    name = "scripted"

    def __init__(self, *replies: str | tuple[str, StopReason]) -> None:
        self.replies = list(replies)
        self.requests: list[LLMRequest] = []

    def model_for(self, tier: Tier) -> str:
        return f"model-{tier}"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        reply = self.replies.pop(0)
        text, stop = reply if isinstance(reply, tuple) else (reply, "end")
        yield Completed(
            LLMResult(
                text=text,
                provider=self.name,
                model=f"model-{request.tier}",
                usage=Usage(input_tokens=1000, output_tokens=200),
                cost_usd=Decimal("0.002"),
                stop_reason=stop,
                latency_ms=900,
            )
        )


class Failing:
    """Every call fails the way an unreachable provider does."""

    name = "failing"

    def __init__(self, message: str = "Could not reach the provider. Try again shortly.") -> None:
        self.message = message
        self.requests: list[LLMRequest] = []

    def model_for(self, tier: Tier) -> str:
        return f"model-{tier}"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        raise LLMError(self.message)
        yield  # pragma: no cover - makes this an async generator
