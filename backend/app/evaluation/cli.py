"""Evaluation entry point.

uv run python -m app.evaluation.cli retrieval --suite full --publish   # make eval
uv run python -m app.evaluation.cli retrieval --suite fast --min-hit10 0.8   # make eval-fast (CI)
uv run --group eval-models python -m app.evaluation.cli models --download --publish
uv run python -m app.evaluation.cli assistant --limit 12      # make eval-assistant-smoke
uv run python -m app.evaluation.cli assistant --publish       # make eval-assistant (real provider)
uv run python -m app.evaluation.cli extraction --limit 12     # make eval-extraction-smoke
uv run python -m app.evaluation.cli extraction --publish      # make eval-extraction (real provider)
uv run python -m app.evaluation.cli risk --publish --gate     # make eval-risk (also in CI)
uv run python -m app.evaluation.cli codes --publish --gate    # make eval-codes (also in CI)

Real public reports (ADR-084; scripts/download_real.py first), make eval-real:
uv run python -m app.evaluation.cli retrieval --suite real \
    --corpus ../data/real --cases ../eval/real/retrieval_cases.jsonl
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path

from app.config import get_settings
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.evaluation.dataset import CORPUS_ROOT, DEFAULT_CASES
from app.logging_config import configure_logging
from app.retrieval.types import RERANKED_MODES


def _existing(kind: str) -> Callable[[str], Path]:
    """An argparse type: the path, resolved, or a usage error if it doesn't exist."""

    def check(value: str) -> Path:
        path = Path(value).resolve()
        if not path.exists():
            raise argparse.ArgumentTypeError(f"{kind} not found: {path}")
        return path

    return check


