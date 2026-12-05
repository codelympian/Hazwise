"""Choose the LLM provider from settings, wrapped so every call's usage is logged."""

from collections.abc import AsyncIterator
from functools import lru_cache

from app.config import Settings, get_settings
from app.llm.base import Completed, LLMProvider, LLMRequest, StreamEvent, Tier
from app.llm.mock import MockProvider
from app.logging_config import get_logger

log = get_logger("app.llm")


class LoggedProvider:
    """Decorator: logs provider, model, purpose, tokens, cost and latency per call
    (spec §5.1). Callers store the same numbers per message or job."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.name = inner.name

    def model_for(self, tier: Tier) -> str:
        return self.inner.model_for(tier)

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        async for event in self.inner.stream(request):
            if isinstance(event, Completed):
                r = event.result
                log.info(
                    "llm.call",
                    provider=r.provider,
                    model=r.model,
                    tier=request.tier,
                    purpose=request.purpose,
                    input_tokens=r.usage.input_tokens,
                    output_tokens=r.usage.output_tokens,
                    cache_read_tokens=r.usage.cache_read_tokens,
                    cost_usd=str(r.cost_usd) if r.cost_usd is not None else None,
                    latency_ms=r.latency_ms,
                    stop_reason=r.stop_reason,
                    flags=list(r.flags),
                )
            yield event


def build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        inner: LLMProvider = AnthropicProvider(settings)
    elif settings.llm_provider == "openai":
        from app.llm.openai_provider import OpenAIProvider

        inner = OpenAIProvider(settings)
    else:
        inner = MockProvider()
    # Fail at startup/first use, not mid-answer, if a model ID is missing.
    inner.model_for("strong")
    inner.model_for("fast")
    return LoggedProvider(inner)


@lru_cache
def get_llm_provider() -> LLMProvider:
    """One provider (and HTTP connection pool) per process."""
    return build_provider(get_settings())
