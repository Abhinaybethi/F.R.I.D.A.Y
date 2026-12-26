"""Unified search provider delegation layer.

SearchManager delegates to existing search providers (DuckDuckGo, Wikipedia,
optional SearXNG) with consistent interfaces, automatic fallback on failure,
and source evaluation integration.

Backward compatible with all three existing web-search paths:
- friday/research/search/ddg_provider.py (DuckDuckGoSearchProvider)
- friday/research/search/wikipedia_provider.py (WikipediaSearchProvider)
- friday/tools/web.py (web_search function)
- friday/tools/browser.py (search_web function)
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional

from friday.research.models import SearchResult
from friday.research.search.base import SearchError, SearchProvider, dedupe_results
from friday.research.search.ddg_provider import DuckDuckGoSearchProvider
from friday.research.search.wikipedia_provider import WikipediaSearchProvider
from friday.research.source_evaluator import SourceEvaluator
from friday.utils.logger import get_logger

logger = get_logger(__name__)

# Default provider order: DDG first (fastest, no API key), then Wikipedia.
_DEFAULT_PROVIDER_ORDER = ["duckduckgo", "wikipedia"]


@dataclass
class SearchResponse:
    """Unified search response across all providers."""

    query: str
    results: list[SearchResult] = field(default_factory=list)
    provider_used: str = ""
    providers_attempted: list[str] = field(default_factory=list)
    total_latency_ms: float = 0.0
    success: bool = False
    error: Optional[str] = None
    source_evaluations: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "results": [
                {
                    "title": r.title,
                    "url": r.url,
                    "snippet": r.snippet,
                    "source": r.source,
                    "rank": r.rank,
                }
                for r in self.results
            ],
            "provider_used": self.provider_used,
            "providers_attempted": self.providers_attempted,
            "total_latency_ms": round(self.total_latency_ms, 1),
            "success": self.success,
            "error": self.error,
            "source_evaluations": self.source_evaluations,
            "result_count": len(self.results),
        }


class SearchManager:
    """Delegates search requests to available providers with fallback.

    Provider resolution order (configurable):
      1. duckduckgo (keyless, fast, primary)
      2. wikipedia (keyless, encyclopedic fallback)
      3. searxng (optional, self-hosted)

    On provider failure, the manager tries the next provider in order.
    Results are deduplicated by canonical URL and source-evaluated.
    """

    def __init__(
        self,
        provider_order: Optional[list[str]] = None,
        enable_source_evaluation: bool = True,
        enable_wikipedia_fallback: bool = True,
        enable_searxng: bool = False,
        searxng_base_url: str = "http://localhost:8080",
    ):
        self.provider_order = provider_order or list(_DEFAULT_PROVIDER_ORDER)
        self.enable_source_evaluation = enable_source_evaluation
        self.enable_wikipedia_fallback = enable_wikipedia_fallback
        self.enable_searxng = enable_searxng
        self.searxng_base_url = searxng_base_url.rstrip("/")

        # Instantiate providers lazily (only when first used)
        self._providers: dict[str, SearchProvider] = {}
        self._evaluator = SourceEvaluator() if enable_source_evaluation else None

    # ------------------------------------------------------------------
    # Provider resolution
    # ------------------------------------------------------------------

    def _get_provider(self, name: str) -> Optional[SearchProvider]:
        """Get or create a provider instance by name."""
        if name in self._providers:
            return self._providers[name]

        try:
            if name == "duckduckgo":
                provider = DuckDuckGoSearchProvider()
            elif name == "wikipedia":
                provider = WikipediaSearchProvider()
            elif name == "searxng":
                # SearXNG is optional; only instantiate if explicitly enabled
                if not self.enable_searxng:
                    return None
                from friday.research.search.searxng_provider import (
                    SearXNGSearchProvider,
                )

                provider = SearXNGSearchProvider(base_url=self.searxng_base_url)
            else:
                logger.warning("[SEARCH] Unknown provider: %s", name)
                return None

            self._providers[name] = provider
            return provider
        except Exception as exc:
            logger.warning("[SEARCH] Failed to instantiate provider %s: %s", name, exc)
            return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        timeout: float = 10.0,
        freshness: Optional[str] = None,
        evaluate_sources: Optional[bool] = None,
    ) -> SearchResponse:
        """Search across providers with automatic fallback.

        Tries providers in order until one returns results. All results are
        merged, deduplicated, and (optionally) source-evaluated.

        Args:
            query: Search query string.
            max_results: Maximum results to return.
            timeout: Per-provider timeout in seconds.
            freshness: Freshness hint ("day", "week", "month").
            evaluate_sources: Override source evaluation setting.

        Returns:
            A SearchResponse with results, provider info, and evaluations.
        """
        t0 = time.monotonic()
        query = (query or "").strip()
        if not query:
            return SearchResponse(
                query=query,
                success=False,
                error="Empty query",
                total_latency_ms=(time.monotonic() - t0) * 1000.0,
            )

        do_evaluate = (
            self.enable_source_evaluation
            if evaluate_sources is None
            else evaluate_sources
        )

        all_results: list[SearchResult] = []
        providers_attempted: list[str] = []
        provider_used = ""
        last_error: Optional[str] = None

        for name in self.provider_order:
            provider = self._get_provider(name)
            if provider is None:
                continue

            providers_attempted.append(name)
            try:
                results = provider.search(
                    query,
                    max_results=max_results,
                    timeout=timeout,
                    freshness=freshness,
                )
                if results:
                    provider_used = name
                    all_results.extend(results)
                    # Stop at first successful provider (don't merge multiple)
                    break
            except SearchError as exc:
                logger.warning(
                    "[SEARCH] provider %s failed: %s (retryable=%s)",
                    name, exc.error_type, exc.retryable,
                )
                last_error = exc.message
                continue
            except Exception as exc:  # noqa: BLE001 - guard against provider bugs
                logger.warning("[SEARCH] provider %s raised: %s", name, exc)
                last_error = str(exc)
                continue

        # Deduplicate by canonical URL
        all_results = dedupe_results(all_results, max_results=max_results)

        # Source evaluation
        source_evaluations: list[dict] = []
        if do_evaluate and self._evaluator is not None and all_results:
            freshness_query = freshness is not None
            evals = self._evaluator.evaluate_batch(
                all_results, freshness_query=freshness_query
            )
            source_evaluations = [e.to_dict() for e in evals]

        total_latency_ms = (time.monotonic() - t0) * 1000.0
        success = bool(all_results)

        return SearchResponse(
            query=query,
            results=all_results,
            provider_used=provider_used,
            providers_attempted=providers_attempted,
            total_latency_ms=total_latency_ms,
            success=success,
            error=last_error if not success else None,
            source_evaluations=source_evaluations,
        )

    async def search_async(
        self,
        query: str,
        *,
        max_results: int = 5,
        timeout: float = 10.0,
        freshness: Optional[str] = None,
        evaluate_sources: Optional[bool] = None,
    ) -> SearchResponse:
        """Async wrapper around search() for non-blocking voice operation."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None,
            lambda: self.search(
                query,
                max_results=max_results,
                timeout=timeout,
                freshness=freshness,
                evaluate_sources=evaluate_sources,
            ),
        )

    def get_provider_status(self) -> dict:
        """Return configuration status of all providers (no network calls)."""
        status: dict[str, dict] = {}
        for name in self.provider_order:
            provider = self._get_provider(name)
            status[name] = {
                "available": provider is not None,
                "requires_api_key": getattr(provider, "requires_api_key", False)
                if provider
                else False,
                "configured": getattr(provider, "configured", False)
                if provider
                else False,
            }
        return status

    def clear_evaluation_cache(self) -> None:
        """Clear the source evaluation cache."""
        if self._evaluator is not None:
            self._evaluator.clear_cache()


__all__ = ["SearchManager", "SearchResponse"]
