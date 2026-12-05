"""LLM provider layer: mock determinism, pricing, and the Anthropic/OpenAI adapters
against fake SDK clients (no network)."""

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from app.config import Settings
from app.llm.anthropic_provider import FALLBACK_BETA, AnthropicProvider
from app.llm.base import (
    ChatMessage,
    Completed,
    LLMConfigError,
    LLMError,
    LLMRejectedError,
    LLMRequest,
    TextDelta,
    Usage,
    complete,
)
from app.llm.factory import build_provider
from app.llm.mock import MockProvider, mock_answer
from app.llm.openai_provider import OpenAIProvider
from app.llm.pricing import estimate_cost

PROMPT = (
    '<source id="S1" title="Hot work">\nHot Work Procedure › Gas testing\n'
    "Gas testing must be repeated every two hours during hot work. Extra text.\n</source>\n"
    '<source id="S2" title="Lifting">\nLifting › Plans\nA lift plan is required.\n</source>\n'
    "<question>How often must gas testing be repeated during hot work?</question>"
)


def settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "llm_provider": "anthropic",
        "llm_model_strong": "claude-opus-5-5",
        "llm_model_fast": "claude-haiku-5-5",
    }
    return Settings(**{**base, **overrides})


def request(tier: str = "strong", purpose: str = "answer") -> LLMRequest:
    return LLMRequest(
        system="sys",
        messages=(ChatMessage("user", PROMPT),),
        tier=tier,  # type: ignore[arg-type]
        purpose=purpose,
    )


# ---------------------------------------------------------------- mock


def test_mock_answer_is_grounded_cited_and_labelled() -> None:
    text = mock_answer(PROMPT)
    assert "## From your documents" in text
    assert "Gas testing must be repeated every two hours during hot work. [S1]" in text
    claims = [line for line in text.splitlines() if line.startswith("- ")]
    assert claims and all(line.startswith("- [MOCK]") for line in claims)
    assert mock_answer(PROMPT) == text  # deterministic


def test_mock_declines_when_no_passage_matches() -> None:
    prompt = PROMPT.replace(
        "How often must gas testing be repeated during hot work?",
        "What is the canteen menu on Fridays?",
    )
    text = mock_answer(prompt)
    assert text.startswith("INSUFFICIENT_EVIDENCE")
    assert "[MOCK]" in text


async def test_mock_streams_then_completes_with_usage() -> None:
    events = [e async for e in MockProvider().stream(request())]
    assert all(isinstance(e, TextDelta) for e in events[:-1])
    final = events[-1]
    assert isinstance(final, Completed)
    assert "".join(e.text for e in events[:-1]) == final.result.text  # type: ignore[union-attr]
    assert final.result.cost_usd == Decimal("0")
    assert final.result.usage.input_tokens > 0


async def test_mock_rewrite_returns_the_question_unlabelled() -> None:
    result = await complete(MockProvider(), request(purpose="rewrite"))
    assert result.text == "How often must gas testing be repeated during hot work?"


# ---------------------------------------------------------------- pricing


def test_cost_estimate_uses_the_price_table() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=10_000)
    # 1M x $4 + 0.1M x $20 + 0.01M x $0.20
    assert estimate_cost("claude-opus-5-5", usage) == Decimal("6.002000")


def test_unknown_model_cost_is_none_not_a_guess() -> None:
    assert estimate_cost("some-new-model", Usage(input_tokens=10)) is None


# ---------------------------------------------------------------- factory


def test_factory_refuses_real_provider_without_model_ids() -> None:
    with pytest.raises(LLMConfigError, match="LLM_MODEL_STRONG"):
        build_provider(settings(llm_model_strong="", anthropic_api_key="test-key"))


def test_factory_defaults_to_mock() -> None:
    provider = build_provider(Settings(llm_provider="mock"))
    assert provider.name == "mock"
    assert provider.model_for("strong") == "mock"


# ---------------------------------------------------------------- anthropic


class FakeStream:
    def __init__(self, texts: list[str], final: Any) -> None:
        self._texts, self._final = texts, final

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    @property
    async def text_stream(self) -> Any:
        for text in self._texts:
            yield text

    async def get_final_message(self) -> Any:
        return self._final


class FakeMessages:
    def __init__(self, stream: FakeStream | None = None, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._stream, self._error = stream, error

    def stream(self, **kwargs: Any) -> FakeStream:
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        assert self._stream is not None
        return self._stream


def final_message(
    stop_reason: str = "end_turn", model: str = "claude-opus-5-5", iterations: Any = None
) -> Any:
    return SimpleNamespace(
        stop_reason=stop_reason,
        model=model,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="Hello world"),
        ],
        usage=SimpleNamespace(
            input_tokens=1000,
            output_tokens=200,
            cache_read_input_tokens=None,
            cache_creation_input_tokens=None,
            iterations=iterations,
        ),
        stop_details=None,
    )


def fake_client(final: Any = None, error: Exception | None = None) -> Any:
    stream = FakeStream(["Hello ", "world"], final or final_message())
    beta = SimpleNamespace(messages=FakeMessages(stream, error))
    return SimpleNamespace(messages=FakeMessages(stream, error), beta=beta)


async def test_anthropic_strong_tier_uses_fallbacks_and_explicit_effort() -> None:
    client = fake_client()
    provider = AnthropicProvider(settings(), client=client)
    events = [e async for e in provider.stream(request("strong"))]
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hello ", "world"]
    call = client.beta.messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["betas"] == [FALLBACK_BETA]
    assert call["fallbacks"] == "default"
    assert call["output_config"] == {"effort": "medium"}
    assert "temperature" not in call  # sampling params are rejected by some current models
    result = events[-1].result  # type: ignore[union-attr]
    assert result.text == "Hello world"  # thinking blocks are not part of the answer
    assert result.stop_reason == "end"
    assert result.cost_usd == Decimal("0.008000")  # 1000 x $4/M + 200 x $20/M


