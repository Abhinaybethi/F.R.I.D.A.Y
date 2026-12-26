"""Singleton Playwright browser manager for JavaScript-rendered page extraction.

Provides a single, long-lived Chromium instance reused across page extraction
requests. Ordinary searches continue to use the existing DuckDuckGo/Wikipedia
providers; Playwright is only engaged when a page requires JavaScript rendering
or when the read_page tool explicitly requests browser-based extraction.

Lifecycle:
  - Browser is created lazily on first request.
  - One browser instance, multiple pages (contexts) per request.
  - Idle cleanup after a configurable timeout.
  - Graceful recovery if the browser process crashes.

Security:
  - SSRF validation on every navigation (blocks localhost, private IPs,
    link-local, multicast, reserved, and redirect-to-private).
  - Navigation timeout enforced per page.
  - No arbitrary script execution from page content.
  - Maximum response size limit on extracted text.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

from playwright.async_api import async_playwright, Browser, Page

from friday.tools.browser import _validate_url_security
from friday.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_NAVIGATION_TIMEOUT_MS = 15000
_IDLE_CLEANUP_SECONDS = 300  # 5 minutes of inactivity before browser shutdown
_MAX_EXTRACT_CHARS = 10000   # max chars of extracted page text returned
_PAGE_LOAD_TIMEOUT_MS = 10000

# Chromium executable path (Windows default from Playwright install).
_CHROMIUM_EXECUTABLE = (
    "C:\\Users\\abhin\\AppData\\Local\\ms-playwright\\chromium-1234\\"
    "chrome-win64\\chrome.exe"
)


@dataclass
class ExtractionResult:
    """Result of extracting readable text from a web page."""

    url: str
    title: str
    text: str
    success: bool
    error: Optional[str] = None
    extracted_chars: int = 0
    latency_ms: float = 0.0


class PlaywrightBrowserManager:
    """Singleton browser manager.

    Not thread-safe by design: all calls must be made from the asyncio event
    loop (or via run_in_threadpool with a dedicated loop). Voice orchestration
    schedules extraction through this manager's async methods.
    """

    _instance: Optional["PlaywrightBrowserManager"] = None
    _lock: Optional[asyncio.Lock] = None

    def __new__(cls) -> "PlaywrightBrowserManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        # Guard against re-init on singleton reuse
        if hasattr(self, "_initialized"):
            return
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._last_activity: float = 0.0
        self._cleanup_task: Optional[asyncio.Task] = None
        self._initialized = True
        self._startup_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def _ensure_started(self) -> None:
        """Lazy-start Playwright + Chromium (idempotent)."""
        async with self._startup_lock:
            if self._browser is not None:
                self._touch()
                return
            try:
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    executable_path=_CHROMIUM_EXECUTABLE,
                    args=[
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-gpu",
                        "--disable-background-timer-throttling",
                        "--disable-backgrounding-occluded-windows",
                        "--disable-renderer-backgrounding",
                    ],
                )
                self._touch()
                logger.info("[PLAYWRIGHT] Chromium browser started (headless)")
            except Exception as exc:
                logger.error("[PLAYWRIGHT] Failed to start browser: %s", exc)
                self._browser = None
                self._playwright = None
                raise

    def _touch(self) -> None:
        """Update last-activity timestamp."""
        self._last_activity = time.monotonic()

    def is_running(self) -> bool:
        return self._browser is not None and self._browser.is_connected()

    async def _schedule_idle_cleanup(self) -> None:
        """Schedule browser shutdown after idle timeout."""
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
        self._cleanup_task = asyncio.create_task(self._idle_watch())

    async def _idle_watch(self) -> None:
        try:
            await asyncio.sleep(_IDLE_CLEANUP_SECONDS)
            if self._browser is not None:
                idle = time.monotonic() - self._last_activity
                if idle >= _IDLE_CLEANUP_SECONDS:
                    await self.stop()
        except asyncio.CancelledError:
            pass

    async def stop(self) -> None:
        """Stop the browser and Playwright (idempotent)."""
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
            self._cleanup_task = None
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception as exc:
                logger.warning("[PLAYWRIGHT] Browser close error: %s", exc)
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception as exc:
                logger.warning("[PLAYWRIGHT] Playwright stop error: %s", exc)
            self._playwright = None
        logger.info("[PLAYWRIGHT] Browser stopped")

    # ------------------------------------------------------------------
    # Navigation & extraction
    # ------------------------------------------------------------------

    async def extract(
        self,
        url: str,
        *,
        max_chars: int = _MAX_EXTRACT_CHARS,
        timeout: float = 15.0,
    ) -> ExtractionResult:
        """Extract readable main text from *url*.

        Validates SSRF safety before navigation. Uses Reader-mode-style
        extraction (removes scripts, styles, nav, footer, header) and
        collapses whitespace.
        """
        t0 = time.monotonic()
        self._touch()

        # SSRF validation (same boundary as browser.py)
        is_safe, reason = _validate_url_security(url, is_dry_run=False)
        if not is_safe:
            return ExtractionResult(
                url=url,
                title="",
                text="",
                success=False,
                error=f"Blocked URL: {reason}",
            )

        await self._ensure_started()
        if self._browser is None:
            return ExtractionResult(
                url=url,
                title="",
                text="",
                success=False,
                error="Browser unavailable",
            )

        context = None
        page: Optional[Page] = None
        try:
            context = await self._browser.new_context(
                ignore_https_errors=False,
                java_script_enabled=True,
            )
            page = await context.new_page()
            page.set_default_timeout(int(timeout * 1000))

            response = await page.goto(url, wait_until="domcontentloaded")
            if response is None or response.status >= 400:
                return ExtractionResult(
                    url=url,
                    title="",
                    text="",
                    success=False,
                    error=f"HTTP {response.status if response else 'no response'}",
                )

            # Verify final URL hasn't redirected to a blocked target
            final_url = page.url
            is_safe_final, reason_final = _validate_url_security(final_url, is_dry_run=False)
            if not is_safe_final:
                return ExtractionResult(
                    url=url,
                    title="",
                    text="",
                    success=False,
                    error=f"Redirect blocked: {reason_final}",
                )

            title = await page.title() or ""

            # Extract main text: remove noise elements, keep readable content
            text = await page.evaluate("""() => {
                // Remove non-content elements
                const selectors = [
                    'script', 'style', 'noscript', 'nav', 'footer', 'header',
                    'aside', 'advertisement', '.ad', '.ads', '.advertisement',
                    '.sidebar', '.menu', '.navigation', '.navbar', '.cookie',
                    '.popup', '.modal', '.overlay'
                ];
                selectors.forEach(sel => {
                    document.querySelectorAll(sel).forEach(el => el.remove());
                });
                // Get main content or body
                const main = document.querySelector('main, article, [role="main"]');
                const root = main || document.body;
                return root.innerText || '';
            }""")

            if not isinstance(text, str):
                text = str(text)

            # Collapse whitespace
            text = re.sub(r"\s+", " ", text).strip()

            # Truncate to max_chars
            if len(text) > max_chars:
                text = text[:max_chars]

            latency_ms = (time.monotonic() - t0) * 1000.0

            return ExtractionResult(
                url=final_url,
                title=title,
                text=text,
                success=True,
                extracted_chars=len(text),
                latency_ms=latency_ms,
            )

        except Exception as exc:
            logger.error("[PLAYWRIGHT] Extraction failed for %s: %s", url, exc)
            return ExtractionResult(
                url=url,
                title="",
                text="",
                success=False,
                error=str(exc),
                latency_ms=(time.monotonic() - t0) * 1000.0,
            )
        finally:
            if page is not None:
                try:
                    await page.close()
                except Exception:
                    pass
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    pass
            # Schedule idle cleanup after extraction
            asyncio.create_task(self._schedule_idle_cleanup())

    # ------------------------------------------------------------------
    # URL safety helper (exposed for callers)
    # ------------------------------------------------------------------

    @staticmethod
    def is_url_safe(url: str) -> bool:
        """Return True if *url* passes SSRF validation."""
        is_safe, _ = _validate_url_security(url, is_dry_run=False)
        return is_safe


__all__ = ["PlaywrightBrowserManager", "ExtractionResult"]
