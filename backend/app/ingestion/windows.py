"""Short windows of a chunk's text, each embedded on its own (ADR-093).

A 400-token chunk gets one vector, so a single fact in it (a wind speed, a time) is
averaged away with everything around it. Search therefore also compares the question with
windows of about 110 tokens and ranks a chunk by its best one. The chunk stays what the
assistant reads and cites; windows only help to find and rerank it.
"""

import re

# Stored on each window. Raise WINDOW_VERSION when `chunk_windows` changes, then run
# `make embed-windows`. STARTER_VERSION marks the copies migration 0014 made.
STARTER_VERSION = 0
WINDOW_VERSION = 1

TARGET_CHARS = 450  # about 110 tokens
MAX_WINDOW_CHARS = 900  # a "sentence" longer than this (a table, a list) is cut up
_MAX_OVERLAP_CHARS = 200  # the last sentence is repeated in the next window if this short
_MAX_LABEL_CHARS = 80

_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")


def _pieces(body: str) -> list[str]:
    """Sentences, with over-long ones cut at spaces (or anywhere, if there are none)."""
    pieces: list[str] = []
    for sentence in _SENTENCES.split(body):
        rest = sentence.strip()
        while len(rest) > MAX_WINDOW_CHARS:
            cut = rest.rfind(" ", 1, TARGET_CHARS + 1)
            cut = cut if cut > 0 else TARGET_CHARS
            pieces.append(rest[:cut])
            rest = rest[cut:].strip()
        if rest:
            pieces.append(rest)
    return pieces


def chunk_windows(filename: str, header: str, body: str) -> list[str]:
    """The texts to embed for one chunk, in order: at least one.

    Each starts with the file's name and the chunk's last section heading, so a window
    still says which report it is from.
    """
    name = filename.rsplit(".", 1)[0].replace("-", " ").replace("_", " ")[:_MAX_LABEL_CHARS]
    prefix = f"{name} › {header.split(' › ')[-1][:_MAX_LABEL_CHARS]}\n"
    windows: list[str] = []
    current: list[str] = []
    for piece in _pieces(body):
        if current and sum(map(len, current)) + len(piece) > TARGET_CHARS:
            windows.append(" ".join(current))
            last = current[-1]
            current = [last] if len(last) < _MAX_OVERLAP_CHARS else []
        current.append(piece)
    windows.append(" ".join(current))
    return [prefix + window for window in windows]
