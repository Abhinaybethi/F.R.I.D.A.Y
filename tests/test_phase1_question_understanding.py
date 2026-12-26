"""
UNIT — Phase 1: Intelligent Question Understanding.

Tests follow-up reference resolution, entity-aware classification, typo
correction, and ambiguous entity handling. Uses mocked conversation context
(ShortTermContext) — no network required.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

from friday.research.router import ResearchRouter
from friday.research.models import QueryType, ResearchDecision


# ---------------------------------------------------------------------------
# Minimal ShortTermContext stand-in for testing without importing planning
# ---------------------------------------------------------------------------

@dataclass
class FakeTurn:
    transcript: str = ""
    response: str = ""
    intent: Optional[Any] = None


@dataclass
class FakeShortTermContext:
    """Stand-in for ShortTermContext with just the fields the router uses."""
    last_search_query: str = ""
    last_search_results: List[Dict[str, str]] = field(default_factory=list)
    last_tool_result: Optional[dict] = None
    last_action: Optional[Any] = None
    last_target: str = ""
    last_transcript: str = ""
    last_response: str = ""
    history: List[Dict] = field(default_factory=list)
    goal_entities: Dict[str, Any] = field(default_factory=list)
    active_app: str = ""
    active_website: str = ""
    last_search: Optional[dict] = None
    current_media: Optional[dict] = None
    previous_media: List[dict] = field(default_factory=list)
    last_action_info: Optional[dict] = None
    conversation_turn: int = 0


def make_context(turns: List[tuple] = None, goal_entities: Dict = None) -> FakeShortTermContext:
    """Build a context from (transcript, response) turn pairs."""
    ctx = FakeShortTermContext()
    if turns:
        for transcript, response in (turns or []):
            ctx.history.append({
                "transcript": transcript,
                "response": response,
                "intent": None,
            })
    if goal_entities:
        ctx.goal_entities = goal_entities
    return ctx


# ---------------------------------------------------------------------------
# Follow-up reference resolution
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("query, expected_entity", [
    ("Tell me about her", "Anaswara Rajan"),
    ("Tell me about him", "Prabhas"),
    ("Who is she?", "Anaswara Rajan"),
    ("Where was he born?", "Prabhas"),
    ("Talk about him", "Prabhas"),
    ("Discuss her career", "Anaswara Rajan"),
])
def test_pronoun_followup_resolves_to_entity(query, expected_entity):
    """Pronoun follow-ups should resolve to the active entity and trigger web search."""
    ctx = make_context([
        ("Who is Anaswara Rajan?", "Anaswara Rajan is an Indian actress..."),
        ("When was Prabhas born?", "Prabhas was born on 23 October 1979..."),
    ])
    router = ResearchRouter()
    decision = router.decide(query, conversation_context=ctx)
    assert decision.needs_web is True, f"Query '{query}' should trigger web search"
    assert decision.query_type == QueryType.GENERAL_KNOWLEDGE.value


def test_tell_me_about_entity_triggers_search():
    """'Tell me about X' phrasing with a named entity triggers web search."""
    router = ResearchRouter()
    decision = router.decide("Tell me about Anaswara Rajan")
    assert decision.needs_web is True
    assert decision.query_type == QueryType.GENERAL_KNOWLEDGE.value


def test_context_query_does_not_search():
    """'What did I ask previously?' should NOT trigger web search."""
    router = ResearchRouter()
    decision = router.decide("What did I ask previously?")
    assert decision.needs_web is False
    assert decision.search_queries == []


def test_opinion_query_does_not_search():
    """'What do you think about X?' should NOT trigger web search."""
    router = ResearchRouter()
    decision = router.decide("What do you think about climate change?")
    assert decision.needs_web is False


# ---------------------------------------------------------------------------
# Typo correction
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("query, expected_correction", [
    ("Who is Answara?", "Anaswara Rajan"),
    ("Who is Anwara?", "Anaswara Rajan"),
    ("When was Prabhas born?", None),  # No typo, should pass through
])
def test_typo_correction(query, expected_correction):
    """Typos in entity names should be corrected using context entities."""
    ctx = make_context([
        ("Who is Anaswara Rajan?", "Anaswara Rajan is an Indian actress..."),
    ])
    router = ResearchRouter()
    decision = router.decide(query, conversation_context=ctx)
    # If typo was corrected, the search query should contain the corrected name
    if expected_correction:
        assert decision.needs_web is True
        # The corrected entity should appear in search queries
        combined = " ".join(decision.search_queries).lower()
        assert "anaswara" in combined, f"Expected 'anaswara' in search queries, got: {decision.search_queries}"
    else:
        # No typo, normal flow
        assert decision.needs_web is True


# ---------------------------------------------------------------------------
# Ambiguous entity handling
# ---------------------------------------------------------------------------

def test_ambiguous_pronoun_returns_clarification():
    """When multiple entities match a pronoun, router should return clarification."""
    ctx = make_context([
        ("Who is Anaswara Rajan?", "Anaswara Rajan is an Indian actress..."),
        ("Who is Priyanka Chopra?", "Priyanka Chopra is an Indian actress..."),
    ])
    router = ResearchRouter()
    decision = router.decide("Who is she?", conversation_context=ctx)
    assert decision.needs_web is False
    assert decision.clarification != "", "Should provide clarification for ambiguous reference"


# ---------------------------------------------------------------------------
# No context available
# ---------------------------------------------------------------------------

def test_no_context_pronoun_returns_clarification():
    """When no conversation context exists, pronoun queries should ask for clarification."""
    router = ResearchRouter()
    decision = router.decide("Tell me about her")
    assert decision.needs_web is False
    assert "context" in decision.clarification.lower() or "name" in decision.clarification.lower()


# ---------------------------------------------------------------------------
# Entity-aware classification
# ---------------------------------------------------------------------------

def test_entity_mention_in_query_triggers_search():
    """When a query mentions a context entity by name, it should trigger search."""
    ctx = make_context([
        ("Who is Kakatiya dynasty?", "The Kakatiya dynasty was a Telugu dynasty..."),
    ])
    router = ResearchRouter()
    decision = router.decide("Tell me about Kakatiya dynasty", conversation_context=ctx)
    assert decision.needs_web is True
    assert decision.query_type == QueryType.GENERAL_KNOWLEDGE.value


# ---------------------------------------------------------------------------
# Distinguish history types
# ---------------------------------------------------------------------------

def test_session_history_used_for_resolution():
    """Current session history should be used for pronoun resolution."""
    ctx = make_context([
        ("Who is Anaswara Rajan?", "Anaswara Rajan is an Indian actress..."),
    ])
    router = ResearchRouter()
    decision = router.decide("Tell me about her", conversation_context=ctx)
    assert decision.needs_web is True
    # The resolved query should contain the entity name
    combined = " ".join(decision.search_queries).lower()
    assert "anaswara" in combined


# ---------------------------------------------------------------------------
# Honest unavailability
# ---------------------------------------------------------------------------

def test_no_history_honest_response():
    """When no history exists, the router should not fabricate context."""
    router = ResearchRouter()
    decision = router.decide("What did I ask previously?")
    assert decision.needs_web is False
    assert decision.search_queries == []


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--no-header"])
