from __future__ import annotations

from database.models import Setting
from database.repositories.base import BaseRepository


class SettingsRepository(BaseRepository[Setting]):
    model = Setting

    async def set(self, key: str, value: str) -> Setting:
        existing = await self.get(key)
        if existing is not None:
            existing.value = value
            await self.session.commit()
            await self.session.refresh(existing)
            return existing
        return await self.add(Setting(key=key, value=value))
