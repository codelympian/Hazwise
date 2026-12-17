"""The follow-up rewrite: when its output can be used as a search query, and that a
failure is logged with its reason, and what is searched instead (real-document brief,
item 8; ADR-077, ADR-085).

The model's wording is measured by the rewrite eval (`make eval-rewrite`); these tests
pin the deterministic parts around it.
"""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import pytest

from app.assistant import service as service_module
from app.assistant.prompt import REWRITE_ANSWER_CHARS, rewrite_messages
from app.assistant.service import (
    MAX_QUERY_CHARS,
    AssistantService,
    check_rewrite,
    fallback_query,
)
from app.llm.base import (
    ChatMessage,
    Completed,
    LLMError,
    LLMRequest,
    LLMResult,
    StopReason,
    StreamEvent,
    Usage,
)

HISTORY = (
    ChatMessage("user", "What happened in IR-0005 at Northmoor Gas Terminal?"),
    ChatMessage("assistant", "A load swung during a crane lift."),
)
FOLLOW_UP = "What was the wind speed when the load swung?"


def test_a_clean_rewrite_is_used_as_is() -> None:
    check = check_rewrite("IR-0005 Northmoor crane lift wind speed", "end")
    assert (check.query, check.reason) == ("IR-0005 Northmoor crane lift wind speed", None)


@pytest.mark.parametrize(
    "text",
    [
        "HSE document search query: corrosion incidents",
        "Search query: corrosion incidents",
        'Query: "corrosion incidents"',
        '"corrosion incidents"',
    ],
)
def test_a_leaked_label_and_quotes_are_stripped(text: str) -> None:
    assert check_rewrite(text, "end").query == "corrosion incidents"


def test_a_query_that_mentions_the_word_query_keeps_it() -> None:
    text = "incidents where a gas test query was raised before entry"
    assert check_rewrite(text, "end").query == text


@pytest.mark.parametrize(
    ("text", "stop_reason", "reason"),
    [
        ("IR-0005 wind", "max_tokens", "stop_reason:max_tokens"),
        ("IR-0005 wind", "refusal", "stop_reason:refusal"),
        ("   ", "end", "empty"),
        ("x" * (MAX_QUERY_CHARS + 1), "end", f"too_long:{MAX_QUERY_CHARS + 1}"),
    ],
)
def test_an_unusable_rewrite_says_why(text: str, stop_reason: StopReason, reason: str) -> None:
    check = check_rewrite(text, stop_reason)
    assert (check.query, check.reason) == (None, reason)


@pytest.mark.parametrize(
    "text",
    [
        'The question is general ("these documents"), so it stays general: isolation lessons',
        "The latest question asks about permit-to-work failures across reports, not IR-0008",
        "This question refers back to IR-0005: wind speed during the lift",
        "Standalone question, so: corrosion incidents",
    ],
)
def test_an_explanation_is_not_used_as_a_query(text: str) -> None:
    check = check_rewrite(text, "end")
    assert (check.query, check.reason) == (None, "explanation")


def test_a_query_about_questions_is_still_a_query() -> None:
    text = "questions raised at the toolbox talk before the IR-0005 lift"
    assert check_rewrite(text, "end").query == text


class _Provider:
    name = "fake"

    def __init__(self, *, text: str = "", stop_reason: StopReason = "end", error: bool = False):
        self.text, self.stop_reason, self.error = text, stop_reason, error

    def model_for(self, tier: Any) -> str:
        return "fake"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        if self.error:
            raise LLMError("Could not reach the provider.")
        yield Completed(
            LLMResult(self.text, "fake", "fake", Usage(10, 5), Decimal(0), self.stop_reason, 5)
        )


class _Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def info(self, event: str, **kw: Any) -> None:
        self.events.append((event, kw))

    warning = info


@pytest.mark.parametrize(
    ("provider", "reason"),
    [
        (_Provider(error=True), "provider_error:LLMError"),
        (_Provider(text="IR-0005 wind", stop_reason="max_tokens"), "stop_reason:max_tokens"),
        (_Provider(text=""), "empty"),
    ],
)
async def test_a_failed_rewrite_searches_with_the_previous_question_and_logs_why(
    monkeypatch: pytest.MonkeyPatch, provider: _Provider, reason: str
) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(service_module, "log", recorder)
    query, flags = await AssistantService(provider).rewrite_query(FOLLOW_UP, HISTORY, [])
    assert (query, flags) == (f"{FOLLOW_UP} {HISTORY[0].content}", ["rewrite_failed"])
    assert ("assistant.rewrite_failed", reason, "previous_question") in [
        (event, kw.get("reason"), kw.get("fallback")) for event, kw in recorder.events
    ]


def test_the_fallback_adds_the_most_recent_question_not_an_older_one() -> None:
    history = (
        ChatMessage("user", "What happened in IR-0002 at Halden Chemical Works?"),
        ChatMessage("assistant", "An entrant felt dizzy inside a vessel."),
        *HISTORY,
    )
    assert fallback_query(FOLLOW_UP, history) == f"{FOLLOW_UP} {HISTORY[0].content}"


def test_the_fallback_cuts_a_long_previous_question() -> None:
    long_question = "crane lift " * 300
    history = (ChatMessage("user", long_question), ChatMessage("assistant", "An answer."))
    query = fallback_query(FOLLOW_UP, history)
    assert query == f"{FOLLOW_UP} {long_question[:MAX_QUERY_CHARS].strip()}"


def test_the_fallback_without_an_earlier_question_is_the_question_as_typed() -> None:
    assert fallback_query(FOLLOW_UP, ()) == FOLLOW_UP


async def test_a_good_rewrite_logs_no_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(service_module, "log", recorder)
    provider = _Provider(text="Search query: IR-0005 Northmoor wind speed during the lift")
    query, flags = await AssistantService(provider).rewrite_query(FOLLOW_UP, HISTORY, [])
    assert (query, flags) == ("IR-0005 Northmoor wind speed during the lift", [])
    assert "assistant.rewrite_failed" not in [event for event, _ in recorder.events]


def test_the_rewrite_sees_only_the_start_of_each_earlier_answer() -> None:
    # The rewrite needs the topic, not the whole answer; long answer text is what pulls
    # it towards one document (ADR-085). Earlier questions are short and kept whole.
    question = "What happened in IR-0005? " + "q" * 900
    reply = "IR-0005 was a crane lift. " + "a" * 2000
    prompt = rewrite_messages(
        "And the wind?", [ChatMessage("user", question), ChatMessage("assistant", reply)]
    )[0].content
    assert f"USER: {question}\n" in prompt
    assert f"ASSISTANT: {reply[:REWRITE_ANSWER_CHARS]}\n" in prompt
    assert reply[: REWRITE_ANSWER_CHARS + 1] not in prompt
