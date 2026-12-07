"""Deterministic citation validation after generation (spec §5.4).

No LLM involved: plain parsing and set membership, so it is cheap, testable and can't
be talked out of its rules.

1. Every cited ID must be one this request handed to the model *and* belong to the
   user's org (the caller passes only refs whose chunk passed a DB org check).
   Anything else is removed and flagged.
2. Every claim in "From your documents" must keep at least one valid citation.
   Uncited claims are removed and flagged.
3. If no claim survives, the whole answer is downgraded to "insufficient evidence".
"""

import re
from dataclasses import dataclass, field

from app.assistant.prompt import ANALYSIS_HEADING, DOCUMENTS_HEADING, INSUFFICIENT_MARKER
from app.db.models.conversation import AnswerStatus

CITATION_GROUP = re.compile(r"[ \t]*\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")
REF = re.compile(r"S\d+")
VALID_MARKER = re.compile(r"\[S\d+\]")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s*(.+?)\s*#*\s*$")
BULLET = re.compile(r"^\s{0,3}(?:[-*•+]|\d+[.)])\s+")
MARKER_LINE = re.compile(rf"^\W*{INSUFFICIENT_MARKER}\W*$")

DOWNGRADED_CONTENT = (
    "The retrieved documents don't support a cited answer to this question, "
    "so no answer is given. Check the sources listed below, or rephrase the question."
)

# Flags stored on the message (and shown in the UI / counted by the eval).
FLAG_INVALID_CITATION = "invalid_citation_removed"
FLAG_UNCITED_CLAIM = "uncited_claim_removed"
FLAG_DOWNGRADED = "downgraded_no_valid_citations"
FLAG_FORMAT = "format_not_followed"


@dataclass
class ValidatedAnswer:
    status: AnswerStatus
    content: str
    cited_refs: list[str]  # valid refs, in order of first appearance
    removed_refs: list[str]  # invalid refs that were stripped
    raw_citation_count: int  # citations the model wrote
    valid_citation_count: int  # of those, how many were valid
    removed_claims: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    documents_section: str = ""
    analysis_section: str = ""


def _citation_patterns(prefix: str) -> tuple[re.Pattern[str], re.Pattern[str]]:
    ref = rf"{re.escape(prefix)}\d+"
    return re.compile(rf"[ \t]*\[({ref}(?:\s*[,;]\s*{ref})*)\]"), re.compile(ref)


def strip_citations(
    text: str, allowed: set[str], prefix: str = "S"
) -> tuple[str, list[str], list[str]]:
    """Rewrite citation groups (`[S1, S2]`) to one marker per valid ref; drop invalid refs.

    Returns the text, every ref the model wrote, and the refs that were removed. Also
    used for risk-finding explanations, whose evidence refs are `E1`, `E2` (ADR-059).
    """
    group, single = (CITATION_GROUP, REF) if prefix == "S" else _citation_patterns(prefix)
    raw: list[str] = []
    removed: list[str] = []

    def replace(match: re.Match[str]) -> str:
        refs = single.findall(match.group(1))
        raw.extend(refs)
        kept = [r for r in refs if r in allowed]
        removed.extend(r for r in refs if r not in allowed)
        return (" " + "".join(f"[{r}]" for r in kept)) if kept else ""

    return group.sub(replace, text), raw, removed


def _strip_invalid(text: str, allowed: set[str], raw: list[str], removed: list[str]) -> str:
    stripped, seen, dropped = strip_citations(text, allowed)
    raw.extend(seen)
    removed.extend(dropped)
    return stripped


