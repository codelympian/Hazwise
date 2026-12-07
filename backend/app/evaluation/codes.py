"""Incident-code eval (ADR-051, ADR-053): the synonym matcher against expected codes.

Two sets, scored apart:
- `eval/incident_codes.jsonl`: the codes each of the 93 ground-truth incidents should
  get, read from its activity, hazard category, equipment and description. Expectations
  were written from the records before the matcher existed; a disagreement is
  investigated, never "fixed" by editing the expectation.
- `eval/code_phrases.jsonl`: 41 short descriptions worded differently from the
  synonyms, held out. A miss here is never fixed by adding that phrase as a synonym,
  or the set stops measuring how the matcher copes with new wording.

The incidents are scored on the ground-truth fields, not the database: the result
doesn't depend on extraction quality, needs no database or model, and runs in CI.
Scoring per kind (activity, hazard): precision = right codes / codes given, recall =
right codes / codes expected.
"""

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.evaluation.dataset import CORPUS_ROOT, REPO_ROOT
from app.evaluation.retrieval import write_report
from app.risk.codes import IncidentCoder, IncidentText
from app.risk.seeds import RiskSeeds, get_seeds

GROUND_TRUTH = CORPUS_ROOT / "ground_truth" / "incidents.jsonl"
INCIDENT_CASES = REPO_ROOT / "eval" / "incident_codes.jsonl"
PHRASES = REPO_ROOT / "eval" / "code_phrases.jsonl"
KINDS = ("activity", "hazard")
# CI floors on the incident set, a little under the first result (no spec target exists):
# they catch a synonym change that breaks matching, not small movements. The held-out
# phrases are measured, not gated.
CI_FLOORS = {"precision": 0.85, "recall": 0.75}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class IncidentCase(_Strict):
    incident_ref: str
    activity_codes: list[str]
    hazard_codes: list[str]
    note: str | None = None


class PhraseCase(_Strict):
    text: str
    activity_codes: list[str]
    hazard_codes: list[str]


def _ground_truth(path: Path = GROUND_TRUTH) -> dict[str, IncidentText]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {
        r["incident_ref"]: IncidentText(
            r["activity"], r["hazard_category"], r["equipment"], r["description_summary"]
        )
        for r in rows
    }


def _code_problems(where: str, case: IncidentCase | PhraseCase, seeds: RiskSeeds) -> list[str]:
    known = {
        "activity": {a.code for a in seeds.activities},
        "hazard": {h.code for h in seeds.hazards},
    }
    return [
        f"{where}: unknown {kind} '{code}'"
        for kind in KINDS
        for code in getattr(case, f"{kind}_codes")
        if code not in known[kind]
    ]


def _lines(path: Path) -> list[Any]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def load_incident_cases(
    path: Path = INCIDENT_CASES, seeds: RiskSeeds | None = None
) -> list[IncidentCase]:
    seeds = seeds or get_seeds()
    truth = _ground_truth()
    cases = [IncidentCase.model_validate(row) for row in _lines(path)]
    problems = []
    for case in cases:
        if case.incident_ref not in truth:
            problems.append(f"{case.incident_ref}: not in the ground truth")
        problems += _code_problems(case.incident_ref, case, seeds)
    if problems:
        raise ValueError("Invalid incident code cases:\n" + "\n".join(problems))
    return cases


def load_phrases(path: Path = PHRASES, seeds: RiskSeeds | None = None) -> list[PhraseCase]:
    seeds = seeds or get_seeds()
    cases = [PhraseCase.model_validate(row) for row in _lines(path)]
    problems = [p for i, c in enumerate(cases, 1) for p in _code_problems(f"phrase {i}", c, seeds)]
    if problems:
        raise ValueError("Invalid code phrases:\n" + "\n".join(problems))
    return cases


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def score(pairs: list[tuple[list[str], list[str]]]) -> dict[str, Any]:
    """(expected, found) per case -> counts per code and overall."""
    per_code: dict[str, dict[str, int]] = {}
    for expected, found in pairs:
        for code in set(expected) | set(found):
            counts = per_code.setdefault(code, {"tp": 0, "fp": 0, "fn": 0})
            counts[
                "tp" if code in expected and code in found else "fn" if code in expected else "fp"
            ] += 1
    tp = sum(c["tp"] for c in per_code.values())
    fp = sum(c["fp"] for c in per_code.values())
    fn = sum(c["fn"] for c in per_code.values())
    return {
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "exact": sum(set(e) == set(f) for e, f in pairs),
        "per_code": dict(sorted(per_code.items())),
    }


def _evaluate(
    coder: IncidentCoder, items: list[tuple[str, IncidentText, IncidentCase | PhraseCase]]
) -> dict[str, Any]:
    found = {key: coder.code(text) for key, text, _ in items}
    metrics = {
        kind: score(
            [
                (getattr(case, f"{kind}_codes"), getattr(found[key], f"{kind}_codes"))
                for key, _, case in items
            ]
        )
        for kind in KINDS
    }
    wrong = []
    for key, text, case in items:
        codes = found[key]
        diff: dict[str, Any] = {"id": key}
        for kind in KINDS:
            expected, got = (
                set(getattr(case, f"{kind}_codes")),
                set(getattr(codes, f"{kind}_codes")),
            )
            if expected != got:
                matcher = coder.activities if kind == "activity" else coder.hazards
                fields = (
                    (text.activity, text.equipment, text.summary)
                    if kind == "activity"
                    else (text.hazard_category, text.summary)
                )
                extra = sorted(got - expected)
                diff[kind] = {
                    "missed": sorted(expected - got),
                    "extra": extra,
                    # Which phrase gave each extra code: the evidence for tuning a synonym.
                    "extra_from": sorted(
                        {f"{c}: '{p}'" for c, p in matcher.hits(*fields) if c in extra}
                    ),
                }
        if len(diff) > 1:
            wrong.append(diff)
    return {"cases": len(items), **metrics, "wrong": wrong}


def run_codes_eval(*, publish: bool, write: bool = True) -> dict[str, Any]:
    started = time.perf_counter()
    seeds = get_seeds()
    coder = IncidentCoder.from_seeds(seeds)
    truth = _ground_truth()
    incidents = load_incident_cases(seeds=seeds)
    phrases = load_phrases(seeds=seeds)
    report: dict[str, Any] = {
        "kind": "codes",
        "name": "seeds",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": {
            "knowledge": "YAML seeds (backend/app/risk/seed/)",
            "fields": {
                "activity": ["activity", "equipment", "summary"],
                "hazard": ["hazard_category", "summary"],
            },
        },
        "incidents": _evaluate(
            coder, [(c.incident_ref, truth[c.incident_ref], c) for c in incidents]
        ),
        "phrases": _evaluate(
            coder,
            [
                (f"phrase {i}", IncidentText(None, None, None, c.text), c)
                for i, c in enumerate(phrases, 1)
            ],
        ),
        "wall_time_s": 0.0,
        "notes": "Same author wrote synonyms and expectations; phrases are held out (ADR-053).",
    }
    report["wall_time_s"] = round(time.perf_counter() - started, 3)
    if write:
        write_report(report, publish)
    return report
