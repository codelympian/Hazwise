"""Heading heuristics shared by the PDF and TXT extractors."""

import re

# "3", "3.2", "3.2.1" followed by a capitalised title, e.g. "3.2 Root Cause".
NUMBERED_HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([A-Z][^\n]{1,90})$")


def numbered_heading_level(line: str) -> int | None:
    """Depth of a numbered heading ("3" -> 1, "3.2" -> 2), or None if it isn't one."""
    match = NUMBERED_HEADING.match(line.strip())
    if not match or match.group(2).rstrip().endswith((".", ",", ";")):
        return None
    words = match.group(2).split()
    if len(words) > 12:  # a numbered *sentence*, not a title
        return None
    return match.group(1).count(".") + 1


def looks_like_caps_heading(line: str) -> bool:
    """Short ALL-CAPS lines such as 'ROOT CAUSE ANALYSIS'."""
    stripped = line.strip()
    letters = [ch for ch in stripped if ch.isalpha()]
    return (
        3 <= len(stripped) <= 70
        and len(letters) >= 3
        and stripped.upper() == stripped
        and not stripped.endswith(".")
    )


# "Site: Kestrel Bay" style form fields, and bullet items. Both stand alone as paragraphs.
LABEL_LINE = re.compile(r"^[A-Z][A-Za-z0-9 /()&\-]{1,40}:\s+\S")
BULLET_LINE = re.compile(r"^\s*([-•*]|\d+\))\s+\S")


def is_standalone_line(line: str) -> bool:
    return bool(LABEL_LINE.match(line) or BULLET_LINE.match(line))
