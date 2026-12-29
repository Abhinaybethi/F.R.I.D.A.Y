# F.R.I.D.A.Y. — Personal AI Assistant for Windows

A local-first voice and desktop assistant designed for a shared laptop, not a dedicated inference server. F.R.I.D.A.Y. combines speech processing, deterministic command routing, local and explicitly configured hosted reasoning, memory, research, and verified tool execution.

![F.R.I.D.A.Y. interface](frontend/public/assets/holographic-reference.png)

## Quick start

Use Python 3.11+ on Windows. From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py --download-models
python main.py
```

Existing installations do not need to recreate the environment or redownload working models. For text-only testing, use `python main.py --text`. Configure local GGUF / llama.cpp paths and optional NVIDIA credentials using `config.yaml` and a private `.env`; see `.env.example`. Never commit credentials.

For an inexpensive offline standby wake gate, install the optional [wake model](docs/WAKE_WORD.md). Without it, the existing Whisper wake path remains available.

## Everyday commands

| Say | Result |
| --- | --- |
| Hey Friday, open Chrome | Open the configured browser/application |
| Hey Friday, resource status | Report the resource mode, CPU and available RAM |
| Switch to gaming mode | Defer heavy local work |
| Switch to developer mode | Restore normal resource admission |
| What do you see on my screen? | Identify the foreground window title when permitted; pixel reading is not implemented |
| Go to sleep | End the active voice session |
| Research Python APIs in the background | Queue a research-only task |
| Background status | Report recent queued or completed jobs |
| Background result 1 | Retrieve sources for task 1 |

## Architecture

```text
friday/
  agents/         bounded background research
  core/           orchestration, resource admission, conversation state
  voice/          wake, VAD, transcription, TTS, audio hub
  intent/         deterministic command classification
  reasoning/      hosted and local reasoner adapters
  planning/       constrained task planning
  safety/         permission and confirmation rules
  tools/          verified tool integrations
  system_control/ Windows-specific capabilities
  research/       bounded live research
  memory/         private persistent memory
  rag/            local knowledge retrieval
  web/           optional dashboard API
  ui/            desktop indicators
frontend/        optional frontend
docs/            guides, architecture and historic validation
scripts/         setup, diagnostics and benchmarks
tests/           regression suites
config.yaml      source-controlled defaults; customize locally
```

The CLI and dashboard share the conversation pipeline. Fast commands bypass LLMs. With the lightweight runtime, hosted chat uses a separate lightweight admission budget; local inference retains its higher resource floor. Local models start on demand. Friday only releases processes it owns.

## Developer workflow

```powershell
python -m pytest tests/test_resource_governor.py tests/test_standby_wake.py
python -m compileall -q friday
python main.py --text
```

Run Windows audio, desktop and GPU tests on the target machine; mocked regressions do not establish physical performance. Never treat historical test counts as current certification. Build the optional dashboard separately (see [Architecture](docs/ARCHITECTURE.md) and the [reference README](docs/archive/README_V1.md)).

### Documentation

- [Documentation index](docs/README.md)
- [Lightweight runtime](docs/LIGHTWEIGHT_RUNTIME.md)
- [Screen OCR and visible video selection](docs/SCREEN_OCR.md)
- [Local desktop conversation and resource troubleshooting](docs/DESKTOP_CONVERSATION.md)
- [Offline wake-word setup](docs/WAKE_WORD.md)
- [Background research](docs/BACKGROUND_RESEARCH.md)
- [Security model](docs/SECURITY.md)
- [Clean installation](docs/CLEAN_INSTALL.md)
- [Image generation](docs/IMAGE_GENERATION.md)
- [Historical detailed README](docs/archive/README_V1.md)

### Privacy and current limits

Audio stays local. Hosted NVIDIA reasoning and live research can send the requested query or context to external services when enabled; disable those providers for fully offline operation. Ordinary screen context reads the current window title/application; explicit YouTube OCR requests may capture visible browser pixels locally and verify accessible links on demand. Tool permissions and confirmations remain in force. The background worker currently runs only explicit research jobs, not arbitrary coding or desktop actions. No automatic game detection or general vision agent is certified by this release. Do not run real-action tests against valuable files or accounts.

Maintained by [Abhinay Bethi](https://github.com/Abhinaybethi).
