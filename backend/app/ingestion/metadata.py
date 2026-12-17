"""Document-level metadata with provenance (spec §5.2).

Every field is one of:
- extracted:   found verbatim in the document (a labelled line such as "Site: ...").
               The source line is kept as evidence.
- inferred:    a rule-based guess (e.g. document type from the title wording).
- unavailable: not found. **Never fabricated.**

Phase 2 uses deterministic rules only. LLM-based inference arrives with
incident extraction in Phase 5.
"""

import re
from collections import Counter
from datetime import date, datetime
from pathlib import PurePath
from typing import Any

from app.db.models.document import DocType, FileType
from app.ingestion.types import Block, ExtractedDocument

Field = dict[str, Any]

# Most specific labels first: "Incident Date" must win over a bare "Date".
LABELS: dict[str, list[str]] = {
    "incident_date": ["date of incident", "incident date", "date of event", "event date", "date"],
    "report_date": ["report date", "date of report", "date reported", "reported on"],
    "site": ["site", "facility", "location"],
    "department": ["department", "dept", "business unit"],
    "equipment": ["equipment involved", "equipment", "asset"],
    "activity": ["activity at time of incident", "work activity", "activity", "task"],
    "category": ["hazard category", "incident category", "incident type", "category"],
    "severity": ["actual severity", "severity rating", "severity"],
    "document_type": ["document type", "report type"],
}
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d %B %Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%b %d, %Y",
)
_SEVERITY_IN_TEXT = re.compile(r"\bseverity\b[^.\n]{0,25}?\b([1-5])\b", re.IGNORECASE)

# A title naming a procedure *about* investigating or reporting ("Incident Investigation
# Procedure", "Near Miss Reporting Procedure") is a procedure, though it also matches the
# incident and near-miss rules below. Checked on the title only: a report's body may cite
# "the incident reporting procedure" without being one.
_PROCEDURE_TITLE = re.compile(
    r"\b(investigation|reporting) (procedure|process|standard|guideline|policy)\b", re.I
)

# Ordered: the first matching rule wins.
_DOC_TYPE_RULES: list[tuple[re.Pattern[str], DocType]] = [
    (re.compile(r"near[\s-]?miss", re.I), DocType.NEAR_MISS),
    (
        re.compile(r"(incident|accident) (report|investigation)|investigation report", re.I),
        DocType.INCIDENT_REPORT,
    ),
    (re.compile(r"job (safety|hazard) analysis|\bJSA\b|\bJHA\b", re.I), DocType.JSA),
    (re.compile(r"corrective action", re.I), DocType.CORRECTIVE_ACTION_LOG),
    (re.compile(r"permit[\s-]to[\s-]work|\bpermit\b|isolation certificate", re.I), DocType.PERMIT),
    (re.compile(r"procedure|standard operating|\bSOP\b|work instruction", re.I), DocType.PROCEDURE),
    # Regulator and board reports ("Investigation of March 25, 2022, ... Fatality") use
    # neither "incident report" nor "investigation report". This wording is broad, so it
    # comes after permits and procedures, which may describe how to investigate a fire.
    (
        re.compile(
            r"investigation (of|into)\b[^\n]{0,80}?\b(fatalit|death|incident|accident|injur"
            r"|explosion|fire|release|collapse|spill)",
            re.I,
        ),
        DocType.INCIDENT_REPORT,
    ),
    (re.compile(r"incident log|incident register", re.I), DocType.INCIDENT_LOG),
]

HSE_TERMS = [
    "hot work",
    "confined space",
    "gas test",
    "h2s",
    "lel",
    "loto",
    "lockout",
    "isolation",
    "permit",
    "simops",
    "lifting",
    "crane",
    "scaffold",
    "work at height",
    "fall",
    "excavation",
    "chemical",
    "spill",
    "fire",
    "gas release",
    "pressure",
    "ventilation",
    "ppe",
    "electrical",
    "arc flash",
    "dropped object",
    "line breaking",
    "fuel transfer",
    "radiography",
]


def _field(value: Any, provenance: str, evidence: str | None = None) -> Field:
    out: Field = {"value": value, "provenance": provenance}
    if evidence:
        out["evidence"] = evidence[:200]
    return out


def _unavailable() -> Field:
    return {"value": None, "provenance": "unavailable"}


def _candidate_lines(blocks: list[Block]) -> list[str]:
    lines: list[str] = []
    for block in blocks:
        if block.kind in ("paragraph", "table_row"):
            for line in block.text.split("\n"):
                lines.extend(part.strip() for part in line.split("; "))
    return lines


