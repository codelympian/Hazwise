"""Footnotes don't split sentences (real-document brief, item 4; owner chose to keep them).

In a real 148-page report, a page's footnotes were spliced into the middle of a sentence
that continued on the next page, and superscript markers stuck to words ("2024.d").
Footnotes are small text at the foot of the page that starts with a marker; they move
to the end of their section, labelled, and the sentence is joined across the page.
"""

import pymupdf

from app.ingestion.clean import clean_blocks
from app.ingestion.extractors.pdf import extract_pdf

Segment = tuple[str, float, bool]  # text, font size, raised (superscript)
Line = tuple[float, list[Segment]]  # y from the top of an A4 page (842 pt), segments


def make_pdf(pages: list[list[Line]]) -> bytes:
    pdf = pymupdf.open()
    for lines in pages:
        page = pdf.new_page()
        for y, segments in lines:
            x = 72.0
            for text, size, raised in segments:
                page.insert_text((x, y - 4 if raised else y), text, fontsize=size)
                x += pymupdf.get_text_length(text, fontsize=size)
    data = bytes(pdf.tobytes())
    pdf.close()
    return data


def body(text: str, y: float) -> Line:
    return y, [(text, 11, False)]


def blocks(pages: list[list[Line]]) -> list[str]:
    doc = extract_pdf(make_pdf(pages))
    return [b.text for b in clean_blocks(doc.blocks, doc.page_count)]


FILLER = [
    body("The warehouse held pool chemicals in sacks stacked three high on pallets.", 120),
    body("Two employees were on site that weekend to watch for leaks and fires.", 150),
]
NOTES: list[Line] = [
    (700, [("a The fire watch is a person assigned to look out for fire.", 9, False)]),
    (715, [("bWind data came from the airport station, which lies", 9, False)]),
    (730, [("about ten kilometres from the site.", 9, False)]),
    (812, [("1", 11, False)]),  # page number in the bottom margin
]


def test_footnotes_move_to_the_end_of_the_section_and_the_sentence_is_joined() -> None:
    page_1: list[Line] = [
        (80, [("2 Incident Description", 16, False)]),
        *FILLER,
        body("At five the attendant reported hearing a popping sound as", 300),
        *NOTES,
    ]
    page_2: list[Line] = [
        body("they stepped out of the breakroom to begin the round.", 80),
        (140, [("3 Emergency Response", 16, False)]),
        body("The crew evacuated upwind and called the fire service.", 180),
    ]
    out = blocks([page_1, page_2])
    joined = (
        "At five the attendant reported hearing a popping sound as "
        "they stepped out of the breakroom to begin the round."
    )
    assert joined in out
    note_a = "Footnote a: The fire watch is a person assigned to look out for fire."
    note_b = (
        "Footnote b: Wind data came from the airport station, which lies "
        "about ten kilometres from the site."
    )
    assert out.index(joined) < out.index(note_a) < out.index(note_b)
    assert out.index(note_b) < out.index("3 Emergency Response")
    assert not any("fire watch" in t for t in out if not t.startswith("Footnote"))


def test_footnotes_at_the_end_of_the_document_are_kept() -> None:
    page: list[Line] = [
        (80, [("1 Summary", 16, False)]),
        *FILLER,
        body("The fire service arrived within twenty minutes of the first call.", 180),
        *NOTES,
    ]
    out = blocks([page])
    assert out[-2:] == [
        "Footnote a: The fire watch is a person assigned to look out for fire.",
        "Footnote b: Wind data came from the airport station, which lies "
        "about ten kilometres from the site.",
    ]


def test_a_wrapped_footnote_line_starting_with_a_year_or_an_article_continues_the_note() -> None:
    page: list[Line] = [
        *FILLER,
        body("The fire service arrived within twenty minutes of the first call.", 180),
        (700, [("a The code is the same in editions 2013, 2016,", 9, False)]),
        (715, [("2019, 2022, and 2025.", 9, False)]),
        (730, [("b A fire watch is the assignment of", 9, False)]),
        (745, [("a person to watch for fire.", 9, False)]),
    ]
    assert blocks([page])[-2:] == [
        "Footnote a: The code is the same in editions 2013, 2016, 2019, 2022, and 2025.",
        "Footnote b: A fire watch is the assignment of a person to watch for fire.",
    ]


def test_a_footnote_line_with_a_body_size_formula_in_it_is_still_a_footnote() -> None:
    page: list[Line] = [
        *FILLER,
        body("The fire service arrived within twenty minutes of the first call.", 180),
        (700, [("a The sacks were stored on wooden pallets.", 9, False)]),
        (
            715,
            [
                ("b Nitrogen trichloride (", 9, False),
                ("NCl3", 11, False),
                (") is explosive.", 9, False),
            ],
        ),
        (730, [("c Water reacts with the product.", 9, False)]),
    ]
    assert blocks([page])[-3:] == [
        "Footnote a: The sacks were stored on wooden pallets.",
        "Footnote b: Nitrogen trichloride (NCl3) is explosive.",
        "Footnote c: Water reacts with the product.",
    ]


