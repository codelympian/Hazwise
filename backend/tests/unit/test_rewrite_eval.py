"""Scoring of the follow-up rewrite eval (app/evaluation/rewrite.py).

The runner needs a real provider; these tests pin how a rewritten query is scored and
that the shipped cases are well formed, because a scoring bug corrupts every result.
"""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

from app.evaluation.dataset import REAL_LABELS
from app.evaluation.rewrite import (
    CASES,
    RewriteCase,
    RewriteOutcome,
    load_cases,
    publish_blockers,
    report_name,
    run_case,
    score,
    summarize,
)
from app.llm.base import ChatMessage, Completed, LLMRequest, LLMResult, StreamEvent, Usage

HISTORY = [
    ChatMessage("user", "What happened in IR-0005 at Northmoor?"),
    ChatMessage("assistant", "A load swung."),
]


def case(**overrides: object) -> RewriteCase:
    base: dict[str, object] = {
        "id": "c",
        "kind": "general_after_specific",
        "history": HISTORY,
        "question": "Which incidents involved corrosion?",
        "must_include": [["corros"]],
        "must_not_include": ["IR-0005", "Northmoor"],
    }
    base.update(overrides)
    return RewriteCase(**base)  # type: ignore[arg-type]


def outcome(**overrides: object) -> RewriteOutcome:
    base: dict[str, object] = {
        "case_id": "c",
        "kind": "general_after_specific",
        "query": "corrosion incidents",
        "failure": None,
        "passed": True,
        "narrowed": [],
        "missing": [],
        "cost_usd": Decimal("0.0001"),
        "latency_ms": 500,
    }
    base.update(overrides)
    return RewriteOutcome(**base)  # type: ignore[arg-type]


def test_a_general_question_kept_general_passes() -> None:
    result = score(case(), "corrosion incidents across all reports")
    assert (result.passed, result.narrowed, result.missing) == (True, [], [])


def test_a_general_question_narrowed_to_the_earlier_incident_fails() -> None:
    result = score(case(), "Corrosion incidents at northmoor gas terminal IR-0005")
    assert result.passed is False
    assert result.narrowed == ["IR-0005", "Northmoor"]


def test_each_include_group_needs_any_one_of_its_terms() -> None:
    vague = case(
        kind="vague_follow_up",
        question="What was the wind speed?",
        must_include=[["IR-0005", "Northmoor"], ["wind"]],
        must_not_include=[],
    )
    assert score(vague, "Northmoor crane lift wind speed").passed is True
    lost = score(vague, "wind speed during the crane lift")
    assert (lost.passed, lost.missing) == (False, [["IR-0005", "Northmoor"]])


def test_summary_separates_narrowing_lost_context_and_failures() -> None:
    metrics = summarize(
        [
            outcome(),
            outcome(passed=False, narrowed=["IR-0005"]),
            outcome(kind="vague_follow_up", passed=False, missing=[["IR-0005"]]),
            outcome(kind="vague_follow_up", passed=False, failure="empty", query="q"),
            outcome(kind="standalone_new_topic"),
        ]
    )
    assert metrics["passed"] == "2 of 5"
    assert metrics["pass_rate"] == 0.4
    assert metrics["by_kind"]["general_after_specific"] == "1 of 2"
    assert metrics["narrowed"] == 1
    assert metrics["lost_context"] == 1
    assert metrics["rewrite_failures"] == {"empty": 1}


def test_provider_errors_block_publishing_but_bad_rewrites_dont() -> None:
    assert publish_blockers(summarize([outcome(failure="empty", passed=False)])) == []
    blocked = publish_blockers(
        summarize([outcome(failure="provider_error:LLMError", passed=False)])
    )
    assert blocked and "provider" in blocked[0]


REAL_CASES = REAL_LABELS / "rewrite_cases.jsonl"


def test_the_shipped_cases_are_well_formed() -> None:
    synthetic, real = load_cases(), load_cases(REAL_CASES)
    assert len({c.id for c in synthetic}) == len(synthetic) >= 12
    assert len({c.id for c in real}) == len(real) >= 1
    for c in [*synthetic, *real]:
        assert c.history and c.history[-1].role == "assistant", c.id
        assert c.must_include, c.id
        if c.kind == "vague_follow_up":
            assert len(c.must_include) >= 1, c.id
        else:  # general or a new topic: there is something it must not drag in
            assert c.must_not_include, c.id


def test_the_real_cases_replay_the_q1_follow_up() -> None:
    # The owner's long chat: Q1 asked after a Bio-Lab question was shortened to its key
    # terms, which lost the answer (ADR-088). A complete question must stay as asked.
    q1 = next(
        c for c in load_cases(REAL_CASES) if c.question.startswith("What happened at Main Pass")
    )
    assert q1.kind == "standalone_new_topic"
    assert ["happened"] in q1.must_include
    assert "warehouse" in q1.must_not_include


def test_a_real_run_publishes_under_its_own_name() -> None:
    assert report_name("anthropic_haiku", CASES) == "anthropic_haiku"
    assert report_name("anthropic_haiku", REAL_CASES) == "real_anthropic_haiku"


class _RecordingProvider:
    name = "fake"

    def __init__(self) -> None:
        self.requests: list[LLMRequest] = []

    def model_for(self, tier: Any) -> str:
        return "fake"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        yield Completed(LLMResult("corrosion", "fake", "fake", Usage(1, 1), Decimal(0), "end", 1))


async def test_the_eval_sends_the_same_history_window_as_the_app() -> None:
    # The API sends the last `assistant_history_messages` turns; the eval must too, or
    # it measures a rewrite the app never makes.
    long_history = [
        m
        for i in range(5)
        for m in (ChatMessage("user", f"question {i}"), ChatMessage("assistant", f"answer {i}"))
    ]
    provider = _RecordingProvider()
    await run_case(case(history=long_history), provider, history_messages=6)
    prompt = provider.requests[0].messages[0].content
    assert "question 1" not in prompt
    assert all(f"question {i}" in prompt for i in (2, 3, 4))
