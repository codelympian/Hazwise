"""Deterministic normalisation of extracted values.

The LLM extracts what a document says; mapping it onto stored vocabularies (sites,
incident types, dates) is done here by rules, so the result is repeatable and an
unresolved value is flagged rather than guessed.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime

_WORD = re.compile(r"[a-z0-9]+")

# Words that describe what kind of site it is, not which one (ADR-042 rule 3).
GENERIC_SITE_WORDS = frozenset(
    {
        *("refinery", "ref", "terminal", "works", "plant", "site", "facility", "depot"),
        *("station", "complex", "unit", "yard", "field", "platform", "pipeline", "shared"),
        *("gas", "oil", "chemical", "chemicals", "chem", "petrochemical", "energy"),
        *("the", "of", "and", "at", "fictional", "ltd", "limited", "plc"),
    }
)


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


@dataclass(frozen=True)
class SiteRef:
    id: uuid.UUID
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class SiteMatch:
    """`site_id` is None when the site is unknown or ambiguous; `name` is then as written."""

    name: str
    site_id: uuid.UUID | None
    rule: str | None  # "exact" | "alias" | "distinctive_word" | None


def _contains_phrase(words: list[str], phrase: list[str]) -> bool:
    n = len(phrase)
    return n > 0 and any(words[i : i + n] == phrase for i in range(len(words) - n + 1))


class SiteNormaliser:
    """Maps a site as written to one of an org's canonical sites (ADR-042)."""

    def __init__(self, sites: list[SiteRef]) -> None:
        self._sites = sites
        self._distinctive = {s.id: set(_words(s.name)) - GENERIC_SITE_WORDS for s in sites}

    def match(self, written: str) -> SiteMatch:
        written = written.strip()
        words = _words(written)
        unmatched = SiteMatch(written, None, None)
        if not words:
            return unmatched

        # 1. Exact match on the name or an alias (ignoring case and punctuation).
        for site in self._sites:
            if words == _words(site.name) or any(words == _words(a) for a in site.aliases):
                return SiteMatch(site.name, site.id, "exact")

        # 2. An alias appears as a whole word ("NGT Northmoor").
        by_alias = [
            s for s in self._sites if any(_contains_phrase(words, _words(a)) for a in s.aliases)
        ]
        if len(by_alias) > 1:
            return unmatched  # aliases of two sites: don't let a weaker rule pick one
        if by_alias:
            return SiteMatch(by_alias[0].name, by_alias[0].id, "alias")

        # 3. Shares a distinctive word with exactly one site ("Halden Chem Works").
        present = set(words)
        by_word = [s for s in self._sites if self._distinctive[s.id] & present]
        if len(by_word) == 1:
            return SiteMatch(by_word[0].name, by_word[0].id, "distinctive_word")
        return unmatched


_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y")


def parse_date(text: str) -> date | None:
    """A date in one of the formats the reports use, or None. Never guesses."""
    text = text.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


# Checked in order: the first phrase found decides ("gas release incident" → gas_release).
_TYPE_PHRASES = (
    ("near miss", "near_miss"),
    ("property damage", "property_damage"),
    ("gas release", "gas_release"),
    ("environmental", "environmental"),
    ("injury", "injury"),
    ("fire", "fire"),
    ("other", "other"),
    ("incident", "other"),
)


def incident_type_from_text(text: str) -> str | None:
    """Map a written incident type ("property damage incident") to the stored value."""
    phrase = " ".join(_words(text.replace("_", " ")))
    padded = f" {phrase} "
    for words, value in _TYPE_PHRASES:
        if f" {words} " in padded:
            return value
    return None
