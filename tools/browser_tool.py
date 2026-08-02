from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future

from pydantic import BaseModel, Field

from tools.base import Tool, ToolResult

NAVIGATE_TIMEOUT_MS = 30_000
ACTION_TIMEOUT_MS = 15_000
CONSENT_DISMISS_TIMEOUT_MS = 2_000
CALL_TIMEOUT_SECONDS = 60
MAX_TEXT_CHARS = 8_000
MAX_CLICK_CANDIDATES = 20

# Best-effort cookie/consent dialog dismissal - not site-specific wording, this
# covers the common phrasing used across most Google properties and many
# EU-facing sites. Silently does nothing if none of these are present.
_CONSENT_BUTTON_TEXTS = ["Accept all", "I agree", "Agree", "Accept", "Got it", "Reject all"]


class BrowserToolInput(BaseModel):
    operation: str = Field(description="One of: navigate, click, type, read_text, close")
    url: str | None = Field(default=None, description="URL to open (required for operation='navigate')")
    target: str | None = Field(
        default=None,
        description=(
            "For operation='click': visible text of the element to click. "
            "For operation='type': placeholder/label/role-name identifying the input field."
        ),
    )
    text: str | None = Field(default=None, description="Text to type (required for operation='type')")
    submit: bool = Field(default=False, description="Press Enter after typing (operation='type')")


class _BrowserRuntime:
    """Owns a single persistent, visible Chromium browser + page on a dedicated background thread.

    Playwright's async API is bound to the thread/loop that created it, and the
    browser has to stay open *after* a tool call returns (so a video keeps
    playing across turns, and so a later `click` can act on the page a
    `navigate` opened) - a plain per-call `asyncio.to_thread` can't guarantee
    the same worker thread twice, so this runs its own loop forever on one
    dedicated thread instead of borrowing the Executor's thread pool.
    """

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._playwright = None
        self._browser = None
        self._page = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                ready = threading.Event()

                def _run_forever() -> None:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    self._loop = loop
                    ready.set()
                    loop.run_forever()

                threading.Thread(target=_run_forever, name="eva-browser-loop", daemon=True).start()
                ready.wait()
            return self._loop

    def _run(self, coro) -> ToolResult:
        loop = self._ensure_loop()
        future: Future = asyncio.run_coroutine_threadsafe(coro, loop)
        return future.result(timeout=CALL_TIMEOUT_SECONDS)

    async def _ensure_page(self):
        if self._page is not None:
            return self._page
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=False)
        self._page = await self._browser.new_page()
        return self._page

    async def _navigate(self, url: str) -> ToolResult:
        page = await self._ensure_page()
        await page.goto(url, timeout=NAVIGATE_TIMEOUT_MS)
        await page.wait_for_load_state("domcontentloaded")
        await self._dismiss_consent_dialog(page)
        title = await page.title()
        text = await page.inner_text("body")
        return ToolResult(success=True, output=f"Opened '{title}'.\n{text[:MAX_TEXT_CHARS]}")

    async def _dismiss_consent_dialog(self, page) -> None:
        for text in _CONSENT_BUTTON_TEXTS:
            try:
                button = page.get_by_role("button", name=text, exact=False)
                if await button.count() > 0 and await button.first.is_visible():
                    await button.first.click(timeout=CONSENT_DISMISS_TIMEOUT_MS)
                    await page.wait_for_load_state("domcontentloaded")
                    return
            except Exception:  # noqa: BLE001 - best-effort only, never block navigation on this
                continue

    async def _click(self, target: str) -> ToolResult:
        """Click the first *visible* element containing `target`.

        Plain `.first.click()` on a text locator is a classic trap: sites
        commonly render duplicate/hidden copies of an element (responsive
        layouts, a11y-only labels, etc.), so `.first` can grab one that will
        never become visible - and `.click()` auto-waits for actionability,
        so that fails as a 15s timeout with no useful explanation. Checking
        `is_visible()` ourselves and picking the first real match avoids that.
        """
        if self._page is None:
            return ToolResult(success=False, error="No page is open - call operation='navigate' first.")
        try:
            candidates = self._page.get_by_text(target, exact=False)
            count = min(await candidates.count(), MAX_CLICK_CANDIDATES)
            for i in range(count):
                candidate = candidates.nth(i)
                if await candidate.is_visible():
                    await candidate.click(timeout=ACTION_TIMEOUT_MS)
                    await self._page.wait_for_load_state("domcontentloaded")
                    title = await self._page.title()
                    return ToolResult(success=True, output=f"Clicked '{target}'. Now on '{title}'.")
            return ToolResult(success=False, error=f"No visible, clickable element containing '{target}' was found.")
        except Exception as exc:  # noqa: BLE001 - Playwright raises assorted timeout/locator error types
            return ToolResult(success=False, error=f"Could not click '{target}': {exc}")

    async def _find_visible_input(self, target: str):
        """Try, in order, the common ways a real search/input field gets its accessible name."""
        for locator in (
            self._page.get_by_placeholder(target, exact=False),
            self._page.get_by_label(target, exact=False),
            self._page.get_by_role("searchbox", name=target, exact=False),
            self._page.get_by_role("textbox", name=target, exact=False),
        ):
            count = min(await locator.count(), MAX_CLICK_CANDIDATES)
            for i in range(count):
                candidate = locator.nth(i)
                if await candidate.is_visible():
                    return candidate
        return None

    async def _type(self, target: str, text: str, submit: bool) -> ToolResult:
        if self._page is None:
            return ToolResult(success=False, error="No page is open - call operation='navigate' first.")
        try:
            field = await self._find_visible_input(target)
            if field is None:
                return ToolResult(success=False, error=f"No visible input field matching '{target}' was found.")
            await field.fill(text, timeout=ACTION_TIMEOUT_MS)
            if submit:
                await field.press("Enter")
                await self._page.wait_for_load_state("domcontentloaded")
        except Exception as exc:  # noqa: BLE001 - Playwright raises assorted timeout/locator error types
            return ToolResult(success=False, error=f"Could not type into '{target}': {exc}")
        title = await self._page.title()
        return ToolResult(success=True, output=f"Typed '{text}' into '{target}'. Now on '{title}'.")

    async def _read_text(self) -> ToolResult:
        if self._page is None:
            return ToolResult(success=False, error="No page is open - call operation='navigate' first.")
        text = await self._page.inner_text("body")
        return ToolResult(success=True, output=text[:MAX_TEXT_CHARS])

    async def _close(self) -> ToolResult:
        if self._browser is not None:
            await self._browser.close()
            await self._playwright.stop()
            self._browser = None
            self._page = None
            self._playwright = None
        return ToolResult(success=True, output="Browser closed.")

    def navigate(self, url: str) -> ToolResult:
        return self._run(self._navigate(url))

    def click(self, target: str) -> ToolResult:
        return self._run(self._click(target))

    def type_text(self, target: str, text: str, submit: bool) -> ToolResult:
        return self._run(self._type(target, text, submit))

    def read_text(self) -> ToolResult:
        return self._run(self._read_text())

    def close(self) -> ToolResult:
        return self._run(self._close())


