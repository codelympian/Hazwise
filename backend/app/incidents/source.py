"""The text an extraction reads: the stored file, re-read the way ingestion reads it.

Chunks overlap (that helps retrieval), so concatenating them would show the model
repeated passages. Re-running the deterministic extract → clean steps on the stored
file gives the clean text once, with no embedding and no network.
"""

from app.db.models.document import FileType
from app.ingestion.clean import clean_blocks
from app.ingestion.extractors import EXTRACTORS

# Incident reports are a few thousand characters; this only guards against a huge
# upload being sent to the model whole (and billed) by mistake.
MAX_DOCUMENT_CHARS = 60_000
TRUNCATED = "\n[The rest of the document was cut off here.]"


def document_text(data: bytes, file_type: FileType) -> str:
    extracted = EXTRACTORS[file_type](data)
    lines: list[str] = []
    for block in clean_blocks(extracted.blocks, extracted.page_count):
        if block.kind == "heading" and lines:
            lines.append("")
        lines.append(block.text)
    text = "\n".join(lines)
    if len(text) > MAX_DOCUMENT_CHARS:
        text = text[:MAX_DOCUMENT_CHARS] + TRUNCATED
    return text
