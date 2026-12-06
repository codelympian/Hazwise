"""The incident-code eval (ADR-051, ADR-053): scoring and the case files' checks."""

import json
from pathlib import Path

import pytest

from app.evaluation.codes import load_incident_cases, load_phrases, score


def test_score_counts_per_code_and_overall() -> None:
    m = score(
        [
            (["fire"], ["fire", "burns"]),  # fire right, burns extra
            (["toxic_gas"], []),  # toxic gas missed
            ([], []),  # nothing expected, nothing found: no effect
        ]
    )
    assert (m["tp"], m["fp"], m["fn"]) == (1, 1, 1)
    assert (m["precision"], m["recall"]) == (0.5, 0.5)
    assert m["per_code"]["burns"] == {"tp": 0, "fp": 1, "fn": 0}
    assert m["exact"] == 1  # only the empty case matched exactly


def _write(tmp_path: Path, name: str, rows: list[dict[str, object]]) -> Path:
    path = tmp_path / name
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_a_case_for_an_unknown_incident_is_caught(tmp_path: Path) -> None:
    path = _write(
        tmp_path, "c.jsonl", [{"incident_ref": "XX-9999", "activity_codes": [], "hazard_codes": []}]
    )
    with pytest.raises(ValueError, match="XX-9999: not in the ground truth"):
        load_incident_cases(path)


def test_an_unknown_code_is_caught(tmp_path: Path) -> None:
    path = _write(
        tmp_path, "p.jsonl", [{"text": "t", "activity_codes": ["juggling"], "hazard_codes": []}]
    )
    with pytest.raises(ValueError, match="phrase 1: unknown activity 'juggling'"):
        load_phrases(path)


def test_the_shipped_files_load() -> None:
    assert len(load_incident_cases()) == 93
    assert len(load_phrases()) >= 40
