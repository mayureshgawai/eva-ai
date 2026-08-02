from __future__ import annotations

from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from database.repositories.audit_log_repository import AuditLogRepository
from database.repositories.permission_repository import PermissionRepository
from permissions.enums import PermissionLevel
from permissions.manager import PermissionManager


def _patch_db_session(monkeypatch, db_session: AsyncSession) -> None:
    @asynccontextmanager
    async def fake_get_session():
        yield db_session

    monkeypatch.setattr("database.session.get_session", fake_get_session)


def _patch_level(monkeypatch, level: PermissionLevel) -> None:
    from config.settings import settings

    monkeypatch.setattr(settings, "default_permission_level", level)


async def test_read_only_tool_never_needs_confirmation(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.READ_ONLY)

    manager = PermissionManager()
    allowed = await manager.check(scope="tool.search", description="search the web", is_write=False)

    assert allowed is True


async def test_read_only_denies_write_tools_without_asking(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.READ_ONLY)

    was_called = False

    async def should_not_be_called(description: str) -> bool:
        nonlocal was_called
        was_called = True
        return True

    manager = PermissionManager()
    manager.set_confirmation_provider(should_not_be_called)
    allowed = await manager.check(scope="tool.file", description="write a file", is_write=True)

    assert allowed is False
    assert was_called is False


async def test_ask_before_write_uses_confirmation_provider(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.ASK_BEFORE_WRITE)

    async def approve(description: str) -> bool:
        return True

    manager = PermissionManager()
    manager.set_confirmation_provider(approve)
    allowed = await manager.check(scope="tool.file", description="write a file", is_write=True)

    assert allowed is True


async def test_ask_before_write_denied_when_user_declines(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.ASK_BEFORE_WRITE)

    async def decline(description: str) -> bool:
        return False

    manager = PermissionManager()
    manager.set_confirmation_provider(decline)
    allowed = await manager.check(scope="tool.file", description="write a file", is_write=True)

    assert allowed is False


async def test_trusted_automation_allows_without_asking(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.TRUSTED_AUTOMATION)

    was_called = False

    async def should_not_be_called(description: str) -> bool:
        nonlocal was_called
        was_called = True
        return False

    manager = PermissionManager()
    manager.set_confirmation_provider(should_not_be_called)
    allowed = await manager.check(scope="tool.terminal", description="run a command", is_write=True)

    assert allowed is True
    assert was_called is False


async def test_default_confirmation_provider_denies_when_unset(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.ASK_BEFORE_WRITE)

    manager = PermissionManager()  # no confirmation provider registered - fail-safe default
    allowed = await manager.check(scope="tool.file", description="write a file", is_write=True)

    assert allowed is False


async def test_check_writes_audit_trail(monkeypatch, db_session: AsyncSession) -> None:
    _patch_db_session(monkeypatch, db_session)
    _patch_level(monkeypatch, PermissionLevel.TRUSTED_AUTOMATION)

    manager = PermissionManager()
    await manager.check(scope="tool.terminal", description="run a command", is_write=True)

    permissions = await PermissionRepository(db_session).list()
    audit_logs = await AuditLogRepository(db_session).list()

    assert len(permissions) == 1
    assert permissions[0].scope == "tool.terminal"
    assert permissions[0].granted is True
    assert len(audit_logs) == 1
    assert audit_logs[0].action == "permission_checked"
