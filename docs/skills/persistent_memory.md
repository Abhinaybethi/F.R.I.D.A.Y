---
name: persistent-memory
description: Persistent memory management, session context, entity tracking, and conversation history for F.R.I.D.A.Y.
version: "1.0.0"
category: memory
---

# F.R.I.D.A.Y. Persistent Memory Skill

## Activation Criteria
- User asks to remember or recall information
- User wants to manage conversation session state
- User needs entity/topic context across turns
- User asks about previous conversation history
- User wants to prune or manage memory retention

## When to Use
- Storing and retrieving user preferences and facts
- Managing conversation session state and context
- Entity resolution across conversation turns
- Memory pruning and retention management
- Conversation history retrieval

## Step-by-Step Workflow
1. Receive memory request from user
2. Identify memory operation (store, retrieve, update, delete, prune)
3. Validate operation against permissions
4. Execute memory operation
5. Verify result and report to user

## Relevant Repository Modules
- friday/memory/ - Memory service implementation
- friday/core/conversation.py - Conversation context management
- friday/core/session.py - Session management
- friday/core/state.py - State management
- friday/research/router.py - Research query routing
- config.yaml - memory section configuration
- .data/memory.db - Memory database (SQLite)

## Boundary Constraints
- Do not store sensitive information without explicit user consent
- Respect retention_days configuration
- Do not expose memory contents in logs
- Respect max_turns_per_session limits
- Do not modify memory database directly outside of service API

## Required Tests and Verification
- Run python -m pytest tests/test_memory_service.py -q
- Run python -m pytest tests/test_memory_store.py -q
- Run python -m pytest tests/test_memory_retrieval.py -q
- Run python -m pytest tests/test_memory_integration.py -q
- Run python -m pytest tests/test_context_integrity.py -q
- Verify config.yaml validates with python -c "from friday.utils.config_validator import validate_config; import yaml; validate_config(yaml.safe_load(open('config.yaml')))"

## Failure Handling
- If memory service unavailable, report degradation to user
- If memory write fails, report error and continue without memory
- If memory read fails, return empty results gracefully
- If retention prune fails, report error but keep existing memory
