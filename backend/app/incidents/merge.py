"""Build one incident from all of its sources (a report, CSV log rows).

The incident is rebuilt from the latest extraction of each source every time, not
patched by whichever job ran last. Sources are folded in a fixed order (the report,
which is the investigated account, then CSV rows), so the result doesn't depend on
which job finished first, and re-extracting a document changes nothing unless the
extraction changed. That's what makes the extraction job idempotent.

- A later source only fills a blank.
- A real disagreement keeps the earlier value and is flagged with both values.
- The site is mapped to a canonical site (ADR-042); an unmatched site is flagged.
- A reviewed incident is never overwritten: `flags_after_review` lists what a new
  source says differently, for the reviewer to decide.
"""

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from app.incidents.normalize import SiteNormaliser
from app.incidents.schema import LIST_FIELDS, SCALAR_FIELDS

SourceKind = Literal["report", "csv"]
_KIND_RANK = {"report": 0, "csv": 1}
MERGE_FIELDS = (*SCALAR_FIELDS, *LIST_FIELDS)
MAX_TITLE = 300

TYPE_LABELS = {
    "injury": "Injury",
    "near_miss": "Near miss",
    "property_damage": "Property damage",
    "environmental": "Environmental release",
    "fire": "Fire",
    "gas_release": "Gas release",
    "other": "Incident",
}
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class SourceExtraction:
    """One source's validated values (`Extraction` flattened) and their evidence."""

    extraction_id: uuid.UUID
    document_id: uuid.UUID
    kind: SourceKind
    values: dict[str, Any]
    evidence: dict[str, Any]


@dataclass
class MergedIncident:
    values: dict[str, Any]  # incident columns, including site_id and title
    evidence: dict[str, Any]
    flags: list[dict[str, Any]] = field(default_factory=list)


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def _text_key(value: str) -> str:
    return _SPACE.sub(" ", value).strip().casefold()


def _comparable(value: Any) -> Any:
    if isinstance(value, str):
        return _text_key(value)
    if isinstance(value, list):
        return tuple(sorted(_comparable(v) for v in value))
    return value


def json_safe(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list):
        return [json_safe(v) for v in value]
    return value


def make_title(values: dict[str, Any]) -> str:
    """A readable title from the facts; never written by the model."""
    label = TYPE_LABELS.get(values.get("incident_type") or "", "Incident")
    if activity := values.get("activity"):
        title = f"{label} during {activity}"
    elif ref := values.get("incident_ref"):
        title = f"{label} {ref}"
    else:
        title = label
    return title[:MAX_TITLE]


def build_incident(sources: list[SourceExtraction], sites: SiteNormaliser) -> MergedIncident:
    ordered = sorted(
        sources, key=lambda s: (_KIND_RANK[s.kind], str(s.document_id), str(s.extraction_id))
    )
    site_matches = {
        s.extraction_id: sites.match(s.values["site"])
        for s in ordered
        if not _empty(s.values.get("site"))
    }

    def provenance(source: SourceExtraction) -> dict[str, Any]:
        return {
            "source": source.kind,
            "extraction_id": str(source.extraction_id),
            "document_id": str(source.document_id),
        }

    values: dict[str, Any] = {}
    evidence: dict[str, Any] = {}
    flags: list[dict[str, Any]] = []
    for name in MERGE_FIELDS:
        chosen: tuple[SourceExtraction, Any, Any] | None = None
        for source in ordered:
            value = source.values.get(name)
            if _empty(value):
                continue
            if name == "site":
                value = site_matches[source.extraction_id].name
            key = _comparable(value)
            if chosen is None:
                chosen = (source, value, key)
            elif key != chosen[2]:
                flags.append(
                    {
                        "type": "source_conflict",
                        "field": name,
                        "kept": {"value": json_safe(chosen[1]), **_short(provenance(chosen[0]))},
                        "other": {"value": json_safe(value), **_short(provenance(source))},
                    }
                )
        if chosen is None:
            values[name] = [] if name in LIST_FIELDS else None
            continue
        source, value, _ = chosen
        values[name] = value
        evidence[name] = {**source.evidence.get(name, {}), **provenance(source)}

    values["site_id"] = None
    if "site" in evidence:
        source_id = uuid.UUID(evidence["site"]["extraction_id"])
        match = site_matches[source_id]
        values["site_id"] = match.site_id
        written = next(s for s in ordered if s.extraction_id == source_id).values["site"]
        evidence["site"] |= {"written": written, "site_rule": match.rule}
        if match.site_id is None:
            flags.append({"type": "unmatched_site", "field": "site", "value": match.name})
    values["title"] = make_title(values)
    return MergedIncident(values=values, evidence=evidence, flags=flags)


def _short(provenance: dict[str, Any]) -> dict[str, Any]:
    return {"source": provenance["source"], "extraction_id": provenance["extraction_id"]}


def flags_after_review(
    current: dict[str, Any], merged: MergedIncident, existing: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """New flags for a reviewed incident whose sources now say something different."""
    new: list[dict[str, Any]] = []
    for name in MERGE_FIELDS:
        value = merged.values.get(name)
        if _empty(value) or _comparable(current.get(name)) == _comparable(value):
            continue
        flag = {
            "type": "new_source_after_review",
            "field": name,
            "value": json_safe(value),
            "extraction_id": merged.evidence[name]["extraction_id"],
        }
        if flag not in existing and flag not in new:
            new.append(flag)
    return new