def test_superscript_letter_markers_are_removed_but_units_and_ordinals_stay() -> None:
    page: list[Line] = [
        *FILLER,
        (
            200,
            [("The rain ended in 2024.", 11, False), ("d", 7, True), (" Work went on.", 11, False)],
        ),
        (230, [("Management was told by phone.", 11, False), ("a,b", 7, True)]),
        (260, [("The tank held 500 m", 11, False), ("3", 7, True), (" of water.", 11, False)]),
        (290, [("It happened on September 21", 11, False), ("st", 7, True), (".", 11, False)]),
    ]
    out = blocks([page])
    assert "The rain ended in 2024. Work went on." in out
    assert "Management was told by phone." in out
    assert "The tank held 500 m3 of water." in out
    assert "It happened on September 21st." in out


def test_a_removed_marker_leaves_the_space_it_held() -> None:
    page: list[Line] = [
        *FILLER,
        (
            200,
            [
                ("The sacks left the bunker", 11, False),
                (" a", 7, True),
                ("before noon.", 11, False),
            ],
        ),
    ]
    assert "The sacks left the bunker before noon." in blocks([page])


def test_a_number_hyphenated_across_a_page_keeps_its_hyphen() -> None:
    page_1: list[Line] = [*FILLER, body("The leak came from the blowout of a 2-", 300)]
    page_2: list[Line] = [body("inch coupling on the riser.", 80)]
    assert "The leak came from the blowout of a 2-inch coupling on the riser." in blocks(
        [page_1, page_2]
    )


def test_a_page_number_above_the_margin_is_not_joined_into_the_next_page() -> None:
    page_1: list[Line] = [
        *FILLER,
        body("The scaffold was built around the blowout", 300),
        body("5", 760),
    ]
    page_2: list[Line] = [body("preventer before the storm arrived.", 80)]
    out = blocks([page_1, page_2])
    assert "The scaffold was built around the blowout preventer before the storm arrived." in out
    assert not any(t.startswith("5") for t in out)


def test_a_running_header_neither_splits_a_sentence_nor_becomes_a_section() -> None:
    header: Line = (30, [("Incident Reports", 14, False)])  # in the top margin of every page
    page_1: list[Line] = [header, *FILLER, body("The operator opened the valve on the", 300)]
    page_2: list[Line] = [header, body("wrong line and the gas escaped.", 80)]
    doc = extract_pdf(make_pdf([page_1, page_2]))
    cleaned = clean_blocks(doc.blocks, doc.page_count)
    assert "The operator opened the valve on the wrong line and the gas escaped." in [
        b.text for b in cleaned
    ]
    assert not any(b.kind == "heading" and b.text == "Incident Reports" for b in cleaned)


def test_a_cover_title_in_the_top_margin_stays_a_heading() -> None:
    cover: list[Line] = [(40, [("Chemical Release at the Ashby Depot", 16, False)]), *FILLER]
    doc = extract_pdf(make_pdf([cover, [body("The second page starts here.", 80)]]))
    first = clean_blocks(doc.blocks, doc.page_count)[0]
    assert (first.kind, first.text) == ("heading", "Chemical Release at the Ashby Depot")


def test_a_small_caption_at_the_foot_of_a_page_is_not_a_footnote() -> None:
    caption = "Figure 2. Layout of the tank farm, looking north."
    page_1: list[Line] = [*FILLER, (700, [(caption, 9, False)])]
    page_2: list[Line] = [body("The next section starts here with the site layout.", 80)]
    out = blocks([page_1, page_2])
    assert caption in out
    assert not any(t.startswith("Footnote") for t in out)


def test_a_finished_sentence_or_a_capital_letter_ends_the_paragraph_at_a_page_break() -> None:
    page_1: list[Line] = [*FILLER, body("The permit was signed at noon.", 300)]
    page_2: list[Line] = [body("then the crew began work on the pump.", 80)]
    assert blocks([page_1, page_2])[-2:] == [
        "The permit was signed at noon.",
        "then the crew began work on the pump.",
    ]
    page_1 = [*FILLER, body("The list of attendees", 300)]
    page_2 = [body("Operations Manager and Shift Supervisor.", 80)]
    assert blocks([page_1, page_2])[-2:] == [
        "The list of attendees",
        "Operations Manager and Shift Supervisor.",
    ]
