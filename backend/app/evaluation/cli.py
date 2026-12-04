"""Evaluation entry point.

uv run python -m app.evaluation.cli retrieval --suite full --publish   # make eval
uv run python -m app.evaluation.cli retrieval --suite fast --min-hit10 0.8   # make eval-fast (CI)
uv run --group eval-models python -m app.evaluation.cli models --download --publish
"""

import argparse
import asyncio
import sys

from app.config import get_settings
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.logging_config import configure_logging


def main() -> None:
    parser = argparse.ArgumentParser(prog="safeops-eval")
    sub = parser.add_subparsers(dest="command", required=True)

    retrieval = sub.add_parser("retrieval", help="retrieval experiments on the eval index")
    retrieval.add_argument("--suite", choices=["fast", "full", "rerank_length"], default="full")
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

    args = parser.parse_args()
    configure_logging("WARNING", json=False)

    if args.command == "retrieval":
        from app.evaluation.retrieval import run_suite
        from app.retrieval.rerank import CrossEncoderReranker

        settings = get_settings()
        embedder = FastEmbedProvider(settings)
        reranker = CrossEncoderReranker(settings) if args.suite != "fast" else None
        reports = asyncio.run(run_suite(args.suite, embedder, reranker, args.publish))
        if args.min_hit10 is not None:
            worst = min(r["metrics"]["hit@10"] for r in reports)
            if worst < args.min_hit10:
                print(f"FAIL: hit@10 {worst} is below the floor {args.min_hit10}", file=sys.stderr)
                raise SystemExit(1)
            print(f"OK: hit@10 {worst} >= floor {args.min_hit10}")
    else:
        from app.evaluation.models import run_models

        asyncio.run(run_models(args.publish, args.download, args.only))


if __name__ == "__main__":
    main()