def _split_sections(text: str) -> tuple[str | None, str, str]:
    """(preamble or None if headings missing, documents section, analysis section)."""
    docs_start = analysis_start = None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        heading = HEADING.match(line)
        if not heading:
            continue
        title = heading.group(1).strip().strip("*").strip().lower()
        if title == DOCUMENTS_HEADING.lower() and docs_start is None:
            docs_start = i
        elif title == ANALYSIS_HEADING.lower() and analysis_start is None:
            analysis_start = i
    if docs_start is None:
        end = analysis_start if analysis_start is not None else len(lines)
        analysis = "\n".join(lines[analysis_start + 1 :]) if analysis_start is not None else ""
        return None, "\n".join(lines[:end]), analysis
    if analysis_start is not None and analysis_start > docs_start:
        docs = "\n".join(lines[docs_start + 1 : analysis_start])
        analysis = "\n".join(lines[analysis_start + 1 :])
    else:
        docs = "\n".join(lines[docs_start + 1 :])
        analysis = "\n".join(lines[analysis_start + 1 : docs_start]) if analysis_start else ""
    return "\n".join(lines[:docs_start]), docs, analysis


def claim_units(section: str) -> list[str]:
    """Split a section into claims: each bullet (with its continuation lines) or each
    non-bullet paragraph."""
    units: list[list[str]] = []
    in_bullet = False
    for line in section.splitlines():
        if not line.strip():
            in_bullet = False
            units.append([])  # paragraph break
            continue
        if BULLET.match(line):
            units.append([line.rstrip()])
            in_bullet = True
        elif in_bullet and units:
            units[-1].append(line.rstrip())
        elif units and units[-1] and not BULLET.match(units[-1][0]):
            units[-1].append(line.rstrip())  # continuing a plain paragraph
        else:
            units.append([line.rstrip()])
    return ["\n".join(u) for u in units if u]


def _refs_in_order(*texts: str) -> list[str]:
    seen: list[str] = []
    for text in texts:
        for marker in VALID_MARKER.findall(text):
            ref = marker[1:-1]
            if ref not in seen:
                seen.append(ref)
    return seen


def validate_answer(raw_text: str, allowed_refs: set[str]) -> ValidatedAnswer:
    raw_refs: list[str] = []
    removed: list[str] = []
    text = _strip_invalid(raw_text.strip(), allowed_refs, raw_refs, removed)
    flags = [FLAG_INVALID_CITATION] if removed else []

    lines = text.splitlines()
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and MARKER_LINE.match(lines[first]):
        explanation = "\n".join(lines[first + 1 :]).strip()
        return ValidatedAnswer(
            status=AnswerStatus.INSUFFICIENT_EVIDENCE,
            content=explanation or DOWNGRADED_CONTENT,
            cited_refs=_refs_in_order(explanation),
            removed_refs=removed,
            raw_citation_count=len(raw_refs),
            valid_citation_count=len(raw_refs) - len(removed),
            flags=flags,
        )

    preamble, docs, analysis = _split_sections(text)
    if preamble is None:
        flags.append(FLAG_FORMAT)
    elif preamble.strip():
        docs = preamble + "\n\n" + docs  # text before the heading is held to the same rule

    kept: list[str] = []
    dropped: list[str] = []
    for unit in claim_units(docs):
        (kept if VALID_MARKER.search(unit) else dropped).append(unit)
    if dropped:
        flags.append(FLAG_UNCITED_CLAIM)

    if not kept:
        flags.append(FLAG_DOWNGRADED)
        return ValidatedAnswer(
            status=AnswerStatus.INSUFFICIENT_EVIDENCE,
            content=DOWNGRADED_CONTENT,
            cited_refs=[],
            removed_refs=removed,
            raw_citation_count=len(raw_refs),
            valid_citation_count=len(raw_refs) - len(removed),
            removed_claims=dropped,
            flags=flags,
        )

    docs_out = "\n".join(kept)
    analysis_out = analysis.strip()
    content = f"## {DOCUMENTS_HEADING}\n{docs_out}"
    if analysis_out:
        content += f"\n\n## {ANALYSIS_HEADING}\n{analysis_out}"
    return ValidatedAnswer(
        status=AnswerStatus.ANSWERED,
        content=content,
        cited_refs=_refs_in_order(docs_out, analysis_out),
        removed_refs=removed,
        raw_citation_count=len(raw_refs),
        valid_citation_count=len(raw_refs) - len(removed),
        removed_claims=dropped,
        flags=flags,
        documents_section=docs_out,
        analysis_section=analysis_out,
    )
