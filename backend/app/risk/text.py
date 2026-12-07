"""Text normalisation shared by the seed checks and the code matcher (ADR-051)."""


def normalise(text: str) -> str:
    """Lower case, every run of punctuation or spacing turned into one space.

    "Confined-space ENTRY (LOTO)" -> "confined space entry loto". Phrases and the text
    they're matched against go through the same function, so "H2S" finds "h2s".
    """
    cleaned = "".join(ch if ch.isalnum() else " " for ch in text.casefold())
    return " ".join(cleaned.split())
