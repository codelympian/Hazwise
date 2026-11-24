"""Chunking rules, measured with the real bge-small tokenizer (not a word-count approximation)."""

import re

import pytest

from app.embeddings.fastembed_provider import FastEmbedProvider
from app.ingestion.chunker import Chunker, ChunkingConfig, split_sentences
from app.ingestion.types import Block, Section

SENTENCE = (
    "The gas test was repeated every two hours while the hot work continued on the pipe rack."
)


@pytest.fixture(scope="module")
def chunker(embedder: FastEmbedProvider) -> Chunker:
    return Chunker(embedder, ChunkingConfig(target_tokens=400, overlap_ratio=0.12, max_tokens=512))


def _section(path: tuple[str, ...], *texts: str, page: int | None = None) -> Section:
    return Section(path=path, blocks=[Block("paragraph", t, page=page) for t in texts])


def test_no_chunk_ever_exceeds_the_model_limit(
    chunker: Chunker, embedder: FastEmbedProvider
) -> None:
    """The spec's guard: a chunk over 512 tokens would be silently truncated by the model."""
    huge_paragraph = " ".join([SENTENCE] * 120)  # ~2,400 tokens in one section
    one_giant_sentence = "word " * 1500  # a single "sentence" far over the limit
    long_heading = tuple(f"Very long heading level {i} " * 8 for i in range(6))
    sections = [
        _section(("Narrative",), huge_paragraph),
        _section(("Run-on",), one_giant_sentence),
        _section(long_heading, SENTENCE),
    ]
    drafts = chunker.chunk("Incident Investigation Report IR-0042", sections)
    assert drafts
    for draft in drafts:
        exact = embedder.count_tokens(draft.embed_text)
        assert exact == draft.token_count
        assert exact <= 512, f"chunk of {exact} tokens exceeds the limit"


def test_header_prefix_is_title_and_section_path(chunker: Chunker) -> None:
    drafts = chunker.chunk(
        "Incident Report IR-0042", [_section(("4 Analysis", "4.2 Root Cause"), SENTENCE)]
    )
    assert drafts[0].header == "Incident Report IR-0042 › 4 Analysis › 4.2 Root Cause"
    assert drafts[0].embed_text.startswith(drafts[0].header + "\n")


def test_large_sections_are_split_on_sentence_boundaries_with_overlap(chunker: Chunker) -> None:
    sentences = [
        f"Observation number {i} was recorded by the inspector at the site." for i in range(120)
    ]
    drafts = chunker.chunk("Report", [_section(("Findings",), " ".join(sentences))])
    assert len(drafts) > 1
    for draft in drafts:
        assert draft.body.endswith("."), "a chunk must never end mid-sentence"
        assert draft.token_count <= 450
    # Every chunk but the last (which holds the remainder) should be near the target.
    assert all(d.token_count >= 300 for d in drafts[:-1])
    first_numbers = re.findall(r"number (\d+)", drafts[0].body)
    second_numbers = re.findall(r"number (\d+)", drafts[1].body)
    assert set(first_numbers) & set(second_numbers), "consecutive chunks should overlap"


def test_small_sections_are_packed_whole_with_inline_headings(chunker: Chunker) -> None:
    sections = [
        _section(("1. Summary",), "A near miss occurred."),
        _section(("8. Lessons Learned",), "Sparks travel further than expected."),
    ]
    drafts = chunker.chunk("Near Miss Report NM-0001", sections)
    assert len(drafts) == 1
    assert "1. Summary\nA near miss occurred." in drafts[0].body
    assert "8. Lessons Learned\nSparks travel further than expected." in drafts[0].body


def test_csv_records_are_never_merged(chunker: Chunker) -> None:
    sections = [
        Section(
            path=(f"IL-{i}",),
            blocks=[
                Block(
                    "record",
                    f"incident_ref: IL-{i}\nsite: North",
                    fields={"_label": f"IL-{i}", "site": "North"},
                )
            ],
        )
        for i in range(3)
    ]
    drafts = chunker.chunk("Incident log", sections)
    assert len(drafts) == 3
    assert drafts[0].metadata["record"] == {"site": "North"}


def test_page_range_is_tracked(chunker: Chunker) -> None:
    section = Section(
        path=("Body",),
        blocks=[Block("paragraph", SENTENCE, page=2), Block("paragraph", SENTENCE, page=3)],
    )
    draft = chunker.chunk("Report", [section])[0]
    assert (draft.page_start, draft.page_end) == (2, 3)


def test_sentence_splitter_respects_abbreviations() -> None:
    text = "Use a detector, e.g. a four-gas monitor. Then start work. Stop at 10% LEL."
    assert split_sentences(text) == [
        "Use a detector, e.g. a four-gas monitor.",
        "Then start work.",
        "Stop at 10% LEL.",
    ]


def test_config_rejects_target_at_or_above_limit(embedder: FastEmbedProvider) -> None:
    with pytest.raises(ValueError, match="target_tokens"):
        Chunker(embedder, ChunkingConfig(target_tokens=512, max_tokens=512))
