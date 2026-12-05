"""Backfill incident extraction: `make extract` (ARGS="--dry-run", "--force", "--org slug").

Queues an extraction job for each ready incident source that hasn't been extracted
yet (every one with --force), logs first. The worker does the work. With a real
provider this costs money, so --dry-run prints what would be queued and an
estimate first.
"""

import argparse
import asyncio
from collections import Counter
from decimal import Decimal

from arq import create_pool
from arq.connections import RedisSettings

from app.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.incidents.service import REPORT_TYPES, pending_documents
from app.llm.base import Usage
from app.llm.factory import get_llm_provider
from app.llm.pricing import estimate_cost
from app.worker.extract import enqueue_extraction

# A generous per-report allowance (prompt + document + schema in; JSON with quotes out).
TOKENS_PER_REPORT = Usage(input_tokens=4_000, output_tokens=2_500)


async def main(org: str | None, force: bool, dry_run: bool) -> None:
    async with get_sessionmaker()() as session:
        docs = await pending_documents(session, org_slug=org, force=force)
    reports = sum(1 for d in docs if d.doc_type in REPORT_TYPES)
    provider = get_llm_provider()
    model = provider.model_for("fast")
    per_report = estimate_cost(model, TOKENS_PER_REPORT)

    print(f"Documents to extract: {len(docs)} ({dict(Counter(d.doc_type for d in docs))})")
    if per_report is None:
        print(f"Model calls: {reports} on {provider.name}/{model} (no price in pricing.yaml)")
    else:
        total = (per_report * reports).quantize(Decimal("0.01"))
        print(f"Model calls: {reports} on {provider.name}/{model}, estimated at most ${total}")
    if dry_run or not docs:
        print("Nothing queued." if not docs else "Dry run: nothing queued.")
        await get_engine().dispose()
        return

    redis = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    queued = 0
    for doc in docs:
        queued += await enqueue_extraction(
            redis, doc.id, doc.doc_type, doc.processed_at, force=force
        )
    await redis.aclose()
    await get_engine().dispose()
    print(f"Queued {queued} job(s); {len(docs) - queued} already queued or recently run.")
    print("Follow progress with `make logs`.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--org", help="Only this organization (slug)")
    parser.add_argument("--force", action="store_true", help="Re-extract documents already done")
    parser.add_argument("--dry-run", action="store_true", help="Show what would run, queue nothing")
    args = parser.parse_args()
    asyncio.run(main(args.org, args.force, args.dry_run))
