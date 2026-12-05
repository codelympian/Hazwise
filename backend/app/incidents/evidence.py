"""Evidence spans and computed confidence (spec §5.5).

The model returns a quote for each value. Here we check the quote against the
document's own text and decide confidence by rule, never by asking the model:

- high: the quote is in the document verbatim, and the value is written in it;
- medium: the quote is in the document, but the value was inferred from it
  (e.g. the canonical site name from "Kestrel Bay Ref.");
- low: no quote, or a quote that isn't in the document (possibly invented).

"Verbatim" ignores case, spacing, line breaks and dash/quote-mark variants, which
text extraction from PDFs and DOCX changes without changing the words.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from app.db.models.incident import IncidentType
from app.incidents.normalize import incident_type_from_text
from app.incidents.schema import LIST_FIELDS, SCALAR_FIELDS, Extraction

Confidence = Literal["high", "medium", "low"]

# Hyphen, non-breaking hyphen, figure/en/em dashes, horizontal bar (U+2010-2015), minus.
_DASHES = re.compile(f"[{chr(0x2010)}-{chr(0x2015)}{chr(0x2212)}]")
# Curly quotes → straight quotes.
_QUOTE_MARKS = str.maketrans({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'})
_SPACE = re.compile(r"\s+")
_BULLET = re.compile(f"^[-*{chr(0x2022)}{chr(0x00B7)}]\\s+")
_TYPE_VALUES = frozenset(t.value for t in IncidentType)


def _norm(text: str) -> str:
    text = _DASHES.sub("-", text).translate(_QUOTE_MARKS)
    return _SPACE.sub(" ", text).strip().lower()


@dataclass(frozen=True)
class SourceChunk:
    id: uuid.UUID
    body: str
    page: int | None


@dataclass(frozen=True)
class Located:
    chunk_id: uuid.UUID
    page: int | None


def locate(quote: str | None, chunks: list[SourceChunk]) -> Located | None:
    """The first chunk that contains the quote, or None."""
    if not quote:
        return None
    wanted = _norm(_BULLET.sub("", quote.strip()))
    if not wanted:
        return None
    for chunk in chunks:
        if wanted in _norm(chunk.body):
            return Located(chunk.id, chunk.page)
    return None


def _date_forms(value: date) -> list[str]:
    month, short = value.strftime("%B"), value.strftime("%b")
    return [
        value.isoformat(),
        f"{value.day:02d} {month} {value.year}",
        f"{value.day} {month} {value.year}",
        f"{value.day} {short} {value.year}",
        f"{month} {value.day}, {value.year}",
        f"{value.day:02d}/{value.month:02d}/{value.year}",
    ]


def value_in_quote(value: Any, quote: str) -> bool:
    """Is the value itself written in the quote (rather than inferred from it)?"""
    text = _norm(quote)
    if isinstance(value, bool):  # bool is an int subclass; no field is boolean
        return False
    if isinstance(value, int):
        return re.search(rf"(?<![\w]){value}(?![\w])", text) is not None
    if isinstance(value, date):
        return any(_norm(form) in text for form in _date_forms(value))
    value_text = _norm(str(value))
    if value_text in text:
        return True
    if value in _TYPE_VALUES:
        return value_text.replace("_", " ") in text or incident_type_from_text(quote) == value
    return False


def confidence_for(value: Any, quote: str | None, located: Located | None) -> Confidence:
    if quote is None or located is None:
        return "low"
    return "high" if value_in_quote(value, quote) else "medium"


_RANK: dict[str, int] = {"low": 0, "medium": 1, "high": 2}


def extraction_evidence(extraction: Extraction, chunks: list[SourceChunk]) -> dict[str, Any]:
    """`field_evidence` for every value an LLM extraction found. A list field's
    confidence is its weakest item's."""
    out: dict[str, Any] = {}
    for name in SCALAR_FIELDS:
        found = getattr(extraction, name)
        if found.value is not None:
            out[name] = evidence_for(found.value, found.quote, chunks)
    for name in LIST_FIELDS:
        items = [
            {"value": item.value, **evidence_for(item.value, item.quote, chunks)}
            for item in getattr(extraction, name)
            if item.value
        ]
        if items:
            weakest = min((i["confidence"] for i in items), key=_RANK.__getitem__)
            out[name] = {"items": items, "confidence": weakest}
    return out


def evidence_for(value: Any, quote: str | None, chunks: list[SourceChunk]) -> dict[str, Any]:
    """What `field_evidence` stores for one value."""
    located = locate(quote, chunks)
    return {
        "quote": quote,
        "chunk_id": str(located.chunk_id) if located else None,
        "page": located.page if located else None,
        "confidence": confidence_for(value, quote, located),
    }
