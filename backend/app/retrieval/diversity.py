"""At most N chunks per document in the final sources (ADR-083).

Without a cap, one long report that mentions a term on every page can fill every
source, and the documents that answer a question across the library never reach the
model. The cap keeps a document's best chunks and gives the remaining slots to the
next-ranked chunks of other documents.
"""

from app.retrieval.types import RetrievedChunk


def cap_per_document(
    ranked: list[RetrievedChunk], top_n: int, max_per_document: int
) -> list[RetrievedChunk]:
    """The top `top_n` of `ranked`, with at most `max_per_document` from any one document.

    When too few other documents are left to fill the slots, the skipped chunks fill
    them, best first, so a question about one report still gets `top_n` sources. The
    result keeps rank order. A cap of 0 turns this off.
    """
    if max_per_document <= 0:
        return ranked[:top_n]
    kept: list[int] = []
    skipped: list[int] = []
    per_document: dict[object, int] = {}
    for position, chunk in enumerate(ranked):
        if len(kept) == top_n:
            break
        count = per_document.get(chunk.document_id, 0)
        if count < max_per_document:
            kept.append(position)
            per_document[chunk.document_id] = count + 1
        else:
            skipped.append(position)
    chosen = sorted(kept + skipped[: top_n - len(kept)])
    return [ranked[position] for position in chosen]
