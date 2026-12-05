"""The LLM provider interface (spec §5.1).

Everything above this layer talks to `LLMProvider`, never to a vendor SDK, so the
provider is a configuration choice (`LLM_PROVIDER`) and tests run on `mock`.

A call names a *tier* (`strong` or `fast`), not a model. The provider maps the tier
to a model ID from settings, so model IDs are never hardcoded in calling code.
"""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol

Tier = Literal["strong", "fast"]
Role = Literal["user", "assistant"]
# Why the model stopped. "refusal" = the provider's safety layer declined the request.
StopReason = Literal["end", "max_tokens", "refusal", "other"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class LLMRequest:
    system: str
    messages: tuple[ChatMessage, ...]
    tier: Tier = "strong"
    max_tokens: int = 4096
    # What the call is for ("answer", "rewrite", "judge", ...). Logged with usage,
    # so cost can be broken down by purpose. The mock also uses it.
    purpose: str = "general"
    # Structured output: the reply must be JSON matching this schema (shape only: the
    # providers reject min/max-style constraints, so callers validate those themselves).
    json_schema: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


@dataclass(frozen=True)
class LLMResult:
    text: str
    provider: str
    model: str  # the model that actually served the call (may differ after a fallback)
    usage: Usage
    cost_usd: Decimal | None  # None when the model has no entry in pricing.yaml
    stop_reason: StopReason
    latency_ms: int
    flags: tuple[str, ...] = field(default=())  # e.g. "refusal_fallback_used"


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Completed:
    result: LLMResult


StreamEvent = TextDelta | Completed


class LLMError(Exception):
    """The provider call failed. `str(exc)` is safe to show to the user."""


class LLMConfigError(LLMError):
    """The provider is selected but not usable (e.g. no model ID configured)."""


class LLMRejectedError(LLMError):
    """The provider refused the request itself (bad request, credentials, unknown
    model): sending it again gets the same answer, so callers shouldn't retry."""


_RETRYABLE_4XX = frozenset({408, 409, 429})  # timeout, conflict, rate limit


def provider_error(message: str, status_code: int | None) -> LLMError:
    """The safe error for a failed provider call. Other 4xx statuses are the request's
    fault, so they're not worth retrying; 5xx and network errors (no status) are."""
    if status_code is not None and 400 <= status_code < 500 and status_code not in _RETRYABLE_4XX:
        return LLMRejectedError(message)
    return LLMError(message)


RATE_LIMITED = "The provider is rate limiting requests. Try again shortly."
PROVIDER_ERROR = "The provider returned an error. Try again shortly."
UNREACHABLE = "Could not reach the provider. Try again shortly."


def configured_model(strong: str, fast: str, tier: Tier, provider: str) -> str:
    """The model ID for a tier, from settings. Missing = a configuration error."""
    model = strong if tier == "strong" else fast
    if not model:
        raise LLMConfigError(f"LLM_MODEL_{tier.upper()} must be set for LLM_PROVIDER={provider}.")
    return model


class LLMProvider(Protocol):
    name: str

    def model_for(self, tier: Tier) -> str: ...

    def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        """Yield text deltas as they arrive, then exactly one `Completed`."""
        ...


async def complete(provider: LLMProvider, request: LLMRequest) -> LLMResult:
    """Run a request to completion, ignoring the deltas."""
    async for event in provider.stream(request):
        if isinstance(event, Completed):
            return event.result
    raise LLMError("The model returned no result.")  # pragma: no cover - adapters always complete
