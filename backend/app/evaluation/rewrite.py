"""Follow-up rewrite evaluation (real-document brief, item 8).

In the owner's real-document test the rewrite narrowed general questions ("which
incidents involved corrosion?", "these documents") to the one report discussed before,
and dropped the site when resolving "the unit". These multi-turn cases check the
rewritten query only, on the fast model, so a run costs about a cent:

- general_after_specific: a general question after several about one incident must not
  pick up that incident's ID, site or equipment;
- vague_follow_up: "it", "the load", "that procedure" must carry the earlier incident,
  site or document into the query;
- standalone_new_topic: a new topic in the same chat must not drag the old one along.

Scoring is deterministic substring matching (case-insensitive) on the query.
"""

import json
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from app.assistant.prompt import (
    REWRITE_ANSWER_CHARS,
    REWRITE_PROMPT_VERSION,
    REWRITE_QUESTION_CHARS,
    recent_turns,
)
from app.assistant.service import check_rewrite, fallback_query, rewrite_request
from app.evaluation.dataset import REAL_LABELS, REPO_ROOT
from app.evaluation.retrieval import write_report
from app.llm.base import ChatMessage, LLMError, LLMProvider, complete

CASES = REPO_ROOT / "eval" / "rewrite_cases.jsonl"
# Replays of the owner's chats over the real documents (ADR-084, ADR-088). The rewrite
# needs no documents, so these run without the real corpus.
REAL_CASES = REAL_LABELS / "rewrite_cases.jsonl"
RewriteKind = Literal["general_after_specific", "vague_follow_up", "standalone_new_topic"]
KINDS: tuple[RewriteKind, ...] = (
    "general_after_specific",
    "vague_follow_up",
    "standalone_new_topic",
)
PROVIDER_ERROR = "provider_error"


@dataclass(frozen=True)
class RewriteCase:
    id: str
    kind: RewriteKind
    history: list[ChatMessage]
    question: str
    must_include: list[list[str]]  # every group needs at least one of its terms
    must_not_include: list[str]  # none of these may appear


@dataclass(frozen=True)
class Score:
    passed: bool
    narrowed: list[str]  # forbidden terms the query picked up
    missing: list[list[str]]  # include groups with no term in the query


@dataclass
class RewriteOutcome:
    case_id: str
    kind: RewriteKind
    query: str  # what was searched: the rewrite, or fallback_query if it failed
    failure: str | None  # why the rewrite couldn't be used
    passed: bool
    narrowed: list[str]
    missing: list[list[str]]
    cost_usd: Decimal | None
    latency_ms: int


def load_cases(path: Path = CASES) -> list[RewriteCase]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        kind = raw["kind"]
        if kind not in KINDS:
            raise ValueError(f"{raw['id']}: unknown kind {kind!r}")
        cases.append(
            RewriteCase(
                id=raw["id"],
                kind=kind,
                history=[ChatMessage(role, text) for role, text in raw["history"]],
                question=raw["question"],
                must_include=raw["must_include"],
                must_not_include=raw.get("must_not_include", []),
            )
        )
    return cases


def score(case: RewriteCase, query: str) -> Score:
    haystack = query.lower()
    narrowed = [t for t in case.must_not_include if t.lower() in haystack]
    missing = [g for g in case.must_include if not any(t.lower() in haystack for t in g)]
    return Score(not narrowed and not missing, narrowed, missing)


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def summarize(outcomes: Sequence[RewriteOutcome]) -> dict[str, Any]:
    costs = [o.cost_usd for o in outcomes if o.cost_usd is not None]
    by_kind = {}
    for kind in KINDS:
        of_kind = [o for o in outcomes if o.kind == kind]
        if of_kind:
            by_kind[kind] = f"{sum(o.passed for o in of_kind)} of {len(of_kind)}"
    return {
        "passed": f"{sum(o.passed for o in outcomes)} of {len(outcomes)}",
        "pass_rate": _rate(sum(o.passed for o in outcomes), len(outcomes)),
        "by_kind": by_kind,
        # Cases where the query picked up the earlier incident, site or topic.
        "narrowed": sum(bool(o.narrowed) for o in outcomes),
        # Vague follow-ups whose query lost what "it" referred to.
        "lost_context": sum(bool(o.missing) for o in outcomes if o.kind == "vague_follow_up"),
        "rewrite_failures": dict(Counter(o.failure for o in outcomes if o.failure)),
        "total_cost_usd": round(float(sum(costs)), 5) if len(costs) == len(outcomes) else None,
        "mean_latency_ms": round(sum(o.latency_ms for o in outcomes) / len(outcomes), 1)
        if outcomes
        else None,
    }