async def test_anthropic_fast_tier_skips_fallbacks() -> None:
    client = fake_client(final_message(model="claude-haiku-5-5"))
    provider = AnthropicProvider(settings(), client=client)
    await complete(provider, request("fast"))
    assert client.beta.messages.calls == []
    call = client.messages.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"] == {"effort": "low"}
    assert "fallbacks" not in call


async def test_anthropic_reports_refusal_and_fallback_use() -> None:
    iterations = [SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")]
    client = fake_client(final_message(model="claude-opus-4-8", iterations=iterations))
    result = await complete(AnthropicProvider(settings(), client=client), request())
    assert result.model == "claude-opus-4-8"  # served-by model, not the requested one
    assert "refusal_fallback_used" in result.flags
    assert result.cost_usd is None  # no price row for the fallback model: unknown, not guessed

    refused = fake_client(final_message(stop_reason="refusal"))
    result = await complete(AnthropicProvider(settings(), client=refused), request())
    assert result.stop_reason == "refusal"


async def test_anthropic_errors_become_safe_messages() -> None:
    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.test"))
    provider = AnthropicProvider(settings(), client=fake_client(error=error))
    with pytest.raises(LLMError, match="Could not reach the provider"):
        await complete(provider, request())


def _status_error(cls: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    http_request = httpx2.Request("POST", "https://example.test")
    response = httpx2.Response(status, request=http_request)
    return cls("detail", response=response, body=None)


@pytest.mark.parametrize(
    ("error", "rejected"),
    [
        (_status_error(anthropic.BadRequestError, 400), True),  # e.g. a schema the API refuses
        (_status_error(anthropic.AuthenticationError, 401), True),
        (_status_error(anthropic.NotFoundError, 404), True),
        (_status_error(anthropic.RateLimitError, 429), False),
        (_status_error(anthropic.InternalServerError, 500), False),
        (_status_error(anthropic.APIStatusError, 529), False),  # overloaded
    ],
)
async def test_anthropic_marks_requests_that_retrying_cannot_fix(
    error: Exception, rejected: bool
) -> None:
    # The extraction worker fails fast on a rejected request instead of retrying it
    # for minutes; an outage or a rate limit is still worth retrying.
    provider = AnthropicProvider(settings(), client=fake_client(error=error))
    with pytest.raises(LLMError) as caught:
        await complete(provider, request())
    assert isinstance(caught.value, LLMRejectedError) is rejected


# ---------------------------------------------------------------- openai


class FakeOpenAIStream:
    def __init__(self, chunks: list[Any]) -> None:
        self._chunks = chunks

    def __aiter__(self) -> "FakeOpenAIStream":
        self._iter = iter(self._chunks)
        return self

    async def __anext__(self) -> Any:
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration from None


def oa_chunk(content: str | None = None, finish: str | None = None, usage: Any = None) -> Any:
    choices = (
        []
        if usage
        else [
            SimpleNamespace(
                delta=SimpleNamespace(content=content, refusal=None), finish_reason=finish
            )
        ]
    )
    return SimpleNamespace(model="gpt-test", choices=choices, usage=usage)


async def test_openai_adapter_streams_and_splits_cached_tokens() -> None:
    usage = SimpleNamespace(
        prompt_tokens=1000,
        completion_tokens=50,
        prompt_tokens_details=SimpleNamespace(cached_tokens=400),
    )
    chunks = [oa_chunk("Hi "), oa_chunk("there", finish="stop"), oa_chunk(usage=usage)]
    calls: list[dict[str, Any]] = []

    async def create(**kwargs: Any) -> FakeOpenAIStream:
        calls.append(kwargs)
        return FakeOpenAIStream(chunks)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    provider = OpenAIProvider(settings(llm_model_strong="gpt-test"), client=client)
    result = await complete(provider, request())
    assert result.text == "Hi there"
    assert result.stop_reason == "end"
    assert result.usage == Usage(input_tokens=600, output_tokens=50, cache_read_tokens=400)
    assert calls[0]["messages"][0] == {"role": "system", "content": "sys"}
    assert calls[0]["stream_options"] == {"include_usage": True}


# ---------------------------------------------------------------- structured JSON output

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ref": {"type": "string"}},
    "required": ["ref"],
    "additionalProperties": False,
}


def json_request(tier: str = "fast") -> LLMRequest:
    return LLMRequest(
        system="sys",
        messages=(ChatMessage("user", "extract"),),
        tier=tier,  # type: ignore[arg-type]
        purpose="extract",
        json_schema=SCHEMA,
    )


async def test_anthropic_sends_the_json_schema_alongside_effort() -> None:
    client = fake_client(final_message(model="claude-haiku-5-5"))
    await complete(AnthropicProvider(settings(), client=client), json_request())
    call = client.messages.calls[0]
    assert call["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }


async def test_anthropic_omits_format_without_a_schema() -> None:
    client = fake_client(final_message(model="claude-haiku-5-5"))
    await complete(AnthropicProvider(settings(), client=client), request("fast"))
    assert "format" not in client.messages.calls[0]["output_config"]


async def test_openai_sends_a_strict_json_schema_response_format() -> None:
    calls: list[dict[str, Any]] = []

    async def create(**kwargs: Any) -> FakeOpenAIStream:
        calls.append(kwargs)
        return FakeOpenAIStream([oa_chunk('{"ref": "IR-1"}', finish="stop")])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    provider = OpenAIProvider(settings(llm_model_fast="gpt-test"), client=client)
    await complete(provider, json_request())
    assert calls[0]["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "extract", "schema": SCHEMA, "strict": True},
    }
