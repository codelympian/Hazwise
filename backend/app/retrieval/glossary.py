"""Query expansion from the HSE glossary (keyword search only).

Vector search already places synonyms near each other in embedding space (in
theory). Keyword search can't: 'LOTO' never matches 'lockout tagout'. So for
keyword search we add the glossary alternatives as extra OR terms. The eval
measures retrieval with and without this.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

_GLOSSARY_PATH = Path(__file__).with_name("glossary.yaml")


@dataclass(frozen=True)
class Glossary:
    groups: tuple[tuple[str, ...], ...]

    def expand(self, query: str) -> list[str]:
        """Alternative terms for every glossary term found in the query (not repeating it)."""
        lowered = query.lower()
        extra: list[str] = []
        for group in self.groups:
            present = [
                t
                for t in group
                if re.search(rf"(?<![\w-]){re.escape(t.lower())}(?![\w-])", lowered)
            ]
            if present:
                extra.extend(t for t in group if t not in present and t.lower() not in lowered)
        return list(dict.fromkeys(extra))


def load_glossary(path: Path = _GLOSSARY_PATH) -> Glossary:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    groups = tuple(tuple(str(term) for term in group) for group in data.get("groups", []) if group)
    return Glossary(groups=groups)


@lru_cache
def get_glossary() -> Glossary:
    return load_glossary()
