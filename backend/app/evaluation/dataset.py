"""Retrieval evaluation cases (eval/retrieval_cases.jsonl).

Gold answers are defined by *file + anchor text*, not chunk IDs. A chunk is gold
if it comes from the named file and contains every anchor string. Chunk IDs
change whenever documents are re-chunked (and the chunk-size experiment does
exactly that), but the anchors stay valid.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CASES = REPO_ROOT / "eval" / "retrieval_cases.jsonl"
CORPUS_ROOT = REPO_ROOT / "data" / "synthetic"

_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _SPACES.sub(" ", text).strip().lower()


@dataclass(frozen=True)
class GoldRef:
    file: str
    contains: tuple[str, ...]

    def matches(self, filename: str, text: str) -> bool:
        if filename != self.file:
            return False
        haystack = normalize(text)
        return all(normalize(anchor) in haystack for anchor in self.contains)


@dataclass(frozen=True)
class RetrievalCase:
    id: str
    question: str
    tags: tuple[str, ...]
    gold: tuple[GoldRef, ...]

    @property
    def answerable(self) -> bool:
        return bool(self.gold)

    def is_gold(self, filename: str, text: str) -> bool:
        return any(ref.matches(filename, text) for ref in self.gold)


def load_cases(path: Path = DEFAULT_CASES) -> list[RetrievalCase]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        cases.append(
            RetrievalCase(
                id=raw["id"],
                question=raw["question"],
                tags=tuple(raw.get("tags", [])),
                gold=tuple(GoldRef(g["file"], tuple(g.get("contains", []))) for g in raw["gold"]),
            )
        )
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate case ids in the retrieval dataset")
    return cases
