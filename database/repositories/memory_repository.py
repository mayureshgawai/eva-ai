from __future__ import annotations

from sqlalchemy import select

from database.models import Memory
from database.repositories.base import BaseRepository


class MemoryRepository(BaseRepository[Memory]):
    model = Memory

    async def get_by_type(self, memory_type: str, limit: int = 100) -> list[Memory]:
        result = await self.session.execute(
            select(Memory)
            .where(Memory.memory_type == memory_type)
            .order_by(Memory.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
