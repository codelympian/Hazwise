"""The risk knowledge seeds (spec §7.1–7.3): the shipped YAML, and the checks that
stop a broken seed from reaching the database."""

import copy
from typing import Any

import pytest

from app.risk.seeds import RiskSeeds, SeedError, load_seeds, parse_seeds


def _matrix() -> dict[str, Any]:
    return {
        "severity": [
            {"level": n, "label": f"S{n}", "people": "p", "environment": "e", "asset": "a"}
            for n in range(1, 6)
        ],
        "likelihood": [{"level": n, "label": f"L{n}", "description": "d"} for n in range(1, 6)],
        # The spec's bands. 17-19 can't be scored (no S x L gives them), so the gap is fine.
        "bands": [
            {"level": "Low", "min": 1, "max": 4},
            {"level": "Medium", "min": 5, "max": 9},
            {"level": "High", "min": 10, "max": 16},
            {"level": "Critical", "min": 20, "max": 25},
        ],
    }


def _valid() -> dict[str, Any]:
    return {
        "activities": [
            {
                "code": "hot_work",
                "name": "Hot work",
                "description": "Welding, cutting, grinding.",
                "synonyms": ["welding"],
                "hazards": [{"hazard": "fire", "rationale": "Sparks ignite combustibles."}],
            },
            {
                "code": "fuel_transfer",
                "name": "Fuel transfer",
                "description": "Moving fuel between containers.",
                "synonyms": [],
                "hazards": [{"hazard": "flammable_atmosphere", "rationale": "Vapour release."}],
            },
        ],
        "hazards": [
            {"code": "fire", "name": "Fire", "description": "d", "synonyms": []},
            {
                "code": "flammable_atmosphere",
                "name": "Flammable atmosphere",
                "description": "d",
                "synonyms": [],
            },
        ],
        "controls": [{"code": "gas_test_done", "name": "Gas test done", "description": "d"}],
        "rules": [
            {
                "id": "R-HW-FUEL-01",
                "name": "Hot work near fuel transfer",
                "when": {
                    "activities_all": ["hot_work"],
                    "activities_any": ["fuel_transfer"],
                    "conditions": {"same_zone": True, "time_overlap": True},
                },
                "hazard": "flammable_atmosphere",
                "base_severity": 5,
                "base_likelihood": 3,
                "rationale": "Sparks can ignite vapour.",
                "suggested_controls": ["Separate the activities"],
            },
            {
                "id": "R-HW-GAS-01",
                "name": "Hot work without a gas test",
                "when": {"activities_all": ["hot_work"], "controls_missing_any": ["gas_test_done"]},
                "hazard": "flammable_atmosphere",
                "base_severity": 5,
                "base_likelihood": 2,
                "rationale": "Vapour may be present unnoticed.",
                "suggested_controls": ["Test the atmosphere first"],
            },
        ],
        "matrix": _matrix(),
    }


def _broken(change: Any) -> str:
    raw = copy.deepcopy(_valid())
    change(raw)
    with pytest.raises(SeedError) as caught:
        parse_seeds(raw)
    return str(caught.value)


def test_a_valid_seed_parses() -> None:
    seeds = parse_seeds(_valid())
    assert [a.code for a in seeds.activities] == ["hot_work", "fuel_transfer"]
    assert seeds.rules[0].when.conditions.same_zone is True
    assert seeds.rules[1].when.controls_missing_any == ["gas_test_done"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda r: r["rules"][0]["when"]["activities_any"].append("crane_lift"),
            "R-HW-FUEL-01: unknown activity 'crane_lift'",
        ),
        (lambda r: r["rules"][0].update(hazard="smoke"), "R-HW-FUEL-01: unknown hazard 'smoke'"),
        (
            lambda r: r["rules"][1]["when"].update(controls_missing_any=["permit"]),
            "R-HW-GAS-01: unknown safeguard check 'permit'",
        ),
        (
            lambda r: r["activities"][0]["hazards"][0].update(hazard="sparks"),
            "hot_work: unknown hazard 'sparks'",
        ),
        (lambda r: r["rules"][1].update(id="R-HW-FUEL-01"), "duplicate rule id 'R-HW-FUEL-01'"),
        (
            lambda r: r["hazards"].append(dict(r["hazards"][0])),
            "duplicate hazard code 'fire'",
        ),
    ],
)
def test_references_must_exist_and_codes_be_unique(change: Any, message: str) -> None:
    assert message in _broken(change)


def test_scores_must_be_on_the_five_point_scale() -> None:
    assert "base_severity" in _broken(lambda r: r["rules"][0].update(base_severity=6))
    assert "base_likelihood" in _broken(lambda r: r["rules"][0].update(base_likelihood=0))


