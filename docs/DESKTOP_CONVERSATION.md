# Desktop local conversation

FRIDAY's short social turns are local and deterministic; they do not call the
reasoning model, web research, RAG, or an external API. A genuine command or
knowledge question is not swallowed by a greeting.

Examples:

- "Hey Freddy" (Whisper rendering of the wake name) -> acknowledge, wait for a command.
- "Yeah sure, can you tell me how are you, what are you doing?" -> answer both social questions.
- "I'm tired today" -> respond conversationally.
- "Can we just chat?" -> invite the user to talk.
- "How are you, and open Chrome" -> do not discard the command.
- "Open YouTube and play the second song which you have seen on screen" -> screen selection, not a web search.

Open-ended reasoning still requires a configured reasoning provider. The
existing `reasoning.provider: nvidia` uses a hosted API, not a local LLM.
To make reasoning local, edit your private `config.yaml` and set
`reasoning.provider: llamacpp`, with the existing local GGUF and server paths.
Do not overwrite other personal config or credentials. Turn off live research
and cloud providers for a strictly offline session.

Do not disable the resource governor merely to stop a deferral notification.
A logged 765 MB of available RAM is too little headroom to start a local
multi-billion-parameter model safely. Close unnecessary applications or use
short local social turns. The heavy-operation default is 3 GiB available RAM;
the lighter hosted operations default to 1.5 GiB, with separate CPU limits.
These are admission policies, not measured model footprints. FRIDAY now checks
admission before enqueuing optional background vector indexing and again before
performing it, avoiding a surprise Chroma/embedding load under pressure.
SQLite history still records turns; skipped indexing is not automatically
backfilled by this release. Explicit semantic-memory queries may still load
the semantic index; set `memory.vector_enabled: false` for SQLite-only use.

For OCR setup and foreground browser restrictions, see [screen OCR](SCREEN_OCR.md).
The new screen route logs `[SCREEN_OCR] selecting visible video number ...` and
the result status. It refuses if it cannot verify the target rather than
opening an unrelated video. Windows desktop capture and live browser action
remain user-machine acceptance tests; automated tests use synthetic pixels
and mocked accessibility controls.