def _corpus_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--corpus",
        type=_existing("corpus folder"),
        default=CORPUS_ROOT,
        help="folder of documents to index (default: the synthetic corpus, org A)",
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="hazwise-eval")
    sub = parser.add_subparsers(dest="command", required=True)

    retrieval = sub.add_parser("retrieval", help="retrieval experiments on the eval index")
    retrieval.add_argument(
        "--suite",
        choices=["fast", "full", "rerank_length", "real", "blend", "windows"],
        default="full",
    )
    _corpus_option(retrieval)
    retrieval.add_argument(
        "--cases",
        type=_existing("case file"),
        default=DEFAULT_CASES,
        help="retrieval cases (default: eval/retrieval_cases.jsonl)",
    )
    retrieval.add_argument(
        "--publish", action="store_true", help="also write to eval/results/published/"
    )
    retrieval.add_argument(
        "--min-hit10", type=float, default=None, help="exit non-zero if hit@10 is below this"
    )

    models = sub.add_parser("models", help="embedding model comparison (vector search only)")
    models.add_argument("--publish", action="store_true")
    models.add_argument(
        "--download", action="store_true", help="allow downloading the comparison models"
    )
    models.add_argument("--only", nargs="*", choices=["bge-small", "bge-base", "bge-m3"])

    assistant = sub.add_parser(
        "assistant", help="refusal, citation, grounding and injection eval of the assistant"
    )
    assistant.add_argument(
        "--publish", action="store_true", help="also write to eval/results/published/"
    )
    assistant.add_argument(
        "--limit", type=int, default=None, help="run a spread sample of this many cases"
    )
    _corpus_option(assistant)
    assistant.add_argument(
        "--cases",
        type=_existing("case file"),
        default=None,
        help="cases in the retrieval format with optional `forbidden` (default: the "
        "retrieval questions plus the injection cases)",
    )

    extraction = sub.add_parser(
        "extraction", help="incident extraction vs ground truth: reports, CSV rows, merged"
    )
    extraction.add_argument(
        "--publish", action="store_true", help="also write to eval/results/published/"
    )
    extraction.add_argument(
        "--limit", type=int, default=None, help="extract only this many reports (messy first)"
    )
    extraction.add_argument(
        "--fresh", action="store_true", help="ignore cached model replies and call the model again"
    )
    _corpus_option(extraction)
    extraction.add_argument(
        "--truth",
        type=_existing("ground-truth file"),
        default=None,
        help="incidents ground truth (default: data/synthetic/ground_truth/incidents.jsonl)",
    )

    risk = sub.add_parser("risk", help="risk rules vs job scenarios: precision, recall, traps")
    risk.add_argument(
        "--publish", action="store_true", help="also write to eval/results/published/"
    )
    risk.add_argument(
        "--gate",
        action="store_true",
        help="exit non-zero below the spec targets (recall >= 0.90, no trap false positives)",
    )

    codes = sub.add_parser("codes", help="incident activity/hazard codes vs expected codes")
    codes.add_argument(
        "--publish", action="store_true", help="also write to eval/results/published/"
    )
    codes.add_argument(
        "--gate", action="store_true", help="exit non-zero below the incident-set floors"
    )

    rewrite = sub.add_parser(
        "rewrite", help="follow-up rewrite: general questions stay general, context carries"
    )
    rewrite.add_argument(
        "--publish", action="store_true", help="also write to eval/results/published/"
    )
    rewrite.add_argument(
        "--cases",
        type=_existing("cases file"),
        default=None,
        help="multi-turn rewrite cases (default: eval/rewrite_cases.jsonl)",
    )

    args = parser.parse_args()
    configure_logging("WARNING", json=False)
    if args.command == "rewrite":  # fast model only: no embedder, no database
        run_rewrite(args.publish, args.cases)
        return
    if args.command == "risk":  # no models, no database: skip the embedder import cost
        run_risk(args.publish, gate=args.gate)
        return
    if args.command == "codes":
        run_codes(args.publish, gate=args.gate)
        return

    if args.command == "retrieval":
        from app.evaluation.retrieval import run_suite
        from app.retrieval.rerank import CrossEncoderReranker

        settings = get_settings()
        embedder = FastEmbedProvider(settings)
        reranker = CrossEncoderReranker(settings)
        reports = asyncio.run(
            run_suite(args.suite, embedder, reranker, args.publish, args.cases, args.corpus)
        )
        if args.min_hit10 is not None:
            worst = min(r["metrics"]["hit@10"] for r in reports)
            if worst < args.min_hit10:
                print(f"FAIL: hit@10 {worst} is below the floor {args.min_hit10}", file=sys.stderr)
                raise SystemExit(1)
            print(f"OK: hit@10 {worst} >= floor {args.min_hit10}")
    elif args.command == "assistant":
        run_assistant(args.publish, args.limit, args.cases, args.corpus)
    elif args.command == "extraction":
        run_extraction(args.publish, args.limit, args.truth, args.corpus, fresh=args.fresh)
    else:
        from app.evaluation.models import run_models

        asyncio.run(run_models(args.publish, args.download, args.only))


def run_assistant(publish: bool, limit: int | None, cases: Path | None, corpus: Path) -> None:
    from app.evaluation.assistant import run_assistant_eval
    from app.llm.base import LLMConfigError
    from app.llm.factory import get_llm_provider
    from app.retrieval.rerank import CrossEncoderReranker

    settings = get_settings()
    try:
        provider = get_llm_provider()
    except LLMConfigError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    if publish and (provider.name == "mock" or limit is not None):
        # Published numbers feed the README: never from mock output or a partial run.
        print("FAIL: --publish needs a real provider and the full case set.", file=sys.stderr)
        raise SystemExit(2)
    embedder = FastEmbedProvider(settings)
    reranker = CrossEncoderReranker(settings) if settings.retrieval_mode in RERANKED_MODES else None
    print(
        f"Assistant eval with {provider.name} "
        f"(strong={provider.model_for('strong')}, fast={provider.model_for('fast')}) ...",
        flush=True,
    )
    report = asyncio.run(
        run_assistant_eval(provider, embedder, reranker, publish, limit, cases, corpus)
    )
    print(json.dumps(report["metrics"], indent=2))
    if publish and report["publish_blockers"]:
        print("FAIL: not published: " + "; ".join(report["publish_blockers"]), file=sys.stderr)
        raise SystemExit(1)