def publish_blockers(metrics: dict[str, Any]) -> list[str]:
    """A provider outage drops cases out of the measurement; a bad rewrite is a result."""
    errors = sum(
        n for reason, n in metrics["rewrite_failures"].items() if reason.startswith(PROVIDER_ERROR)
    )
    return [f"{errors} case(s) hit a provider error; re-run"] if errors else []


async def run_case(
    case: RewriteCase, provider: LLMProvider, *, history_messages: int
) -> RewriteOutcome:
    """Rewrite one case's question, seeing the same window of earlier turns as the app
    (`assistant_history_messages`)."""
    started = time.perf_counter()
    history = recent_turns(case.history, history_messages)
    cost: Decimal | None = Decimal(0)
    failure: str | None
    try:
        result = await complete(provider, rewrite_request(case.question, history))
    except LLMError as exc:
        query = fallback_query(case.question, history)
        failure = f"{PROVIDER_ERROR}:{type(exc).__name__}"
    else:
        cost = result.cost_usd
        check = check_rewrite(result.text, result.stop_reason)
        query = check.query or fallback_query(case.question, history)
        failure = check.reason
    s = score(case, query)
    return RewriteOutcome(
        case_id=case.id,
        kind=case.kind,
        query=query,
        failure=failure,
        passed=s.passed and failure is None,
        narrowed=s.narrowed,
        missing=s.missing,
        cost_usd=cost,
        latency_ms=round((time.perf_counter() - started) * 1000),
    )


def _is_real(cases_path: Path) -> bool:
    return cases_path.resolve().parent == REAL_LABELS.resolve()


def report_name(name: str, cases_path: Path) -> str:
    """Real-document cases publish under their own name, so a run of them never
    overwrites the synthetic result file."""
    return f"real_{name}" if _is_real(cases_path) else name


async def run_rewrite_eval(
    provider: LLMProvider, publish: bool, *, history_messages: int, cases_path: Path = CASES
) -> dict[str, Any]:
    cases = load_cases(cases_path)
    outcomes = []
    started = time.perf_counter()
    for i, case in enumerate(cases, start=1):
        o = await run_case(case, provider, history_messages=history_messages)
        outcomes.append(o)
        verdict = "ok  " if o.passed else "FAIL"
        detail = o.failure or (f"narrowed {o.narrowed}" if o.narrowed else "")
        detail = detail or (f"missing {o.missing}" if o.missing else "")
        print(
            f"  [{i}/{len(cases)}] {verdict} {o.case_id:<5} {o.query[:70]!r} {detail}", flush=True
        )
    metrics = summarize(outcomes)
    fast = provider.model_for("fast")
    report: dict[str, Any] = {
        "kind": "rewrite",
        "name": report_name(
            provider.name if provider.name == "mock" else f"{provider.name}_{fast}", cases_path
        ),
        "corpus": "real" if _is_real(cases_path) else "synthetic",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": {
            "provider": provider.name,
            "model_fast": fast,
            "rewrite_prompt_version": REWRITE_PROMPT_VERSION,
            "cases": cases_path.name,
            "history_messages": history_messages,
            "question_chars": REWRITE_QUESTION_CHARS,
            "answer_chars": REWRITE_ANSWER_CHARS,
        },
        "dataset": {kind: sum(c.kind == kind for c in cases) for kind in KINDS},
        "metrics": metrics,
        "wall_time_s": round(time.perf_counter() - started, 1),
        "per_case": [
            {**asdict(o), "cost_usd": None if o.cost_usd is None else float(o.cost_usd)}
            for o in outcomes
        ],
    }
    report["publish_blockers"] = publish_blockers(metrics)
    path = write_report(report, publish and not report["publish_blockers"])
    print(f"-> {path.name}", flush=True)
    return report
