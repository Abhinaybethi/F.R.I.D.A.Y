"""
Knowledge skill: answers general questions using the local LLM (if Ollama
is running) grounded with a quick free web search, falling back to a plain
web-search summary if no LLM is available.
"""

from typing import List, TypedDict
from friday.brain.web_search import WebSearch, SearchResult
from friday.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _format_summary(results: List[SearchResult]) -> str:
    """Return a concise summary from search results for UI display."""
    if not results:
        return ""

    if len(results) == 1:
        top = results[0]
        if len(top["summary"].split()) <= 12:
            return top["summary"].strip()
        words = top["summary"].split()[:20]
        return " ".join(words) + "…"

    summaries = []
    for result in results[:3]:
        snippet = result["summary"][:150].strip()
        if snippet:
            summaries.append(f"- {result['title']}: {snippet}")

    if not summaries:
        return results[0]["summary"].strip() if results else ""

    return " ".join(summaries) + "…"


def _format_context(results: List[SearchResult]) -> str:
    """Format search results as numbered sources with full snippets for LLM context.

    Uses up to ~300 characters per snippet, includes title and URL so the
    model can cite sources. Results are NOT truncated to 20 words — the LLM
    needs enough text to ground its answer.
    """
    if not results:
        return ""

    lines = []
    for idx, result in enumerate(results[:5], start=1):
        title = result["title"] or "Untitled"
        url = result["url"] or ""
        snippet = result["summary"] or ""
        # Give the LLM up to 300 chars of snippet
        snippet = snippet[:300].strip()
        if not snippet:
            continue
        lines.append(f"[{idx}] {title}\nURL: {url}\nSnippet: {snippet}\n")

    if not lines:
        return ""

    return "\n".join(lines)


def web_search_answer(query: str, web_search: WebSearch) -> str:
    results: List[SearchResult] = web_search.search(query, max_results=3)
    if not results:
        return f"I couldn't find anything online for {query}."
    summary = _format_summary(results)
    return f"Here's what I found: {summary}"


def answer_question(question: str, llm_client, web_search) -> str:
    """Answer a question grounded in live web search results.

    Search results are injected for this turn only — they are never stored in
    conversation history and never carried into later turns. This prevents
    context leaking between unrelated questions.
    """
    context = ""
    results: List[SearchResult] = []
    try:
        results = web_search.search(question, max_results=5)
        if results:
            context = _format_context(results)
    except Exception as e:
        logger.warning("Web search failed: %s", e)

    if llm_client.is_available():
        prompt = (
            "You are Friday, a helpful voice assistant. Answer the user's "
            "question in 1-3 short spoken sentences, plainly, with no "
            "markdown formatting.\n\n"
        )
        if context:
            prompt += (
                "Use the following web search results to answer the question. "
                "Answer only from what is in the results. If the results do "
                "not contain the answer, say the search found nothing "
                "relevant. Never claim to lack real-time access. Never reuse "
                "facts from earlier questions to answer this one.\n\n"
                f"{context}\n"
            )
        prompt += f"Question: {question}\nAnswer:"

        answer = llm_client.generate(prompt)
        if answer:
            return answer.strip()

    if context:
        return _format_summary(results)

    return "I'm not able to find an answer for that right now."
