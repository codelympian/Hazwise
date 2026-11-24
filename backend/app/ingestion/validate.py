"""Upload validation: type by *content* (magic bytes), size, integrity, filename.

The extension must be on the allowlist AND agree with what the bytes actually
are. A renamed .exe can't pass as a PDF, and an encrypted or corrupt file is
rejected with a plain reason before anything is stored.
"""

import csv
import hashlib
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass

import docx
import pymupdf

from app.db.models.document import FileType
from app.ingestion.text import decode_text
from app.ingestion.types import IngestionError

ALLOWED_EXTENSIONS = {
    ".pdf": FileType.PDF,
    ".docx": FileType.DOCX,
    ".txt": FileType.TXT,
    ".csv": FileType.CSV,
}
_SAFE_CHARS = re.compile(r"[^A-Za-z0-9 ._()\-]")


@dataclass(frozen=True)
class ValidatedFile:
    file_type: FileType
    filename: str
    sha256: str
    size_bytes: int


def sanitize_filename(raw: str) -> str:
    """Display name only (storage uses generated keys). Strips paths and odd characters."""
    name = unicodedata.normalize("NFKC", raw).replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = _SAFE_CHARS.sub("_", name).strip(" .")
    if len(name) > 200:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 200 - len(ext) - 1] + dot + ext) if dot else name[:200]
    return name or "upload"


def _extension(filename: str) -> str:
    dot = filename.rfind(".")
    return filename[dot:].lower() if dot != -1 else ""


def _sniff(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "zip"
    if b"\x00" in data[:8192]:
        return "binary"
    return "text"


def _check_pdf(data: bytes) -> None:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
            if pdf.needs_pass or pdf.is_encrypted:
                raise IngestionError(
                    "The PDF is encrypted or password-protected. Upload an unlocked copy."
                )
            if pdf.page_count == 0:
                raise IngestionError("The PDF has no pages.")
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError("The PDF is corrupt or unreadable.") from exc


def _check_docx(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise IngestionError("The file is a ZIP archive but not a Word document.")
        docx.Document(io.BytesIO(data))
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError("The Word document is corrupt or unreadable.") from exc


def _check_csv(data: bytes) -> None:
    rows = list(csv.reader(io.StringIO(decode_text(data))))
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if len(rows) < 2:
        raise IngestionError("The CSV needs a header row and at least one data row.")
    width = len(rows[0])
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != width:
            raise IngestionError(
                f"CSV row {number} has {len(row)} columns, but the header has {width}."
            )


def validate_upload(raw_filename: str, data: bytes, max_bytes: int) -> ValidatedFile:
    filename = sanitize_filename(raw_filename)
    file_type = ALLOWED_EXTENSIONS.get(_extension(filename))
    if file_type is None:
        raise IngestionError("Unsupported file type. Upload a PDF, DOCX, TXT or CSV file.")
    if not data:
        raise IngestionError("The file is empty.")
    if len(data) > max_bytes:
        raise IngestionError(f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.")

    sniffed = _sniff(data)
    expected = {
        FileType.PDF: "pdf",
        FileType.DOCX: "zip",
        FileType.TXT: "text",
        FileType.CSV: "text",
    }
    if sniffed != expected[file_type]:
        raise IngestionError(f"The file content doesn't match its .{file_type.value} extension.")

    if file_type is FileType.PDF:
        _check_pdf(data)
    elif file_type is FileType.DOCX:
        _check_docx(data)
    elif file_type is FileType.CSV:
        _check_csv(data)
    else:
        decode_text(data)  # raises if the encoding can't be determined

    return ValidatedFile(
        file_type=file_type,
        filename=filename,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
    )
