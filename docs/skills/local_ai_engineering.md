---
name: local-ai-engineering
description: Local LLM engineering, model management, Bonsai/llama.cpp server lifecycle, NVIDIA provider configuration, and local inference optimization.
version: "1.0.0"
category: local-ai
---

# F.R.I.D.A.Y. Local AI Engineering Skill

## Activation Criteria
- User asks about local LLM model management (Bonsai, Ollama, llama.cpp)
- User needs to configure NVIDIA API provider or local model
- User wants to start/stop the local reasoning server
- User needs model quantization, context window, or performance tuning
- User asks about local inference health or diagnostics
- User wants to switch between NVIDIA and local reasoning providers

## When to Use
- Configuring or managing the local reasoning server (llama.cpp/Bonsai)
- Switching between NVIDIA API and local LLM providers
- Diagnosing model loading or inference failures
- Managing model context windows and quantization settings
- Verifying local inference health and performance

## Step-by-Step Workflow
1. Receive AI engineering request from user
2. Check current reasoning provider configuration (config.yaml, env vars)
3. Verify local model availability and server status
4. Perform requested action (start server, switch provider, etc.)
5. Verify the change took effect
6. Report status to user

## Relevant Repository Modules
- friday/reasoning/llamacpp_reasoner.py - Local llama.cpp/Bonsai reasoner
- friday/reasoning/nvidia_reasoner.py - NVIDIA API reasoner
- friday/reasoning/local_reasoner.py - Local reasoner wrapper
- friday/reasoning/llamacpp_server.py - llama.cpp server manager
- friday/reasoning/gating.py - Reasoner gating logic
- friday/reasoning/prompt.py - System prompt configuration
- friday/core/assistant.py - Assistant initialization with reasoner
- friday/utils/config_validator.py - Configuration validation
- config.yaml - reasoning section configuration
- .env / .env.example - Environment variable configuration

## Boundary Constraints
- Never expose NVIDIA API keys in logs or output
- Do not modify model files without user consent
- Respect dry_run and allow_real_execution settings
- Do not start/stop inference servers without user request
- Keep API keys out of conversation history

## Required Tests and Verification
- Run python -m pytest tests/test_llamacpp_reasoner.py -q --tb=short
- Run python -m pytest tests/test_llamacpp_server.py -q --tb=short
- Run python -m pytest tests/test_reasoner_gating.py -q --tb=short
- Verify reasoning config loads: python -c "from friday.utils.config_validator import validate_config; import yaml; validate_config(yaml.safe_load(open('config.yaml')))"

## Failure Handling
- If NVIDIA API key missing, suggest setting NVIDIA_API_KEY env var
- If llama.cpp server not running, suggest starting it
- If model file missing, report missing file path
- If provider fails, suggest fallback to local model
