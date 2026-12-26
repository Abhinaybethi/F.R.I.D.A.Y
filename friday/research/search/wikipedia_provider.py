"""Wikipedia search provider following the same pattern as DuckDuckGo provider.

Uses MediaWiki API to find the best article title, then the summary endpoint
to extract a clean summary (up to ~600 characters). Returns a SearchResult with
snippet field.
"""

import requests
from typing import List, Optional

from friday.research.models import SearchResult
from friday.research.search.base import SearchError, SearchProvider, _render_datetime
from friday.utils.logger import get_logger


logger = get_logger(__name__)


class WikipediaSearchProvider(SearchProvider):
    """Wikipedia search provider.

    Uses MediaWiki API:
    - Search endpoint: https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=QUERY&utf8=|
    - Then get the best match's page and use action=query&prop=extracts&exintro&explaintext to get a summary.
    """

    name = "wikipedia"
    requires_api_key = False

    def __init__(self, user_agent: str = "F.R.I.D.A.Y/1.0"):
        self.user_agent = user_agent

    def _search_wikipedia(self, query: str) -> Optional[str]:
        """Search Wikipedia via MediaWiki API and return the best title, or None."""
        search_url = "https://en.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "utf8": 1,
            "format": "json",
        }
        try:
            resp = requests.get(search_url, params=params, timeout=8, headers={
                "User-Agent": self.user_agent
            })
            resp.raise_for_status()
            data = resp.json()
            if "query" in data and "search" in data["query"]:
                # Return the first (most relevant) result's title
                return data["query"]["search"][0]["title"]
        except Exception as e:
            logger.warning("Wikipedia search failed: %s", e)
            return None

    def _get_summary(self, title: str) -> Optional[str]:
        """Get the introductory text summary for a Wikipedia article."""
        summary_url = "https://en.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "prop": "extracts",
            "exintro": 1,
            "explaintext": 1,
            "titles": title,
            "utf8": 1,
            "format": "json",
        }
        try:
            resp = requests.get(summary_url, params=params, timeout=8, headers={
                "User-Agent": self.user_agent
            })
            resp.raise_for_status()
            data = resp.json()
            pages = data.get("query", {}).get("pages", {})
            # Find the page that matches the title (case-insensitive)
            for page_id, page_data in pages.items():
                if page_id == "-1":
                    continue  # means not found
                page_title = page_data.get("title", "")
                if page_title.lower() == title.lower():
                    extract = page_data.get("extract", "")
                    if extract:
                        # Clean up any remaining markup or extra whitespace
                        return " ".join(extract.split())
        except Exception as e:
            logger.warning("Wikipedia summary fetch failed: %s", e)
            return None
        return None

    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        timeout: float = 10.0,
        freshness: Optional[str] = None,
    ) -> List[SearchResult]:
        """Search Wikipedia and return normalized results."""
        if not query or not query.strip():
            raise SearchError("empty search query", error_type="empty_query",
                              provider=self.name)

        # Wikipedia doesn't support freshness filters directly, but we can
        # apply a simple heuristic: prepend freshness terms for recency queries.
        query_to_search = query
        if freshness:
            freshness_map = {
                "day": "today",
                "week": "current",
                "month": "recent",
            }
            freshness_term = freshness_map.get(freshness.lower(), None)
            if freshness_term:
                query_to_search = f"{freshness_term} {query}"

        # Find the best article title
        title = self._search_wikipedia(query_to_search)
        if not title:
            return []  # no results

        # Get the summary (snippet)
        summary = self._get_summary(title)
        if not summary:
            return []  # no summary available

        # Return a single SearchResult (Wikipedia typically yields one best match)
        return [SearchResult(
            title=title,
            url=f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
            snippet=summary[:600],
            source=self.name,
            published_at=_render_datetime(None),
            rank=1,
            _boost=0.0,
        )]


__all__ = ["WikipediaSearchProvider"]