"""Deterministic normalisation of extracted values: sites (ADR-042), dates, types."""

import uuid
from datetime import date

import pytest

from app.incidents.normalize import (
    SiteNormaliser,
    SiteRef,
    incident_type_from_text,
    parse_date,
)

KBR, NGT, HCW = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
SITES = [
    SiteRef(KBR, "Kestrel Bay Refinery (fictional)", ("KBR",)),
    SiteRef(NGT, "Northmoor Gas Terminal (fictional)", ("NGT",)),
    SiteRef(HCW, "Halden Chemical Works (fictional)", ("HCW",)),
]


@pytest.fixture
def sites() -> SiteNormaliser:
    return SiteNormaliser(SITES)


@pytest.mark.parametrize(
    ("written", "site_id", "rule"),
    [
        ("Kestrel Bay Refinery (fictional)", KBR, "exact"),
        ("  kestrel bay refinery (FICTIONAL) ", KBR, "exact"),  # case and spacing
        ("NGT", NGT, "exact"),  # an alias on its own
        ("NGT Northmoor (fictional)", NGT, "alias"),
        ("KBR - Kestrel Bay (fictional)", KBR, "alias"),
        ("Halden Chem Works (fictional)", HCW, "distinctive_word"),
        ("Kestrel Bay Ref. (fictional)", KBR, "distinctive_word"),
        ("Northmoor Terminal (fictional)", NGT, "distinctive_word"),
    ],
)
def test_maps_written_site_to_canonical(
    sites: SiteNormaliser, written: str, site_id: uuid.UUID, rule: str
) -> None:
    match = sites.match(written)
    assert (match.site_id, match.rule) == (site_id, rule)
    assert match.name == next(s.name for s in SITES if s.id == site_id)


@pytest.mark.parametrize(
    "written",
    [
        "Ridgeway Polymer Plant (fictional)",  # another org's site: unknown here
        "Kestrel Northmoor depot",  # distinctive words from two sites: ambiguous
        "KBR / NGT shared pipeline",  # aliases of two sites: ambiguous
        "Gas Terminal",  # only generic words
    ],
)
def test_unknown_or_ambiguous_site_is_kept_as_written(sites: SiteNormaliser, written: str) -> None:
    match = sites.match(written)
    assert match.site_id is None
    assert match.rule is None
    assert match.name == written.strip()


def test_alias_must_be_a_whole_word(sites: SiteNormaliser) -> None:
    # "HCW" inside another token is not the alias.
    assert sites.match("XHCWY yard").site_id is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2024-08-19", date(2024, 8, 19)),
        ("19 August 2024", date(2024, 8, 19)),
        ("August 19, 2024", date(2024, 8, 19)),
        ("19 Aug 2024", date(2024, 8, 19)),
        (" 2024-08-19 ", date(2024, 8, 19)),
        ("", None),
        ("During the reporting period", None),
        ("2024-02-30", None),  # not a real day
    ],
)
def test_parse_date(text: str, expected: date | None) -> None:
    assert parse_date(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("injury incident", "injury"),
        ("near miss", "near_miss"),
        ("Near-miss", "near_miss"),
        ("property damage incident", "property_damage"),
        ("environmental release", "environmental"),
        ("fire", "fire"),
        ("gas release", "gas_release"),
        ("gas_release", "gas_release"),  # CSV logs use the stored value
        ("incident", "other"),
        ("banana", None),
    ],
)
def test_incident_type_from_text(text: str, expected: str | None) -> None:
    assert incident_type_from_text(text) == expected
