"""Text decoding and normalization shared by the extractors."""

import re
import unicodedata

from charset_normalizer import from_bytes

from app.ingestion.types import IngestionError

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Spaces and tabs only: NFKC (applied first) already turns no-break spaces into spaces.
_SPACES = re.compile(r"[ \t]+")
# "12", "Page 12", "12 of 40", "12/40": a page number on its own.
PAGE_NUMBER = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$", re.IGNORECASE)


def decode_text(data: bytes) -> str:
    """Decode TXT/CSV bytes with encoding detection (UTF-8 BOM, cp1252, latin-1, ...)."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    best = from_bytes(data).best()
    if best is None:
        raise IngestionError("The text file's character encoding couldn't be determined.")
    return str(best)


def normalize(text: str) -> str:
    """NFKC, drop control characters, collapse runs of spaces. Keeps newlines."""
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL.sub("", text)
    lines = (_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return "\n".join(lines).strip()


def join_wrapped_lines(lines: list[str]) -> str:
    """Join visually wrapped lines into one paragraph, repairing end-of-line hyphenation."""
    out = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if out.endswith("-") and out[-2:-1].isalpha() and line[:1].islower():
            out = out[:-1] + line  # "equip-" + "ment" -> "equipment"
        elif out.endswith("-") and line[:1].islower():
            out += line  # "2-" + "inch" -> "2-inch": a number's hyphen is real
        else:
            out = f"{out} {line}" if out else line
    return out
