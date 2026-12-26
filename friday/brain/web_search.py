"""
Free, unlimited web search using the `duckduckgo-search` package - no API
key required. This is how Friday stays grounded in live internet
information without needing any expensive "training" of her own.

Result items carry a relevance score so the caller can rank or filter.
"""

from duckduckgo_search import DDGS
from typing import List, TypedDict, Optional
from urllib.parse import quote_plus
from friday.utils.logger import get_logger

logger = get_logger(__name__)

# Words to strip from queries when converting questions to search terms.
_FILLER_WORDS = {
    "who", "what", "when", "where", "why", "how", "which", "whom", "whose",
    "is", "was", "are", "were", "do", "does", "did", "tell", "me", "about",
    "the", "a", "an", "many", "much", "old", "search", "for",
}


def _strip_fillers(words: List[str]) -> List[str]:
    """Remove filler words from a list of words."""
    return [w for w in words if w.lower() not in _FILLER_WORDS]


def _clean_query(query: str) -> str:
    """Convert a natural language question into a concise search query.

    Rules:
    - Strip trailing punctuation.
    - Remove question/filler words: who, what, when, where, why, how, which,
      whom, whose, is, was, are, were, do, does, did, tell, me, about,
      the, a, an, many, much, old, search, for.
    - "Who is/was X" / "What is/was X" / "Where is X" → "X"
    - "When was X born" → "X date of birth"
    - "When did X die" → "X date of death"
    - Strip extra whitespace.
    """
    if not query:
        return ""

    # Strip leading/trailing whitespace and common trailing punctuation
    query = query.strip().rstrip(".,;:!?")

    words = query.split()
    if not words:
        return ""

    lowered = [w.lower() for w in words]
    text_lower = " ".join(lowered)

    # --- Special pattern handling ---

    # "When was X born" → "X date of birth"
    if "when" in lowered and "born" in lowered:
        subject_words = [w for w in words if w.lower() not in {"when", "was", "born"}]
        subject = " ".join(subject_words).strip()
        return f"{subject} date of birth" if subject else query

    # "When did X die" → "X date of death"
    if "when" in lowered and "die" in lowered:
        subject_words = [w for w in words if w.lower() not in {"when", "did", "die"}]
        subject = " ".join(subject_words).strip()
        return f"{subject} date of death" if subject else query

    # "Who is/was X" / "What is/was X" / "Where is X" → "X" (with fillers stripped)
    for phrase in ("who is", "who was", "what is", "what was", "where is", "where was"):
        if text_lower.startswith(phrase):
            subject = query[len(phrase):].strip()
            if subject:
                subject_words = _strip_fillers(subject.split())
                return " ".join(subject_words) if subject_words else subject

    # "Tell me about X" → "X"
    if text_lower.startswith("tell me about"):
        subject = query[len("tell me about"):].strip()
        if subject:
            subject_words = _strip_fillers(subject.split())
            return " ".join(subject_words) if subject_words else subject

    # "How old is X" → "X"
    if text_lower.startswith("how old is"):
        subject = query[len("how old is"):].strip()
        if subject:
            return subject

    # "How many X" → "X" (strip "how many")
    if text_lower.startswith("how many"):
        subject = query[len("how many"):].strip()
        if subject:
            subject_words = _strip_fillers(subject.split())
            return " ".join(subject_words) if subject_words else subject

    # --- General filler word removal ---

    filtered = _strip_fillers(words)

    if not filtered:
        return query  # fallback to original if nothing meaningful left

    return " ".join(filtered)


class SearchResult(TypedDict):
    title: str
    url: str
    summary: str
    rank: int


class WebSearch:
    def search(self, query: str, max_results: int = 3) -> List[SearchResult]:
        """Return up to *max_results* grounded DDG results.

        Each result carries ``title``, ``url``, ``summary`` and a simple
        ``rank`` (1 = most relevant the API returned).  Empty list means
        nothing was found – callers should treat that as "no answer" rather
        than an error.
        """
        if not query or not query.strip():
            logger.warning("Web search called with empty query")
            return []

        # Clean the query before sending to DDGS
        query = _clean_query(query)
        if not query:
            return []

        results: List[SearchResult] = []
        try:
            with DDGS() as ddgs:
                for idx, r in enumerate(ddgs.text(query, max_results=max_results), start=1):
                    title = r.get("title") or ""
                    body = r.get("body") or ""
                    href = r.get("href") or ""
                    # Normalise: skip results with no URL or empty title
                    if not href or not title.strip():
                        continue
                    results.append(SearchResult(
                        title=title,
                        url=href,
                        summary=body,
                        rank=idx,
                    ))
        except Exception as e:
            logger.warning("Web search failed: %s", e)
        return results