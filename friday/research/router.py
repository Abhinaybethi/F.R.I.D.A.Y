"""
ResearchRouter — deterministic Phase 1 routing.

Decides whether a query needs live web research, and if so then *what kind*
of research and *which* concrete search queries to run.

The router is deliberately heuristic (regex signals + lightweight keyword
classification) so no expensive LLM call is required just to decide whether to
search. An optional ``classify`` callable can be injected later — when the
heuristics are ambiguous about a query type — without changing the interface.

Phase 1 additions:
- Follow-up reference resolution using conversation context (pronouns,
  demonstratives, ellipsis).
- Entity-aware classification: "tell me about X", "talk about X", "discuss X"
  are treated as factual lookups when X matches a known entity from context.
- Typo correction using context entities (prefix + Jaccard similarity) — never
  silently guesses ambiguous entities.
- Distinguishes current-session context from persistent history and semantic
  memory.
"""

import re
from typing import Callable, Optional, Set

from friday.research.models import QueryType, ResearchDecision

# Explicit research requests: the user says so directly.
_EXPLICIT_REQUEST = re.compile(
    r"\b(search\s+(?:the\s+)?(?:web|internet|online)|"
    r"search\s+for|look\s+(?:it\s+)?up\b|look\s+this\s+up\b|"
    r"research\s+(?:this|it)|find\s+current\s+information|"
    r"check\s+the\s+latest|browse\s+(?:the\s+)?(?:web|internet)|"
    r"google\s+it|search\s+online|find\s+online)\b",
    re.IGNORECASE,
)

# Framing verbs removed from an explicit search request to recover the
# underlying subject ("search the web for React 20 changes" -> "React 20
# changes").
_EXPLICIT_STRIP = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+)?(?:search|look|research|browse|google|find)"
    r"(?:\s+(?:the\s+)?(?:web|internet|online|it|this|up))?\s*"
    r"(?:for\s+|into\s+)?",
    re.IGNORECASE,
)

_NEWS = re.compile(
    r"\b(news|breaking|latest\s+news|headlines?|happened\s+today|"
    r"today'?s?\s+(?:headlines|news|updates)|current\s+events)\b",
    re.IGNORECASE,
)

_FRESHNESS = re.compile(
    r"\b(latest|current|recent|recently|today|tonight|yesterday|today'?s?|"
    r"now|this\s+week|this\s+month|updates?|newest|"
    r"202[0-9]|price|weather|stock|released?\s+(?:today|now|this)|"
    r"who\s+won|what\s+happened)\b",
    re.IGNORECASE,
)

_TIME_SENSITIVE = re.compile(
    r"\b(at\s+the\s+moment|right\s+now|as\s+of\s+(?:now|today)|"
    r"currently\s+(?:available|happening|going\s+on)|still\s+available|"
    r"how\s+much\s+is\s+insurance|today'?s?\s+rate|exchange\s+rate|"
    r"weather\s+(?:today|now|tomorrow)|is\s+it\s+(?:still|currently))\b",
    re.IGNORECASE,
)

_DOCS = re.compile(
    r"\b(documentation|docs|release\s+notes|changelog|"
    r"official\s+(?:docs|documentation)|api\s+changes|deprecated\b|"
    r"migration\s+guide|upgrade\s+guide)\b",
    re.IGNORECASE,
)

_FACT_CHECK = re.compile(
    r"\b(fact\s*check|verify|claim\b|debunk|misinformation)\b",
    re.IGNORECASE,
)

_COMPARISON = re.compile(r"\b(compare|comparison|vs\.?|versus|difference\s+between)\b", re.IGNORECASE)

_RECOMMENDATION = re.compile(
    r"\b(best|recommend|top\s+rated|top\s+10|worth\s+buying|"
    r"should\s+i\s+buy|which\s+to\s+buy|good\s+options?)\b",
    re.IGNORECASE,
)

_LOCAL = re.compile(
    r"\b(near\s+me|in\s+my\s+area|local|weather\s+(?:today|now)"
    r"|opening\s+hours|timings?\s+today)\b",
    re.IGNORECASE,
)

