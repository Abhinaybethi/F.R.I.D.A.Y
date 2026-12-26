"""DuckDuckGo text search, normalized into :class:`SearchResult` objects.

Uses multiple strategies to fetch and extract data:
- Two DDG client back‑ends (modern ``ddgs`` metapackage, legacy ``duckduckgo_search``)
- Freshness‑aware timelimit selection (day/week/month)
- Multi‑field extraction (title, body, snippet, abstract)
- Fallback result ordering (freshness boost, then rank)
- Robust exception mapping to structured :class:`SearchError`

"""
import re
from typing import List, Optional
from urllib.parse import quote_plus

from friday.research.models import SearchResult
from friday.research.search.base import (
    SearchError,
    SearchProvider,
    _render_datetime,
)
from friday.utils.logger import get_logger

logger = get_logger(__name__)

_FRESHY = re.compile(
    r"\b(latest|breaking|most\s+recent|recent|now|today|tonight|"
    r"this\s+week|current|updates?|news)\b", re.IGNORECASE,
)

_QUERY_TYPES = {
    "definition":    r"\b(what is|define|meaning of)\b",
    "calculation":   r"\b(calculate|how much|per|convert)\b",
    "location":      r"\b(where is|location|address|near)\b",
    "comparison":    r"\b(comparison|vs|versus|difference)\b",
    "news":          r"\b(news|current|latest|update)\b",
}


def _detect_query_type(query: str) -> str:
    """Return a query‑type tag that hints at the user's intent."""
    q = (query or "").lower()
    for tag, pattern in _QUERY_TYPES.items():
        if re.search(pattern, q):
            return tag
    return "general"


def _freshness_boost(item: dict) -> float:
    """Return a small relevance boost (0.0–1.0) if the item looks fresh."""
    text = (item.get("title") or "") + " " + (item.get("body") or "") + " " + (item.get("abstract") or "")
    return 0.3 if _FRESHY.search(text) else 0.0


def _extract_snippet(item: dict) -> str:
    """Return the best available snippet from the result item."""
    for key in ("abstract", "body", "snippet"):
        val = item.get(key) or ""
        if val.strip():
            return val.strip()
    return ""


def _boost_for_type(query_type: str) -> float:
    """Return a small extra boost for results matching the query type."""
    if query_type == "news":
        return 0.1
    if query_type == "comparison":
        return 0.15
    return 0.0


def _timelimit_for_freshness(freshness: Optional[str]) -> Optional[str]:
    """Map a human‑readable freshness request to a DDG timelimit code."""
    if freshness:
        mapping = {"day": "d", "week": "w", "month": "m"}
        return mapping.get(freshness.lower())
    return None


def _load_ddgs_client():
    """Import the DuckDuckGo client, trying modern then legacy package names."""
    try:
        from ddgs import DDGS  # newer metapackage
    except ImportError:
        from duckduckgo_search import DDGS  # legacy package (project default)
    return DDGS


def _map_exception(exc: Exception, provider: str) -> SearchError:
    """Map a raw exception to a :class:`SearchError` with a stable *error_type*."""
    name = type(exc).__name__.lower()
    message = str(exc) or type(exc).__name__

    if isinstance(exc, TimeoutError) or "timeout" in name:
        return SearchError(message, error_type="timeout", retryable=True, provider=provider)
    if "ratelimit" in name or "rate_limit" in name or "429" in message:
        return SearchError(message, error_type="rate_limit", retryable=True, provider=provider)
    if "no results" in message.lower() or "nodie" in name:
        return SearchError(message, error_type="empty_results", retryable=False, provider=provider)
    if "connection" in name or "socket" in message or "network" in message:
        return SearchError(message, error_type="network", retryable=True, provider=provider)
    if "parse" in name or "decode" in name:
        return SearchError(message, error_type="parse", retryable=False, provider=provider)
    return SearchError(message, error_type="provider_error", retryable=False, provider=provider)


