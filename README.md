# Eva - Personal AI Operating System

A persistent, modular AI assistant that lives on your computer: centralized reasoning,
specialized agents, durable memory, and safe automation. Not a chatbot - an operating
system for AI.

This repository is being built in phases (see `Roadmap` below). **Phase 1 (foundation)
and Phase 2 (core intelligence engine) are both done.** Eva can now hold a direct
conversation *or* plan and execute multi-step tool use (file, terminal, python, browser,
search) behind a permission gate - end to end, from a natural-language request to a
summarized response.

## Architecture

```
User Input -> Conversation Manager -> Brain -> Planner -> Executor -> Permission Manager
           -> Tool Manager -> Tools -> Observations -> Brain -> Response
```

| Stage | Status |
|---|---|
| Conversation Manager | **implemented** |
| Brain | **implemented** (decides directly, or hands off to the Planner) |
| Planner | **implemented** (Plan-and-Execute only - no ReAct loop or reflection pass yet) |
| Executor | **implemented** (sequential, fail-fast, retries once per step) |
| Permission Manager | **implemented** (3 policy levels + audit trail) |
| Tool Manager | **implemented** (registry + validation) |
| Tools | **5 built-in**: File, Terminal, Python, Browser, Search |

The Brain never executes actions directly - it understands, reasons, decides whether
planning is needed, and (after execution) turns raw tool output into a natural-language
answer. Execution always happens through the Executor/Tool Manager, and every component
talks to every other component through the **event bus**, not direct calls. That's what
keeps new agents/tools/memory backends pluggable without touching existing code.

## Directory structure

| Directory | Purpose | Status |
|---|---|---|
| `config/` | Typed settings (Pydantic Settings) + structured logging setup | **Phase 1** |
| `events/` | In-process async event bus, event types, event schema | **Phase 1** |
| `database/` | SQLAlchemy async models, session factory, repository-pattern data access | **Phase 1** |
| `conversation/` | Single entry point for every request; owns session context, runs the pipeline | **Phase 2** |
| `brain/` | Central reasoning engine (LLM, currently Gemini) | **Phase 2** |
| `planner/` | Breaks requests into an ordered, executable task graph | **Phase 2** |
| `executor/` | Runs planned steps via the Tool Manager, retries, gathers observations | **Phase 2** |
| `tools/` | Tool Manager registry + the 5 initial tools | **Phase 2** |
| `permissions/` | Permission levels + the enforcement gate (policies, confirmation, audit) | **Phase 2** |
| `memory/` | Short-term, long-term, semantic (vector), episodic memory | Phase 3 |
| `agents/` | Specialized agents (File, Browser, Terminal, Code, Email, ...) | Phase 4 |
| `workflows/` | Predefined multi-step workflows | Later |
| `api/` | FastAPI HTTP/WebSocket interface | Later |
| `ui/` | User-facing interface | Later |
| `logs/` | Rotating log files written at runtime (git-ignored) | Phase 1 |
| `tests/` | Unit/integration tests | Phase 1+ |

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

Events currently defined: `CONVERSATION_STARTED`, `TASK_CREATED`, `PLAN_CREATED`,
`TOOL_REQUESTED`, `TOOL_COMPLETED`, `PERMISSION_REQUESTED` *(vocabulary defined; not yet
published anywhere - Permission Manager audits via the database directly today)*,
`MEMORY_UPDATED` *(reserved for Phase 3)*, `TASK_COMPLETED`, `TASK_FAILED`,
`ERROR_OCCURRED`.

### Database (`database/`)
Async SQLAlchemy 2.0 ORM over SQLite (`aiosqlite`), chosen so the same models/queries
can point at Postgres later by changing `DATABASE_URL` alone. All access goes through a
`BaseRepository[Model]` + one repository per table under `database/repositories/` -
nothing outside this package touches a session or writes raw SQL. Tables:

- **`tasks`** - the Task Model (see below).
- **`conversations`** - one row per user/assistant turn, linked to the root task.
- **`tool_executions`** - one row per tool call (input, output, status, timing).
- **`permissions`** - one row per permission check (scope, policy level, granted?).
- **`memories`**, **`settings`**, **`audit_logs`** - memory rows (Phase 3), key/value
  settings, and a general audit trail.