# Static-knowledge phrasings must never trigger research on their own.
_KNOWLEDGE_PHRASING = re.compile(
    r"^(?:what\s+is|what\s+are|explain|describe|define|how\s+does|"
    r"how\s+do|what\s+does|who\s+is)\b",
    re.IGNORECASE,
)

# "Tell me about X", "talk about X", "discuss X", "what about X" — follow-up
# phrasings that request information about a topic/entity.
_TELL_ME_ABOUT = re.compile(
    r"^(?:tell\s+me\s+(?:more\s+)?about|talk\s+about|discuss|what\s+about|"
    r"give\s+me\s+(?:more\s+)?info(?:rmation)?\s+(?:about|on)|"
    r"tell\s+me\s+(?:more\s+)?(?:about|regarding))\s+(.+?)\s*\??$",
    re.IGNORECASE,
)

# Conversation-context queries must never trigger web search — they refer to
# the current session, not to external facts.
_CONTEXT_QUERY = re.compile(
    r"\b(what\s+did\s+i\s+(?:ask|say|tell\s+you)|"
    r"what\s+was\s+my\s+(?:previous|last)\s+question|"
    r"what\s+did\s+i\s+ask\s+you|"r"do\s+you\s+remember|what\s+have\s+i\s+asked)\b",
    re.IGNORECASE,
)

# Opinion / subjective queries starting with "what" are not factual lookups.
_OPINION_QUERY = re.compile(
    r"\b(what\s+do\s+you\s+think|what\s+are\s+your\s+thoughts|"r"what\s+is\s+your\s+opinion|what\s+are\s+your\s+views|"r"what\s+do\s+you\s+feel)\b",
    re.IGNORECASE,
)

# Factual question starters that always trigger web search.
_FACTUAL_STARTERS = re.compile(
    r"^(?:who|when|where|what|which|how\s+many|how\s+old)\b",
    re.IGNORECASE,
)

# URL / website lookup phrases that always trigger web search.
_URL_PHRASES = re.compile(
    r"\b(url|website|link|official\s+page|homepage|site)\b",
    re.IGNORECASE,
)

# Pronoun / context-dependent tokens that require antecedent resolution.
_PRONOUN_TOKENS = re.compile(
    r"\b(he|him|his|she|her|they|them|their|it|its|this|that|these|those)\b",
    re.IGNORECASE,
)

# Common head nouns that follow "this/that/these/those" — these make them
# determiners, not pronouns, and should not trigger pronoun resolution.
_DEM_HEAD_EXCLUDE = frozenset({
    "job", "work", "task", "thing", "time", "day", "week", "month", "year",
    "question", "answer", "point", "issue", "problem", "topic", "subject",
    "matter", "case", "situation", "example", "idea", "concept",
})

# Words that indicate a person-type entity (for pronoun gender matching).
_PERSON_INDICATORS = frozenset({
    "actor", "actress", "director", "singer", "writer", "author", "poet",
    "president", "prime", "minister", "king", "queen", "ceo", "chancellor",
    "leader", "governor", "mayor", "captain", "player", "athlete",
    "musician", "artist", "scientist", "researcher", "professor",
    "politician", "diplomat", "journalist", "anchor", "host",
    "indian", "american", "british", "telugu", "tamil", "malayalam",
})

_CONFIDENCE = {
    QueryType.NEWS: 0.9,
    QueryType.CURRENT_INFORMATION: 0.85,
    QueryType.TIME_SENSITIVE: 0.85,
    QueryType.LOCAL_INFORMATION: 0.7,
    QueryType.TECHNICAL_DOCUMENTATION: 0.7,
    QueryType.FACT_CHECK: 0.75,
    QueryType.COMPARISON: 0.6,
    QueryType.RECOMMENDATION: 0.65,
    QueryType.GENERAL_KNOWLEDGE: 0.4,
    QueryType.UNKNOWN: 0.2,
}


def _query_type_to_string(query_type: QueryType) -> str:
    return query_type.value


def _jaccard_similarity(a: str, b: str) -> float:
    """Character-level Jaccard similarity between two strings."""
    set_a: Set[str] = set(a.lower())
    set_b: Set[str] = set(b.lower())
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


