"""OpenAI adapter (Chat Completions, streamed), for the Claude-vs-OpenAI comparison
the spec asks for. Same contract as the other adapters."""

import time
from collections.abc import AsyncIterator
from typing import Any

import openai

from app.config import Settings
from app.llm.base import (
    PROVIDER_ERROR,
    RATE_LIMITED,
    UNREACHABLE,
    Completed,
    LLMConfigError,
    LLMError,
    LLMRequest,
    LLMResult,
    StopReason,
    StreamEvent,
    TextDelta,
    Tier,
    Usage,
    configured_model,
    provider_error,
)
from app.llm.pricing import estimate_cost
from app.logging_config import get_logger

FINISH_REASONS: dict[str, StopReason] = {
    "stop": "end",
    "length": "max_tokens",
    "content_filter": "refusal",
}

log = get_logger(__name__)


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings = settings
        if client is not None:
            self._client = client
            return
        key = settings.openai_api_key.get_secret_value()
        try:
            self._client = openai.AsyncOpenAI(
                api_key=key or None, timeout=settings.llm_timeout_s, max_retries=2
            )
        except openai.OpenAIError as exc:
            raise LLMConfigError("OPENAI_API_KEY must be set for LLM_PROVIDER=openai.") from exc

    def model_for(self, tier: Tier) -> str:
        s = self._settings
        return configured_model(s.llm_model_strong, s.llm_model_fast, tier, self.name)

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        model = self.model_for(request.tier)
        messages = [{"role": "system", "content": request.system}] + [
            {"role": m.role, "content": m.content} for m in request.messages
        ]
        started = time.perf_counter()
        parts: list[str] = []
        refusal_parts: list[str] = []
        finish: str | None = None
        served_model = model
        raw_usage: Any = None
        try:
            extra: dict[str, Any] = {}
            if request.json_schema is not None:
                extra["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.purpose,
                        "schema": dict(request.json_schema),
                        "strict": True,
                    },
                }
            stream = await self._client.chat.completions.create(
                model=model,
                messages=messages,
                max_completion_tokens=request.max_tokens,
                stream=True,
                stream_options={"include_usage": True},
                **extra,
            )
            async for chunk in stream:
                served_model = chunk.model or served_model
                if chunk.usage is not None:
                    raw_usage = chunk.usage
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                finish = choice.finish_reason or finish
                if getattr(choice.delta, "refusal", None):
                    refusal_parts.append(choice.delta.refusal)
                if choice.delta.content:
                    parts.append(choice.delta.content)
                    yield TextDelta(choice.delta.content)
        except openai.AuthenticationError as exc:
            raise self._fail(exc, "The OpenAI API rejected the credentials.") from None
        except openai.NotFoundError as exc:
            raise self._fail(exc, f"Model '{model}' was not found. Check LLM_MODEL_*.") from None
        except openai.RateLimitError as exc:
            raise self._fail(exc, RATE_LIMITED) from None
        except openai.APIStatusError as exc:
            raise self._fail(exc, PROVIDER_ERROR) from None
        except openai.APIConnectionError as exc:
            raise self._fail(exc, UNREACHABLE) from None
        except openai.OpenAIError as exc:
            raise self._fail(exc, "The provider call failed.") from None

        stop_reason: StopReason = FINISH_REASONS.get(finish or "", "other")
        if refusal_parts:
            stop_reason = "refusal"
        cached = 0
        if raw_usage is not None:
            details = getattr(raw_usage, "prompt_tokens_details", None)
            cached = getattr(details, "cached_tokens", None) or 0
        usage = Usage(
            # OpenAI counts cached tokens inside prompt_tokens; split them out.
            input_tokens=(raw_usage.prompt_tokens - cached) if raw_usage else 0,
            output_tokens=raw_usage.completion_tokens if raw_usage else 0,
            cache_read_tokens=cached,
        )
        yield Completed(
            LLMResult(
                text="".join(parts),
                provider=self.name,
                model=served_model,
                usage=usage,
                cost_usd=estimate_cost(served_model, usage),
                stop_reason=stop_reason,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        )

    def _fail(self, exc: Exception, message: str) -> LLMError:
        log.error(
            "llm.error",
            provider=self.name,
            error_type=type(exc).__name__,
            status_code=getattr(exc, "status_code", None),
            detail=str(exc)[:500],
        )
        return provider_error(message, getattr(exc, "status_code", None))
