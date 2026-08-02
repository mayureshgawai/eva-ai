from __future__ import annotations

import asyncio
import uuid

import typer

from config.logging_config import get_logger, setup_logging
from config.settings import settings
from database.models import AuditLog, Conversation, Task
from database.repositories import AuditLogRepository, ConversationRepository, TaskRepository
from database.session import get_session, init_db
from events.event_bus import event_bus
from events.event_types import EventType
from events.schemas import Event

app = typer.Typer(help="Eva - Personal AI Operating System (Phase 1 foundation)")
logger = get_logger(__name__)


async def _log_event_handler(event: Event) -> None:
    logger.info("event_observed", event_type=event.event_type.value, payload=event.payload)


async def _bootstrap() -> None:
    setup_logging()
    await init_db()
    event_bus.subscribe_all(_log_event_handler)
    logger.info("eva_bootstrapped", environment=settings.environment)


async def _handle_message(message: str) -> str:
    """Round-trips a message through task creation, the event bus, and persistence.

    There is no Brain yet (Phase 2) - this only proves the Phase 1 plumbing
    (config, logging, events, database) works end-to-end.
    """
    correlation_id = str(uuid.uuid4())
    async with get_session() as session:
        task_repo = TaskRepository(session)
        conversation_repo = ConversationRepository(session)
        audit_repo = AuditLogRepository(session)

        task = await task_repo.add(Task(description=message, status="pending"))
        await event_bus.publish(
            Event(event_type=EventType.TASK_CREATED, correlation_id=correlation_id, payload={"task_id": task.id})
        )
        await conversation_repo.add(Conversation(task_id=task.id, role="user", content=message))

        response = (
            "Foundation is live, but I don't have a brain yet (that's Phase 2). "
            "Your message was durably recorded."
        )

        await conversation_repo.add(Conversation(task_id=task.id, role="assistant", content=response))
        await task_repo.update_status(task, status="finished", result=response)
        await audit_repo.add(AuditLog(actor="system", action="task_finished", details={"task_id": task.id}))

        await event_bus.publish(
            Event(event_type=EventType.TASK_FINISHED, correlation_id=correlation_id, payload={"task_id": task.id})
        )

    return response


@app.command()
def chat() -> None:
    """Start an interactive session (Phase 1: plumbing only, no reasoning yet)."""

    async def _run() -> None:
        await _bootstrap()
        typer.echo(f"{settings.app_name} online. Type 'exit' to quit.")
        while True:
            message = typer.prompt("You")
            if message.strip().lower() in {"exit", "quit"}:
                break
            response = await _handle_message(message)
            typer.echo(f"Eva: {response}")

    asyncio.run(_run())


@app.command()
def status() -> None:
    """Print the current configuration and confirm the foundation is wired up."""

    async def _run() -> None:
        await _bootstrap()
        typer.echo(f"App: {settings.app_name} ({settings.environment})")
        typer.echo(f"LLM provider: {settings.llm_provider.value}")
        typer.echo(f"Database: {settings.database_url}")
        typer.echo(f"Log dir: {settings.log_dir.resolve()}")
        typer.echo("Status: OK")

    asyncio.run(_run())


if __name__ == "__main__":
    app()
