from __future__ import annotations

from collections.abc import Awaitable, Callable

from permissions.enums import PermissionLevel

# `config.settings` imports `permissions.enums.PermissionLevel`, and importing any
# submodule of `permissions` runs `permissions/__init__.py` first (which re-exports
# this module) - so importing config/database at module level here would cycle
# straight back to `config.settings` while it's still initializing. Deferred
# (in-function) imports below are the standard fix: by the time these run, at
# request time, everything is already fully loaded.

ConfirmationProvider = Callable[[str], Awaitable[bool]]


async def _deny_all(description: str) -> bool:
    """Fail-safe default: if no interface has registered a real way to ask the user, deny."""
    from config.logging_config import get_logger

    get_logger(__name__).warning("permission_denied_no_confirmation_provider", description=description)
    return False


class PermissionManager:
    """Gates write-capable tool calls behind the configured policy and keeps an audit trail.

    Policy (from `settings.default_permission_level`):
      - READ_ONLY: write-capable tools are always denied.
      - ASK_BEFORE_WRITE: write-capable tools require interactive confirmation.
      - TRUSTED_AUTOMATION: everything is allowed without prompting.
    """

    def __init__(self) -> None:
        self._confirm: ConfirmationProvider = _deny_all

    def set_confirmation_provider(self, provider: ConfirmationProvider) -> None:
        """Interfaces (CLI today; API/UI/voice later) register how to actually ask the user."""
        self._confirm = provider

    async def check(self, *, scope: str, description: str, is_write: bool) -> bool:
        from config.settings import settings

        level = settings.default_permission_level

        if not is_write:
            allowed = True
        elif level == PermissionLevel.TRUSTED_AUTOMATION:
            allowed = True
        elif level == PermissionLevel.READ_ONLY:
            allowed = False
        else:  # ASK_BEFORE_WRITE
            allowed = await self._confirm(description)

        await self._audit(scope=scope, level=level, is_write=is_write, allowed=allowed)
        return allowed

    async def _audit(self, *, scope: str, level: PermissionLevel, is_write: bool, allowed: bool) -> None:
        from database.models import AuditLog, Permission
        from database.repositories import AuditLogRepository, PermissionRepository
        from database.session import get_session

        async with get_session() as session:
            await PermissionRepository(session).add(Permission(scope=scope, level=level.value, granted=allowed))
            await AuditLogRepository(session).add(
                AuditLog(
                    actor="system",
                    action="permission_checked",
                    details={"scope": scope, "level": level.value, "is_write": is_write, "granted": allowed},
                )
            )


permission_manager = PermissionManager()
