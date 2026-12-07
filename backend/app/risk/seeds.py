"""The risk knowledge seeds: taxonomy, safeguard checks, rules and matrix (spec §7.1–7.3).

They live as YAML in `seed/` and are copied into each org's tables by `make seed`
(ADR-050). Rules are data, never prompt text: changing one needs no code change.

Two layers of checks, so a broken seed fails loudly before it reaches a database:
- Pydantic: shapes, the 1-5 scale, code formats, no unknown keys (a typo like
  `same_zon` would otherwise silently drop a condition).
- `_problems` (with `rule_problems` and `matrix_problems`, which the API reuses for
  admin edits): what one field can't see on its own. References between files exist,
  codes are unique, each rule is a real interaction or a missing safeguard
  (ADR-048), and every score the matrix can produce lands in exactly one band.
"""

from collections import Counter
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.risk.text import normalise

SEED_DIR = Path(__file__).with_name("seed")
SEED_FILES = ("activities", "hazards", "controls", "rules", "matrix")

RiskLevel = Literal["Low", "Medium", "High", "Critical"]
RISK_LEVELS: tuple[RiskLevel, ...] = ("Low", "Medium", "High", "Critical")
SCALE = range(1, 6)
# Only these scores exist: 17, 18 and 19 aren't a product of two numbers from 1 to 5.
POSSIBLE_SCORES = sorted({s * lk for s in SCALE for lk in SCALE})

Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=60)]
RuleId = Annotated[str, StringConstraints(pattern=r"^R-[A-Z0-9]+(-[A-Z0-9]+)*$", max_length=40)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Scale = Annotated[int, Field(ge=1, le=5)]
Score = Annotated[int, Field(ge=1, le=25)]


class SeedError(ValueError):
    """The seeds are invalid. The message lists every problem found."""


class _Seed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ActivityHazard(_Seed):
    hazard: Code
    rationale: Text


class Activity(_Seed):
    code: Code
    name: Text
    description: Text
    synonyms: list[Text] = []
    hazards: list[ActivityHazard] = Field(min_length=1)


class Hazard(_Seed):
    code: Code
    name: Text
    description: Text
    synonyms: list[Text] = []


class SafetyControl(_Seed):
    """A safeguard check a job can confirm, e.g. "isolation verified" (ADR-048)."""

    code: Code
    name: Text
    description: Text


class Conditions(_Seed):
    same_zone: bool = False
    time_overlap: bool = False


class RuleWhen(_Seed):
    activities_all: list[Code] = Field(min_length=1)
    activities_any: list[Code] = []
    any_other_activity: bool = False  # "personnel below a lift": any other activity at all
    controls_missing_any: list[Code] = []
    conditions: Conditions = Conditions()

    @property
    def has_partner(self) -> bool:
        return bool(self.activities_any) or self.any_other_activity


class Rule(_Seed):
    id: RuleId
    name: Text
    when: RuleWhen
    hazard: Code
    base_severity: Scale
    base_likelihood: Scale
    rationale: Text
    suggested_controls: list[Text] = Field(min_length=1)
    is_active: bool = True  # admins switch rules off rather than delete them (ADR-050)


class SeverityLevel(_Seed):
    level: Scale
    label: Text
    people: Text
    environment: Text
    asset: Text


class LikelihoodLevel(_Seed):
    level: Scale
    label: Text
    description: Text


class Band(_Seed):
    level: RiskLevel
    min: Score
    max: Score


class Matrix(_Seed):
    severity: list[SeverityLevel]
    likelihood: list[LikelihoodLevel]
    bands: list[Band]


class RiskSeeds(_Seed):
    activities: list[Activity]
    hazards: list[Hazard]
    controls: list[SafetyControl]
    rules: list[Rule]
    matrix: Matrix


# ------------------------------------------------------------------ checks


def _duplicates(kind: str, codes: Iterable[str]) -> list[str]:
    return [f"duplicate {kind} '{code}'" for code, n in Counter(codes).items() if n > 1]


def _unknown(where: str, kind: str, codes: Iterable[str], known: set[str]) -> list[str]:
    return [f"{where}: unknown {kind} '{code}'" for code in codes if code not in known]


def _shared_phrases(kind: str, entries: Iterable[Activity | Hazard]) -> list[str]:
    """A phrase (name or synonym, once normalised) that two codes claim would give both
    codes wherever it appears (ADR-051)."""
    owners: dict[str, set[str]] = {}
    for entry in entries:
        for phrase in {normalise(p) for p in (entry.name, *entry.synonyms)}:
            owners.setdefault(phrase, set()).add(entry.code)
    return [
        f"{kind} phrase '{phrase}' belongs to {' and '.join(sorted(codes))}"
        for phrase, codes in sorted(owners.items())
        if len(codes) > 1
    ]


def rule_problems(
    rule: Rule, activities: set[str], hazards: set[str], controls: set[str]
) -> list[str]:
    when = rule.when
    named = [*when.activities_all, *when.activities_any]
    problems = _unknown(rule.id, "activity", named, activities)
    problems += _unknown(rule.id, "hazard", [rule.hazard], hazards)
    problems += _unknown(rule.id, "safeguard check", when.controls_missing_any, controls)
    if when.activities_any and when.any_other_activity:
        problems.append(f"{rule.id}: use activities_any or any_other_activity, not both")
    if not when.has_partner:
        if when.conditions.same_zone or when.conditions.time_overlap:
            problems.append(f"{rule.id}: same_zone and time_overlap need a second activity")
        if not when.controls_missing_any:
            # "Hot work -> fire" alone is a single-activity hazard: the taxonomy covers it.
            problems.append(f"{rule.id}: needs a second activity or a missing safeguard")
    return problems


def matrix_problems(matrix: Matrix) -> list[str]:
    problems = []
    for name, levels in (("severity", matrix.severity), ("likelihood", matrix.likelihood)):
        if sorted(item.level for item in levels) != list(SCALE):
            problems.append(f"{name} levels must be 1 to 5, once each")
    if [band.level for band in matrix.bands] != list(RISK_LEVELS):
        problems.append("bands must run Low, Medium, High, Critical, once each")
    for band in matrix.bands:
        if band.min > band.max:
            problems.append(f"band {band.level}: min is above max")
    for score in POSSIBLE_SCORES:
        hits = sum(band.min <= score <= band.max for band in matrix.bands)
        if hits == 0:
            problems.append(f"score {score} is in no band")
        elif hits > 1:
            problems.append(f"score {score} is in more than one band")
    return problems


def _problems(seeds: RiskSeeds) -> list[str]:
    activities = {a.code for a in seeds.activities}
    hazards = {h.code for h in seeds.hazards}
    controls = {c.code for c in seeds.controls}
    problems = [
        *_duplicates("activity code", (a.code for a in seeds.activities)),
        *_duplicates("hazard code", (h.code for h in seeds.hazards)),
        *_duplicates("safeguard check code", (c.code for c in seeds.controls)),
        *_duplicates("rule id", (r.id for r in seeds.rules)),
        *_shared_phrases("activity", seeds.activities),
        *_shared_phrases("hazard", seeds.hazards),
    ]
    for activity in seeds.activities:
        problems += _unknown(activity.code, "hazard", (h.hazard for h in activity.hazards), hazards)
    for rule in seeds.rules:
        problems += rule_problems(rule, activities, hazards, controls)
    return problems + matrix_problems(seeds.matrix)


def _report(problems: list[str]) -> SeedError:
    return SeedError("Invalid risk seeds:\n" + "\n".join(f"- {p}" for p in problems))


def parse_seeds(raw: dict[str, Any]) -> RiskSeeds:
    """Validate raw seed data (as loaded from YAML). Raises `SeedError` listing every problem."""
    try:
        seeds = RiskSeeds.model_validate(raw)
    except ValidationError as exc:
        raise _report(
            [
                f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
                for err in exc.errors(include_url=False)
            ]
        ) from None
    problems = _problems(seeds)
    if problems:
        raise _report(problems)
    return seeds


def load_seeds(directory: Path = SEED_DIR) -> RiskSeeds:
    raw = {
        name: yaml.safe_load((directory / f"{name}.yaml").read_text(encoding="utf-8"))
        for name in SEED_FILES
    }
    return parse_seeds(raw)


@lru_cache
def get_seeds() -> RiskSeeds:
    return load_seeds()
