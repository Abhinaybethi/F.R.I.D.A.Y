"""
UNIT — Wikipedia search provider.

Tests the Wikipedia provider using mocked requests. No live network required.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

from friday.research.search.wikipedia_provider import WikipediaSearchProvider


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_SEARCH_RESPONSE = {
    "query": {
        "search": [
            {"title": "Anaswara Rajan", "snippet": "Indian journalist..."},
        ]
    }
}

_SUMMARY_RESPONSE = {
    "query": {
        "pages": {
            "12345": {
                "title": "Anaswara Rajan",
                "extract": "Anaswara Rajan is an Indian journalist and writer "
                "known for her reporting on politics and culture.",
            }
        }
    }
}


# ---------------------------------------------------------------------------
# Successful search
# ---------------------------------------------------------------------------

def test_wikipedia_search_returns_result(monkeypatch):
    provider = WikipediaSearchProvider()

    def fake_get(url, params=None, timeout=None, headers=None):
        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                if params.get("list") == "search":
                    return _SEARCH_RESPONSE
                return _SUMMARY_RESPONSE

        return FakeResponse()

    monkeypatch.setattr("requests.get", fake_get)

    results = provider.search("Anaswara Rajan", max_results=5)
    assert len(results) == 1
    assert results[0].title == "Anaswara Rajan"
    assert "Indian journalist" in results[0].snippet
    assert results[0].source == "wikipedia"
    assert results[0].rank == 1


def test_wikipedia_summary_truncated_to_600(monkeypatch):
    provider = WikipediaSearchProvider()

    long_text = "x" * 1000
    summary_response = {
        "query": {
            "pages": {
                "12345": {
                    "title": "Test Topic",
                    "extract": long_text,
                }
            }
        }
    }

    def fake_get(url, params=None, timeout=None, headers=None):
        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                if params.get("list") == "search":
                    return {"query": {"search": [{"title": "Test Topic"}]}}
                return summary_response

        return FakeResponse()

    monkeypatch.setattr("requests.get", fake_get)

    results = provider.search("Test Topic")
    assert len(results[0].snippet) <= 600


# ---------------------------------------------------------------------------
# Failure handling — no results
# ---------------------------------------------------------------------------

def test_wikipedia_no_search_results_returns_empty(monkeypatch):
    provider = WikipediaSearchProvider()

    def fake_get(url, params=None, timeout=None, headers=None):
        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return {"query": {"search": []}}

        return FakeResponse()

    monkeypatch.setattr("requests.get", fake_get)

    results = provider.search("Obscure topic that does not exist xyz")
    assert results == []


def test_wikipedia_no_summary_returns_empty(monkeypatch):
    provider = WikipediaSearchProvider()

    def fake_get(url, params=None, timeout=None, headers=None):
        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                if params.get("list") == "search":
                    return {"query": {"search": [{"title": "Some Topic"}]}}
                # No extract in summary
                return {"query": {"pages": {"-1": {"title": "Some Topic", "missing": True}}}}

        return FakeResponse()

    monkeypatch.setattr("requests.get", fake_get)

    results = provider.search("Some Topic")
    assert results == []


# ---------------------------------------------------------------------------
# Network failure handling
# ---------------------------------------------------------------------------

def test_wikipedia_network_error_returns_empty(monkeypatch):
    provider = WikipediaSearchProvider()

    def fake_get(url, params=None, timeout=None, headers=None):
        raise ConnectionError("Network is down")

    monkeypatch.setattr("requests.get", fake_get)

    results = provider.search("Anything")
    assert results == []


def test_wikipedia_timeout_returns_empty(monkeypatch):
    provider = WikipediaSearchProvider()

    def fake_get(url, params=None, timeout=None, headers=None):
        raise TimeoutError("Request timed out")

    monkeypatch.setattr("requests.get", fake_get)

    results = provider.search("Anything")
    assert results == []


# ---------------------------------------------------------------------------
# Empty query handling
# ---------------------------------------------------------------------------

def test_wikipedia_empty_query_raises_error():
    from friday.research.search.base import SearchError
    provider = WikipediaSearchProvider()

    with pytest.raises(SearchError) as exc_info:
        provider.search("")
    assert exc_info.value.error_type == "empty_query"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--no-header"])
