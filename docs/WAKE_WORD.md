# Lightweight offline wake word

Friday supports an optional CPU-only **grammar-restricted Vosk wake prefilter**. It explicitly listens for "Hey Friday" (or "hey" plus your configured wake word), not a broad open-ended transcription. It is not a trained custom keyword neural network. The existing Whisper decoder confirms positive detections and receives the complete original audio, including one-shot commands. Non-wake segments never invoke Whisper when Vosk is available.

## One-time setup (Windows)

From the project root:

```powershell
python -m pip install -r requirements-wake.txt
python scripts/setup_wake_model.py
python main.py
```

The setup script explicitly downloads the [official small English Vosk model](https://alphacephei.com/vosk/models) (~40 MB archive, Apache-2.0 license). The models page describes a typical small model's runtime memory as ~300 MB, not its compressed file size. This is a CPU / GPU-memory trade-off and should be benchmarked on the target machine. The model is **not** bundled in Git and no downloads occur during wake listening. If preferred, download the archive manually and pass `--archive path/to/zip`.

```yaml
voice:
  standby_wake:
    engine: auto
    model_path: models/wake/vosk-model-small-en-us-0.15
    unload_stt_on_standby: true
```

The CLI waits for Vosk in wake-gated standby, loads Whisper on a candidate wake, and drops its own Whisper reference at subsequent standby entry. The dashboard uses the same gate before STT, but may retain its already-loaded STT for manual microphone requests. CLI and dashboard should not both own independent listeners. `engine: whisper` restores the previous implementation. Missing/incompatible optional dependencies, model files or detector faults fall back to existing Whisper behavior with an explicit log. Say **Hey Friday**, not merely Friday, in prefilter mode.

## Manual acceptance test

1. Start Friday; check for `[WAKE] Offline Vosk prefilter ready` with no Whisper model-load line before the first wake.
2. Speak non-wake commands; nothing should execute and Whisper should remain unloaded.
3. Say "Hey Friday, resource status" and check both the command and the full original transcript.
4. Say "Hey Friday" then wait for the acknowledgment and give a command.
5. Say "go to sleep" and check the return to standby. Measure CPU, RAM and VRAM with Windows Task Manager. Verify wake accuracy with your actual microphone and voice, with and without movie audio.

The prefilter processes VAD-segmented speech, so end-to-end latency includes speech endpointing and the first Whisper cold start. No claim of real microphone accuracy or measured hardware improvement is made by unit tests.
