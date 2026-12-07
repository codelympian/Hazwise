"""Activity and hazard codes from free text, by synonym matching (ADR-051).

Each taxonomy entry's name and synonyms are its phrases. A phrase matches whole words
after `normalise` ("cranes" doesn't match "crane"; "Confined-space" matches "confined
space"). Where two matches overlap, the longer phrase wins, so "chemical burn" gives
chemical exposure and not thermal burns as well.

Incidents (`IncidentCoder`): activity codes come from the activity, equipment and
summary; hazard codes from the hazard category and summary. Equipment names often
contain words like "Electrical cabinet" that say nothing about what went wrong.

Pure functions: the database loads the org's taxonomy and calls these.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.risk.seeds import RiskSeeds
from app.risk.text import normalise

Entry = tuple[str, str, Sequence[str]]  # (code, name, synonyms)


class CodeMatcher:
    def __init__(self, entries: Iterable[Entry]) -> None:
        # First word -> [(phrase words, code)], longest first.
        self._by_first: dict[str, list[tuple[tuple[str, ...], str]]] = {}
        for code, name, synonyms in entries:
            for phrase in {normalise(p) for p in (name, *synonyms)} - {""}:
                words = tuple(phrase.split())
                self._by_first.setdefault(words[0], []).append((words, code))
        for options in self._by_first.values():
            options.sort(key=lambda o: (-len(o[0]), o[0], o[1]))

    def hits(self, *texts: str | None) -> list[tuple[str, str]]:
        """(code, phrase) for each match, longest-first where matches overlap."""
        found: list[tuple[str, str]] = []
        for text in texts:
            if text:
                found += self._hits_in(normalise(text).split())
        return found

    def _hits_in(self, words: list[str]) -> list[tuple[str, str]]:
        spans: list[tuple[int, int, str, str]] = []  # (start, end, code, phrase)
        for i, word in enumerate(words):
            for phrase, code in self._by_first.get(word, []):
                if tuple(words[i : i + len(phrase)]) == phrase:
                    spans.append((i, i + len(phrase), code, " ".join(phrase)))
        kept: list[tuple[int, int, str, str]] = []
        taken: set[int] = set()
        for span in sorted(spans, key=lambda s: (s[0] - s[1], s[0], s[2])):  # longest first
            positions = set(range(span[0], span[1]))
            if positions & taken:
                continue
            taken |= positions
            kept.append(span)
        return [(code, phrase) for _, _, code, phrase in sorted(kept)]

    def codes(self, *texts: str | None) -> list[str]:
        return sorted({code for code, _ in self.hits(*texts)})


@dataclass(frozen=True)
class IncidentText:
    activity: str | None
    hazard_category: str | None
    equipment: str | None
    summary: str | None


@dataclass(frozen=True)
class IncidentCodes:
    activity_codes: list[str]
    hazard_codes: list[str]


class IncidentCoder:
    def __init__(self, activities: Iterable[Entry], hazards: Iterable[Entry]) -> None:
        self.activities = CodeMatcher(activities)
        self.hazards = CodeMatcher(hazards)

    @classmethod
    def from_seeds(cls, seeds: RiskSeeds) -> "IncidentCoder":
        return cls(
            [(a.code, a.name, a.synonyms) for a in seeds.activities],
            [(h.code, h.name, h.synonyms) for h in seeds.hazards],
        )

    def code(self, incident: IncidentText) -> IncidentCodes:
        return IncidentCodes(
            activity_codes=self.activities.codes(
                incident.activity, incident.equipment, incident.summary
            ),
            hazard_codes=self.hazards.codes(incident.hazard_category, incident.summary),
        )
