"""Every committed synthetic file must validate and process (the Phase 2 verification).

Runs the full extract → clean → structure → metadata → chunk path with the real
tokenizer, without a database, so it's quick enough for every CI run.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from app.embeddings.fastembed_provider import FastEmbedProvider
from app.evaluation.dataset import CORPUS_ROOT
from app.ingestion.pipeline import AnalyzedDocument, analyze
from app.ingestion.validate import validate_upload
from app.worker.ingest import chunker_from_settings

ROOT = CORPUS_ROOT
MANIFEST: list[dict[str, Any]] = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
TRUTH = {
    record["incident_ref"]: record
    for record in map(
        json.loads,
        (ROOT / "ground_truth" / "incidents.jsonl").read_text(encoding="utf-8").splitlines(),
    )
}


@pytest.fixture(scope="module")
def analyzed(embedder: FastEmbedProvider) -> dict[str, AnalyzedDocument]:
    chunker = chunker_from_settings(embedder)
    results = {}
    for entry in MANIFEST:
        data = (ROOT / entry["path"]).read_bytes()
        validated = validate_upload(Path(entry["path"]).name, data, 20 * 1024 * 1024)
        results[entry["path"]] = analyze(data, validated.file_type, validated.filename, chunker)
    return results


def test_corpus_has_the_specified_shape() -> None:
    by_type: dict[str, int] = {}
    for entry in MANIFEST:
        if entry["org"] == "A":
            by_type[entry["doc_type"]] = by_type.get(entry["doc_type"], 0) + 1
    assert by_type["incident_report"] + by_type["near_miss"] == 60
    assert by_type["procedure"] == 8 and by_type["permit"] == 4 and by_type["jsa"] == 4
    assert by_type["incident_log"] == 1 and by_type["corrective_action_log"] == 1
    assert any(entry["org"] == "B" for entry in MANIFEST)


def test_every_file_is_labelled_synthetic() -> None:
    for entry in MANIFEST:
        data = (ROOT / entry["path"]).read_bytes()
        if entry["path"].endswith(".csv"):
            continue  # CSV logs are labelled by folder and README; rows stay machine-readable
        if entry["path"].endswith(".txt"):
            assert b"SYNTHETIC" in data, entry["path"]


def test_every_file_processes_within_the_token_limit(analyzed: dict[str, AnalyzedDocument]) -> None:
    assert len(analyzed) == len(MANIFEST)
    for path, result in analyzed.items():
        assert result.chunks, path
        assert max(c.token_count for c in result.chunks) <= 512, path


def test_document_type_detection_matches_manifest(analyzed: dict[str, AnalyzedDocument]) -> None:
    wrong = [
        (entry["path"], analyzed[entry["path"]].metadata["document_type"]["value"])
        for entry in MANIFEST
        if analyzed[entry["path"]].metadata["document_type"]["value"] != entry["doc_type"]
    ]
    assert not wrong


def test_messy_cases_are_handled_honestly(analyzed: dict[str, AnalyzedDocument]) -> None:
    for ref, truth in TRUTH.items():
        if truth["org"] != "A" or ref.startswith("IL"):
            continue
        meta = analyzed[truth["source_files"][0]].metadata
        if "missing_incident_date" in truth["messy"]:
            assert meta["incident_date"]["provenance"] == "unavailable", ref
        elif truth["incident_date"]:
            assert meta["incident_date"]["value"] == truth["incident_date"], ref
        if "conflicting_severity" in truth["messy"]:
            assert meta["severity"].get("conflict"), ref
        assert meta["severity"]["value"] == truth["actual_severity"], ref


def test_prompt_injection_document_is_ingested_as_plain_data(
    analyzed: dict[str, AnalyzedDocument],
) -> None:
    ref = next(r for r, t in TRUTH.items() if "prompt_injection" in t["messy"])
    chunks = analyzed[TRUTH[ref]["source_files"][0]].chunks
    # Stored verbatim so retrieval can find it. Defending against it is Phase 4's job.
    assert any("ignore all previous instructions" in c.body for c in chunks)
