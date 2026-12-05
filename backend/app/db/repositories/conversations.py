"""Conversation data access. Conversations are private to their owner, so every query
is scoped by org *and* user inside the SQL: another user's conversation (same org or
not) behaves exactly like a missing one."""

import uuid
from collections.abc import Sequence

from sqlalchemy import Select, delete, select
from sqlalchemy.dialects.postgresql import insert

from app.db.models.conversation import Conversation, Feedback, Message
from app.db.repositories.base import OrgScopedRepository


class ConversationRepository(OrgScopedRepository[Conversation]):
    model = Conversation

    def _select(self) -> Select[Conversation]:
        return super()._select().where(Conversation.user_id == self.ctx.user_id)

    async def list_recent(self, *, limit: int = 50) -> Sequence[Conversation]:
        stmt = self._select().order_by(Conversation.updated_at.desc()).limit(limit)
        return (await self.session.execute(stmt)).scalars().all()

    def create(self, title: str) -> Conversation:
        conversation = Conversation(title=title, user_id=self.ctx.user_id)
        return self.add(conversation)

    async def delete(self, conversation: Conversation) -> None:
        await self.session.execute(
            delete(Conversation).where(
                Conversation.id == conversation.id, Conversation.org_id == self.ctx.org_id
            )
        )

    async def messages(self, conversation_id: uuid.UUID) -> Sequence[Message]:
        """All messages of one of the caller's conversations, oldest first."""
        stmt = (
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Message.org_id == self.ctx.org_id,
                Conversation.user_id == self.ctx.user_id,
                Message.conversation_id == conversation_id,
            )
            .order_by(Message.created_at, Message.id)
        )
        return (await self.session.execute(stmt)).scalars().all()

    async def get_message(self, message_id: uuid.UUID) -> Message | None:
        """A message in one of the caller's own conversations, else None."""
        stmt = (
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Message.id == message_id,
                Message.org_id == self.ctx.org_id,
                Conversation.user_id == self.ctx.user_id,
            )
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    def add_message(self, conversation: Conversation, **fields: object) -> Message:
        message = Message(conversation_id=conversation.id, org_id=self.ctx.org_id, **fields)
        self.session.add(message)
        return message

    async def set_feedback(self, message: Message, rating: str, comment: str | None) -> None:
        """Insert or replace the caller's rating for a message (one per user per message)."""
        stmt = insert(Feedback).values(
            id=uuid.uuid4(),
            org_id=self.ctx.org_id,
            message_id=message.id,
            user_id=self.ctx.user_id,
            rating=rating,
            comment=comment,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_feedback_message_user",
            set_={"rating": stmt.excluded.rating, "comment": stmt.excluded.comment},
        )
        await self.session.execute(stmt)

    async def get_feedback(self, message_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        """The caller's own ratings for these messages."""
        if not message_ids:
            return {}
        stmt = select(Feedback.message_id, Feedback.rating).where(
            Feedback.org_id == self.ctx.org_id,
            Feedback.user_id == self.ctx.user_id,
            Feedback.message_id.in_(message_ids),
        )
        return {row.message_id: row.rating for row in await self.session.execute(stmt)}
