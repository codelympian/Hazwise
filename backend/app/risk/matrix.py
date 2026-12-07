"""Scoring with an org's 5x5 risk matrix (spec §7.3).

Score = severity x likelihood; the level comes from the org's bands, which admins can
edit (ADR-050), so nothing here hard-codes "10 is High".
"""

from dataclasses import dataclass

from app.risk.seeds import SCALE, Matrix, RiskLevel


@dataclass(frozen=True)
class RiskScore:
    severity: int
    likelihood: int
    score: int
    level: RiskLevel


def score(matrix: Matrix, severity: int, likelihood: int) -> RiskScore:
    if severity not in SCALE or likelihood not in SCALE:
        raise ValueError("Severity and likelihood must each be 1 to 5.")
    value = severity * likelihood
    for band in matrix.bands:
        if band.min <= value <= band.max:
            return RiskScore(severity, likelihood, value, band.level)
    # Unreachable for a validated matrix: every possible score is in exactly one band.
    raise ValueError(f"Score {value} is in no band of this matrix.")