### CLI entry point (`main.py`)
A Typer CLI: `status` prints the resolved configuration; `ask <prompt>` is a one-shot
call straight to the LLM for testing the Brain client in isolation; `chat` is the real
interactive session, routed entirely through the Conversation Manager. `chat` also
registers the CLI's confirmation provider with the Permission Manager (`typer.confirm`,
run off the event loop via `asyncio.to_thread`).

## Phase 2 components

### Task Model (`database/models.py`)
Every unit of work - the root request *and* every step the Planner creates - is a
`Task` row: `id`, `goal`, `status`, `parent_id` (self-referential, so subtasks form a
tree under the root), `assigned_tool`, `priority`, `result`, `error`, timestamps.
Lifecycle: `TaskStatus.CREATED -> PLANNED -> EXECUTING -> COMPLETED/FAILED` (a root task
that's answered directly by the Brain skips straight from `CREATED` to
`COMPLETED`/`FAILED`).

### Conversation Manager (`conversation/manager.py`)
Single entry point for every request, regardless of interface. `ConversationManager`:
- **Maintains session context** - `start_session()` returns a `session_id`; an
  in-memory `SessionContext` (process-local, not yet persisted across restarts) holds
  that session's turn history.
- **Runs the full pipeline** - calls `brain.decide(...)`; if it says `requires_planning`,
  calls the Planner, then the Executor, then `brain.summarize(...)` on the observations;
  otherwise uses the Brain's direct response.
- **Persists everything** - the root `Task` and its subtasks, `Conversation` rows, audit
  log entries, and `TASK_CREATED`/`PLAN_CREATED`/`TASK_COMPLETED`/`TASK_FAILED` events.
- **Is interface-agnostic** - `handle_message(session_id, message) -> str` is the only
  entry point; the CLI's `chat` command is a thin adapter over it.

### Brain (`brain/brain.py`, `brain/schemas.py`)
Two entry points, both Gemini calls with structured/JSON output:
- `decide(message, history, tool_specs)` - decides whether the request needs tools (given
  the live tool registry's names/descriptions) or can be answered directly. Returns a
  `BrainDecision {requires_planning, response}` - `response` is only set when
  `requires_planning=False`.
- `summarize(message, observations)` - after the Executor runs, turns the raw
  step-by-step results into a natural-language reply. Never spins a failed step as a
  success - the observations are ground truth.

`brain/llm_client.py` stays the thin, replaceable provider client underneath (only
Gemini is wired up so far). The Brain deliberately never imports the Executor's types
(see `brain.schemas.Observation`) - Planner needs the Brain, and Executor needs the
Planner, so a Brain -> Executor edge would cycle straight back.

### Planner (`planner/`)
`create_plan(message, history, tool_specs) -> Plan` asks Gemini (JSON-mode, not strict
schema binding - `tool_input` is an open dict that varies per tool, so a prompted JSON
shape plus manual `pydantic` validation is more robust than schema-constrained output
here) for the shortest ordered list of steps, each assigned to exactly one tool. A
`PlannerError` is raised if the response doesn't parse - the Conversation Manager turns
that into a failed task rather than crashing. **Scope note:** this implements
Plan-and-Execute only; ReAct (interleaved reasoning/action) and a dedicated reflection
pass are not implemented.

### Executor (`executor/`)
Runs a `Plan`'s steps in priority order. For each step: creates a subtask `Task` row
under the root, checks the Permission Manager (skips the check entirely for read-only
tools), calls the Tool Manager (off the event loop via `asyncio.to_thread`), retries
once on failure, records a `ToolExecution` row + audit log entry, and publishes
`TOOL_REQUESTED`/`TOOL_COMPLETED`. **Fail-fast**: a denied permission or an
exhausted-retry failure aborts the remaining steps rather than running them against a
now-inconsistent plan. Returns the list of `StepObservation`s to the Conversation
Manager. **Scope note:** steps don't currently pass data to each other (e.g. step 2
can't reference step 1's output) - the Planner has to make each step self-contained.

### Tool Manager (`tools/`)
`ToolManager` is a registry: validates raw input against each tool's Pydantic
`input_model` before calling it, catches any exception a tool raises (a crashing tool
can never crash the Executor), and exposes `describe_tools()` (name/description/schema/
`is_write`) for the Planner's prompt. Five initial tools:

