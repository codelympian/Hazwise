"""The real-document eval labels (eval/real/, ADR-084).

CI has no copy of the real PDFs, so these tests check the labels themselves: they load,
the two case files agree, and every file they name is one the download script fetches.
"""

import importlib.util
import json

from app.evaluation.assistant import all_cases
from app.evaluation.dataset import REAL_LABELS, REPO_ROOT, load_cases
from app.evaluation.extraction import FACT_FIELDS, LIST_FIELDS, NARRATIVE_FIELDS, load_ground_truth


def _downloaded_files() -> set[str]:
    spec = importlib.util.spec_from_file_location(
        "download_real", REPO_ROOT / "scripts" / "download_real.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {report.file for report in module.REPORTS}


def _rows(name: str) -> list[dict[str, object]]:
    text = (REAL_LABELS / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_retrieval_cases_name_only_downloaded_files() -> None:
    files = _downloaded_files()
    cases = load_cases(REAL_LABELS / "retrieval_cases.jsonl")
    assert len(cases) == 28
    assert {ref.file for c in cases for ref in c.gold} <= files


def test_assistant_cases_match_the_retrieval_cases_plus_forbidden_phrases() -> None:
    # Apart from cases whose answer reaches the model only as a merged neighbour: the
    # retrieval eval scores the ranking before neighbours, so it can't score them (ADR-088).
    rows = _rows("assistant_cases.jsonl")
    extra = [r for r in rows if "neighbour_gold" in r["tags"]]  # type: ignore[operator]
    strip = [{k: v for k, v in r.items() if k != "forbidden"} for r in rows if r not in extra]
    assert strip == _rows("retrieval_cases.jsonl")
    assert [r["id"] for r in extra] == ["real-q01-fall"]
    cases = all_cases(cases_path=REAL_LABELS / "assistant_cases.jsonl")
    assert {c.kind for c in cases} == {"answerable", "unanswerable"}  # no injection cases
    assert next(c for c in cases if c.id == "real-q27").forbidden


def test_only_the_multi_incident_questions_are_known_limitations() -> None:
    # Q9 and Q14 need every Volume 4 incident at once: structured data, after item 11.
    cases = load_cases(REAL_LABELS / "retrieval_cases.jsonl")
    assert [c.id for c in cases if "known_limitation" in c.tags] == ["real-q09", "real-q14"]


def test_incident_truth_scores_only_labelled_extraction_fields() -> None:
    truth = load_ground_truth(REAL_LABELS / "incidents.jsonl")
    fields = {*FACT_FIELDS, *NARRATIVE_FIELDS, *LIST_FIELDS}
    assert truth and all(gt.scored and set(gt.scored) <= fields for gt in truth)
    assert {gt.report_file for gt in truth} <= _downloaded_files()
    assert not any(gt.in_csv for gt in truth)


def test_real_labels_hold_no_long_passages() -> None:
    # The brief allows short labelling phrases only: never text copied from the reports.
    for row in [*_rows("retrieval_cases.jsonl"), *_rows("assistant_cases.jsonl")]:
        for ref in row["gold"]:  # type: ignore[attr-defined]
            assert all(len(anchor) <= 80 for anchor in ref["contains"])


def test_volume_4_has_one_truth_row_per_incident() -> None:
    truth = load_ground_truth(REAL_LABELS / "incidents.jsonl")
    vol4 = [gt for gt in truth if gt.report_file == "csb-incident-reports-vol4.pdf"]
    assert sorted(gt.section for gt in vol4 if gt.section is not None) == list(range(1, 14))
    assert len({gt.ref for gt in truth}) == len(truth)
    assert all(gt.section is None for gt in truth if gt not in vol4)
