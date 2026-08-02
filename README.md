# Eva - Personal AI Operating System

A persistent, modular AI assistant that lives on your computer: centralized reasoning,
specialized agents, durable memory, and safe automation. Not a chatbot - an operating
system for AI.

This repository is being built in phases (see `Roadmap` below). **This is Phase 1: the
foundation.** There is no reasoning yet - the goal of Phase 1 is a clean, modular,
scalable skeleton that every later capability plugs into without architectural rework.

## Architecture

```
User
  -> Conversation Layer (CLI today; API/UI later)
  -> Central Brain (LLM)              [Phase 2]
  -> Planner / Task Manager           [Phase 2]
  -> Decision & Reasoning             [Phase 2]
  -> Memory + Knowledge Base          [Phase 3]
  -> Tool Manager / Agent Manager     [Phase 4]
       -> File / Browser / Terminal / Code / Email / Calendar / System /
          Vision / Voice / Search / Automation / Notification / Database /
          MCP Tools / Future Agents
  -> Operating System
```

The Brain never executes actions directly - it understands, reasons, plans, and
decides. Execution always happens through tools/agents, and every component talks to
every other component through the **event bus**, not direct calls. That's what keeps
new agents/tools/memory backends pluggable without touching existing code.

## Directory structure

| Directory | Purpose | Status |
|---|---|---|
| `config/` | Typed settings (Pydantic Settings) + structured logging setup | **Phase 1** |
| `events/` | In-process async event bus, event types, event schema | **Phase 1** |
| `database/` | SQLAlchemy async models, session factory, repository-pattern data access | **Phase 1** |
| `permissions/` | Permission-level vocabulary (enforcement lands in a later phase) | **Phase 1** (scaffold) |
| `brain/` | Central reasoning engine (LLM) | Phase 2 |
| `planner/` | Breaks requests into subtasks (ReAct / Plan-and-Execute) | Phase 2 |
| `executor/` | Runs planned steps via tools/agents, retries, gathers observations | Phase 2 |
| `memory/` | Short-term, long-term, semantic (vector), episodic memory | Phase 3 |
| `agents/` | Specialized agents (File, Browser, Terminal, Code, Email, ...) | Phase 4 |
| `tools/` | Tool implementations invoked by agents/executor | Phase 4 |
| `workflows/` | Predefined multi-step workflows | Later |
| `api/` | FastAPI HTTP/WebSocket interface | Later |
| `ui/` | User-facing interface | Later |
| `logs/` | Rotating log files written at runtime (git-ignored) | Phase 1 |
| `tests/` | Unit/integration tests | Phase 1 |

Every currently-empty package has an `__init__.py` docstring stating which phase
populates it, so the seam is explicit rather than implicit.

## Phase 1 components

### Configuration (`config/settings.py`)
A single `Settings` object (Pydantic Settings v2) is the only source of truth for
config - LLM provider selection/keys, database URL, logging, paths, permission
defaults, feature flags. Values are read from `.env` (see `.env.example`) and
environment variables; nothing is hardcoded elsewhere in the codebase.

### Structured logging (`config/logging_config.py`)
`structlog` on top of stdlib `logging`. Console output is human-readable in dev (or
JSON if `LOG_JSON=true`); the rotating file handler (`logs/eva.log`) always writes
JSON so later phases can parse/alert on logs. `setup_logging()` is idempotent and
should be called once at startup.

### Event bus (`events/`)
An async in-process pub/sub bus (`event_bus.py`). Components subscribe to specific
`EventType`s or to everything (`subscribe_all`, used for audit/observability). A failing
handler is caught and logged so it can never take down the publisher or other
subscribers. The public API (`subscribe`/`publish`) is broker-agnostic - swapping in
Redis pub/sub later requires no changes to callers.

Events currently defined: `TASK_CREATED`, `TOOL_REQUESTED`, `TOOL_COMPLETED`,
`MEMORY_UPDATED`, `PERMISSION_REQUESTED`, `TASK_FINISHED`, `ERROR_OCCURRED`.

### Database (`database/`)
Async SQLAlchemy 2.0 ORM over SQLite (`aiosqlite`), chosen so the same models/queries
can point at Postgres later by changing `DATABASE_URL` alone. Tables: `tasks`,
`conversations`, `memories`, `tool_executions`, `permissions`, `settings`,
`audit_logs`. All access goes through a `BaseRepository[Model]` + one repository per
table under `database/repositories/` - nothing outside this package touches a
session or writes raw SQL.

### Permissions (`permissions/enums.py`)
`PermissionLevel` (`read_only`, `ask_before_write`, `trusted_automation`) is defined
now so config and the `permissions` table can reference it. The actual enforcement
gate (the thing that pauses and asks for confirmation before a risky action) is built
in a later phase, on top of this vocabulary.

### CLI entry point (`main.py`)
A Typer CLI that proves the whole Phase 1 stack works together end-to-end:
`chat` records a message as a `Task`, publishes `TASK_CREATED`/`TASK_FINISHED` on the
event bus, persists the conversation and an audit log entry - then replies that
there's no brain yet. `status` prints the resolved configuration.

## Setup (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then fill in whichever LLM provider key you'll use later
python main.py status
python main.py chat
```

## Running tests

```powershell
pytest
```

Tests cover settings resolution, the event bus (delivery, global subscribers, handler
isolation, unsubscribe), and the database repositories - all against an in-memory
SQLite database so they run without touching `data/`.

## Roadmap

1. **Phase 1 - Foundation** (this repo state): project structure, config, structured
   logging, event bus, database + repository layer, CLI entry point.
2. **Phase 2 - Brain, Planner, Executor**: LLM-backed reasoning, task decomposition,
   tool/agent selection, retries, reflection.
3. **Phase 3 - Memory**: short-term, long-term, semantic (vector store), episodic
   memory, wired into the Brain's context.
4. **Phase 4 - Agents & Tools**: File, Browser, Terminal, Code, Email, Calendar,
   System, Search, Automation agents; the pluggable tool system (incl. MCP).
5. **Later**: permission enforcement + audit UI, FastAPI + UI layer, workflows,
   scheduled/autonomous tasks, voice/vision, plugin marketplace.

Each phase is designed to slot into the architecture above without breaking what
came before it.
