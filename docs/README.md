# F.R.I.D.A.Y. Documentation

## Start here

- [Clean installation](CLEAN_INSTALL.md): environment and dependencies.
- [Architecture](ARCHITECTURE.md): subsystem boundaries.
- [Lightweight runtime](LIGHTWEIGHT_RUNTIME.md): resource modes and on-demand models.
- [Wake-word setup](WAKE_WORD.md): optional CPU-only standby recognition.
- [Background research](BACKGROUND_RESEARCH.md): bounded background task execution.
- [Security](SECURITY.md): permissions, confirmation, local data boundaries.
- [Image generation](IMAGE_GENERATION.md): optional model setup.

## Engineering knowledge

The [skills](skills/) directory contains Markdown agent guides, not executable Python code. Runtime Python stays under `friday/`. Tests live under `tests/`; installation and diagnostics scripts live under `scripts/`.

## Historical evidence

Existing phase reports, plans and scorecards are retained as historical evidence. The [previous detailed README](archive/README_V1.md) records older architecture and performance claims; do not use those as current certification. Fresh generated test logs belong under `logs/` or `reports/` (ignored by Git).
