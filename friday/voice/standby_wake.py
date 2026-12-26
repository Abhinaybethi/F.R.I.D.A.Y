"""Optional offline, grammar-restricted wake prefilter.

The small CPU Vosk recognizer rejects ordinary utterances before Whisper.
A positive result is only a prefilter: Whisper and WakeMatcher still verify
the actual wake phrase and transcribe the entire original command.
No model is fetched at runtime, and no audio leaves the machine.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import numpy as np

from friday.utils.logger import get_logger

logger = get_logger(__name__)
DEFAULT_MODEL = Path("models/wake/vosk-model-small-en-us-0.15")


class VoskWakeGate:
    def __init__(self, model, recognizer_factory: Callable, wake_word: str = "friday"):
        self._model = model
        self._factory = recognizer_factory
        self.phrase = "hey " + (wake_word or "friday").lower().strip()
        self.grammar = json.dumps([self.phrase, "[unk]"])

    def matches(self, samples, sample_rate: int = 16000) -> bool:
        # Vosk expects 16-bit mono PCM. Work only on the first 3 seconds so
        # continuous speech cannot turn wake detection into unbounded work.
        if sample_rate != 16000:
            raise ValueError("Standby wake requires 16 kHz input")
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)[:3 * sample_rate]
        if not audio.size or not np.isfinite(audio).all():
            return False
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        recognizer = self._factory(self._model, sample_rate, self.grammar)
        words = []
        for offset in range(0, len(pcm), 8000):
            if recognizer.AcceptWaveform(pcm[offset:offset + 8000]):
                words.extend(json.loads(recognizer.Result()).get("text", "").split())
        words.extend(json.loads(recognizer.FinalResult()).get("text", "").split())
        prefix = self.phrase.split()
        # Unknown/filler speech BEFORE the keyword must not activate Friday.
        return words[:len(prefix)] == prefix


def load_wake_gate(config=None, wake_word: str = "friday"):
    cfg = config if isinstance(config, dict) else {}
    engine = str(cfg.get("engine", "whisper")).lower()
    if engine not in ("auto", "vosk"):
        return None
    raw = cfg.get("model_path") or str(DEFAULT_MODEL)
    path = Path(raw).expanduser()
    if not path.is_dir():
        logger.info("[WAKE] Small offline model not installed; retaining Whisper wake detection. See docs/WAKE_WORD.md.")
        return None
    try:
        from vosk import Model, KaldiRecognizer
        # Explicit local path prevents Vosk from downloading a model.
        gate = VoskWakeGate(Model(str(path)), KaldiRecognizer, wake_word)
        logger.info("[WAKE] Offline Vosk prefilter ready; Whisper only after wake.")
        return gate
    except Exception as exc:
        logger.warning("[WAKE] Offline prefilter unavailable (%s); retaining Whisper wake detection.", type(exc).__name__)
        return None
