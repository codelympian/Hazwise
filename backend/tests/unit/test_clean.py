"""Table-of-contents and figure-list lines are layout, not content (real-document brief, item 3).

In a real 22-page report, 11 of 34 chunks held contents lines such as
"Figure 1: <site> Location ........ 3". Their exact names out-scored the summary on keyword
search. The shapes below are the ones the PDF extractor produced from three real reports:
one entry per block, many entries joined into one block, and roman-numeral page numbers.
"""

import time

from app.ingestion.clean import clean_blocks
from app.ingestion.extractors.pdf import extract_pdf
from app.ingestion.types import Block
from tests.factories import make_pdf

DOTS = "." * 60
BODY = [
    Block("heading", "1 Summary", page=3, level=1),
    Block("paragraph", "The pump seal failed during the night shift and oil reached the drain.", 3),
]


def texts(blocks: list[Block]) -> list[str]:
    return [b.text for b in clean_blocks(blocks, page_count=None)]


def test_a_contents_page_and_a_figure_list_leave_only_the_body() -> None:
    blocks = [
        Block("heading", "TABLE OF CONTENTS", page=1, level=1),
        Block("paragraph", f"Executive Summary {DOTS} 1", page=1),
        Block("paragraph", f"1.2 Pump House Layout{DOTS}16 1.2.1 Seal Design {DOTS} 17", page=1),
        Block("paragraph", "i", page=1),
        Block("heading", "List of Figures", page=2, level=2),
        Block(
            "paragraph",
            f"Figure 1: Ashby Depot Location {DOTS} 3 Figure 2:View of the pump {DOTS} 4",
            page=2,
        ),
        Block("paragraph", "ii", page=2),
        *BODY,
    ]
    assert texts(blocks) == [b.text for b in BODY]


def test_a_joined_figure_list_whose_last_entry_wraps_into_the_next_block_is_removed() -> None:
    blocks = [
        Block("heading", "LIST OF FIGURES", page=2, level=1),
        Block(
            "paragraph",
            f"Figure 1: Depot Location {DOTS} 3 Figure 2: Pump Seal {DOTS} 4 Figure 3: Wall"
            " Thickness (Left) and",
            page=2,
        ),
        Block("paragraph", f"Thickness (Right) {DOTS} 5", page=2),
        *BODY,
    ]
    assert texts(blocks) == [b.text for b in BODY]


def test_entries_without_leaders_are_dropped_only_right_after_a_contents_heading() -> None:
    entry = Block("paragraph", "Executive Summary 1", page=1)
    after_heading = [Block("heading", "Contents", page=1, level=1), entry, *BODY]
    assert texts(after_heading) == [b.text for b in BODY]
    elsewhere = [*BODY, Block("paragraph", "Executive Summary 1", page=4)]
    assert texts(elsewhere) == [*(b.text for b in BODY), "Executive Summary 1"]


def test_the_contents_zone_ends_at_the_first_block_that_is_not_an_entry() -> None:
    blocks = [
        Block("heading", "Contents", page=1, level=1),
        Block("paragraph", "Executive Summary 1", page=1),
        Block("paragraph", "This report covers the seal failure at the pump house.", page=1),
        Block("paragraph", "Shift handover 2", page=1),
    ]
    assert texts(blocks) == [
        "This report covers the seal failure at the pump house.",
        "Shift handover 2",
    ]


def test_a_contents_heading_over_real_content_is_kept() -> None:
    blocks = [
        Block("heading", "Contents", page=1, level=2),
        Block("paragraph", "The first-aid kit holds bandages, gloves and eye wash.", page=1),
    ]
    assert texts(blocks) == [b.text for b in blocks]


def test_ellipses_and_leaders_inside_real_sentences_are_kept() -> None:
    kept = [
        "The standard says the employer shall act.... The order of precedence applies.",
        "Failure to learn shows when crews repeat mistakes... [T]his is a warning sign.",
        f"Signed {DOTS} 3 times by the supervisor before the permit was issued.",
        f"{'The crew isolated the pump and tested for gas. ' * 6}See {DOTS} 12",
    ]
    assert texts([Block("paragraph", t, page=5) for t in kept]) == kept


def test_lone_roman_numeral_page_numbers_go_but_words_made_of_those_letters_stay() -> None:
    blocks = [Block("paragraph", t, page=2) for t in ("iv", "xiv", "civil", "mix")]
    assert texts(blocks) == ["civil", "mix"]


def test_a_long_run_of_dots_is_checked_in_linear_time() -> None:
    # Fill-in lines on forms are long dot runs. A pattern that backtracks took 18 s on
    # 5,000 dots; uploads are untrusted, so this must stay linear.
    blocks = [
        Block("paragraph", f"Name {'.' * 200_000} signed", page=1),
        Block("paragraph", f"Date {'. ' * 100_000}", page=1),
    ]
    started = time.perf_counter()
    assert len(texts(blocks)) == 2
    assert time.perf_counter() - started < 1.0


def test_contents_lines_extracted_from_a_pdf_are_removed() -> None:
    data = make_pdf(
        [
            [
                ("Contents", 14, True),
                (f"Background {DOTS} 2", 10, False),
                (f"Findings {DOTS} 3", 10, False),
            ],
            [("Background", 14, True), ("The seal failed after the night shift began.", 10, False)],
        ]
    )
    doc = extract_pdf(data)
    assert [b.text for b in clean_blocks(doc.blocks, doc.page_count)] == [
        "Background",
        "The seal failed after the night shift began.",
    ]
