from sqlalchemy.ext.asyncio import AsyncSession

from database.models import AuditLog, Conversation, Task
from database.repositories.audit_log_repository import AuditLogRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.settings_repository import SettingsRepository
from database.repositories.task_repository import TaskRepository


async def test_task_repository_add_and_get(db_session: AsyncSession) -> None:
    repo = TaskRepository(db_session)
    task = await repo.add(Task(description="find PDFs about Azure AI Search"))

    fetched = await repo.get(task.id)
    assert fetched is not None
    assert fetched.description == "find PDFs about Azure AI Search"
    assert fetched.status == "pending"


async def test_task_repository_update_status(db_session: AsyncSession) -> None:
    repo = TaskRepository(db_session)
    task = await repo.add(Task(description="test"))

    updated = await repo.update_status(task, status="finished", result="done")

    assert updated.status == "finished"
    assert updated.result == "done"


async def test_conversation_repository_get_by_task(db_session: AsyncSession) -> None:
    task_repo = TaskRepository(db_session)
    conversation_repo = ConversationRepository(db_session)

    task = await task_repo.add(Task(description="test"))
    await conversation_repo.add(Conversation(task_id=task.id, role="user", content="hello"))
    await conversation_repo.add(Conversation(task_id=task.id, role="assistant", content="hi there"))

    messages = await conversation_repo.get_by_task(task.id)
    assert len(messages) == 2
    assert [m.role for m in messages] == ["user", "assistant"]


async def test_audit_log_repository_add(db_session: AsyncSession) -> None:
    repo = AuditLogRepository(db_session)
    entry = await repo.add(AuditLog(actor="system", action="task_finished", details={"task_id": "abc"}))

    assert entry.id is not None
    assert entry.details == {"task_id": "abc"}


async def test_settings_repository_set_is_upsert(db_session: AsyncSession) -> None:
    repo = SettingsRepository(db_session)

    await repo.set("theme", "dark")
    updated = await repo.set("theme", "light")

    assert updated.value == "light"
    all_settings = await repo.list()
    assert len(all_settings) == 1
