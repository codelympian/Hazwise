from collections.abc import Callable

from app.db.models.document import FileType
from app.ingestion.extractors.csv_extractor import extract_csv
from app.ingestion.extractors.docx_extractor import extract_docx
from app.ingestion.extractors.pdf import extract_pdf
from app.ingestion.extractors.txt import extract_txt
from app.ingestion.types import ExtractedDocument

EXTRACTORS: dict[FileType, Callable[[bytes], ExtractedDocument]] = {
    FileType.PDF: extract_pdf,
    FileType.DOCX: extract_docx,
    FileType.TXT: extract_txt,
    FileType.CSV: extract_csv,
}

__all__ = ["EXTRACTORS"]
