---
name: friday-regression-review
description: Regression testing, test suite management, performance monitoring, and regression detection for F.R.I.D.A.Y.
version: "1.0.0"
category: regression-review
---

# F.R.I.D.A.Y. Regression Review Skill

## Activation Criteria
- User wants to run regression tests on F.R.I.D.A.Y.
- User wants to compare test results against baseline
- User needs to identify test failures or performance regressions
- User wants to verify no regressions after code changes
- User wants to review test coverage and identify gaps

## When to Use
- Running full test suite after code changes
- Comparing test results against baseline metrics
- Identifying new test failures or performance regressions
- Verifying test coverage across modules
- Running pre-release regression checks

## Step-by-Step Workflow
1. Receive regression review request from user
2. Identify test scope (full suite, specific module, specific category)
3. Run test suite with appropriate markers
4. Compare results against baseline
5. Identify new failures or performance regressions
6. Report findings and recommendations

## Relevant Repository Modules
- tests/ - Test suite directory
- friday/core/conversation.py - Conversation manager (regression target)
- friday/core/assistant.py - Main assistant (regression target)
- friday/brain/web_search.py - Web search (regression target)
- friday/research/ - Research subsystem (regression target)
- friday/reasoning/ - Reasoning layer (regression target)
- friday/tools/ - Tools layer (regression target)
- friday/skills/ - Skills layer (regression target)
- friday/safety/ - Safety layer (regression target)
- pytest.ini - Test configuration and markers
- tests/ - Regression tests; generated outputs stay in ignored logs/ or reports/

## Boundary Constraints
- Do not modify test files without explicit user approval
- Do not change test expectations without justification
- Respect test markers (unit, integration, hardware, ollama, security, release)
- Do not skip tests without documentation
- Do not fabricate test results

## Required Tests and Verification
- Run python -m pytest tests -q --tb=line -p no:cacheprovider (full suite)
- Run python -m pytest tests/test_research_router.py tests/test_query_cleaning.py tests/test_wikipedia_provider.py tests/test_research_search.py -v
- Run python -m pytest tests/test_research_agent.py tests/test_research_routing.py -v
- Run python -m pytest tests/test_knowledge_skill.py -q (if exists)
- Compare results against baseline (95 failed / 1658 passed baseline)
- Report new failures vs. pre-existing failures

## Failure Handling
- If test suite fails to collect, report import errors
- If test suite crashes, report crash details
- If new failures detected, report them separately from pre-existing failures
- If performance regression detected, report metrics comparison
- If test infrastructure broken, report setup issues
