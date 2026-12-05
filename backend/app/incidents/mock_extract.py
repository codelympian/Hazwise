"""Deterministic stand-in for the extraction model (provider `mock`).

It reads the `Key: Value` header and numbered sections that the synthetic reports
use, and returns JSON in the same `{value, quote}` shape a real model returns. That
lets CI and keyless demos run the whole pipeline (validation, evidence, merge,
review, eval) without a key. It's a parser for one template, not a model: accuracy
measured on `mock` says nothing about real extraction. Extractions record their
provider, so mock output is always labelled.
"""

import json
import re
from typing import Any

from app.incidents.normalize import incident_type_from_text, parse_date
from app.incidents.schema import LIST_FIELDS, SCALAR_FIELDS

_DOCUMENT = re.compile(r"<document[^>]*>\n?(.*?)\n?</document>", re.DOTALL)
_KEY_VALUE = re.compile(r"^([A-Za-z][A-Za-z ]{1,40}):\s*(.+)$")
_HEADING = re.compile(r"^\d+(?:\.\d+)*\.?\s+([A-Z].*)$")
_BULLET = re.compile(r"^[\-•*]\s+")
_ACTION = re.compile(r"Action:\s*(.+?);\s*Owner:\s*(.+?);\s*Due Date:\s*(\S+)")
_CONSEQUENCES = re.compile(
    r"(Actual consequence:\s*(.+?))\s*(Potential consequence:\s*(.+))$", re.DOTALL
)

_HEADER_FIELDS = {
    "report no": "incident_ref",
    "date of incident": "incident_date",
    "site": "site",
    "department": "department",
    "activity": "activity",
    "equipment": "equipment",
    "incident type": "incident_type",
    "hazard category": "hazard_category",
    "actual severity": "actual_severity",
    "potential severity": "potential_severity",
}


def _sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in lines:
        heading = _HEADING.match(line)
        if heading and not _KEY_VALUE.match(line):
            current = heading.group(1).strip().lower()
            sections.setdefault(current, [])
        elif current:
            sections[current].append(_BULLET.sub("", line))
    return sections


def _header_value(name: str, raw: str) -> Any:
    if name == "incident_date":
        parsed = parse_date(raw)
        return parsed.isoformat() if parsed else None
    if name.endswith("_severity"):
        return int(raw) if raw.isdigit() else None
    if name == "incident_type":
        return incident_type_from_text(raw)
    return raw


def _item(value: str) -> dict[str, Any]:
    return {"value": value, "quote": value}


def mock_extraction(prompt: str) -> str:
    match = _DOCUMENT.search(prompt)
    text = match.group(1) if match else prompt
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    out: dict[str, Any] = {name: {"value": None, "quote": None} for name in SCALAR_FIELDS}
    out.update({name: [] for name in LIST_FIELDS})
    out["corrective_actions"] = []

    for line in lines:
        kv = _KEY_VALUE.match(line)
        if not kv:
            continue
        name = _HEADER_FIELDS.get(kv.group(1).strip().lower())
        if name and out[name]["value"] is None:
            value = _header_value(name, kv.group(2).strip())
            if value is not None:
                out[name] = {"value": value, "quote": line}

    sections = _sections(lines)
    if summary := sections.get("summary"):
        out["summary"] = _item(summary[0])
    if root := sections.get("root cause"):
        out["root_cause"] = _item(root[0])
    if lessons := sections.get("lessons learned"):
        out["lessons_learned"] = _item(" ".join(lessons))
    out["contributing_factors"] = [_item(f) for f in sections.get("contributing factors", [])]
    for line in sections.get("unsafe conditions and acts", []):
        for prefix, name in (
            ("Unsafe condition:", "unsafe_conditions"),
            ("Unsafe act:", "unsafe_acts"),
        ):
            if line.startswith(prefix):
                out[name].append({"value": line[len(prefix) :].strip(), "quote": line})
    consequences = " ".join(sections.get("consequences", []))
    if found := _CONSEQUENCES.search(consequences):
        out["actual_consequence"] = {"value": found.group(2).strip(), "quote": found.group(1)}
        out["potential_consequence"] = {"value": found.group(4).strip(), "quote": found.group(3)}
    # PDFs wrap long action lines, so match across the whole section.
    for action in _ACTION.finditer(" ".join(sections.get("corrective actions", []))):
        due = parse_date(action.group(3))
        out["corrective_actions"].append(
            {
                "description": action.group(1).strip(),
                "owner": action.group(2).strip(),
                "due_date": due.isoformat() if due else None,
                "quote": action.group(0),
            }
        )
    return json.dumps(out)
