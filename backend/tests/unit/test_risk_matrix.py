"""Scoring with the 5x5 matrix (spec §7.3): score = severity x likelihood, banded."""

import pytest

from app.risk.matrix import score
from app.risk.seeds import get_seeds


@pytest.mark.parametrize(
    ("severity", "likelihood", "expected", "level"),
    [
        (1, 4, 4, "Low"),
        (5, 1, 5, "Medium"),
        (3, 3, 9, "Medium"),
        (5, 2, 10, "High"),
        (4, 4, 16, "High"),
        (4, 5, 20, "Critical"),
        (5, 5, 25, "Critical"),
    ],
)
def test_score_is_severity_times_likelihood_in_its_band(
    severity: int, likelihood: int, expected: int, level: str
) -> None:
    result = score(get_seeds().matrix, severity, likelihood)
    assert (result.severity, result.likelihood, result.score, result.level) == (
        severity,
        likelihood,
        expected,
        level,
    )


@pytest.mark.parametrize(("severity", "likelihood"), [(0, 3), (3, 6)])
def test_values_off_the_scale_are_refused(severity: int, likelihood: int) -> None:
    with pytest.raises(ValueError, match="1 to 5"):
        score(get_seeds().matrix, severity, likelihood)


def test_bands_come_from_the_org_matrix_not_code() -> None:
    # An admin who moves 10 into Medium sees it scored Medium (ADR-050).
    matrix = get_seeds().matrix
    edited = matrix.model_copy(
        update={
            "bands": [
                matrix.bands[0],
                matrix.bands[1].model_copy(update={"max": 10}),
                matrix.bands[2].model_copy(update={"min": 11}),
                matrix.bands[3],
            ]
        }
    )
    assert score(edited, 5, 2).level == "Medium"
