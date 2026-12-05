"""Eval harness: metric maths, and integrity of the retrieval dataset against the real corpus."""

import json
from pathlib import Path

import pytest

from app.embeddings.fastembed_provider import FastEmbedProvider
from app.evaluation.dataset import CORPUS_ROOT, GoldRef, load_cases
from app.evaluation.metrics import QueryOutcome, hit_at_k, recall_at_k, reciprocal_rank, summarize
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.pipeline import analyze
from app.ingestion.validate import validate_upload


def test_metric_formulas() -> None:
    flags = [False, True, False, True]
    assert recall_at_k(flags, n_gold=2, k=2) == 0.5
    assert recall_at_k(flags, n_gold=2, k=4) == 1.0
    assert hit_at_k(flags, k=1) == 0.0
    assert hit_at_k(flags, k=2) == 1.0
    assert reciprocal_rank(flags, k=10) == 0.5
    assert reciprocal_rank([False, False], k=10) == 0.0


def test_recall_is_undefined_without_gold() -> None:
    with pytest.raises(ValueError, match="undefined"):
        recall_at_k([True], n_gold=0, k=5)


def test_summary_ignores_unanswerable_questions() -> None:
    outcomes = [
        QueryOutcome("a", ("x",), [True], n_gold=1, latency_ms=1),
        QueryOutcome("b", ("x",), [False, True], n_gold=1, latency_ms=1),
        QueryOutcome("u", ("unanswerable",), [False], n_gold=0, latency_ms=1),
    ]
    summary = summarize(outcomes, ks=(1,))
    assert summary["n"] == 2
    assert summary["hit@1"] == 0.5
    assert summary["mrr@10"] == 0.75


def test_gold_matching_is_by_file_and_normalized_anchor_text() -> None:
    ref = GoldRef("sp-01.pdf", ("alarm set at  10% LEL",))
    assert ref.matches(
        "sp-01.pdf", "Continuous monitoring with an ALARM set at 10% lel is required."
    )
    assert not ref.matches("other.pdf", "alarm set at 10% LEL")
    assert not ref.matches("sp-01.pdf", "alarm set at 20% LEL")


def test_dataset_has_50_answerable_and_10_unanswerable_with_a_jargon_subset() -> None:
    cases = load_cases()
    assert sum(c.answerable for c in cases) == 50
    assert sum(not c.answerable for c in cases) == 10
    assert sum("jargon" in c.tags for c in cases) >= 10


@pytest.mark.parametrize("target", [400, 250])
def test_every_answerable_question_has_gold_chunks_in_the_corpus(
    embedder: FastEmbedProvider, target: int
) -> None:
    """Guards the dataset: an anchor typo, or a chunker change that splits an anchor
    across chunks, would make a question unanswerable and silently skew the numbers."""
    chunker = Chunker(
        embedder, ChunkingConfig(target_tokens=target, overlap_ratio=0.12, max_tokens=512)
    )
    manifest = json.loads((CORPUS_ROOT / "manifest.json").read_text(encoding="utf-8"))
    chunks = []
    for entry in manifest:
        if entry["org"] != "A":
            continue
        data = (CORPUS_ROOT / entry["path"]).read_bytes()
        validated = validate_upload(Path(entry["path"]).name, data, 20 * 1024 * 1024)
        chunks += [
            (validated.filename, d.embed_text)
            for d in analyze(data, validated.file_type, validated.filename, chunker).chunks
        ]
    missing = [
        c.id for c in load_cases() if c.answerable and not any(c.is_gold(f, t) for f, t in chunks)
    ]
    assert not missing, f"no gold chunk found for: {missing}"