def test_zone_and_time_conditions_need_a_second_activity() -> None:
    # same_zone compares two activities; on a safeguard-only rule there's nothing to compare.
    def change(r: dict[str, Any]) -> None:
        r["rules"][1]["when"]["conditions"] = {"same_zone": True}

    assert "R-HW-GAS-01: same_zone and time_overlap need a second activity" in _broken(change)


def test_a_rule_needs_an_interaction_or_a_missing_safeguard() -> None:
    # "Hot work -> fire" on its own is a single-activity hazard: it belongs in the taxonomy.
    def change(r: dict[str, Any]) -> None:
        r["rules"][1]["when"] = {"activities_all": ["hot_work"]}

    assert "R-HW-GAS-01: needs a second activity or a missing safeguard" in _broken(change)


def test_a_partner_is_either_listed_activities_or_any_activity() -> None:
    def change(r: dict[str, Any]) -> None:
        r["rules"][0]["when"]["any_other_activity"] = True

    assert "R-HW-FUEL-01: use activities_any or any_other_activity" in _broken(change)


def test_unexpected_keys_are_rejected() -> None:
    # A typo like `same_zon` would otherwise silently drop a condition.
    def change(r: dict[str, Any]) -> None:
        r["rules"][0]["when"]["conditions"] = {"same_zon": True, "time_overlap": True}

    assert "same_zon" in _broken(change)


def test_matrix_levels_must_be_exactly_one_to_five() -> None:
    assert "severity levels must be 1 to 5" in _broken(lambda r: r["matrix"]["severity"].pop())


@pytest.mark.parametrize(
    ("bands", "message"),
    [
        (
            [("Low", 1, 5), ("Medium", 5, 9), ("High", 10, 16), ("Critical", 20, 25)],
            "score 5 is in more than one band",
        ),
        (
            [("Low", 1, 4), ("Medium", 6, 9), ("High", 10, 16), ("Critical", 20, 25)],
            "score 5 is in no band",
        ),
        (
            [("Low", 1, 4), ("Medium", 5, 9), ("High", 10, 16), ("Critical", 20, 24)],
            "score 25 is in no band",
        ),
        (
            [("Low", 1, 4), ("High", 5, 9), ("Medium", 10, 16), ("Critical", 20, 25)],
            "bands must run Low, Medium, High, Critical",
        ),
    ],
)
def test_every_possible_score_is_in_exactly_one_band(
    bands: list[tuple[str, int, int]], message: str
) -> None:
    def change(r: dict[str, Any]) -> None:
        r["matrix"]["bands"] = [{"level": n, "min": lo, "max": hi} for n, lo, hi in bands]

    assert message in _broken(change)


# ---------------------------------------------------------------- the shipped seeds


@pytest.fixture(scope="module")
def shipped() -> RiskSeeds:
    return load_seeds()


def test_shipped_seeds_have_the_spec_sizes(shipped: RiskSeeds) -> None:
    assert len(shipped.activities) >= 15
    assert len(shipped.hazards) >= 25
    assert len(shipped.rules) >= 20
    assert all(a.hazards for a in shipped.activities)  # each activity has its hazards


# Spec §7.2 "required rules": (anchor activity, partner activities or "any", safeguard).
REQUIRED = [
    ("hot_work", {"fuel_transfer", "chemical_transfer"}, None),
    ("confined_space_entry", None, "gas_test_done"),  # hazardous atmosphere
    ("confined_space_entry", {"chemical_transfer"}, None),  # nearby chemical release
    ("lifting", "any", None),  # personnel below
    ("electrical_work", None, "isolation_verified"),
    ("work_at_height", {"lifting"}, None),  # overhead lifting
    ("excavation", None, "utility_survey_done"),  # buried utilities
    ("pressure_testing", "any", None),  # personnel in the exclusion zone
    ("chemical_handling", None, "ventilation_in_place"),
]


@pytest.mark.parametrize(("anchor", "partner", "safeguard"), REQUIRED)
def test_every_rule_the_spec_requires_is_seeded(
    shipped: RiskSeeds, anchor: str, partner: set[str] | str | None, safeguard: str | None
) -> None:
    def covers(when: Any) -> bool:
        if anchor not in when.activities_all:
            return False
        if partner == "any" and not when.any_other_activity:
            return False
        if isinstance(partner, set) and not partner <= set(when.activities_any):
            return False
        if partner is not None and not when.conditions.same_zone:
            return False  # an interaction is about activities sharing a zone
        return safeguard is None or safeguard in when.controls_missing_any

    assert any(covers(rule.when) for rule in shipped.rules)
