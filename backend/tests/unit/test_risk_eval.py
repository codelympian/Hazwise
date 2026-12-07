"""The risk detection eval (spec §9): scoring, the case file's checks, and the targets."""

import json
from pathlib import Path

import pytest

from app.evaluation.risk import CaseOutcome, load_cases, run_risk_eval, summarize
from app.risk.seeds import get_seeds


def outcome(
    case_id: str, expected: set[str], fired: set[str], must_not: set[str] | None = None
) -> CaseOutcome:
    return CaseOutcome(
        case_id=case_id,
        expected=frozenset(expected),
        fired=frozenset(fired),
        must_not_fire=frozenset(must_not or set()),
        assumed=(),
        limitation=None,
    )


def test_precision_and_recall_per_rule_and_overall() -> None:
    outcomes = [
        outcome("c1", expected={"A"}, fired={"A", "B"}),  # A right, B extra
        outcome("c2", expected={"B"}, fired=set()),  # B missed
        outcome("c3", expected=set(), fired={"A"}, must_not={"A"}),  # a trap sprung
    ]
    metrics = summarize(outcomes, ["A", "B", "C"])
    a, b, c = (metrics["per_rule"][r] for r in "ABC")
    assert (a["tp"], a["fp"], a["fn"]) == (1, 1, 0)
    assert (a["precision"], a["recall"]) == (0.5, 1.0)
    assert (b["tp"], b["fp"], b["fn"]) == (0, 1, 1)
    assert (b["precision"], b["recall"]) == (0.0, 0.0)
    # Never fired and never expected: no score, not a perfect one.
    assert (c["precision"], c["recall"]) == (None, None)
    assert metrics["precision"] == round(1 / 3, 3)  # 1 right out of 3 fired
    assert metrics["recall"] == 0.5  # 1 found out of 2 expected
    assert metrics["trap_false_positives"] == 1
    assert metrics["cases_correct"] == 0


def _activity(
    activity: str, zone: str | None, start: str | None, end: str | None
) -> dict[str, object]:
    return {"key": "a", "activity": activity, "zone": zone, "start": start, "end": end}


def _write(tmp_path: Path, case: dict[str, object]) -> Path:
    base = {
        "id": "x1",
        "title": "t",
        "description": "d",
        "activities": [_activity("hot_work", "U1", "08:00", "12:00")],
        "controls_missing": [],
        "expected_rules": [],
        "must_not_fire": [],
    }
    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps(base | case) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"expected_rules": ["R-NOPE-01"]}, "x1: unknown rule 'R-NOPE-01'"),
        (
            {"activities": [_activity("juggling", None, None, None)]},
            "x1: unknown activity 'juggling'",
        ),
        ({"controls_missing": ["luck"]}, "x1: unknown safeguard check 'luck'"),
        (
            {"expected_rules": ["R-HW-GAS-01"], "must_not_fire": ["R-HW-GAS-01"]},
            "x1: R-HW-GAS-01 is both expected and must not fire",
        ),
    ],
)
def test_case_file_mistakes_are_caught(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        load_cases(_write(tmp_path, change))


def test_the_shipped_cases_cover_the_spec() -> None:
    cases = load_cases()
    assert len(cases) == 20
    assert sum(bool(c.must_not_fire) for c in cases) >= 7  # false-positive traps
    expected = {rule for c in cases for rule in c.expected_rules}
    assert expected == {r.id for r in get_seeds().rules}  # every rule is exercised


def test_the_shipped_rules_meet_the_spec_targets() -> None:
    # Spec §9: risk recall >= 0.90 with zero trap false positives.
    metrics = run_risk_eval(publish=False, write=False)["metrics"]
    assert metrics["recall"] >= 0.9
    assert metrics["trap_false_positives"] == 0