def run_rewrite(publish: bool, cases: Path | None) -> None:
    from app.evaluation.rewrite import CASES, run_rewrite_eval
    from app.llm.base import LLMConfigError
    from app.llm.factory import get_llm_provider

    try:
        provider = get_llm_provider()
    except LLMConfigError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    if publish and provider.name == "mock":
        print("FAIL: --publish needs a real provider.", file=sys.stderr)
        raise SystemExit(2)
    print(f"Rewrite eval with {provider.name} (fast={provider.model_for('fast')}) ...", flush=True)
    history = get_settings().assistant_history_messages
    report = asyncio.run(
        run_rewrite_eval(provider, publish, history_messages=history, cases_path=cases or CASES)
    )
    print(json.dumps(report["metrics"], indent=2))
    if publish and report["publish_blockers"]:
        print("FAIL: not published: " + "; ".join(report["publish_blockers"]), file=sys.stderr)
        raise SystemExit(1)


def run_extraction(
    publish: bool, limit: int | None, truth: Path | None, corpus: Path, *, fresh: bool
) -> None:
    from app.evaluation.extraction import GROUND_TRUTH, run_extraction_eval
    from app.llm.base import LLMConfigError
    from app.llm.factory import get_llm_provider

    try:
        provider = get_llm_provider()
    except LLMConfigError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    if publish and (provider.name == "mock" or limit is not None):
        print("FAIL: --publish needs a real provider and every report.", file=sys.stderr)
        raise SystemExit(2)
    print(f"Extraction eval with {provider.name} (fast={provider.model_for('fast')}) ...")
    report = asyncio.run(
        run_extraction_eval(
            provider,
            publish=publish,
            limit=limit,
            use_cache=not fresh,
            truth_path=truth or GROUND_TRUTH,
            corpus=corpus,
        )
    )
    m = report["metrics"]
    for source in ("report", "csv", "merged"):
        s = m[source]
        print(
            f"{source:<7} cases={s['cases']} failed={s['failed']} facts={s['facts_overall']} "
            f"narrative_f1={s['narrative_mean']} outcomes={s['fact_outcomes']}"
        )
    print("messy:", sum(c["ok"] for c in m["messy"]), "of", len(m["messy"]), "ok")
    print("cost:", json.dumps(m["cost"]))


def run_risk(publish: bool, *, gate: bool) -> None:
    from app.evaluation.risk import CI_MIN_RECALL, run_risk_eval

    report = run_risk_eval(publish=publish)
    m = report["metrics"]
    print(
        f"cases={m['cases']} correct={m['cases_correct']} precision={m['precision']} "
        f"recall={m['recall']} trap_false_positives={m['trap_false_positives']} "
        f"(of {m['trap_cases']} trap cases) assumed={m['assumed_firings']}"
    )
    for case in report["per_case"]:
        if not case["correct"]:
            note = f" [{case['limitation']}]" if case["limitation"] else ""
            print(f"  {case['id']}: missed {case['missed']} extra {case['extra']}{note}")
    if gate:
        recall = m["recall"] or 0.0
        if recall < CI_MIN_RECALL or m["trap_false_positives"]:
            print(
                f"FAIL: needs recall >= {CI_MIN_RECALL} and no trap false positives.",
                file=sys.stderr,
            )
            raise SystemExit(1)
        print(f"OK: recall {recall} >= {CI_MIN_RECALL}, no trap false positives")


def run_codes(publish: bool, *, gate: bool) -> None:
    from app.evaluation.codes import CI_FLOORS, KINDS, run_codes_eval

    report = run_codes_eval(publish=publish)
    failures = []
    for part in ("incidents", "phrases"):
        for kind in KINDS:
            m = report[part][kind]
            print(
                f"{part:<9} {kind:<8} precision={m['precision']} recall={m['recall']} "
                f"exact={m['exact']}/{report[part]['cases']}"
            )
            if part == "incidents":
                failures += [
                    f"{kind} {name} {m[name]} < {floor}"
                    for name, floor in CI_FLOORS.items()
                    if (m[name] or 0.0) < floor
                ]
    if gate:
        if failures:
            print("FAIL: " + "; ".join(failures), file=sys.stderr)
            raise SystemExit(1)
        print(f"OK: incident codes at or above {CI_FLOORS}")


if __name__ == "__main__":
    main()