def _levenshtein_distance(a: str, b: str) -> int:
    """Simple Levenshtein distance for typo detection."""
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + cost,
            ))
        previous = current
    return previous[-1]


def _find_entity_typo_correction(word: str, entities: list) -> Optional[str]:
    """Return a corrected entity name if *word* is a likely typo of one.

    Uses three strategies:
    1. Prefix match: query word starts with entity word start (or vice versa)
    2. Jaccard similarity: character overlap > 0.75
    3. Levenshtein distance: <= 2 for short words, <= 3 for long words

    Returns None when no confident match exists or when multiple entities
    are equally close (ambiguous).
    """
    if not word or not entities:
        return None

    best_match: Optional[str] = None
    best_score = 0.0
    tied = False

    for entity in entities:
        name = entity.get("name", "")
        if not name:
            continue
        # Compare against the full name and each individual word
        candidates = [name.lower()] + name.lower().split()
        for cand in candidates:
            score = 0.0

            # Strategy 1: prefix match (strong signal)
            if word.lower().startswith(cand[:3]) or cand.startswith(word[:3]):
                score = 0.9
            # Strategy 2: Jaccard similarity
            elif _jaccard_similarity(word, cand) > 0.75:
                score = 0.8
            # Strategy 3: Levenshtein distance
            else:
                dist = _levenshtein_distance(word.lower(), cand)
                threshold = 2 if len(word) <= 6 else 3
                if dist <= threshold:
                    score = 0.7 - (dist * 0.1)

            if score > best_score:
                best_score = score
                best_match = name
                tied = False
            elif score == best_score and score > 0 and name != best_match:
                # Don't mark as tied if one name contains the other (e.g.
                # "Anaswara Rajan" vs "Anaswara") — prefer the longer match.
                if name in best_match or best_match in name:
                    if len(name) > len(best_match):
                        best_match = name
                else:
                    tied = True

    if tied or best_match is None or best_score < 0.7:
        return None
    return best_match


def _extract_entity_candidates(text: str) -> list:
    """Extract potential entity names (capitalized phrases) from *text*.

    Extracts multi-word capitalized phrases first, then single capitalized
    words that are not part of a multi-word match.
    """
    candidates = []
    # Find multi-word capitalized phrases first
    multi_word_matches = list(
        re.finditer(r"\b([A-Z][a-z]{1,}(?:\s+[A-Z][a-z]{1,}){0,3})\b", text)
    )
    multi_word_spans = set()
    for m in multi_word_matches:
        phrase = m.group(1)
        if phrase.lower() not in {
            "the", "this", "that", "these", "those", "who", "what",
            "where", "when", "why", "how",
            "indian", "american", "british", "telugu", "tamil", "malayalam",
            "january", "february", "march", "april", "may", "june", "july",
            "august", "september", "october", "november", "december",
            "monday", "tuesday", "wednesday", "thursday", "friday",
            "saturday", "sunday",
        }:
            candidates.append(phrase)
        # Mark all character positions covered by this match
        for i in range(m.start(), m.end()):
            multi_word_spans.add(i)

    # Find single capitalized words NOT part of multi-word matches
    for m in re.finditer(r"\b([A-Z][a-z]{2,})\b", text):
        # Skip if this word is entirely within a multi-word match
        if any(m2.start() <= m.start() < m2.end() for m2 in multi_word_matches):
            continue
        word = m.group(1)
        if word.lower() not in {
            "the", "this", "that", "these", "those", "who", "what",
            "where", "when", "why", "how", "tell", "talk", "discuss",
            "about", "more", "go", "on", "continue", "elaborate", "expand",
            "indian", "american", "british", "telugu", "tamil", "malayalam",
            "january", "february", "march", "april", "may", "june", "july",
            "august", "september", "october", "november", "december",
            "monday", "tuesday", "wednesday", "thursday", "friday",
            "saturday", "sunday",
        }:
            candidates.append(word)
    return candidates