def _find_label(lines: list[str], labels: list[str]) -> tuple[str, str] | None:
    for label in labels:
        pattern = re.compile(rf"^{re.escape(label)}\s*[:\-–]\s*(.+)$", re.IGNORECASE)
        for line in lines:
            match = pattern.match(line)
            if match and match.group(1).strip():
                return match.group(1).strip(), line
    return None


def parse_date(raw: str) -> date | None:
    cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw.strip().rstrip("."))
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _date_field(lines: list[str], labels: list[str]) -> Field:
    found = _find_label(lines, labels)
    if not found:
        return _unavailable()
    raw, evidence = found
    parsed = parse_date(raw)
    if parsed is None:
        # Found, but not a recognisable date: keep the raw text, don't guess.
        return {**_field(raw, "extracted", evidence), "parsed": None, "note": "unparsed date"}
    return _field(parsed.isoformat(), "extracted", evidence)


def _severity_field(lines: list[str], full_text: str) -> Field:
    found = _find_label(lines, LABELS["severity"])
    labelled: int | None = None
    evidence = None
    if found:
        digit = re.search(r"\b([1-5])\b", found[0])
        labelled = int(digit.group(1)) if digit else None
        evidence = found[1]
    mentioned = {int(m.group(1)) for m in _SEVERITY_IN_TEXT.finditer(full_text)}
    if labelled is None and not mentioned:
        return _unavailable()
    value = labelled if labelled is not None else min(mentioned)
    field = _field(value, "extracted" if labelled is not None else "inferred", evidence)
    others = sorted(mentioned - {value})
    if others:
        # Deliberately surfaced, not resolved: a human should decide.
        field["conflict"] = sorted({value, *others})
        field["note"] = "conflicting severity statements in the document"
    return field


def _title(doc: ExtractedDocument, filename: str) -> Field:
    native = (doc.native_title or "").strip()
    if native and native.lower() not in {"untitled", "document", "microsoft word document"}:
        return _field(native, "extracted", "document properties")
    for block in doc.blocks[:4]:
        if block.kind == "heading" and len(block.text) <= 150:
            return _field(block.text, "extracted", block.text)
    stem = PurePath(filename).stem.replace("_", " ").replace("-", " ").strip()
    return _field(stem or filename, "inferred", "filename")


def _doc_type(
    doc: ExtractedDocument, file_type: FileType, title: str, lines: list[str], text: str
) -> Field:
    labelled = _find_label(lines, LABELS["document_type"])
    if labelled:
        for pattern, doc_type in _DOC_TYPE_RULES:
            if pattern.search(labelled[0]):
                return _field(doc_type.value, "extracted", labelled[1])
    if file_type is FileType.CSV:
        columns = " ".join(doc.columns).lower()
        if "action" in columns and ("due" in columns or "owner" in columns):
            return _field(DocType.CORRECTIVE_ACTION_LOG.value, "inferred", "CSV columns")
        if "incident" in columns or "severity" in columns:
            return _field(DocType.INCIDENT_LOG.value, "inferred", "CSV columns")
    if match := _PROCEDURE_TITLE.search(title):
        return _field(DocType.PROCEDURE.value, "inferred", f"title: {match.group(0)}")
    haystack = f"{title}\n{text[:600]}"
    for pattern, doc_type in _DOC_TYPE_RULES:
        if match := pattern.search(haystack):
            return _field(doc_type.value, "inferred", f"keyword: {match.group(0)}")
    return {"value": DocType.OTHER.value, "provenance": "unavailable"}


def _keywords(text: str) -> Field:
    lowered = text.lower()
    counts = Counter({term: lowered.count(term) for term in HSE_TERMS})
    top = [term for term, count in counts.most_common(8) if count > 0]
    return _field(top, "inferred", "HSE term frequency") if top else _unavailable()


def extract_metadata(
    doc: ExtractedDocument, file_type: FileType, filename: str
) -> dict[str, Field]:
    lines = _candidate_lines(doc.blocks) if file_type is not FileType.CSV else []
    full_text = "\n".join(block.text for block in doc.blocks)
    title = _title(doc, filename)

    meta: dict[str, Field] = {
        "title": title,
        "document_type": _doc_type(doc, file_type, str(title["value"]), lines, full_text),
        "incident_date": _date_field(lines, LABELS["incident_date"]),
        "report_date": _date_field(lines, LABELS["report_date"]),
        "severity": _severity_field(lines, full_text) if lines else _unavailable(),
        "keywords": _keywords(full_text),
        "filename": _field(filename, "extracted", "upload"),
    }
    for name in ("site", "department", "equipment", "activity", "category"):
        found = _find_label(lines, LABELS[name])
        meta[name] = _field(found[0], "extracted", found[1]) if found else _unavailable()
    return meta
