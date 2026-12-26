---
name: friday-architecture
description: Architecture planning, system design review, and technology decision documentation for F.R.I.D.A.Y. components.
version: "1.0.0"
category: architecture
---

# F.R.I.D.A.Y. Architecture Skill

## Activation Criteria
- User requests system architecture planning, design review, or technology evaluation
- User asks about system boundaries, component interactions, or data flow
- User needs to evaluate technology choices (LLM providers, vector DBs, UI frameworks)
- User requests documentation of architecture decisions (ADRs)
- User asks about module boundaries, coupling, or dependency analysis

## When to Use
- Planning new features or refactoring existing components
- Evaluating technology stack decisions (e.g., Bonsai vs. Ollama, Qdrant vs. Chroma)
- Reviewing system design for consistency with F.R.I.D.A.Y. architecture principles
- Documenting architecture decisions for future reference
- Analyzing coupling between modules (brain <-> router <-> skills)

## Step-by-Step Workflow
1. Receive architecture request from user
2. Review current architecture docs (docs/ARCHITECTURE.md, docs/PLAN-phase3-research.md)
3. Analyze affected modules and their dependencies
4. Identify security boundaries and permission requirements
5. Document the architecture decision with pros/cons
6. Update relevant documentation files
7. Verify no circular dependencies or security violations
8. Return architectural recommendation to user

## Relevant Repository Modules
- friday/core/conversation.py - Conversation flow and context management
- friday/core/assistant.py - Main assistant orchestration
- friday/intent/router.py - Intent classification and routing
- friday/brain/router.py - Brain routing decisions
- friday/brain/llm_client.py - LLM client interface
- friday/reasoning/llamacpp_reasoner.py - Local LLM reasoning
- friday/reasoning/nvidia_reasoner.py - NVIDIA API reasoning
- friday/research/agent.py - Research agent pipeline
- friday/research/search/ddg_provider.py - DuckDuckGo search provider
- friday/research/search/wikipedia_provider.py - Wikipedia search provider
- friday/research/search/base.py - Base provider and dedupe logic
- friday/tools/registry.py - Tool registry and dispatch
- friday/safety/permissions.py - Permission validation
- friday/safety/validator.py - Action validation

## Boundary Constraints
- Never modify production code without explicit user approval
- Do not delete or refactor existing modules without documentation
- Respect permission gates - never execute destructive actions without confirmation
- Keep architecture documentation in sync with actual code structure
- Do not introduce new dependencies without evaluation

## Required Tests and Verification
- Run python -m pytest tests/test_research_router.py -q --tb=short
- Run python -m pytest tests/test_intent_router.py -q --tb=short
- Run python -m pytest tests/test_reasoner_gating.py -q --tb=short
- Verify config.yaml validates with python -c "from friday.utils.config_validator import validate_config; import yaml; validate_config(yaml.safe_load(open('config.yaml')))"

## Failure Handling
- If config validation fails, report specific validation errors to user
- If module imports fail, report missing dependencies
- If circular dependencies detected, report and suggest refactoring
