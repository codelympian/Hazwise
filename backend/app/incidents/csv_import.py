"""CSV log importers (incident log and corrective action log).

Logs are structured already, so they're parsed by code, not an LLM. Each incident
log row is turned into the same `{value, quote}` shape the model returns and checked
by the same `Extraction` validation, so the rest of the pipeline (merge, evidence,
evaluation) treats both sources alike. A bad row fails on its own; a file without
the expected columns fails as a whole.
"""

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.db.models.incident import ActionStatus
from app.incidents.normalize import incident_type_from_text, parse_date
from app.incidents.schema import (
    LIST_FIELDS,
    SCALAR_FIELDS,
    Extraction,
    InvalidExtractionError,
    parse_extraction,
)


class CsvFormatError(ValueError):
    """The file isn't a log this importer understands. Safe to show to the user."""


# Incident log column → extraction field.
INCIDENT_LOG_COLUMNS = {
    "incident_ref": "incident_ref",
    "incident_date": "incident_date",
    "site": "site",
    "department": "department",
    "activity": "activity",
    "incident_type": "incident_type",
    "description": "summary",
    "actual_severity": "actual_severity",
    "potential_severity": "potential_severity",
    "root_cause": "root_cause",
}
ACTION_LOG_COLUMNS = ("action_id", "incident_ref", "action", "owner", "due_date", "status")


def _read(data: bytes, required: tuple[str, ...] | list[str]) -> list[dict[str, str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvFormatError("The CSV file isn't UTF-8 text.") from None
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in required if c not in header]
    if missing:
        raise CsvFormatError(f"The CSV file is missing columns: {', '.join(missing)}.")
    reader.fieldnames = header
    return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


@dataclass(frozen=True)
class IncidentLogRow:
    row: int  # 1-based data row (the header isn't counted)
    raw: dict[str, str]
    extraction: Extraction | None
    error: str | None
    evidence: dict[str, Any] = field(default_factory=dict)


def _cell_value(column: str, cell: str) -> Any:
    """Turn a cell into what the schema expects; leave bad values for it to reject."""
    if not cell:
        return None
    if column == "incident_date":
        parsed = parse_date(cell)
        return parsed.isoformat() if parsed else cell
    if column == "incident_type":
        return incident_type_from_text(cell) or cell
    if column.endswith("_severity"):
        return int(cell) if cell.isdigit() else cell
    return cell


def _incident_row(number: int, raw: dict[str, str]) -> IncidentLogRow:
    payload: dict[str, Any] = {name: {"value": None, "quote": None} for name in SCALAR_FIELDS}
    payload.update({name: [] for name in LIST_FIELDS})
    payload["corrective_actions"] = []
    evidence: dict[str, Any] = {}
    for column, name in INCIDENT_LOG_COLUMNS.items():
        cell = raw.get(column, "")
        quote = f"{column}: {cell}" if cell else None
        payload[name] = {"value": _cell_value(column, cell), "quote": quote}
        if cell:
            evidence[name] = {"quote": quote, "row": number, "column": column, "confidence": "high"}
    try:
        extraction = parse_extraction(json.dumps(payload))
    except InvalidExtractionError as exc:
        return IncidentLogRow(number, raw, None, f"Row {number}: {exc}")
    return IncidentLogRow(number, raw, extraction, None, evidence)


def parse_incident_log(data: bytes) -> list[IncidentLogRow]:
    rows = _read(data, list(INCIDENT_LOG_COLUMNS))
    return [_incident_row(number, raw) for number, raw in enumerate(rows, start=1)]


@dataclass(frozen=True)
class ActionLogRow:
    row: int
    action_ref: str | None
    incident_ref: str | None
    description: str | None
    owner: str | None
    due_date: date | None
    status: str | None
    error: str | None


_STATUSES = {s.value for s in ActionStatus}


def _action_row(number: int, raw: dict[str, str]) -> ActionLogRow:
    problems: list[str] = []
    for column in ("action_id", "incident_ref", "action"):
        if not raw.get(column):
            problems.append(f"{column} is blank")
    due_text = raw.get("due_date", "")
    due = parse_date(due_text) if due_text else None
    if due_text and due is None:
        problems.append(f"due_date isn't a date: {due_text!r}")
    status_text = raw.get("status", "").lower().replace(" ", "_").replace("-", "_")
    status = status_text or None
    if status is not None and status not in _STATUSES:
        problems.append(f"status isn't one of {sorted(_STATUSES)}: {raw.get('status')!r}")
        status = None
    return ActionLogRow(
        row=number,
        action_ref=raw.get("action_id") or None,
        incident_ref=raw.get("incident_ref") or None,
        description=raw.get("action") or None,
        owner=raw.get("owner") or None,
        due_date=due,
        status=status,
        error=f"Row {number}: {'; '.join(problems)}" if problems else None,
    )


def parse_corrective_action_log(data: bytes) -> list[ActionLogRow]:
    rows = _read(data, ACTION_LOG_COLUMNS)
    return [_action_row(number, raw) for number, raw in enumerate(rows, start=1)]
