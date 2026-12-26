---
name: agent-orchestration
description: Agent coordination, conversation management, tool orchestration, and multi-agent workflow orchestration for F.R.I.D.A.Y.
version: "1.0.0"
category: agent-orchestration
---

# F.R.I.D.A.Y. Agent Orchestration Skill

## Activation Criteria
- User wants to coordinate multiple assistant actions in sequence
- User needs to manage conversation state across multiple turns
- User wants to chain tool executions with dependency tracking
- User requests agent handoff or context transfer between tasks
- User needs to manage pending confirmations or approvals

## When to Use
- Multi-step user requests requiring coordination
- Conversation state management across turns
- Tool execution chaining with dependency tracking
- Approval/confirmation workflows for sensitive actions
- Session lifecycle management

## Step-by-Step Workflow
1. Receive orchestration request from user
2. Parse request into sequential actions
3. Validate each action against safety permissions
4. Execute actions in sequence with error handling
5. Track conversation state throughout execution
6. Handle confirmations for sensitive actions
7. Report completion status and any errors

## Relevant Repository Modules
- friday/core/conversation.py - Conversation manager and state
- friday/core/assistant.py - Main assistant orchestration
- friday/core/command_router.py - Command routing to skills
- friday/core/system_commands.py - System command handling
- friday/intent/router.py - Intent classification
- friday/intent/models.py - Intent data models
- friday/tools/registry.py - Tool registry and dispatch
- friday/safety/permissions.py - Permission validation
- friday/safety/confirmation.py - Confirmation handling
- friday/safety/validator.py - Action validation
- friday/memory/ - Memory service (if enabled)

## Boundary Constraints
- Never execute destructive actions without explicit confirmation
- Respect dry_run and allow_real_execution settings
- Never bypass permission gates
- Do not carry search results between unrelated conversation turns
- Do not inject temporary search diagnostics into conversation history

## Required Tests and Verification
- Run python -m pytest tests/test_conversation_state.py -q --tb=short
- Run python -m pytest tests/test_context_integrity.py -q --tb=short
- Run python -m pytest tests/test_voice_conversation.py -q --tb=short
- Run python -m pytest tests/test_voice_flow.py -q --tb=short

## Failure Handling
- If permission denied, report denial reason to user
- If tool execution fails, report error and continue with next action if possible
- If confirmation required, pause and request user confirmation
- If conversation state corrupted, suggest session reset
