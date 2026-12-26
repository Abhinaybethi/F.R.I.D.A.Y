"""Low-overhead admission control for F.R.I.D.A.Y. on a shared computer.

No background polling, GPU claims, process killing or OS-wide priority changes.
Only explicitly expensive Friday operations are admitted or deferred. A failed
resource probe is treated conservatively, while deterministic commands survive.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import threading
from typing import Callable

import psutil

_MODES = frozenset({"developer", "agent", "gaming", "entertainment"})
_RESTRICTED = frozenset({"gaming", "entertainment"})
_MODE_COMMAND = re.compile(
    r"(?:(?:set|enable|activate|switch to) )?(?:resource mode )?"
    r"(developer|agent|gaming|entertainment)(?: mode)?"
)
_STATUS_COMMANDS = {"resource status", "show resource status", "system resource status",
                    "what resource mode are you in", "current resource mode"}


def _number(value, default, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if not math.isfinite(value):
        return default
    return max(minimum, min(maximum, value))


@dataclass(frozen=True)
class ResourceSnapshot:
    available_mb: float
    cpu_percent: float


def read_resources() -> ResourceSnapshot:
    # Nonblocking CPU sample. psutil may report zero on its first call; later
    # calls measure the elapsed interval. Memory availability is sampled anew.
    return ResourceSnapshot(
        available_mb=psutil.virtual_memory().available / (1024 * 1024),
        cpu_percent=psutil.cpu_percent(interval=None),
    )


class ResourceGovernor:
    def __init__(self, config=None, sampler: Callable[[], ResourceSnapshot] = read_resources):
        config = config if isinstance(config, dict) else {}
        self.enabled = config.get("enabled") is True
        mode = config.get("mode", "developer")
        self.mode = mode if isinstance(mode, str) and mode in _MODES else "developer"
        self.min_available_mb = _number(config.get("min_available_mb"), 3072, 512, 16384)
        self.max_cpu_percent = _number(config.get("max_cpu_percent"), 85, 25, 100)
        self.light_available_mb = _number(config.get("light_available_mb"), 1536, 512, 16384)
        self.light_max_cpu_percent = _number(config.get("light_max_cpu_percent"), 90, 25, 100)
        self.lazy_model_start = self.enabled and config.get("lazy_model_start", True) is True
        self.defer_rag_ingest = self.enabled and config.get("defer_rag_ingest", True) is True
        self.idle_unload_seconds = _number(config.get("idle_unload_seconds"), 90, 15, 3600)
        self._sampler = sampler
        if self.enabled and sampler is read_resources:
            # Prime the nonblocking CPU counter so the first real admission
            # samples the interval since startup rather than treating 0 as idle.
            try:
                psutil.cpu_percent(interval=None)
            except Exception:
                pass

    def snapshot(self):
        try:
            snap = self._sampler()
            if not (math.isfinite(snap.available_mb) and math.isfinite(snap.cpu_percent)):
                return None
            if snap.available_mb < 0 or not 0 <= snap.cpu_percent <= 100:
                return None
            return snap
        except Exception:
            return None

    def denial(self, operation: str) -> str | None:
        """Return a truthful deferral message or None. Do not enqueue implicitly."""
        if not self.enabled:
            return None
        # A hosted completion does not load a local LLM or embedding model.
        # Explicit cloud chat remains available even in gaming mode; local
        # fallback, image generation and multi-query research remain gated.
        if self.mode in _RESTRICTED and operation != "hosted reasoning":
            return (f"I deferred {operation} in {self.mode} mode to protect your laptop. "
                    "Switch to developer or agent mode and try again.")
        snap = self.snapshot()
        if snap is None:
            return f"I deferred {operation} because resource availability is unknown. Please try again."
        light = operation in ("hosted reasoning", "live research")
        minimum = self.light_available_mb if light else self.min_available_mb
        maximum = self.light_max_cpu_percent if light else self.max_cpu_percent
        if snap.available_mb < minimum:
            return (f"I deferred {operation}: only {snap.available_mb:.0f} MB RAM is available. "
                    f"Free up memory (target {minimum:.0f} MB) and try again.")
        if snap.cpu_percent >= maximum:
            return (f"I deferred {operation}: CPU usage is {snap.cpu_percent:.0f}%. "
                    "Please try again when the CPU is less busy.")
        return None

    def command(self, utterance: str) -> str | None:
        """Recognize explicit resource controls; never use an LLM or launch tools."""
        if not self.enabled:
            return None
        text = re.sub(r"[^a-z ]", " ", utterance.lower())
        text = " ".join(text.split())
        if text in _STATUS_COMMANDS:
            snap = self.snapshot()
            if snap is None:
                return f"Resource mode: {self.mode}. CPU and RAM availability are unknown."
            return (f"{self.mode.capitalize()} mode. CPU {snap.cpu_percent:.0f} percent. "
                    f"Free RAM {snap.available_mb / 1024:.1f} GB.")
        match = _MODE_COMMAND.fullmatch(text)
        # A lone ordinary word such as "agent" is not a mode command.
        if not match or (" " not in text):
            return None
        self.mode = match.group(1)
        if self.mode in _RESTRICTED:
            return f"{self.mode.capitalize()} mode enabled. Expensive AI and research tasks are deferred."
        return f"{self.mode.capitalize()} mode enabled. Expensive tasks require sufficient CPU and RAM."


class ManagedModelIdle:
    """Reclaim only the llama.cpp process owned by Friday, at idle boundaries.

    A single cancellable timer is armed after a turn, not a polling loop.
    Token checks and a lock prevent a stale timer from stopping an active turn.
    """

    def __init__(self, manager, governor: ResourceGovernor, timer_factory=threading.Timer):
        self.manager = manager
        self.governor = governor
        self._timer_factory = timer_factory
        self._lock = threading.RLock()
        self._timer = None
        self._token = 0
        self._active = 0
        self._closed = False

    def _cancel(self):
        self._token += 1
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def begin_turn(self):
        with self._lock:
            self._active += 1
            self._cancel()

    def end_turn(self):
        with self._lock:
            self._active = max(0, self._active - 1)
            if self._closed or self._active or not self.manager.is_owned():
                return
            self._cancel()
            if self.governor.denial("model inference"):
                self.manager.stop()
                return
            token = self._token
            self._timer = self._timer_factory(
                self.governor.idle_unload_seconds, lambda: self._expire(token)
            )
            self._timer.daemon = True
            self._timer.start()

    def _expire(self, token):
        with self._lock:
            if self._closed or self._active or token != self._token:
                return
            self._timer = None
            if self.manager.is_owned():
                self.manager.stop()

    def close(self):
        with self._lock:
            self._closed = True
            self._cancel()