| Tool | What it does | `is_write` |
|---|---|---|
| `file` | Read a file, write a file, list a directory | `True` (all three, for a simple single-flag-per-tool permission model) |
| `terminal` | Run a shell command (PowerShell on Windows, `/bin/sh` on POSIX - timeout-bounded) | `True` |
| `python` | Run Python code in an isolated subprocess (timeout-bounded) | `True` |
| `browser` | Drive a real, visible Chromium browser (Playwright): `navigate`, `type` into a search/input field (+`submit`), `click` an element by its visible text, `read_text`, `close` | `True` |
| `search` | Tavily search API (needs `TAVILY_API_KEY`) | `False` (real web search, not limited to encyclopedic/factual topics) |

### Browser tool internals (`tools/browser_tool.py`)
Unlike the other four (thin, stateless, `subprocess`/stdlib-only wrappers), the browser
tool holds a **persistent** browser context so a multi-step plan (navigate to a search
page, then click a result by title) acts on the same page, and so playback/state
survives after the tool call returns - closing the browser the instant a step finished
would defeat the point of e.g. playing a video. Playwright's async API is bound to the
thread/loop that created it, so `_BrowserRuntime` runs its own event loop forever on one
dedicated background thread (not the Executor's generic thread pool) and the tool's
synchronous `execute()` bridges into it via `asyncio.run_coroutine_threadsafe`. Runs
non-headless (a real visible window) since the point is for you to see/hear it - closing
Eva doesn't close it (the browser subprocess isn't tied to Eva's process lifetime), so
close it yourself or ask Eva to (`operation="close"`).

Launches via `channel="chrome"` (the real, already-installed Google Chrome, not
Playwright's bundled minimal-codec testing build) with a **persistent profile** under
`data/browser_profile/` rather than a fresh throwaway session every launch - falls back
to bundled Chromium if Chrome isn't installed. This is standard, well-documented
Playwright usage, not fingerprint spoofing: no `navigator.webdriver` patching or other
explicit anti-detection measures are used, since that would mean actively working
around a site's bot-detection, not just improving codec support and behaving more like
a normal returning browser session.

Reliability fixes worth calling out (all found via live testing, not hypothetically):
- **`click` falls back to keyword matching.** The Planner writes the whole plan upfront,
  before any step has run - so `click`'s `target` is a *guess* at the real element's text
  (a video title, say), not something read off the actual page. Asked to play "Calling"
  by Metro Boomin, the Planner guessed `"Calling (feat. Metro Boomin)"` and then
  `"Calling Metro Boomin (Official)"` - neither matched the real, differently-punctuated
  title text, so the exact-substring match found nothing both times. `click` now falls
  back to clicking the first visible link/button/heading whose text contains every
  significant word of `target`, in any order, when no element literally contains the
  full guessed phrase.
- **`click`/`type` are visibility-aware.** A naive `.first.click()` on a text match is a
  classic Playwright trap - sites commonly render duplicate/hidden copies of an element
  (responsive layouts, a11y-only labels), so `.first` can grab one that's never visible,
  and `.click()`'s auto-wait then times out at 15s with no useful explanation. Both walk
  the matches and act on the first one that's actually `is_visible()`.
- **Post-click/type title reads wait for the page to actually settle.** Sites like
  YouTube route from search results to a video via client-side (SPA/History API)
  navigation, not a full reload - reading `page.title()` right after
  `wait_for_load_state("domcontentloaded")` returned stale content (still showing the
  search page) even though the click had genuinely worked. `_settle()` best-effort waits
  for `networkidle` too (capped at 5s) before reading title, so Eva's own description of
  what happened reflects where the page actually ended up.
- **`type` exists because the Planner can't always guess a search URL.** The first
  working version only had `navigate`/`click`; asked to "play X on YouTube" a second
  time, the Planner navigated to the bare `youtube.com` homepage (no search query) and
  then had nothing matching to click - it has no way to search without a `type`
  capability, and can't always be relied on to construct the right query-string URL
  itself. The tool description now tells the Planner to prefer a known search URL
  pattern when one exists (YouTube, Google) and fall back to `type` (+`submit=true`)
  into the page's own search box otherwise.
- A best-effort cookie/consent-dialog dismissal ("Accept all", "I agree", etc.) runs
  after every `navigate`, since that overlay blocks interaction on most Google
  properties and many EU-facing sites and would otherwise cause the same kind of
  silent `click` failure.
- **A locked profile falls back to a fresh one instead of crashing.** The browser is
  deliberately never auto-closed (so playback/state survives a tool call returning), but
  that means a *second*, separate Eva process (e.g. restarting `chat`) launching against
  the same profile directory while an older instance is still alive fails outright -
  Chrome allows only one process per profile. An earlier version of this fix tried to
  have the new process reconnect to the already-running browser over CDP instead of
  launching a competing instance; that doesn't work reliably with real Chrome (recent
  versions block/ignore `--remote-debugging-port` for a persistent-profile launch,
  specifically to prevent unauthenticated remote control - it silently did nothing).
  Simpler, and actually verified working: if the primary profile is locked, launch
  against a fresh, uniquely-suffixed profile directory instead. **Trade-off worth
  knowing:** restarting `chat` while a browser is open gets you a *new* window, not the
  old one back - close old windows yourself (or ask Eva to, `operation="close"`) if
  they're piling up.
- **`click`/`type`/`read_text` all call `_ensure_page()`.** They used to just check `if
  self._page is None` and give up with "call navigate first" - but a fresh process has
  no page yet regardless of whether a browser is already open, so `read_text` asked
  right after a `navigate` finished in an *earlier* process failed for no good reason.
  All operations now open (or launch) a page for themselves if one isn't already tracked.

**Known limitation:** `click`/`type` matching (exact or keyword-fallback) is
text/placeholder/label based, which is a reasonable first pass but not robust against
every possible page structure - there's no deeper DOM/accessibility-tree reasoning yet.

### Permission Manager (`permissions/manager.py`)
Gates every write-capable tool call behind `settings.default_permission_level`:
- **`read_only`** - write-capable tools are always denied, no prompt.
- **`ask_before_write`** *(default)* - write-capable tools require interactive
  confirmation via a pluggable `ConfirmationProvider` (`Callable[[str], Awaitable[bool]]`)
  - the CLI registers one backed by `typer.confirm`; if nothing registers one, the
  fail-safe default denies everything.
- **`trusted_automation`** - everything runs without prompting.

Every check - allowed or denied - is written to both the `permissions` table (scope,
policy level, granted?) and `audit_logs`.

## Setup (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium   # downloads the browser binary the `browser` tool drives
copy .env.example .env   # then set the LLM provider key(s) and TAVILY_API_KEY you plan to use
python main.py status
python main.py chat
```

`chat` needs a working `GEMINI_API_KEY` in `.env` - `LLM_PROVIDER`/`LLM_MODEL` already
default to Gemini. `status` and the test suite work without a key. With the default
`ask_before_write` policy, asking Eva to do something like "list the files in this
folder" or "run a command" will prompt you with a `y/N` confirmation in the terminal
before the tool actually runs.

## Running tests

```powershell
pytest
```

64 tests, all offline (mocked Gemini client, in-memory SQLite, mocked `urllib` for the
Browser/Search tools) - no network calls or API key needed. Coverage: settings, the
event bus, database repositories + Task Model lifecycle, the Brain (decide/summarize),
the Planner (valid/malformed responses), the 5 tools individually, the Tool Manager
registry, the Permission Manager (all 3 policy levels + audit trail), the Executor
(sequencing, retries, permission denial, unknown tools, event publishing), and the
Conversation Manager (both the direct-answer and full plan/execute paths).

## Roadmap

1. **Phase 1 - Foundation** (done): project structure, config, structured logging,
   event bus, database + repository layer, CLI entry point.
2. **Phase 2 - Core Intelligence Engine** (done): Conversation Manager, Brain, Planner
   (Plan-and-Execute), Executor, Permission Manager, Tool Manager + 5 tools, expanded
   Task Model and event vocabulary. Not implemented: ReAct/reflection loops, ordered
   confirmation batching, inter-step data passing.
3. **Phase 3 - Memory**: short-term, long-term, semantic (vector store), episodic
   memory, wired into the Brain's context.
4. **Phase 4 - Agents & Tools**: File, Browser, Terminal, Code, Email, Calendar,
   System, Search, Automation agents as first-class agents (today's tools are
   function-call-style, not full agents); MCP tool support.
5. **Later**: FastAPI + UI layer, workflows, scheduled/autonomous tasks, voice/vision,
   plugin marketplace, self-evaluation/reflection loops.

Each phase is designed to slot into the architecture above without breaking what came
before it.
