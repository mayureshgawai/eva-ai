from __future__ import annotations

from sqlalchemy import select

from database.models import Permission
from database.repositories.base import BaseRepository


class PermissionRepository(BaseRepository[Permission]):
    model = Permission

    async def get_by_scope(self, scope: str) -> Permission | None:
        result = await self.session.execute(select(Permission).where(Permission.scope == scope))
        return result.scalars().first()
