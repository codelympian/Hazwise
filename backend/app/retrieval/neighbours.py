"""Give each top chunk the chunk that follows it (real-document brief, item 2, ADR-078).

A chunk is ~230 tokens, so an answer often continues past it: in the owner's test the
9-1-1 call, the injury count and an earlier incident were each in the chunk right after
a retrieved one. The top `count` ranked chunks get their next chunk (same document,
chunk_index + 1) merged in, so the model and the evidence panel see one passage:

- the sentences the chunker repeats at the start of the next chunk are not repeated;
- a next chunk that is already ranked lower is merged up and not shown twice;
- one already shown higher up is left where it is;
- a merged chunk isn't expanded again (one neighbour per top chunk);
- every other ranked chunk keeps its place, so other documents aren't pushed out.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import replace

from app.retrieval.types import RetrievedChunk

Key = tuple[uuid.UUID, int]  # (document_id, chunk_index)


def _key(chunk: RetrievedChunk) -> Key:
    return chunk.document_id, chunk.chunk_index


def _plan(ranked: Sequence[RetrievedChunk], count: int) -> dict[int, Key]:
    """For each ranked position that gets a neighbour: the key of that neighbour."""
    position = {_key(c): i for i, c in enumerate(ranked)}
    absorbed: set[int] = set()
    plan: dict[int, Key] = {}
    for i, chunk in enumerate(ranked[:count]):
        if i in absorbed:
            continue
        following = (chunk.document_id, chunk.chunk_index + 1)
        at = position.get(following)
        if at is not None and at < i:
            continue  # already shown above: don't show it twice
        if at is not None:
            absorbed.add(at)
        plan[i] = following
    return plan


def wanted_neighbours(ranked: Sequence[RetrievedChunk], count: int) -> list[Key]:
    """The neighbours to load from the database: those not already ranked."""
    present = {_key(c) for c in ranked}
    return [key for key in _plan(ranked, count).values() if key not in present]


def _without_repeat(first: str, second: str) -> str:
    """`second` minus its opening sentences that repeat the end of `first`.

    The chunker repeats whole sentences or lines, so a repeat starts and ends at a word
    boundary on both sides; a match inside a word is a coincidence, not overlap.
    """
    for size in range(min(len(first), len(second)), 0, -1):
        starts_word = size == len(first) or first[-size - 1] in " \n"
        ends_word = size == len(second) or second[size] in " \n"
        if starts_word and ends_word and first.endswith(second[:size]):
            return second[size:].lstrip()
    return second


def merge_body(first: RetrievedChunk, following: RetrievedChunk) -> str:
    rest = _without_repeat(first.body, following.body)
    if following.section_path != first.section_path:
        return f"{first.body}\n\n{following.section_path}\n{following.body}"
    return f"{first.body}\n{rest}" if rest else first.body


def merge_one(first: RetrievedChunk, following: RetrievedChunk) -> RetrievedChunk:
    """`first` with `following` merged in: one passage, pages extended, its id recorded."""
    pages = [p for p in (first.page_end, following.page_end) if p is not None]
    return replace(
        first,
        body=merge_body(first, following),
        page_end=max(pages) if pages else None,
        neighbour_ids=[*first.neighbour_ids, following.chunk_id],
    )


def merge_neighbours(
    ranked: Sequence[RetrievedChunk], loaded: Mapping[Key, RetrievedChunk], count: int
) -> list[RetrievedChunk]:
    plan = _plan(ranked, count)
    by_key = {_key(c): c for c in ranked} | dict(loaded)
    merged_away = {key for i, key in plan.items() if key in {_key(c) for c in ranked}}
    out = []
    for i, chunk in enumerate(ranked):
        if _key(chunk) in merged_away and i not in plan:
            continue
        following = by_key.get(plan[i]) if i in plan else None
        if following is None:
            out.append(chunk)
            continue
        out.append(merge_one(chunk, following))
    return out
