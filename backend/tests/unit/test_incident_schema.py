"""The extraction schema: what the model must return, and how it's validated."""

import json
from datetime import date
from typing import Any, get_args

import pytest

from app.db.models.incident import IncidentType
from app.incidents.schema import (
    LIST_FIELDS,
    SCALAR_FIELDS,
    IncidentTypeValue,
    InvalidExtractionError,
    finds_no_incident,
    llm_json_schema,
    parse_extraction,
)


def _payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {name: {"value": None, "quote": None} for name in SCALAR_FIELDS}
    data.update({name: [] for name in LIST_FIELDS})
    data["corrective_actions"] = []
    data.update(overrides)
    return data


def test_parses_a_valid_extraction() -> None:
    raw = _payload(
        incident_ref={"value": "IR-0030", "quote": "Report No: IR-0030"},
        incident_date={"value": "2024-11-29", "quote": "Date of Incident: 2024-11-29"},
        actual_severity={"value": 2, "quote": "Actual Severity: 2"},
        incident_type={"value": "property_damage", "quote": "property damage incident"},
        contributing_factors=[{"value": "Deferred maintenance", "quote": "- Deferred maintenance"}],
        corrective_actions=[
            {
                "description": "Add lagging to the checklist",
                "owner": "Mechanical Engineer",
                "due_date": "2025-01-13",
                "quote": "Action: Add lagging to the checklist",
            }
        ],
    )
    result = parse_extraction(json.dumps(raw))
    assert result.incident_ref.value == "IR-0030"
    assert result.incident_date.value == date(2024, 11, 29)
    assert result.actual_severity.value == 2
    assert result.contributing_factors[0].value == "Deferred maintenance"
    assert result.corrective_actions[0].due_date == date(2025, 1, 13)


@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"actual_severity": {"value": 7, "quote": "Actual Severity: 7"}}, "actual_severity"),
        ({"potential_severity": {"value": "4", "quote": "x"}}, "potential_severity"),  # a string
        ({"incident_date": {"value": "19 August 2024", "quote": "x"}}, "incident_date"),
        ({"incident_type": {"value": "explosion", "quote": "x"}}, "incident_type"),
    ],
)
def test_invalid_values_name_the_field(override: dict[str, Any], field: str) -> None:
    with pytest.raises(InvalidExtractionError) as caught:
        parse_extraction(json.dumps(_payload(**override)))
    assert field in str(caught.value)


def test_type_values_match_the_database_enum() -> None:
    assert set(get_args(IncidentTypeValue)) == {t.value for t in IncidentType}


def test_not_json_is_invalid() -> None:
    with pytest.raises(InvalidExtractionError, match="JSON"):
        parse_extraction("Sure! Here is the incident: {")


def test_unexpected_keys_are_invalid() -> None:
    with pytest.raises(InvalidExtractionError, match="severity_notes"):
        parse_extraction(json.dumps(_payload(severity_notes={"value": "x", "quote": None})))


def test_blank_strings_become_missing() -> None:
    result = parse_extraction(
        json.dumps(
            _payload(
                equipment={"value": "  ", "quote": ""}, site={"value": " KBR ", "quote": "KBR"}
            )
        )
    )
    assert result.equipment.value is None
    assert result.equipment.quote is None
    assert result.site.value == "KBR"


def _walk(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        return [node, *(n for v in node.values() for n in _walk(v))]
    if isinstance(node, list):
        return [n for v in node for n in _walk(v)]
    return []


def test_llm_schema_fits_provider_structured_output_rules() -> None:
    # Providers require every object to be closed and fully required, and reject
    # range constraints; a schema that breaks this fails every real extraction.
    schema = llm_json_schema()
    objects = [n for n in _walk(schema) if n.get("type") == "object"]
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    banned = {"minimum", "maximum", "minLength", "maxLength", "format", "pattern"}
    assert not [n for n in _walk(schema) if banned & n.keys()]
    assert set(schema["properties"]) == {*SCALAR_FIELDS, *LIST_FIELDS, "corrective_actions"}


def test_llm_schema_stays_under_anthropics_union_limit() -> None:
    # Anthropic rejects a structured-output schema with more than 16 parameters that
    # are unions (anyOf or a list of types), e.g. nullable strings: a 400 on every
    # real extraction (found by the extraction eval, ADR-047).
    nodes = _walk(llm_json_schema())
    unions = [n for n in nodes if "anyOf" in n or isinstance(n.get("type"), list)]
    assert len(unions) <= 16


def test_empty_strings_mean_not_stated_for_dates_types_and_due_dates() -> None:
    # The LLM schema has no nulls for these (ADR-047): "" is how the model says "not stated".
    action = {"description": "Re-label buckets", "owner": "", "due_date": "", "quote": ""}
    result = parse_extraction(
        json.dumps(
            _payload(
                incident_date={"value": "", "quote": ""},
                incident_type={"value": "", "quote": ""},
                corrective_actions=[action],
            )
        )
    )
    assert result.incident_date.value is None
    assert result.incident_type.value is None
    assert result.corrective_actions[0].due_date is None
    assert result.corrective_actions[0].owner is None


def test_an_extraction_with_no_ref_date_type_or_summary_finds_no_incident() -> None:
    # Other fields alone (a site, a hazard category) don't make one incident.
    raw = _payload(site={"value": "Ashby depot", "quote": "the Ashby depot"})
    assert finds_no_incident(parse_extraction(json.dumps(raw)))


@pytest.mark.parametrize(
    "field",
    [
        {"incident_ref": {"value": "IR-0030", "quote": "Report No: IR-0030"}},
        {"incident_date": {"value": "2024-11-29", "quote": "29 November 2024"}},
        {"incident_type": {"value": "fire", "quote": "a fire broke out"}},
        {"summary": {"value": "A pump seal failed.", "quote": "A pump seal failed."}},
    ],
)
def test_any_one_key_field_is_enough_for_an_incident(field: dict[str, Any]) -> None:
    assert not finds_no_incident(parse_extraction(json.dumps(_payload(**field))))
