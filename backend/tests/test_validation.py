import pytest

from app.db.models.document import FileType
from app.ingestion.types import IngestionError
from app.ingestion.validate import sanitize_filename, validate_upload
from tests.factories import SAMPLE_TXT, make_docx, make_pdf

MAX = 20 * 1024 * 1024


def _pdf() -> bytes:
    return make_pdf([[("Hello", 11, False)]])


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("report.pdf", _pdf(), FileType.PDF),
        ("jsa.docx", make_docx(lambda d: d.add_paragraph("Step one")), FileType.DOCX),
        ("notes.txt", SAMPLE_TXT, FileType.TXT),
        ("log.csv", b"id,site\nIL-1,Test\n", FileType.CSV),
    ],
)
def test_accepts_each_supported_format(name: str, data: bytes, expected: FileType) -> None:
    result = validate_upload(name, data, MAX)
    assert result.file_type is expected
    assert len(result.sha256) == 64
    assert result.size_bytes == len(data)


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("tool.exe", b"MZ\x90\x00", "Unsupported file type"),
        ("fake.pdf", b"MZ\x90\x00binary", "doesn't match"),  # renamed executable
        ("fake.pdf", b"just some text", "doesn't match"),
        ("fake.txt", b"%PDF-1.7 hidden pdf", "doesn't match"),
        ("archive.docx", b"PK\x03\x04not-really-a-zip", "corrupt or unreadable"),
        ("binary.txt", b"abc\x00def", "doesn't match"),
        ("empty.txt", b"", "empty"),
        ("broken.pdf", b"%PDF-1.4\n%garbage that is not a pdf", "corrupt or unreadable"),
        ("ragged.csv", b"a,b\n1,2\n3\n", "row 3 has 1 columns"),
        ("header-only.csv", b"a,b\n", "at least one data row"),
    ],
)
def test_rejects_invalid_files_with_a_clear_reason(name: str, data: bytes, message: str) -> None:
    with pytest.raises(IngestionError, match=message):
        validate_upload(name, data, MAX)


def test_rejects_encrypted_pdf() -> None:
    with pytest.raises(IngestionError, match="encrypted or password-protected"):
        validate_upload("locked.pdf", make_pdf([[("Secret", 11, False)]], password="pw123"), MAX)


def test_rejects_zip_that_is_not_a_word_document() -> None:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "hello")
    with pytest.raises(IngestionError, match="not a Word document"):
        validate_upload("sneaky.docx", buffer.getvalue(), MAX)


def test_rejects_oversized_file() -> None:
    with pytest.raises(IngestionError, match="larger than"):
        validate_upload("big.txt", b"a" * 2048, max_bytes=1024)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\x\\report.pdf", "report.pdf"),
        ("<script>alert(1)</script>.pdf", "script_.pdf"),
        ("report\x00.pdf", "report.pdf"),
        ("", "upload"),
    ],
)
def test_filename_sanitization(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected
