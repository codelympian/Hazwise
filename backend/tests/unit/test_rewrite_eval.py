"""Scoring of the follow-up rewrite eval (app/evaluation/rewrite.py).

The runner needs a real provider; these tests pin how a rewritten query is scored and
that the shipped cases are well formed, because a scoring bug corrupts every result.
"""

from decimal import Decimal

from app.evaluation.rewrite import (
    RewriteCase,
    RewriteOutcome,
    load_cases,
    publish_blockers,
    score,
    summarize,
)
from app.llm.base import ChatMessage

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


def test_the_shipped_cases_are_well_formed() -> None:
    cases = load_cases()
    assert len({c.id for c in cases}) == len(cases) >= 12
    for c in cases:
        assert c.history and c.history[-1].role == "assistant", c.id
        assert c.must_include, c.id
        if c.kind == "vague_follow_up":
            assert len(c.must_include) >= 1, c.id
        else:  # general or a new topic: there is something it must not drag in
            assert c.must_not_include, c.id
