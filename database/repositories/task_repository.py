from __future__ import annotations

from sqlalchemy import select

from database.models import Task
from database.repositories.base import BaseRepository


class TaskRepository(BaseRepository[Task]):
    model = Task

    async def get_by_status(self, status: str) -> list[Task]:
        result = await self.session.execute(select(Task).where(Task.status == status))
        return list(result.scalars().all())

    async def update_status(
        self, task: Task, status: str, result: str | None = None, error: str | None = None
    ) -> Task:
        task.status = status
        if result is not None:
            task.result = result
        if error is not None:
            task.error = error
        await self.session.commit()
        await self.session.refresh(task)
        return task
