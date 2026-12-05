"""Anthropic adapter, using the official `anthropic` SDK.

- Streams with `messages.stream()`, then reads the accumulated final message.
- Effort is set explicitly per tier (`output_config.effort`): thinking can't be turned
  off on current Opus models, so effort is the depth/latency/cost control.
- Refusal fallback: when enabled for the tier, the request carries
  `fallbacks="default"` (beta `server-side-fallback-2026-07-01`). If the model's safety
  classifier declines, the API re-runs the request on Anthropic's recommended fallback
  model inside the same call. Some models (e.g. Haiku 5.5) don't support it, hence the
  per-tier setting.
- `stop_reason` is always checked: "refusal" is reported, never treated as an answer.
"""

import time
from collections.abc import AsyncIterator
from typing import Any

import anthropic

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

FALLBACK_BETA = "server-side-fallback-2026-07-01"
STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end",
    "stop_sequence": "end",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
}

log = get_logger(__name__)


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings = settings
        if client is not None:
            self._client = client
            return
        kwargs: dict[str, Any] = {"timeout": settings.llm_timeout_s, "max_retries": 2}
        key = settings.anthropic_api_key.get_secret_value()
        if key:
            kwargs["api_key"] = key  # otherwise the SDK resolves env / `ant auth login`
        try:
            self._client = anthropic.AsyncAnthropic(**kwargs)
        except anthropic.AnthropicError as exc:
            raise LLMConfigError(
                "No Anthropic credentials found. Run `ant auth login` or set ANTHROPIC_API_KEY."
            ) from exc

    def model_for(self, tier: Tier) -> str:
        s = self._settings
        return configured_model(s.llm_model_strong, s.llm_model_fast, tier, self.name)

    def _request_kwargs(self, request: LLMRequest, model: str) -> dict[str, Any]:
        s = self._settings
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        }
        output_config: dict[str, Any] = {}
        effort = s.llm_effort_strong if request.tier == "strong" else s.llm_effort_fast
        if effort:
            output_config["effort"] = effort
        if request.json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": dict(request.json_schema)}
        if output_config:
            kwargs["output_config"] = output_config
        fallbacks = s.llm_fallbacks_strong if request.tier == "strong" else s.llm_fallbacks_fast
        if fallbacks == "default":
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        model = self.model_for(request.tier)
        kwargs = self._request_kwargs(request, model)
        messages_api = self._client.beta.messages if "betas" in kwargs else self._client.messages
        started = time.perf_counter()
        try:
            async with messages_api.stream(**kwargs) as stream:
                async for text in stream.text_stream:
                    yield TextDelta(text)
                final = await stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise self._fail(exc, "The Anthropic API rejected the credentials.") from None
        except anthropic.PermissionDeniedError as exc:
            message = f"The credentials don't have access to model '{model}'."
            raise self._fail(exc, message) from None
        except anthropic.NotFoundError as exc:
            raise self._fail(exc, f"Model '{model}' was not found. Check LLM_MODEL_*.") from None
        except anthropic.RateLimitError as exc:
            raise self._fail(exc, RATE_LIMITED) from None
        except anthropic.BadRequestError as exc:
            raise self._fail(exc, "The provider rejected the request.") from None
        except anthropic.APIStatusError as exc:
            raise self._fail(exc, PROVIDER_ERROR) from None
        except anthropic.APIConnectionError as exc:
            raise self._fail(exc, UNREACHABLE) from None
        except anthropic.AnthropicError as exc:
            raise self._fail(exc, "The provider call failed.") from None

        stop_reason = STOP_REASONS.get(final.stop_reason or "", "other")
        text = "".join(block.text for block in final.content if block.type == "text")
        u = final.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", None) or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", None) or 0,
        )
        iterations = getattr(u, "iterations", None) or []
        flags = []
        if any(getattr(entry, "type", None) == "fallback_message" for entry in iterations):
            flags.append("refusal_fallback_used")
        if stop_reason == "refusal":
            details = getattr(final, "stop_details", None)
            log.warning(
                "llm.refusal",
                model=final.model,
                category=getattr(details, "category", None),
            )
        yield Completed(
            LLMResult(
                text=text,
                provider=self.name,
                model=final.model,  # the model that served it, after any fallback
                usage=usage,
                cost_usd=estimate_cost(final.model, usage),
                stop_reason=stop_reason,
                latency_ms=int((time.perf_counter() - started) * 1000),
                flags=tuple(flags),
            )
        )

    def _fail(self, exc: Exception, message: str) -> LLMError:
        # Full detail goes to the log only; the user sees a short, safe message.
        log.error(
            "llm.error",
            provider=self.name,
            error_type=type(exc).__name__,
            status_code=getattr(exc, "status_code", None),
            request_id=getattr(exc, "request_id", None),
            detail=str(exc)[:500],
        )
        return provider_error(message, getattr(exc, "status_code", None))
