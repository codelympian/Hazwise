"""Seed two fictional demo organizations, their demo logins and sites: `make seed`.

Idempotent: running it twice leaves one copy of each org, user and site. Demo logins
are documented in the README and are for local demos only.

Then it loads the SYNTHETIC corpus: org A gets the full dataset and org B a small
separate set (see app/seed_documents.py). Use --no-documents to skip that step.
"""

import asyncio
import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.core.security import hash_password
from app.db.models import Organization, Site, User
from app.db.session import get_engine, get_sessionmaker
from app.logging_config import configure_logging, get_logger
from app.risk.coding import recode_incidents
from app.risk.seeding import backfill_risk_knowledge


@dataclass(frozen=True)
class DemoUser:
    email: str
    full_name: str
    role: Role


@dataclass(frozen=True)
class DemoSite:
    """A canonical site; aliases are what the documents also call it (ADR-042)."""

    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class DemoOrg:
    slug: str
    name: str
    users: tuple[DemoUser, ...]
    sites: tuple[DemoSite, ...]


DEMO_ORGS = (
    DemoOrg(
        slug="kestrel-energy-demo",
        name="Kestrel Energy (fictional demo org A)",
        users=(
            DemoUser("admin@kestrel.example", "Ada Okafor (demo)", Role.ADMIN),
            DemoUser("reviewer@kestrel.example", "Ravi Menon (demo)", Role.REVIEWER),
            DemoUser("engineer@kestrel.example", "Elena Petrova (demo)", Role.ENGINEER),
        ),
        sites=(
            DemoSite("Kestrel Bay Refinery (fictional)", ("KBR",)),
            DemoSite("Northmoor Gas Terminal (fictional)", ("NGT",)),
            DemoSite("Halden Chemical Works (fictional)", ("HCW",)),
        ),
    ),
    DemoOrg(
        slug="harrow-petrochem-demo",
        name="Harrow Petrochem (fictional demo org B)",
        users=(
            DemoUser("admin@harrow.example", "Ben Adeyemi (demo)", Role.ADMIN),
            DemoUser("engineer@harrow.example", "Grace Lin (demo)", Role.ENGINEER),
        ),
        sites=(DemoSite("Ridgeway Polymer Plant (fictional)"),),
    ),
)


async def seed_orgs(session: AsyncSession, password: str) -> dict[str, Organization]:
    password_hash = hash_password(password)
    orgs: dict[str, Organization] = {}
    for demo in DEMO_ORGS:
        org = (
            await session.execute(select(Organization).where(Organization.slug == demo.slug))
        ).scalar_one_or_none()
        if org is None:
            org = Organization(slug=demo.slug, name=demo.name)
            session.add(org)
            await session.flush()
        orgs[demo.slug] = org

        for demo_user in demo.users:
            user = (
                await session.execute(select(User).where(User.email == demo_user.email))
            ).scalar_one_or_none()
            if user is None:
                session.add(
                    User(
                        org_id=org.id,
                        email=demo_user.email,
                        full_name=demo_user.full_name,
                        password_hash=password_hash,
                        role=demo_user.role.value,
                        show_technical_details=True,
                    )
                )
            else:
                # Demo accounts show how the app works, so they show technical details
                # (ADR-090). Set to a constant: seeding again is harmless.
                user.show_technical_details = True

        existing_sites = set(
            (await session.execute(select(Site.name).where(Site.org_id == org.id))).scalars()
        )
        for demo_site in demo.sites:
            if demo_site.name not in existing_sites:
                session.add(
                    Site(org_id=org.id, name=demo_site.name, aliases=list(demo_site.aliases))
                )
    await session.commit()
    return orgs


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=False)
    log = get_logger("app.seed")
    async with get_sessionmaker()() as session:
        orgs = await seed_orgs(session, settings.demo_password)
        log.info("seed_orgs_complete", orgs=[org.name for org in orgs.values()])
        # Every org, demo or registered: new orgs get the knowledge, and existing ones
        # pick up YAML additions without losing admin edits (ADR-050).
        gained = await backfill_risk_knowledge(session)
        # The taxonomy may have changed: incident codes follow it (ADR-053).
        recoded = await recode_incidents(session)
        await session.commit()
        log.info("risk_knowledge_seeded", orgs_gaining_rules=gained, incidents_recoded=recoded)
        if "--no-documents" not in sys.argv:
            from app.seed_documents import seed_documents

            counts = await seed_documents(session)
            log.info("documents_queued_for_processing", **counts)
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
