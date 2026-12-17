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
# Real public reports: downloaded by scripts/download_real.py, never committed (ADR-084).
REAL_CORPUS = REPO_ROOT / "data" / "real"
REAL_LABELS = REPO_ROOT / "eval" / "real"
_SUPPORTED = frozenset({".pdf", ".docx", ".txt", ".csv"})  # FileType, without the model import

_SPACES = re.compile(r"\s+")


def is_synthetic_corpus(corpus: Path) -> bool:
    return corpus.resolve() == CORPUS_ROOT.resolve()


def repo_path(path: Path) -> str:
    """`path` relative to the repo, with forward slashes, as result files record it."""
    return path.resolve().relative_to(REPO_ROOT).as_posix()


def corpus_files(corpus: Path) -> list[str]:
    """The files an eval index is built from, as paths relative to `corpus`.

    The synthetic corpus lists org A's files in its manifest. Any other folder (the real
    documents) uses every supported file in it, hidden files left out.
    """
    manifest = corpus / "manifest.json"
    if manifest.exists():
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        return [entry["path"] for entry in entries if entry["org"] == "A"]
    return sorted(
        path.relative_to(corpus).as_posix()
        for path in corpus.rglob("*")
        if path.is_file()
        and path.suffix.lower() in _SUPPORTED
        and not any(part.startswith(".") for part in path.relative_to(corpus).parts)
    )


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
