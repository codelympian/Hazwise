"""Incident activity and hazard codes by synonym matching (ADR-051)."""

import copy

import pytest

from app.risk.codes import CodeMatcher, IncidentCoder, IncidentText
from app.risk.seeds import SeedError, get_seeds, parse_seeds
from app.risk.text import normalise
from tests.unit.test_risk_seeds import _valid


def matcher(*entries: tuple[str, str, list[str]]) -> CodeMatcher:
    return CodeMatcher(entries)


@pytest.fixture(scope="module")
def coder() -> IncidentCoder:
    return IncidentCoder.from_seeds(get_seeds())


def text(
    activity: str | None = None,
    hazard: str | None = None,
    equipment: str | None = None,
    summary: str | None = None,
) -> IncidentText:
    return IncidentText(activity, hazard, equipment, summary)


# ------------------------------------------------------------------ matching


def test_normalise_ignores_case_punctuation_and_spacing() -> None:
    assert normalise("  Confined-space   ENTRY (LOTO)! ") == "confined space entry loto"
    assert normalise("H2S at 12% LEL") == "h2s at 12 lel"


def test_phrases_match_whole_words_only() -> None:
    m = matcher(("fire", "Fire", []), ("lifting", "Lifting", ["crane"]))
    assert m.codes("Fireproofing on the cranes was uplifting") == []
    assert m.codes("A small FIRE near the crane.") == ["fire", "lifting"]


def test_a_longer_phrase_wins_over_one_inside_it() -> None:
    m = matcher(
        ("chemical_exposure", "Chemical exposure", ["chemical burn"]), ("burns", "Burns", ["burn"])
    )
    assert m.codes("Minor chemical burn to the forearm") == ["chemical_exposure"]
    # Separate occurrences still count.
    assert m.codes("A chemical burn, then a burn from steam") == ["burns", "chemical_exposure"]


def test_hits_name_the_phrase_that_matched() -> None:
    m = matcher(("toxic_gas", "Toxic gas", ["H2S"]))
    assert m.hits("H2S was released") == [("toxic_gas", "h2s")]


def test_codes_are_sorted_and_unique() -> None:
    m = matcher(("hot_work", "Hot work", ["welding", "grinding"]))
    assert m.codes("welding", "grinding and welding") == ["hot_work"]


# ------------------------------------------------------------------ incident fields


def test_activity_codes_come_from_activity_equipment_and_summary(coder: IncidentCoder) -> None:
    codes = coder.code(
        text(activity="Process operations", equipment="Fuel bowser", summary="Welding nearby.")
    )
    assert codes.activity_codes == ["fuel_transfer", "hot_work"]
    assert codes.hazard_codes == []


def test_hazard_codes_come_from_hazard_category_and_summary(coder: IncidentCoder) -> None:
    codes = coder.code(text(hazard="Toxic gas release", summary="Then a small fire started."))
    assert codes.hazard_codes == ["fire", "toxic_gas"]
    assert codes.activity_codes == []


def test_equipment_names_give_no_hazard(coder: IncidentCoder) -> None:
    assert coder.code(text(equipment="Electrical cabinet EC-14")).hazard_codes == []


# ------------------------------------------------------------------ the shipped synonyms
# Each case is a mistake the first synonyms made on the incident corpus.


@pytest.mark.parametrize(
    ("summary", "wrong_code"),
    [
        ("Hose disconnected in the Solvent Recovery Plant.", "chemical_handling"),
        ("A flange broke in the Acid Storage Bund.", "chemical_exposure"),
        ("A missing handrail on the top lift of the walkway.", "lifting"),
        ("A painter working from the scaffold stepped back.", "scaffolding"),
        ("A two-person maintenance crew started grinding.", "mechanical_maintenance"),
        ("The sling slipped on the load.", "slips_trips"),
        ("A technician's screwdriver slipped.", "slips_trips"),
    ],
)
def test_area_and_place_names_are_not_codes(
    coder: IncidentCoder, summary: str, wrong_code: str
) -> None:
    codes = coder.code(text(summary=summary))
    assert wrong_code not in codes.activity_codes + codes.hazard_codes


def test_fire_and_explosion_means_both(coder: IncidentCoder) -> None:
    assert coder.code(text(hazard="Fire and explosion")).hazard_codes == [
        "fire",
        "flammable_atmosphere",
    ]


def test_hazardous_atmosphere_alone_is_too_vague_for_a_code(coder: IncidentCoder) -> None:
    # Toxic, oxygen-deficient or flammable: the description has to say which.
    assert coder.code(text(hazard="Hazardous atmosphere")).hazard_codes == []
    assert coder.code(
        text(hazard="Hazardous atmosphere", summary="H2S rose to 14 ppm.")
    ).hazard_codes == ["toxic_gas"]


# ------------------------------------------------------------------ seed check


def test_a_phrase_in_two_codes_of_one_kind_is_rejected() -> None:
    raw = copy.deepcopy(_valid())
    raw["hazards"][0]["synonyms"] = ["Ignition"]
    raw["hazards"][1]["synonyms"] = ["ignition"]  # the same once normalised
    with pytest.raises(SeedError, match="hazard phrase 'ignition' belongs to fire and"):
        parse_seeds(raw)
