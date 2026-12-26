"""
Web tools — registry executors for web_search and read_page.

``web_search`` grounds the assistant in live internet information via
DuckDuckGo. ``read_page`` extracts the readable main text of a page after
SSRF validation, using httpx for fetching and trafilatura for extraction.

Both tools fail soft: any network or parsing problem returns a short error
string so the voice agent can say so gracefully instead of raising.
"""
from typing import Any, Dict, List

import httpx
import trafilatura
from friday.utils.logger import get_logger

from friday.tools.browser import _validate_url_security

logger = get_logger(__name__)

_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def web_search(query: str, max_results: int = 5, dry_run: bool = True) -> dict:
    """Perform a web search for ``query`` via DuckDuckGo and return results."""
    if not query or not query.strip():
        return {"success": False, "message": "Empty search query.", "spoken_message": "I didn't catch that."}

    query_str = query.strip()

    if dry_run:
        dummy_results = [
            {
                "title": f"Result {i} for {query_str}",
                "url": f"https://example.com/{i}?q={query_str}",
                "snippet": f"Summary for {query_str}.",
            }
            for i in range(1, max(1, max_results) + 1)
        ]
        return {
            "success": True,
            "message": f"[DRY RUN] Would search: {query_str}",
            "spoken_message": f"Searching for {query_str}.",
            "results": dummy_results,
        }

    try:
        from ddgs import DDGS  # newer metapackage

        results: List[Dict[str, Any]] = []
        with DDGS() as ddgs:
            for idx, r in enumerate(ddgs.text(query_str, max_results=max_results), start=1):
                title = (r.get("title") or "").strip()
                href = (r.get("href") or "").strip()
                snippet = (r.get("body") or r.get("snippet") or "").strip()
                if not href or not title:
                    continue
                results.append({
                    "title": title,
                    "url": href,
                    "snippet": snippet,
                })

        if not results:
            return {
                "success": False,
                "message": f"Search returned 0 results for: {query_str}",
                "spoken_message": f"I couldn't find any results for {query_str}.",
                "results": [],
            }

        return {
            "success": True,
            "message": f"Searched: {query_str}",
            "spoken_message": f"I found {len(results)} search results for {query_str}.",
            "results": results,
        }
    except Exception as e:
        logger.warning("Web search failed: %s", e)
        return {"success": False, "message": f"Web search failed: {e}", "spoken_message": "I could not search the web right now."}


def read_page(url: str, max_chars: int = 6000, timeout: float = 15.0, dry_run: bool = True) -> dict:
    """Extract readable main text from a web page with SSRF validation."""
    if not url or not str(url).strip():
        return {"success": False, "message": "Empty page URL.", "spoken_message": "I could not read that page."}

    target = str(url).strip()

    is_safe, err_reason = _validate_url_security(target, is_dry_run=dry_run)
    if not is_safe:
        return {
            "success": False,
            "message": f"Blocked URL for security reasons: {err_reason}",
            "spoken_message": "I cannot access that website due to security restrictions.",
        }

    if dry_run:
        return {"success": True, "message": f"[DRY RUN] Would read {target}", "spoken_message": f"Reading page {target}."}

    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": _BROWSER_USER_AGENT}) as client:
            response = client.get(target)
            response.raise_for_status()
            final_url = str(response.url)
            is_safe_final, err_final = _validate_url_security(final_url, is_dry_run=dry_run)
            if not is_safe_final:
                return {
                    "success": False,
                    "message": f"Blocked redirect URL for security reasons: {err_final}",
                    "spoken_message": "I cannot access that website due to security restrictions.",
                }
            html = response.text

        text = trafilatura.extract(html=html, output_format="text")
        text = (text or "").strip()
        if len(text) > max_chars:
            text = text[:max_chars]

        return {
            "success": True,
            "message": f"Read page {final_url}",
            "spoken_message": f"Here is the page content: {text}",
            "text": text,
        }
    except Exception as e:
        logger.error("Error reading page %s: %s", target, e)
        return {"success": False, "message": f"Error reading {target}: {e}", "spoken_message": "I could not read the page."}
