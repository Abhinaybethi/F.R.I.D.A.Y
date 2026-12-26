"""Source reliability scoring for search results.

Provides lightweight, deterministic source evaluation based on domain
reputation, HTTPS usage, and content freshness signals. No external
dependencies, no API keys required.

Scoring model (0.0 - 1.0):
  - Base score by domain tier (official/educational > news > general)
  - HTTPS bonus
  - Recency bonus for freshness-sensitive queries
  - Penalty for known low-quality domains
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from friday.research.models import SearchResult
from friday.utils.logger import get_logger

logger = get_logger(__name__)

# Domain tiers mapped to base trust scores (0.0 - 1.0).
# Higher = more trusted for factual information.
_DOMAIN_TIERS: dict[str, float] = {
    # Government / official
    "gov": 0.95,
    "edu": 0.93,
    # Major news / established media
    "reuters.com": 0.90,
    "apnews.com": 0.90,
    "bbc.com": 0.88,
    "bbc.co.uk": 0.88,
    "nytimes.com": 0.87,
    "washingtonpost.com": 0.87,
    "theguardian.com": 0.86,
    "wsj.com": 0.86,
    "bloomberg.com": 0.86,
    "cnn.com": 0.84,
    "nbcnews.com": 0.84,
    "abcnews.go.com": 0.84,
    # Tech / developer documentation
    "mozilla.org": 0.89,
    "python.org": 0.89,
    "developer.mozilla.org": 0.89,
    "github.com": 0.85,
    "stackoverflow.com": 0.82,
    "wikipedia.org": 0.80,
    # General / search aggregators
    "duckduckgo.com": 0.60,
    "bing.com": 0.60,
    "google.com": 0.60,
}

# Default scores when domain not in the tier list.
_DEFAULT_SCORE = 0.55
_LOW_QUALITY_SCORE = 0.25

# Known low-quality / content-farm domains (partial match).
_LOW_QUALITY_DOMAINS: tuple[str, ...] = (
    "content.farm",
    "articlefactory",
    "contentfarm",
)

# Freshness bonus applied when the query type suggests current info.
_FRESHNESS_BONUS = 0.05


def _domain_from_url(url: str) -> str:
    """Extract the registrable domain from a URL."""
    try:
        from urllib.parse import urlparse

        host = urlparse(url).hostname or ""
    except Exception:
        return ""
    host = host.lower().strip()
    # Strip www.
    if host.startswith("www."):
        host = host[4:]
    return host


def _match_tier(domain: str) -> Optional[float]:
    """Look up the trust tier for a domain (exact or parent match)."""
    if not domain:
        return None
    # Exact match first
    if domain in _DOMAIN_TIERS:
        return _DOMAIN_TIERS[domain]
    # Parent domain match (e.g. "en.wikipedia.org" -> "wikipedia.org")
    parts = domain.split(".")
    for i in range(1, len(parts)):
        parent = ".".join(parts[i:])
        if parent in _DOMAIN_TIERS:
            return _DOMAIN_TIERS[parent]
    return None


def _is_low_quality(domain: str) -> bool:
    """Check if a domain matches known low-quality patterns."""
    if not domain:
        return False
    d = domain.lower()
    for bad in _LOW_QUALITY_DOMAINS:
        if bad in d:
            return True
    return False


@dataclass
class SourceEvaluation:
    """Result of evaluating a single search result source."""

    url: str
    domain: str
    score: float  # 0.0 - 1.0 overall reliability
    tier_score: float  # base domain tier score
    https: bool  # whether the URL uses HTTPS
    freshness: bool  # whether freshness signals detected
    low_quality: bool  # whether flagged as low-quality
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "domain": self.domain,
            "score": round(self.score, 3),
            "tier_score": round(self.tier_score, 3),
            "https": self.https,
            "freshness": self.freshness,
            "low_quality": self.low_quality,
            "reasons": self.reasons,
        }


class SourceEvaluator:
    """Evaluates search result sources for reliability.

    Deterministic and dependency-free. Results are cached per instance
    so repeated evaluations of the same URL are O(1).
    """

    def __init__(self) -> None:
        self._cache: dict[str, SourceEvaluation] = {}

    def evaluate(
        self,
        result: SearchResult,
        *,
        freshness_query: bool = False,
    ) -> SourceEvaluation:
        """Evaluate a single search result.

        Args:
            result: The search result to evaluate.
            freshness_query: Whether the original query suggests
                current/recent information (adds recency bonus).

        Returns:
            A SourceEvaluation with score and breakdown.
        """
        url = result.url or ""
        domain = _domain_from_url(url)

        if url in self._cache:
            return self._cache[url]

        tier_score = _match_tier(domain) or _DEFAULT_SCORE
        https = url.lower().startswith("https://")
        low_quality = _is_low_quality(domain)

        score = tier_score

        # HTTPS bonus
        if https:
            score += 0.03

        # Freshness bonus for current-information queries
        freshness = False
        if freshness_query:
            # Check if result has a recent date or freshness keywords
            text = (result.title or "") + " " + (result.snippet or "")
            if re.search(r"\b(202[0-9]|latest|recent|today|now|this week)\b", text, re.IGNORECASE):
                freshness = True
                score += _FRESHNESS_BONUS

        # Low-quality penalty
        if low_quality:
            score = _LOW_QUALITY_SCORE

        # Clamp to [0, 1]
        score = max(0.0, min(1.0, score))

        reasons: list[str] = []
        if domain in _DOMAIN_TIERS:
            reasons.append(f"trusted domain ({domain})")
        elif https:
            reasons.append("HTTPS")
        if freshness:
            reasons.append("freshness signals")
        if low_quality:
            reasons.append("low-quality domain")
        if tier_score >= 0.85:
            reasons.append("authoritative source")
        elif tier_score >= 0.70:
            reasons.append("established source")
        elif tier_score < 0.50:
            reasons.append("general source")

        evaluation = SourceEvaluation(
            url=url,
            domain=domain,
            score=score,
            tier_score=tier_score,
            https=https,
            freshness=freshness,
            low_quality=low_quality,
            reasons=reasons,
        )
        self._cache[url] = evaluation
        return evaluation

    def evaluate_batch(
        self,
        results: list[SearchResult],
        *,
        freshness_query: bool = False,
    ) -> list[SourceEvaluation]:
        """Evaluate multiple results, sorted by score descending."""
        evaluations = [self.evaluate(r, freshness_query=freshness_query) for r in results]
        evaluations.sort(key=lambda e: e.score, reverse=True)
        return evaluations

    def clear_cache(self) -> None:
        """Clear the evaluation cache."""
        self._cache.clear()


__all__ = ["SourceEvaluator", "SourceEvaluation", "_domain_from_url", "_match_tier", "_is_low_quality"]