class ResearchRouter:
    """Decide whether (and how) a user query needs live web research."""

    def __init__(self, planner=None, classify: Optional[Callable[..., str]] = None):
        from friday.research.planner import ResearchPlanner

        self.planner = planner or ResearchPlanner()
        self.classify = classify

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def decide(
        self,
        user_query: str,
        conversation_context=None,
        existing_retrieval_context=None,
    ) -> ResearchDecision:
        """Classify *user_query* and produce a :class:`ResearchDecision`.

        *conversation_context* is a :class:`ShortTermContext` carrying
        short-term session state (history, goal entities, last search, etc.).
        It is used for follow-up reference resolution and typo correction.
        """
        text = (user_query or "").strip()
        if not text:
            return ResearchDecision(reason="empty query", query_type=QueryType.UNKNOWN.value)

        low = text.lower()

        # Explicit research requests take priority (checked before context
        # resolution so that "Look this up on the internet" is not blocked by
        # a missing antecedent for "this").
        if _EXPLICIT_REQUEST.search(low):
            subject = _EXPLICIT_STRIP.sub("", text).strip().rstrip("?.! ")
            subject = subject or text
            query_type = self._classify(subject, conversation_context)
            if query_type == QueryType.UNKNOWN:
                query_type = QueryType.CURRENT_INFORMATION
            queries = self.planner.plan(subject, query_type)
            return ResearchDecision(
                needs_web=True,
                reason="explicit search request",
                query_type=_query_type_to_string(query_type),
                confidence=0.95,
                search_queries=queries,
                explicit_request=True,
            )

        # Phase 1: Resolve follow-up references using conversation context.
        resolved_text, resolution_info = self._resolve_with_context(text, low, conversation_context)
        if resolution_info.get("status") == "ambiguous":
            return ResearchDecision(
                needs_web=False,
                reason=resolution_info.get("reason", "ambiguous entity reference"),
                query_type=QueryType.UNKNOWN.value,
                confidence=0.0,
                search_queries=[],
                clarification=resolution_info.get("clarification", ""),
            )
        if resolution_info.get("status") == "unresolved":
            return ResearchDecision(
                needs_web=False,
                reason=resolution_info.get("reason", "unresolved reference"),
                query_type=QueryType.UNKNOWN.value,
                confidence=0.0,
                search_queries=[],
                clarification=resolution_info.get("clarification", ""),
            )

        query_type = self._classify(resolved_text, conversation_context)
        # Phase 1: If classification returned UNKNOWN but the resolved text
        # contains a known entity, treat as factual knowledge.
        if query_type == QueryType.UNKNOWN and conversation_context is not None:
            context_entities = self._gather_context_entities(conversation_context)
            if context_entities and _extract_entity_candidates(resolved_text):
                entity_match = self._match_entity_in_query(resolved_text, context_entities)
                if entity_match:
                    query_type = QueryType.GENERAL_KNOWLEDGE

        # Phase 1: Try typo correction for entity-name typos in factual queries.
        if conversation_context is not None and query_type in (
            QueryType.GENERAL_KNOWLEDGE,
            QueryType.UNKNOWN,
        ):
            context_entities = self._gather_context_entities(conversation_context)
            if context_entities and _extract_entity_candidates(resolved_text):
                corrected = self._try_typo_correction(
                    resolved_text, resolved_text.lower(), context_entities
                )
                if corrected and corrected != resolved_text:
                    resolved_text = corrected
                    query_type = QueryType.GENERAL_KNOWLEDGE

        needs_web = self._needs_web(query_type, resolved_text.lower(), conversation_context)

        # Phase 1: If resolution produced a resolved entity via pronoun
        # resolution, typo correction, or entity match, treat as factual
        # knowledge needing web search. Plain tell-me-about phrasing without
        # resolution lets the classifier decide the query type.
        if resolution_info.get("status") == "resolved":
            resolution_reason = resolution_info.get("reason", "")
            if resolution_reason in (
                "pronoun resolution",
                "pronoun resolution in tell-me-about",
                "typo correction",
                "entity match",
            ):
                query_type = QueryType.GENERAL_KNOWLEDGE
                needs_web = True
            elif resolution_reason == "tell-me-about phrasing":
                # Tell-me-about with a named entity is a factual lookup.
                subject = resolution_info.get("entity", "")
                if subject and _extract_entity_candidates(subject):
                    query_type = QueryType.GENERAL_KNOWLEDGE
                    needs_web = True
                elif conversation_context is not None:
                    context_entities = self._gather_context_entities(conversation_context)
                    if context_entities and _extract_entity_candidates(subject):
                        entity_match = self._match_entity_in_query(subject, context_entities)
                        if entity_match:
                            query_type = QueryType.GENERAL_KNOWLEDGE
                            needs_web = True

        plan: list = []
        if needs_web:
            plan = self.planner.plan(resolved_text, query_type)
            factual_types = (
                QueryType.GENERAL_KNOWLEDGE,
                QueryType.FACT_CHECK,
                QueryType.COMPARISON,
                QueryType.RECOMMENDATION,
                QueryType.TECHNICAL_DOCUMENTATION,
            )
            if query_type in factual_types:
                wikipedia_query = f"Wikipedia {resolved_text}"
                plan.append(wikipedia_query)
            plan = list(dict.fromkeys(plan))

        return ResearchDecision(
            needs_web=needs_web,
            reason=self._reason(query_type, needs_web),
            query_type=_query_type_to_string(query_type),
            confidence=float(_CONFIDENCE.get(query_type, 0.0)),
            search_queries=plan,
            clarification=resolution_info.get("clarification", ""),
        )

    # ------------------------------------------------------------------
    # Phase 1: Follow-up resolution & entity-aware classification
    # ------------------------------------------------------------------

    def _classify(self, text: str, conversation_context=None) -> QueryType:
        """Classify *text* into a QueryType, using the injected ``classify``
        callable if one was provided, otherwise falling back to deterministic
        heuristics."""
        if self.classify is not None:
            try:
                return QueryType(self.classify(text))
            except (ValueError, TypeError):
                return QueryType.UNKNOWN
        return self._classify_type(text, conversation_context)

    def _classify_type(self, text: str, conversation_context=None) -> QueryType:
        """Classify *text* into a QueryType using deterministic signals."""
        low = text.lower()
        if _CONTEXT_QUERY.search(low):
            return QueryType.UNKNOWN
        if _OPINION_QUERY.search(low):
            return QueryType.UNKNOWN
        if _FACT_CHECK.search(low):
            return QueryType.FACT_CHECK
        if _NEWS.search(low):
            return QueryType.NEWS
        if _FRESHNESS.search(low):
            return QueryType.CURRENT_INFORMATION
        if _TIME_SENSITIVE.search(low):
            return QueryType.TIME_SENSITIVE
        if _COMPARISON.search(low):
            return QueryType.COMPARISON
        if _RECOMMENDATION.search(low):
            return QueryType.RECOMMENDATION
        if _DOCS.search(low):
            return QueryType.TECHNICAL_DOCUMENTATION
        if _LOCAL.search(low):
            return QueryType.LOCAL_INFORMATION
        if _FACTUAL_STARTERS.search(low):
            return QueryType.GENERAL_KNOWLEDGE
        if _KNOWLEDGE_PHRASING.search(low):
            return QueryType.GENERAL_KNOWLEDGE
        return QueryType.UNKNOWN

    def _needs_web(self, query_type: QueryType, low: str, conversation_context=None) -> bool:
        """Decide whether *query_type* requires live web research."""
        always_web = {
            QueryType.NEWS,
            QueryType.CURRENT_INFORMATION,
            QueryType.TIME_SENSITIVE,
            QueryType.FACT_CHECK,
            QueryType.COMPARISON,
            QueryType.RECOMMENDATION,
            QueryType.TECHNICAL_DOCUMENTATION,
            QueryType.GENERAL_KNOWLEDGE,
        }
        return query_type in always_web

    def _reason(self, query_type: QueryType, needs_web: bool) -> str:
        """Human-readable reason for the routing decision."""
        if not needs_web:
            return "no external information needed"
        reasons = {
            QueryType.NEWS: "query requests latest news",
            QueryType.CURRENT_INFORMATION: "query asks for current information",
            QueryType.TIME_SENSITIVE: "query is time-sensitive",
            QueryType.FACT_CHECK: "query asks to verify a claim",
            QueryType.COMPARISON: "query compares current options",
            QueryType.RECOMMENDATION: "query asks for a current recommendation",
            QueryType.TECHNICAL_DOCUMENTATION: "query requests technical documentation",
            QueryType.GENERAL_KNOWLEDGE: "query asks factual question requiring external verification",
            QueryType.UNKNOWN: "unresolved query type",
        }
        return reasons.get(query_type, "needs external verification")

    def _resolve_with_context(
        self,
        text: str,
        low: str,
        conversation_context=None,
    ) -> tuple:
        """Resolve pronouns and context-dependent references using context.

        Returns ``(resolved_text, info)``.
        """
        info = {"status": "not_needed"}

        # Check for "tell me about X" style phrasings FIRST (before pronoun
        # check) because "Tell me about her" contains "her" which is a
        # pronoun token, but we still want to handle the tell-me-about
        # structure.
        m_tell = _TELL_ME_ABOUT.match(text)
        if m_tell:
            subject = m_tell.group(1).strip()
            if subject:
                # If the subject is a pronoun, we need context to resolve it.
                if self._has_real_pronoun(subject):
                    context_entities = self._gather_context_entities(conversation_context)
                    if not context_entities:
                        info["status"] = "unresolved"
                        info["reason"] = "no conversation context available for pronoun resolution"
                        info["clarification"] = (
                            "I don't have previous conversation context to resolve that "
                            "reference. Could you please restate your question with the full name?"
                        )
                        return text, info
                    resolved_subject, _is_amb = self._resolve_pronouns(subject, subject.lower(), context_entities)
                    if _is_amb:
                        info["status"] = "ambiguous"
                        info["reason"] = "pronoun reference matches multiple entities"
                        info["clarification"] = (
                            "I'm not sure which person or topic you're referring to. "
                            "Could you please specify the name?"
                        )
                        return text, info
                    if resolved_subject != subject:
                        info["status"] = "resolved"
                        info["reason"] = "pronoun resolution in tell-me-about"
                        info["entity"] = resolved_subject
                        return resolved_subject, info
                    # Pronoun couldn't be resolved
                    info["status"] = "unresolved"
                    info["reason"] = "unresolved pronoun in tell-me-about"
                    info["clarification"] = (
                        "I'm not sure who you're referring to. Could you please specify the name?"
                    )
                    return text, info
                # Non-pronoun subject: factual lookup
                info["status"] = "resolved"
                info["reason"] = "tell-me-about phrasing"
                info["entity"] = subject
                return subject, info

        # Quick check: does the query contain any real pronoun/context token?
        if not self._has_real_pronoun(low):
            return text, info

        # Without conversation context, we cannot resolve pronouns — but the
        # query should still proceed to normal classification rather than being
        # blocked outright.
        context_entities = self._gather_context_entities(conversation_context)
        if not context_entities:
            return text, info

        # Try typo correction first
        corrected = self._try_typo_correction(text, low, context_entities)
        if corrected:
            info["status"] = "resolved"
            info["reason"] = "typo correction"
            info["entity"] = corrected
            return corrected, info

        # Try pronoun resolution against context entities
        resolved, is_ambiguous = self._resolve_pronouns(text, low, context_entities)
        if is_ambiguous:
            info["status"] = "ambiguous"
            info["reason"] = "pronoun reference matches multiple entities"
            info["clarification"] = (
                "I'm not sure which person or topic you're referring to. "
                "Could you please specify the name?"
            )
            return text, info
        if resolved != text:
            info["status"] = "resolved"
            info["reason"] = "pronoun resolution"
            return resolved, info

        # Check if query mentions a context entity by name (possibly with typo)
        entity_match = self._match_entity_in_query(text, context_entities)
        if entity_match:
            info["status"] = "resolved"
            info["reason"] = "entity match"
            info["entity"] = entity_match
            return text, info

        # Pronouns present but no match
        info["status"] = "ambiguous"
        info["reason"] = "pronoun reference without clear antecedent"
        info["clarification"] = (
            "I'm not sure which person or topic you're referring to. "
            "Could you please specify the name?"
        )
        return text, info

    def _gather_context_entities(self, conversation_context=None) -> list:
        """Gather known entities from conversation context.

        Looks at ShortTermContext.history for past entity mentions and
        goal_entities for structured entities.
        """
        entities = []
        if conversation_context is None:
            return entities

        history = getattr(conversation_context, "history", None) or []
        for turn in history:
            if not isinstance(turn, dict):
                continue
            transcript = turn.get("transcript", "")
            response = turn.get("response", "")
            for phrase in _extract_entity_candidates(transcript):
                ent_info = self._infer_entity_type(phrase, transcript + " " + response)
                entities.append({"name": phrase, "type": ent_info.get("type", "ENTITY"), "gender": ent_info.get("gender", ""), "source": "history_transcript"})
            for phrase in _extract_entity_candidates(response):
                ent_info = self._infer_entity_type(phrase, transcript + " " + response)
                entities.append({"name": phrase, "type": ent_info.get("type", "ENTITY"), "gender": ent_info.get("gender", ""), "source": "history_response"})

        goal_entities = getattr(conversation_context, "goal_entities", None) or {}
        for key, val in goal_entities.items():
            if isinstance(val, str) and val:
                entities.append({"name": val, "type": key.upper(), "source": "goal_entities"})

        last_search = getattr(conversation_context, "last_search", None) or {}
        if isinstance(last_search, dict):
            query = last_search.get("query", "")
            if query:
                entities.append({"name": query, "type": "SEARCH_QUERY", "source": "last_search"})

        seen = set()
        deduped = []
        for e in entities:
            key = e["name"].lower()
            if key not in seen:
                seen.add(key)
                deduped.append(e)
        return deduped

    @staticmethod
    def _infer_entity_type(name: str, context_text: str) -> str:
        """Infer entity type from context clues.

        Looks for person indicators (actor, actress, director, nationality,
        etc.) near *any* occurrence of the entity mention to classify as
        PERSON vs ENTITY. Checks every occurrence so gender/person clues in
        response text (e.g. "actress") are found even when the name first
        appears in a question transcript.
        """
        low_ctx = context_text.lower()
        name_lower = name.lower()
        gender = ""

        # Scan ALL occurrences of the name for gender clues.
        start = 0
        while True:
            idx = low_ctx.find(name_lower, start)
            if idx == -1:
                break
            s = max(0, idx - 50)
            e = min(len(low_ctx), idx + len(name_lower) + 50)
            window = low_ctx[s:e]
            if re.search(r"\b(actress|she|her|hers)\b", window):
                gender = "female"
                break
            elif re.search(r"\b(actor|he|him|his)\b", window):
                gender = "male"
                break
            start = idx + 1

        # Scan ALL occurrences for person indicators.
        start = 0
        while True:
            idx = low_ctx.find(name_lower, start)
            if idx == -1:
                break
            s = max(0, idx - 50)
            e = min(len(low_ctx), idx + len(name_lower) + 50)
            window = low_ctx[s:e]
            for indicator in _PERSON_INDICATORS:
                if indicator in window:
                    return {"type": "PERSON", "gender": gender}
            start = idx + 1

        return {"type": "ENTITY", "gender": gender}

    def _try_typo_correction(self, text: str, low: str, context_entities: list) -> Optional[str]:
        """Attempt to correct typos in entity names using context entities."""
        candidates = _extract_entity_candidates(text)
        if not candidates:
            return None

        corrections = {}
        for candidate in candidates:
            corrected = _find_entity_typo_correction(candidate, context_entities)
            if corrected and corrected.lower() != candidate.lower():
                corrections[candidate] = corrected

        if not corrections:
            return None

        result = text
        for original, fixed in corrections.items():
            result = re.sub(
                r"\b" + re.escape(original) + r"\b",
                fixed,
                result,
                flags=re.IGNORECASE,
            )
        return result

    def _has_real_pronoun(self, low: str) -> bool:
        """Check if *low* contains a real pronoun (not a determiner like "this job").

        "this/that/these/those" followed by a noun are determiners, not pronouns,
        and should not trigger pronoun resolution.
        """
        for m in _PRONOUN_TOKENS.finditer(low):
            word = m.group(0).lower()
            if word in ("this", "that", "these", "those"):
                # Check if followed by a noun (determiner usage)
                m2 = re.search(r"\b" + re.escape(word) + r"\s+([a-z]{2,})\b", low)
                if m2 and m2.group(1).lower() in _DEM_HEAD_EXCLUDE:
                    continue
            return True
        return False

    def _resolve_pronouns(self, text: str, low: str, context_entities: list) -> tuple:
        """Replace pronouns with the most recent matching entity from context.

        Uses gender/number hints + recency ordering. Relaxes entity-type
        matching since context entities may not be precisely typed.

        Returns (resolved_text, is_ambiguous).
        """
        has_male = bool(re.search(r"\b(he|him|his)\b", low))
        has_female = bool(re.search(r"\b(she|her)\b", low))
        has_group = bool(re.search(r"\b(they|them|their)\b", low))
        has_entity = bool(re.search(r"\b(it|its)\b", low))
        has_dem = bool(re.search(r"\b(this|that|these|those)\\b", low))

        if not (has_male or has_female or has_group or has_entity or has_dem):
            return text, False

        # Filter entities by pronoun compatibility (relaxed typing)
        compatible = []
        gendered_matches = []
        unknown_gender_matches = []
        for e in context_entities:
            etype = e.get("type", "").upper()
            egender = e.get("gender", "")
            name = e.get("name", "")
            if has_male:
                if etype in ("PERSON", "PERSON_ROLE") or etype == "ENTITY":
                    if egender in ("male", ""):
                        compatible.append(e)
                        if egender == "male":
                            gendered_matches.append(e)
                        else:
                            unknown_gender_matches.append(e)
            elif has_female:
                if etype in ("PERSON", "PERSON_ROLE") or etype == "ENTITY":
                    if egender == "female":
                        compatible.append(e)
                        gendered_matches.append(e)
                    elif egender in ("", "unknown"):
                        compatible.append(e)
                        unknown_gender_matches.append(e)
            elif has_group:
                if etype in ("GROUP", "ORGANIZATION") or etype == "ENTITY":
                    compatible.append(e)
            elif has_entity:
                if etype not in ("PERSON", "PERSON_ROLE", "GROUP", "ORGANIZATION"):
                    compatible.append(e)
            elif has_dem:
                if etype in ("ENTITY", "EVENT", "PLACE", "GROUP", "ORGANIZATION"):
                    compatible.append(e)

        if not compatible:
            return text, False

        # For gendered pronouns, prefer explicitly gender-matched entities
        # over unknown-gender entities. If any gender-matched entity exists,
        # only consider those; otherwise fall back to unknown-gender entities.
        if has_male or has_female:
            if gendered_matches:
                compatible = gendered_matches

        # Detect ambiguity: multiple candidates means we cannot confidently
        # resolve the pronoun.
        if len(compatible) > 1:
            return text, True

        # Sort by recency (entities already in recency order from _gather_context_entities)
        best = compatible[0]
        entity_name = best["name"]

        result = text
        if has_male:
            result = re.sub(
                r"\b(he|him|his)\b",
                lambda m: entity_name if m.group(0).lower() in ("he", "him") else entity_name + "'s",
                result,
                flags=re.IGNORECASE,
            )
        elif has_female:
            result = re.sub(r"\b(she|her)\b", entity_name, result, flags=re.IGNORECASE)
        elif has_group:
            result = re.sub(r"\b(they|them|their)\b", entity_name, result, flags=re.IGNORECASE)
        elif has_entity:
            result = re.sub(r"\b(it|its)\b", entity_name, result, flags=re.IGNORECASE)
        elif has_dem:
            result = re.sub(r"\b(this|that|these|those)\b", entity_name, result, flags=re.IGNORECASE)

        return result, False

    def _match_entity_in_query(self, text: str, context_entities: list) -> Optional[str]:
        """Check if *text* mentions a context entity by name.

        Returns the matched entity name or None.
        """
        text_words = set(text.lower().split())
        for e in context_entities:
            name = e["name"]
            name_words = set(name.lower().split())
            significant = {w for w in name_words if len(w) > 3}
            if significant and significant.intersection(text_words):
                return name
        return None


__all__ = ["ResearchRouter"]
