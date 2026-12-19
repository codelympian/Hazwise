"""A rate limit value, written in .env as "<count>/<period>" (ADR-092).

Examples: "20/10m" (20 per 10 minutes), "5/h", "60/1h", "10/30s", "3/1d". "off" or a
count of 0 means no limit. Kept free of app imports, so config.py can use it.
"""

import math
import re
from dataclasses import dataclass

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_PATTERN = re.compile(r"^(\d+)/(\d*)([smhd])$")


@dataclass(frozen=True)
class Rate:
    count: int
    window_s: int

    @property
    def enabled(self) -> bool:
        return self.count > 0


def parse_rate(text: object) -> Rate:
    if isinstance(text, Rate):
        return text
    value = re.sub(r"\s+", "", str(text)).lower()
    if value == "off":
        return Rate(count=0, window_s=1)
    match = _PATTERN.match(value)
    if match is None or match.group(2) == "0":
        raise ValueError(f"rate limit {text!r} must look like 20/10m, 5/h or off")
    count, amount, unit = match.groups()
    return Rate(count=int(count), window_s=int(amount or 1) * _UNITS[unit])


def describe_wait(seconds: float) -> str:
    """'45 seconds', '1 minute', '10 minutes': whole minutes from 60 s up, rounded up."""
    whole = max(1, math.ceil(seconds))
    if whole < 60:
        return f"{whole} second" + ("s" if whole != 1 else "")
    minutes = math.ceil(whole / 60)
    return f"{minutes} minute" + ("s" if minutes != 1 else "")
