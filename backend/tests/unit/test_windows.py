"""Short windows inside a chunk (ADR-093)."""

from app.ingestion.windows import MAX_WINDOW_CHARS, chunk_windows


def test_a_long_body_becomes_sentence_aligned_windows_that_lose_nothing() -> None:
    sentences = [
        f"Finding number {i} says that valve {i} was left open overnight." for i in range(40)
    ]
    windows = chunk_windows("report.pdf", "Report › 2 Findings", " ".join(sentences))
    assert len(windows) > 3
    for sentence in sentences:  # every sentence is whole in at least one window
        assert any(sentence in w for w in windows), sentence


def test_a_fact_is_separated_from_the_text_around_it() -> None:
    filler = "The crew carried on with the planned rig-up work and nothing unusual was noted. " * 6
    body = f"{filler}At this time, wind speeds were 13 to 21 mph. {filler}"
    holding = [w for w in chunk_windows("r.pdf", "R", body) if "13 to 21 mph" in w]
    assert holding and all(len(w) < len(body) / 2 for w in holding)


def test_windows_name_the_file_and_the_last_section() -> None:
    [window] = chunk_windows("bio-lab-conyers.pdf", "Report › 2 Events › 2.2 Release", "Smoke.")
    assert window == "bio lab conyers › 2.2 Release\nSmoke."


def test_text_without_sentence_ends_is_still_split() -> None:
    body = "tag reading " * 400
    windows = chunk_windows("log.csv", "Log", body)
    assert len(windows) > 1
    assert all(len(w) <= MAX_WINDOW_CHARS + 200 for w in windows)
    assert sum(w.count("reading") for w in windows) >= 400


def test_an_unbroken_string_is_split_too() -> None:
    windows = chunk_windows("x.txt", "X", "a" * 3000)
    assert all(len(w) <= MAX_WINDOW_CHARS + 200 for w in windows)
    assert sum(w.split("\n", 1)[1].count("a") for w in windows) == 3000


def test_a_short_body_is_one_window() -> None:
    assert len(chunk_windows("a.txt", "A", "One line.")) == 1
