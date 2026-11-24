"""Small in-memory test documents for every supported format."""

import io
from collections.abc import Sequence

import docx
import pymupdf


def make_pdf(
    pages: Sequence[Sequence[tuple[str, float, bool]]], password: str | None = None
) -> bytes:
    """pages = [[(text, font_size, bold), ...], ...]"""
    pdf = pymupdf.open()
    for lines in pages:
        page = pdf.new_page()
        y = 72.0
        for text, size, bold in lines:
            page.insert_text((72, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size * 1.6
    if password:
        data = pdf.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password
        )
    else:
        data = pdf.tobytes()
    pdf.close()
    return bytes(data)


def make_docx(build) -> bytes:  # type: ignore[no-untyped-def]
    document = docx.Document()
    build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


SAMPLE_TXT = b"""Near Miss Report NM-9001
========================

Report No: NM-9001
Date of Incident: 2025-02-11
Site: Test Site (fictional)
Actual Severity: 1

1. Summary

Hot work was stopped when the gas detector alarmed at 12% LEL near the fuel transfer line.

2. Lessons Learned

A gas test is only valid for the conditions at the time it was taken.
"""
