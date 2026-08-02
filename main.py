from __future__ import annotations

import asyncio

import typer

from brain.llm_client import generate_text
from config.logging_config import get_logger, setup_logging
from config.settings import settings
from conversation.manager import conversation_manager
from database.session import init_db
from events.event_bus import event_bus
from events.schemas import Event
from permissions.manager import permission_manager

app = typer.Typer(help="Eva - Personal AI Operating System (Phase 2: core intelligence engine)")
logger = get_logger(__name__)


async def _log_event_handler(event: Event) -> None:
    logger.info("event_observed", event_type=event.event_type.value, payload=event.payload)


async def _cli_confirm(description: str) -> bool:
    """The CLI's way of answering the Permission Manager's confirmation prompts."""
    return await asyncio.to_thread(typer.confirm, f"Eva wants to: {description}. Allow?")


async def _bootstrap() -> None:
    setup_logging()
    await init_db()
    event_bus.subscribe_all(_log_event_handler)
    permission_manager.set_confirmation_provider(_cli_confirm)
    logger.info("eva_bootstrapped", environment=settings.environment)


@app.command()
def chat() -> None:
    """Start an interactive session with Eva, routed through Conversation Manager -> Brain -> Planner -> Executor."""

    async def _run() -> None:
        await _bootstrap()
        session_id = await conversation_manager.start_session()
        typer.echo(f"{settings.app_name} online. Type 'exit' to quit.")
        while True:
            message = typer.prompt("You")
            if message.strip().lower() in {"exit", "quit"}:
                break
            response = await conversation_manager.handle_message(session_id, message)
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
        typer.echo(f"Default permission level: {settings.default_permission_level.value}")
        typer.echo("Status: OK")

    asyncio.run(_run())


@app.command()
def ask(prompt: str) -> None:
    """One-shot call straight to the configured LLM (bypasses Conversation Manager/tasks/events/db) - for testing the Brain client in isolation."""
    setup_logging()
    typer.echo(generate_text(prompt))


if __name__ == "__main__":
    app()
