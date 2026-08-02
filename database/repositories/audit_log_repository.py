from __future__ import annotations

from database.models import AuditLog
from database.repositories.base import BaseRepository


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog
