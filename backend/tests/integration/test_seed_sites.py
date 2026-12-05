"""The demo seed gives each org its canonical sites (ADR-042), exactly once."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Site
from app.seed import seed_orgs


async def test_seed_creates_each_orgs_sites_once(session: AsyncSession) -> None:
    orgs = await seed_orgs(session, get_settings().demo_password)
    await seed_orgs(session, get_settings().demo_password)  # idempotent

    rows = (await session.execute(select(Site))).scalars().all()
    by_org: dict[str, dict[str, list[str]]] = {}
    for slug, org in orgs.items():
        by_org[slug] = {s.name: s.aliases for s in rows if s.org_id == org.id}

    assert by_org["kestrel-energy-demo"] == {
        "Kestrel Bay Refinery (fictional)": ["KBR"],
        "Northmoor Gas Terminal (fictional)": ["NGT"],
        "Halden Chemical Works (fictional)": ["HCW"],
    }
    # Org B's sites are its own: no org A site leaks into it.
    assert by_org["harrow-petrochem-demo"] == {"Ridgeway Polymer Plant (fictional)": []}
