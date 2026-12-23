"""Which documents a question names (ADR-093).

The per-document cap (ADR-083) stops one long report from filling every source. That is
right for "which incidents involved corrosion?", but wrong for "how many people were
injured at Bio-Lab?", where every good source is in one report. A capitalised word far more
frequent in one document than in the others names it, and the cap is lifted for it.
"""

import re
import uuid
from collections import defaultdict
from collections.abc import Iterable

_WORD = re.compile(r"[A-Za-z][\w-]+")
_SENTENCE_END = re.compile(r"[.?!]\s+")
MAX_WORDS = 12  # bounds the query for a very long question
MIN_CHUNKS = 3  # a word seen once or twice names nothing
MIN_SHARE = 0.7  # the document's part of the word's frequencies, added over all documents


def name_words(question: str) -> list[str]:
    """Capitalised words, in order. Any word is capitalised at the start of a sentence, so
    there it must have another capital or a digit too ("Bio-Lab", "OSHA", not "List")."""
    words = []
    for sentence in _SENTENCE_END.split(question):
        for position, word in enumerate(_WORD.findall(sentence)):
            looks_like_a_name = any(c.isupper() or c.isdigit() for c in word[1:])
            if word[0].isupper() and (position > 0 or looks_like_a_name):
                words.append(word)
    return list(dict.fromkeys(words))[:MAX_WORDS]


def named_documents(counts: Iterable[tuple[str, uuid.UUID, int, int]]) -> set[uuid.UUID]:
    """`counts` holds (word, document, its chunks with the word, all its chunks).

    Documents are compared by the part of their chunks that has the word, not by the number:
    a 200-page report has more of every common word than a 3-page one.
    """
    by_word: dict[str, list[tuple[float, int, uuid.UUID]]] = defaultdict(list)
    for word, document_id, chunks, all_chunks in counts:
        by_word[word].append((chunks / max(all_chunks, chunks), chunks, document_id))
    named: set[uuid.UUID] = set()
    for documents in by_word.values():
        frequency, chunks, document_id = max(documents, key=lambda item: item[:2])
        if chunks >= MIN_CHUNKS and frequency / sum(d[0] for d in documents) >= MIN_SHARE:
            named.add(document_id)
    return named
