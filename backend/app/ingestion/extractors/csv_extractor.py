"""CSV: one row = one record (spec §4), keeping every column as a labelled field."""

import csv
import io
import re

from app.ingestion.text import decode_text, normalize
from app.ingestion.types import Block, ExtractedDocument

_ID_COLUMN = re.compile(r"(^id$|_id$|ref|number|^no$)", re.IGNORECASE)


def _label_column(columns: list[str]) -> str:
    for column in columns:
        if _ID_COLUMN.search(column):
            return column
    return columns[0]


def extract_csv(data: bytes) -> ExtractedDocument:
    reader = csv.DictReader(io.StringIO(decode_text(data)))
    columns = [normalize(c) for c in (reader.fieldnames or [])]
    label_column = _label_column(columns) if columns else ""
    blocks: list[Block] = []
    for number, raw in enumerate(reader, start=1):
        fields = {normalize(k or ""): normalize(v or "") for k, v in raw.items() if k}
        if not any(fields.values()):
            continue
        label = fields.get(label_column) or f"Row {number}"
        text = "\n".join(f"{key}: {value}" for key, value in fields.items() if value)
        blocks.append(Block("record", text, level=0, fields={"_label": label, **fields}))
    return ExtractedDocument(blocks=blocks, columns=columns)
