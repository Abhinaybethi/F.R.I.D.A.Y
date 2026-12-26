"""
UNIT — Query cleaning for web search queries.

Tests that natural language questions are converted to concise search queries
before being sent to DuckDuckGo. No network required.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

from friday.brain.web_search import _clean_query


# ---------------------------------------------------------------------------
# Question-to-query conversion
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("input_q, expected", [
    ("Who is Anaswara Rajan?", "Anaswara Rajan"),
    ("Who is Prabhas?", "Prabhas"),
    ("What is Python?", "Python"),
    ("Tell me about Kakatiya dynasty", "Kakatiya dynasty"),
    ("When was Prabhas born?", "Prabhas date of birth"),
    ("When did Indira Gandhi die?", "Indira Gandhi date of death"),
    ("Where do the Kakatiyas live?", "Kakatiyas live"),
    ("What is the capital of France?", "capital of France"),
    ("How many people live in India?", "people live in India"),
    ("How old is Narendra Modi?", "Narendra Modi"),
    ("When was the iPhone released?", "iPhone released"),
    ("When did World War II end?", "World War II end"),
    ("Search for Python tutorials", "Python tutorials"),
])
def test_clean_query_converts_questions(input_q, expected):
    result = _clean_query(input_q)
    assert result == expected, f"Expected '{expected}', got '{result}'"


# ---------------------------------------------------------------------------
# Punctuation stripping
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("input_q, expected", [
    ("What is Python?", "Python"),
    ("Who is Elon Musk!", "Elon Musk"),
    ("Where is Paris?", "Paris"),
    ("When was Python created?", "Python created"),
    ("What is AI.", "AI"),
    ("What is blockchain...", "blockchain"),
])
def test_clean_query_strips_trailing_punctuation(input_q, expected):
    result = _clean_query(input_q)
    assert result == expected


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_clean_query_empty_string():
    assert _clean_query("") == ""


def test_clean_query_only_filler_words():
    # "Who what when" → nothing meaningful left, falls back to original
    result = _clean_query("Who what when")
    assert result == "Who what when"


def test_clean_query_preserves_meaningful_terms():
    result = _clean_query("What is the capital of France?")
    assert "capital" in result
    assert "France" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--no-header"])
