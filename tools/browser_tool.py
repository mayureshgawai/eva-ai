from __future__ import annotations

import asyncio
import re
import threading
import time
from concurrent.futures import Future

from pydantic import BaseModel, Field

from config.settings import settings
from tools.base import Tool, ToolResult

NAVIGATE_TIMEOUT_MS = 30_000
ACTION_TIMEOUT_MS = 15_000
CONSENT_DISMISS_TIMEOUT_MS = 2_000
CALL_TIMEOUT_SECONDS = 60
MAX_TEXT_CHARS = 8_000
MAX_CLICK_CANDIDATES = 20
MAX_KEYWORD_CANDIDATES = 60
_CLICKABLE_SELECTOR = "a, [role='link'], [role='button'], button, h1, h2, h3"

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
        self._context = None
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
        self._context = await self._launch_context()
        self._page = self._context.pages[0] if self._context.pages else await self._context.new_page()
        return self._page

    async def _launch_context(self):
        """Launch a persistent browser context, degrading gracefully in two ways.

        Note: an earlier version of this tried to make a *separate* Eva
        process reconnect to an already-running browser over CDP (using a
        fixed debugging port), so a fresh `chat` run wouldn't collide with
        one left open from before. That doesn't work reliably with real
        Chrome: recent Chrome versions block/ignore `--remote-debugging-port`
        for a persistent-profile launch specifically to prevent unauthenticated
        remote control - the "fix" silently did nothing. Simpler and actually
        verified to work: if the primary profile is locked by an old instance,
        just use a fresh, uniquely-suffixed one instead of trying to share it.
        The trade-off is real and worth knowing: restarting `chat` while a
        browser is open gets you a *new* window, not the old one back.
        """
        profile_dir = str(settings.data_dir / "browser_profile")
        launch_kwargs = {"headless": False}

        # Prefer the real, already-installed Google Chrome over Playwright's bundled
        # minimal-codec testing build (better media codec support, and it's the actual
        # browser installed on this machine, not a special automation-only build) -
        # fall back to bundled Chromium if Chrome isn't installed.
        last_error: Exception | None = None
        for target_dir in (profile_dir, f"{profile_dir}_{int(time.time())}"):
            for kwargs in ({"channel": "chrome", **launch_kwargs}, launch_kwargs):
                try:
                    return await self._playwright.chromium.launch_persistent_context(target_dir, **kwargs)
                except Exception as exc:  # noqa: BLE001 - try the next option
                    last_error = exc
        raise last_error

    async def _navigate(self, url: str) -> ToolResult:
        page = await self._ensure_page()
        await page.goto(url, timeout=NAVIGATE_TIMEOUT_MS)
        await page.wait_for_load_state("domcontentloaded")
        await self._dismiss_consent_dialog(page)
        title = await page.title()
        text = await page.inner_text("body")
        return ToolResult(success=True, output=f"Opened '{title}'.\n{text[:MAX_TEXT_CHARS]}")

    async def _settle(self, page) -> None:
        """Wait for a page to actually finish updating after an action that might trigger
        client-side (SPA-style) routing rather than a full navigation.

        `wait_for_load_state("domcontentloaded")` fires on hard navigations,
        but many sites (YouTube included) route between search results and a
        video via History API + async rendering with no full reload - reading
        `page.title()` right after that resolves gets stale content. Best
        effort only: never fail the caller just because the page stayed busy.
        """
        try:
            await page.wait_for_load_state("domcontentloaded")
        except Exception:  # noqa: BLE001
            pass
        try:
            await page.wait_for_load_state("networkidle", timeout=5_000)
        except Exception:  # noqa: BLE001
            pass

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

    async def _click_first_visible_exact(self, locator, max_count: int) -> bool:
        """Click the first visible match. Plain `.first.click()` is a classic Playwright
        trap: sites commonly render duplicate/hidden copies of an element (responsive
        layouts, a11y-only labels), so `.first` can grab one that never becomes visible -
        and `.click()`'s auto-wait then times out at 15s with no useful explanation.
        Checking `is_visible()` ourselves and picking the first real match avoids that."""
        count = min(await locator.count(), max_count)
        for i in range(count):
            candidate = locator.nth(i)
            if await candidate.is_visible():
                await candidate.click(timeout=ACTION_TIMEOUT_MS)
                return True
        return False

    async def _click_first_keyword_match(self, target: str) -> bool:
        """Fallback for when no element's text literally contains `target`.

        The Planner writes the whole plan upfront, before any step has run -
        so `click`'s target is a *guess* at the real element's text (a video
        title, say), not something read off the actual page. Real text
        (exact punctuation/wording/order) rarely matches that guess
        character-for-character, even when the obviously-intended element is
        right there. This clicks the first visible link/button/heading whose
        text contains every significant word of `target`, in any order.
        """
        keywords = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", target) if len(w) > 2]
        if not keywords:
            return False

        candidates = self._page.locator(_CLICKABLE_SELECTOR)
        count = min(await candidates.count(), MAX_KEYWORD_CANDIDATES)
        for i in range(count):
            candidate = candidates.nth(i)
            try:
                if not await candidate.is_visible():
                    continue
                text = (await candidate.inner_text()).lower()
            except Exception:  # noqa: BLE001 - element may detach mid-scan on a dynamic page
                continue
            if all(keyword in text for keyword in keywords):
                try:
                    await candidate.click(timeout=ACTION_TIMEOUT_MS)
                    return True
                except Exception:  # noqa: BLE001 - try the next candidate instead of failing outright
                    continue
        return False

    async def _click(self, target: str) -> ToolResult:
        try:
            await self._ensure_page()
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"Could not open a browser: {exc}")
        try:
            clicked = await self._click_first_visible_exact(
                self._page.get_by_text(target, exact=False), MAX_CLICK_CANDIDATES
            )
            if not clicked:
                clicked = await self._click_first_keyword_match(target)
            if not clicked:
                return ToolResult(
                    success=False, error=f"No visible, clickable element matching '{target}' was found."
                )
            await self._settle(self._page)
            title = await self._page.title()
            return ToolResult(success=True, output=f"Clicked '{target}'. Now on '{title}'.")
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
        try:
            await self._ensure_page()
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"Could not open a browser: {exc}")
        try:
            field = await self._find_visible_input(target)
            if field is None:
                return ToolResult(success=False, error=f"No visible input field matching '{target}' was found.")
            await field.fill(text, timeout=ACTION_TIMEOUT_MS)
            if submit:
                await field.press("Enter")
                await self._settle(self._page)
        except Exception as exc:  # noqa: BLE001 - Playwright raises assorted timeout/locator error types
            return ToolResult(success=False, error=f"Could not type into '{target}': {exc}")
        title = await self._page.title()
        return ToolResult(success=True, output=f"Typed '{text}' into '{target}'. Now on '{title}'.")

    async def _read_text(self) -> ToolResult:
        try:
            page = await self._ensure_page()
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"Could not open a browser: {exc}")
        text = await page.inner_text("body")
        return ToolResult(success=True, output=text[:MAX_TEXT_CHARS])

    async def _close(self) -> ToolResult:
        if self._context is not None:
            await self._context.close()
        if self._playwright is not None:
            await self._playwright.stop()
        self._context = None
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
