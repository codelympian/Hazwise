from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.repositories.base import OrgScopedRepository


class UserRepository(OrgScopedRepository[User]):
    """Users inside the caller's organization."""

    model = User


async def find_user_by_email_for_login(session: AsyncSession, email: str) -> User | None:
    """The one deliberately unscoped lookup by email.

    At login, and when someone asks for a password reset, we don't know the org yet.
    This returns only the matching user's own row. It is used solely to verify
    credentials and, in the worker, to address a reset email (ADR-091).
    """
    result = await session.execute(select(User).where(User.email == email.lower()))
    return result.scalar_one_or_none()