class BrowserTool(Tool):
    name = "browser"
    description = (
        "Control a real, visible web browser: navigate to a URL, type into a search/input "
        "field, click an element by its visible text, read the current page's visible "
        "text, or close the browser. The browser stays open across calls, so multi-step "
        "flows work (unlike a plain HTTP fetch): e.g. navigate to a site, type a query "
        "into its search box with submit=true, then click a result by its title. "
        "For sites with a well-known, reliable search URL (e.g. YouTube: "
        "https://www.youtube.com/results?search_query=<query>, Google: "
        "https://www.google.com/search?q=<query>), navigating straight to that URL is "
        "more reliable than typing - prefer it when you know the pattern. Otherwise use "
        "type (+submit=true) to search via the page's own search box, then click. "
        "`operation` must be one of: navigate, type, click, read_text, close. `url` is "
        "required for navigate. For type: `target` identifies the input field (its "
        "placeholder/label/role-name) and `text` is what to type. For click: `target` is "
        "the element's visible text."
    )
    input_model = BrowserToolInput
    is_write = True

    def __init__(self) -> None:
        self._runtime = _BrowserRuntime()

    def execute(self, params: BrowserToolInput) -> ToolResult:
        if params.operation == "navigate":
            if not params.url:
                return ToolResult(success=False, error="url is required for operation='navigate'")
            return self._runtime.navigate(params.url)
        if params.operation == "type":
            if not params.target or params.text is None:
                return ToolResult(success=False, error="target and text are required for operation='type'")
            return self._runtime.type_text(params.target, params.text, params.submit)
        if params.operation == "click":
            if not params.target:
                return ToolResult(success=False, error="target is required for operation='click'")
            return self._runtime.click(params.target)
        if params.operation == "read_text":
            return self._runtime.read_text()
        if params.operation == "close":
            return self._runtime.close()
        return ToolResult(success=False, error=f"Unknown operation: {params.operation}")
