"""The incident extraction schema (spec §5.5, §6).

Every field comes back as `{value, quote}`: the value, plus the exact source text it
was taken from (the evidence span). Two schemas describe the same shape:

- `llm_json_schema()` is sent to the provider as structured output. Providers accept
  shape only (types, enums, required keys), not ranges or formats.
- `Extraction` (Pydantic) is the real check: severity 1–5, ISO dates, the incident
  type list, no unexpected keys. A failure here triggers the one repair retry, with
  `InvalidExtractionError`'s message fed back to the model.
"""

import re
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from app.db.models.incident import IncidentType

IncidentTypeValue = Literal[
    "injury", "near_miss", "property_damage", "environmental", "fire", "gas_release", "other"
]  # must equal IncidentType's values (tested)

TEXT_FIELDS = (
    "incident_ref",
    "site",
    "department",
    "activity",
    "equipment",
    "hazard_category",
    "summary",
    "actual_consequence",
    "potential_consequence",
    "root_cause",
    "lessons_learned",
)
SEVERITY_FIELDS = ("actual_severity", "potential_severity")
SCALAR_FIELDS = (*TEXT_FIELDS, "incident_date", "incident_type", *SEVERITY_FIELDS)
LIST_FIELDS = ("contributing_factors", "unsafe_conditions", "unsafe_acts")

MAX_TEXT = 4000
MAX_QUOTE = 1000


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# The length limit applies to the string; blanks become None before validation.
_Blank = BeforeValidator(_blank_to_none)
Text = Annotated[Annotated[str, Field(max_length=MAX_TEXT)] | None, _Blank]
Quote = Annotated[Annotated[str, Field(max_length=MAX_QUOTE)] | None, _Blank]
Ref = Annotated[Annotated[str, Field(max_length=40)] | None, _Blank]
Severity = Annotated[int, Field(ge=1, le=5)]


class _Strict(BaseModel):
    # strict: "4" is not a severity, and a date must be an ISO string.
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class TextField(_Strict):
    value: Text = None
    quote: Quote = None


class RefField(_Strict):
    value: Ref = None
    quote: Quote = None


class DateField(_Strict):
    value: date | None = None
    quote: Quote = None


class TypeField(_Strict):
    value: IncidentTypeValue | None = None
    quote: Quote = None


class SeverityField(_Strict):
    value: Severity | None = None
    quote: Quote = None


class ActionItem(_Strict):
    description: Annotated[str, BeforeValidator(_blank_to_none), Field(max_length=MAX_TEXT)]
    owner: Text = None
    due_date: date | None = None
    quote: Quote = None


class Extraction(_Strict):
    incident_ref: RefField
    site: TextField
    department: TextField
    activity: TextField
    equipment: TextField
    hazard_category: TextField
    summary: TextField
    actual_consequence: TextField
    potential_consequence: TextField
    root_cause: TextField
    lessons_learned: TextField
    incident_date: DateField
    incident_type: TypeField
    actual_severity: SeverityField
    potential_severity: SeverityField
    contributing_factors: list[TextField]
    unsafe_conditions: list[TextField]
    unsafe_acts: list[TextField]
    corrective_actions: list[ActionItem]


def values_of(extraction: Extraction) -> dict[str, Any]:
    """The extracted values without their quotes, as the merge step consumes them."""
    values: dict[str, Any] = {name: getattr(extraction, name).value for name in SCALAR_FIELDS}
    for name in LIST_FIELDS:
        values[name] = [item.value for item in getattr(extraction, name) if item.value]
    return values


class InvalidExtractionError(ValueError):
    """The model's output failed validation. The message is fed back on the repair retry."""


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def parse_extraction(text: str) -> Extraction:
    match = _FENCE.match(text)
    if match:  # tolerate a fenced reply, though structured output shouldn't produce one
        text = match.group(1)
    try:
        return Extraction.model_validate_json(text)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}"
            for err in exc.errors(include_url=False)
        ]
        raise InvalidExtractionError("; ".join(problems[:20])) from None


# ---------------------------------------------------------------- LLM-facing schema

_FIELD_HELP = {
    "incident_ref": "The report or incident number, e.g. IR-0042.",
    "site": "The site exactly as written in the document.",
    "department": "The department responsible.",
    "activity": "The work activity being done, as written.",
    "equipment": "The main equipment involved.",
    "hazard_category": "The hazard category, as written.",
    "summary": "One or two sentences on what happened, taken from the document.",
    "actual_consequence": "What actually happened as a result.",
    "potential_consequence": "What could credibly have happened.",
    "root_cause": "The root cause the investigation states.",
    "lessons_learned": "The lessons learned, as stated.",
    "incident_date": "The date the incident happened, as YYYY-MM-DD. Never the report date.",
    "incident_type": "The type of incident.",
    "actual_severity": "Actual severity, an integer from 1 to 5.",
    "potential_severity": "Potential severity, an integer from 1 to 5.",
    "contributing_factors": "Each contributing factor stated.",
    "unsafe_conditions": "Each unsafe condition stated.",
    "unsafe_acts": "Each unsafe act stated.",
}
_QUOTE_HELP = "The exact text copied from the document that states the value, or null."


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def _object(properties: dict[str, Any], description: str | None = None) -> dict[str, Any]:
    obj: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    if description:
        obj["description"] = description
    return obj


def _evidenced(value: dict[str, Any], description: str) -> dict[str, Any]:
    quote = _nullable({"type": "string"}) | {"description": _QUOTE_HELP}
    return _object({"value": _nullable(value), "quote": quote}, description)


def llm_json_schema() -> dict[str, Any]:
    string: dict[str, Any] = {"type": "string"}
    properties: dict[str, Any] = {}
    for name in TEXT_FIELDS:
        properties[name] = _evidenced(string, _FIELD_HELP[name])
    properties["incident_date"] = _evidenced(string, _FIELD_HELP["incident_date"])
    properties["incident_type"] = _evidenced(
        {"type": "string", "enum": [t.value for t in IncidentType]}, _FIELD_HELP["incident_type"]
    )
    for name in SEVERITY_FIELDS:
        properties[name] = _evidenced({"type": "integer"}, _FIELD_HELP[name])
    for name in LIST_FIELDS:
        properties[name] = {
            "type": "array",
            "description": _FIELD_HELP[name],
            "items": _evidenced(string, "One item, with its own quote."),
        }
    properties["corrective_actions"] = {
        "type": "array",
        "description": "Each corrective action listed.",
        "items": _object(
            {
                "description": string,
                "owner": _nullable(string),
                "due_date": _nullable(string) | {"description": "YYYY-MM-DD"},
                "quote": _nullable(string) | {"description": _QUOTE_HELP},
            }
        ),
    }
    return _object(properties)