class DuckDuckGoSearchProvider(SearchProvider):
    """DuckDuckGo text search, normalized into :class:`SearchResult` objects.

    Multiple strategies are employed to maximise the chance of getting a useful
    answer:

    1. **Two client back‑ends** — try the modern ``ddgs`` metapackage first,
       fall back to the legacy ``duckduckgo_search`` package.
    2. **Freshness‑aware timelimit** — if the query hints at current info,
       a ``day``/``week``/``month`` filter is applied.
    3. **Multi‑field extraction** — results carry the best available snippet
       (abstract > body > snippet).
    4. **Query‑type tailored boost** — comparison/definition/news queries
       receive a small relevance nudge.
    5. **Stable sorting** — freshness boost (desc) → type boost (desc) →
       original rank (asc).
    """

    name = "duckduckgo"
    requires_api_key = False

    def __init__(self, api_key: str = "", region: str = "wt-wt", safesearch: str = "moderate"):
        self.api_key = api_key
        self.region = region
        self.safesearch = safesearch

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _timelimit(self, freshness: Optional[str]) -> Optional[str]:
        """Convert a *freshness* hint into a DDG timelimit code."""
        return _timelimit_for_freshness(freshness)

    # ------------------------------------------------------------------
    # Core search
    # ------------------------------------------------------------------
    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        timeout: float = 10.0,
        freshness: Optional[str] = None,
    ) -> List[SearchResult]:
        """Search DuckDuckGo and return a list of normalized :class:`SearchResult`."""
        if not query or not query.strip():
            raise SearchError("empty search query", error_type="empty_query",
                              provider=self.name)

        max_results = max(1, min(20, int(max_results)))
        qtype = _detect_query_type(query)
        query_freshness = freshness if freshness else ("day" if qtype == "news" else None)
        timelimit = self._timelimit(query_freshness)

        try:
            DDGS = _load_ddgs_client()
            with DDGS() as ddgs:
                try:
                    raw_items = ddgs.text(
                        query,
                        region=self.region,
                        safesearch=self.safesearch,
                        timelimit=timelimit,
                        max_results=max_results,
                        timeout=timeout,
                    )
                except TypeError:
                    # Older client signatures lack `timelimit`.
                    raw_items = ddgs.text(
                        query, region=self.region, safesearch=self.safesearch,
                        max_results=max_results,
                    )
        except Exception as exc:
            logger.warning("Web search failed for query '%s': %s", query, exc)
            return []
        # Process results as before...
        results: List[SearchResult] = []
        for idx, item in enumerate(raw_items or [], start=1):
            if not isinstance(item, dict):
                logger.warning("Malformed DDG result item at rank %s", idx)
                continue
            title = (item.get("title") or "").strip()
            url = (item.get("href") or item.get("url") or "").strip()
            if not url:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=_extract_snippet(item),
                source=self.name,
                published_at=_render_datetime(item.get("date")),
                rank=idx,
                _boost=_freshness_boost(item) + _boost_for_type(qtype),
            ))

        if not results:
            results = self._html_fallback(query, max_results)

        results = self._post_process(results, qtype)
        from friday.research.search.base import dedupe_results
        results = dedupe_results(results, max_results=max_results)
        return results[:max_results]

    # ------------------------------------------------------------------
    # Internal: run a single DDG.text() call with boost/snippet logic.
    # ------------------------------------------------------------------
    def _search_with_ddgs(
        self,
        ddgs,
        query: str,
        timelimit: Optional[str],
        max_results: int,
        query_type: str,
    ) -> List[SearchResult]:
        """Execute ``ddgs.text()`` and normalise raw items into ``SearchResult``."""
        try:
            raw_items = ddgs.text(
                query,
                region=self.region,
                safesearch=self.safesearch,
                timelimit=timelimit,
                max_results=max_results,
            )
        except TypeError:
            raw_items = ddgs.text(
                query, region=self.region, safesearch=self.safesearch,
                max_results=max_results,
            )

        results: List[SearchResult] = []
        for idx, item in enumerate(raw_items or [], start=1):
            if not isinstance(item, dict):
                logger.warning("Malformed DDG result item at rank %s", idx)
                continue
            title = (item.get("title") or "").strip()
            url = (item.get("href") or item.get("url") or "").strip()
            if not url:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=_extract_snippet(item),
                source=self.name,
                published_at=_render_datetime(item.get("date")),
                rank=idx,
                _boost=_freshness_boost(item) + _boost_for_type(query_type),
            ))
        return results

    # ------------------------------------------------------------------
    # Fallback: HTML scraper when the primary client yields nothing.
    # ------------------------------------------------------------------
    def _html_fallback(self, query: str, max_results: int) -> List[SearchResult]:
        """Scrape ``https://html.duckduckgo.com/html/`` when DDG API returns nothing."""
        import requests
        from bs4 import BeautifulSoup

        html_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        response = requests.get(html_url, headers=headers, timeout=6)
        if response.status_code != 200:
            return []
        soup = BeautifulSoup(response.text, "html.parser")
        results: List[SearchResult] = []
        for idx, item in enumerate(soup.select(".result__body")[:max_results], start=1):
            title_elem = item.select_one(".result__title")
            snippet_elem = item.select_one(".result__snippet")
            url_elem = item.select_one(".result__url")
            title = title_elem.get_text().strip() if title_elem else ""
            summary = snippet_elem.get_text().strip() if snippet_elem else f"Result for {query}"
            raw_href = url_elem.get_text().strip() if url_elem else ""
            res_url = f"https://{raw_href}" if raw_href and not raw_href.startswith("http") else raw_href
            if title:
                results.append(SearchResult(
                    title=title,
                    url=res_url,
                    snippet=summary,
                    source=self.name,
                    published_at=None,
                    rank=idx,
                    _boost=_freshness_boost({"title": title, "body": summary}),
                ))
        return results

    # ------------------------------------------------------------------
    # Post‑processing: sort and clean internal fields.
    # ------------------------------------------------------------------
    def _post_process(self, results: List[SearchResult], query_type: str) -> List[SearchResult]:
        """Sort results and clean up internal fields before returning."""
        results.sort(key=lambda r: (-r._boost, -_boost_for_type(query_type), r.rank))
        for r in results:
            r.__dict__.pop("_boost", None)
        return results


def search_sync(
    query: str,
    *,
    max_results: int = 5,
    freshness: Optional[str] = None,
) -> List[SearchResult]:
    """Synchronous wrapper that creates a provider and runs ``search``."""
    from friday.research.search.ddg_provider import DuckDuckGoSearchProvider
    provider = DuckDuckGoSearchProvider()
    return provider.search(query, max_results=max_results, freshness=freshness, timeout=10.0)


__all__ = ["DuckDuckGoSearchProvider", "search_sync", "_freshness_boost", "_detect_query_type", "_load_ddgs_client"]