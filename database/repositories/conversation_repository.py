from __future__ import annotations

from sqlalchemy import select

from database.models import Conversation
from database.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    model = Conversation

    async def get_by_task(self, task_id: str) -> list[Conversation]:
        result = await self.session.execute(
            select(Conversation).where(Conversation.task_id == task_id).order_by(Conversation.created_at)
        )
        return list(result.scalars().all())
