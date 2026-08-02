from __future__ import annotations

from sqlalchemy import select

from database.models import ToolExecution
from database.repositories.base import BaseRepository


class ToolExecutionRepository(BaseRepository[ToolExecution]):
    model = ToolExecution

    async def get_by_task(self, task_id: str) -> list[ToolExecution]:
        result = await self.session.execute(
            select(ToolExecution).where(ToolExecution.task_id == task_id).order_by(ToolExecution.started_at)
        )
        return list(result.scalars().all())
