"""Regression checks for the optional prefilter and unobtrusive standby."""
from types import SimpleNamespace
from unittest.mock import Mock
import json

import numpy as np
import pytest

from friday.voice.standby_wake import VoskWakeGate, load_wake_gate
from friday.voice.session_manager import VoiceSessionManager
from friday.voice.wake import WakeMatcher


class FakeRecognizer:
    def __init__(self, text):
        self.text = text
        self.total = 0

    def AcceptWaveform(self, data):
        self.total += len(data)
        assert isinstance(data, bytes)
        return False

    def FinalResult(self):
        return json.dumps({"text": self.text})


@pytest.mark.parametrize("text, expected", [
    ("hey friday", True),
    ("hey friday [unk]", True),
    ("[unk] hey friday", False),
    ("friday", False),
    ("[unk]", False),
    ("hey fridays", False),
])
def test_grammar_prefilter_requires_wake_prefix(text, expected):
    rec = FakeRecognizer(text)
    factory = Mock(return_value=rec)
    gate = VoskWakeGate(object(), factory)
    assert gate.matches(np.ones(16000, dtype=np.float32)) is expected
    assert json.loads(factory.call_args.args[2]) == ["hey friday", "[unk]"]
    assert rec.total == 32000


def test_missing_model_gracefully_retains_legacy(tmp_path):
    assert load_wake_gate({"engine": "auto", "model_path": str(tmp_path / "missing")}) is None


def fake_session(gate):
    sm = object.__new__(VoiceSessionManager)
    sm.audio = SimpleNamespace(
        is_active=lambda: True, drain=lambda: None,
        sample_rate=16000, chunk_size=1600,
        read_chunks=lambda: iter([np.ones(1600, dtype=np.float32)] * 10),
    )
    sm.vad = SimpleNamespace(is_speech=lambda c: True, reset_states=lambda: None)
    sm.max_silence = 0.8
    sm.max_listen = 6
    sm.max_phrase = 8
    sm._debug_saver = SimpleNamespace(save=lambda *a: None, maybe_playback=lambda *a: None)
    sm.wake_gate = gate
    sm._unload_stt = True
    sm._stt = None
    sm._create_stt = Mock(return_value=SimpleNamespace(
        transcribe_detailed=Mock(return_value=("hey friday open chrome", 0.1,
                                              SimpleNamespace(quality_ok=True)))))
    return sm


def test_nonwake_never_loads_whisper_and_one_shot_preserves_audio():
    gate = Mock()
    gate.matches.return_value = False
    sm = fake_session(gate)
    assert sm.listen_for_wake() == ""
    sm._create_stt.assert_not_called()
    gate.matches.return_value = True
    text = sm.listen_for_wake()
    assert WakeMatcher("friday").extract(text) == (True, "open chrome")
    sm._create_stt.assert_called_once()
    audio = sm._stt.transcribe_detailed.call_args.args[0]
    assert len(audio) == 16000
    sm.enter_standby()
    assert sm._stt is None


def test_active_command_bypasses_prefilter_and_fault_falls_back():
    gate = Mock()
    gate.matches.side_effect = RuntimeError("backend fault")
    sm = fake_session(gate)
    assert sm.listen_once() == "hey friday open chrome"
    gate.matches.assert_not_called()
    sm.enter_standby()
    assert sm.listen_for_wake() == "hey friday open chrome"
    assert sm.wake_gate is None


def test_continuous_noise_capture_has_hard_limit():
    sm = fake_session(None)
    sm.max_phrase = 0.3
    sm.audio.read_chunks = lambda: iter([np.ones(1600, dtype=np.float32)] * 100)
    sm.listen_once()
    assert len(sm._stt.transcribe_detailed.call_args.args[0]) == 4800


def test_dashboard_gate_only_filters_in_standby():
    from friday.web.handsfree import HandsFreeListener
    gate = Mock()
    gate.matches.return_value = False
    listener = HandsFreeListener(lambda audio: "", lambda text: None, vad=False, standby_wake_gate=gate)
    audio = np.ones(16000, dtype=np.float32)
    assert not listener._admit_wake_audio(audio)
    listener._session_active = True
    assert listener._admit_wake_audio(audio)
    listener._session_active = False
    listener._mode = "command"
    assert listener._admit_wake_audio(audio)
    gate.matches.assert_called_once()


def test_setup_rejects_unsafe_archive_and_accepts_valid_local_model(tmp_path):
    import zipfile
    from scripts.setup_wake_model import NAME, install
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr(NAME + "/am/final.mdl", "fake test model")
        z.writestr(NAME + "/conf/model.conf", "fake test model")
    target = install(good, tmp_path / "models")
    assert (target / "am" / "final.mdl").is_file()
    assert install(good, tmp_path / "models") == target
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr(NAME + "/../escape.txt", "bad")
    with pytest.raises(ValueError, match="Unsafe"):
        install(bad, tmp_path / "bad-models")
    assert not (tmp_path / "bad-models" / "escape.txt").exists()
