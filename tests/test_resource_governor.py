"""Deterministic resource-policy, pipeline and idle lifecycle regression tests."""
from unittest.mock import Mock
import pytest

from friday.core.resource_governor import ResourceGovernor, ResourceSnapshot, ManagedModelIdle
from friday.core.conversation import ConversationManager
from friday.research.agent import ResearchAgent
from friday.research.config import ResearchConfig


def governor(mode="developer", mb=6500, cpu=20, **overrides):
    return ResourceGovernor(
        {"enabled": True, "mode": mode, **overrides},
        sampler=lambda: ResourceSnapshot(mb, cpu),
    )


@pytest.mark.parametrize("mode", ["gaming", "entertainment"])
def test_restricted_profiles_defer_expensive_operations(mode):
    g = governor(mode)
    assert mode in g.denial("model inference")
    assert mode in g.denial("live research")


@pytest.mark.parametrize("mb,cpu,expected", [
    (3071, 20, "RAM"),
    (4500, 90, "CPU"),
    (3072, 84, None),
    (4500, 85, "CPU"),
])
def test_auto_admission_thresholds(mb, cpu, expected):
    result = governor(mb=mb, cpu=cpu).denial("inference")
    assert (result is None) if expected is None else (expected in result)


def test_invalid_or_failed_monitor_is_conservative():
    for sample in (ResourceSnapshot(float("nan"), 10), ResourceSnapshot(5000, -1)):
        g = ResourceGovernor({"enabled": True}, lambda: sample)
        assert "unknown" in g.denial("inference")
    g = ResourceGovernor({"enabled": True}, Mock(side_effect=RuntimeError("unavailable")))
    assert "unknown" in g.denial("inference")
    assert "unknown" in g.command("resource status")


def test_absent_or_disabled_configuration_preserves_legacy_behavior():
    g = ResourceGovernor({}, Mock(side_effect=RuntimeError))
    assert g.denial("anything") is None
    assert g.command("gaming mode") is None
    assert not g.lazy_model_start
    assert not g.defer_rag_ingest


def test_mode_commands_require_explicit_full_match_and_are_local():
    g = governor()
    assert g.command("tell me about gaming mode") is None
    assert g.command("agent") is None
    assert g.command("switch to gaming mode")
    assert g.mode == "gaming"
    assert "6.3 GB" in g.command("resource status")
    assert g.command("set resource mode developer")
    assert g.mode == "developer"


class RecordingReasoner:
    def __init__(self):
        self.available = True
        self.calls = 0
        self.hits = 0

    def is_available(self):
        self.hits += 1
        return self.available

    def request(self, transcript, context, mode="action", retrieval_context=""):
        self.calls += 1
        return {"type": "response", "text": "Reasoned response."}


def manager(g, reasoner=None, **kwargs):
    reasoner = reasoner or RecordingReasoner()
    cm = ConversationManager(reasoner=reasoner, resource_governor=g, **kwargs)
    cm.start_session()
    return cm, reasoner


def test_gaming_preserves_time_and_blocks_reasoning_without_health_check():
    cm, reasoner = manager(governor("gaming"))
    response, keep = cm.handle_transcript("what time is it")
    assert keep and ("time" in response.lower() or "it's" in response.lower())
    response, keep = cm.handle_transcript("explain how databases work")
    assert keep and "gaming mode" in response
    assert reasoner.hits == 0
    assert reasoner.calls == 0


def test_mode_switch_and_recovery_to_reasoning():
    cm, reasoner = manager(governor())
    assert "Gaming mode enabled" in cm.handle_transcript("switch to gaming mode")[0]
    assert "deferred" in cm.handle_transcript("explain how databases work")[0]
    assert "Developer mode enabled" in cm.handle_transcript("switch to developer mode")[0]
    assert cm.handle_transcript("explain how databases work")[0] == "Reasoned response."
    assert reasoner.calls == 1


def test_live_research_blocks_without_static_fallback():
    provider = Mock()
    provider.name = "test"
    research = ResearchAgent(provider=provider, config=ResearchConfig(enabled=True))
    cm, reasoner = manager(governor("gaming"), research_agent=research)
    for query in ("what is the latest news today", "can you tell me the latest news?"):
        response, keep = cm.handle_transcript(query)
        assert keep and "deferred live research" in response
    assert reasoner.calls == 0
    provider.search.assert_not_called()


def test_lazy_start_callback_only_for_admitted_reasoning():
    r = RecordingReasoner()
    r.available = False

    def start():
        r.available = True
        return True

    ensure = Mock(side_effect=start)
    cm, _ = manager(governor(), reasoner=r, ensure_reasoner_ready=ensure)
    cm.handle_transcript("what time is it")
    ensure.assert_not_called()
    assert cm.handle_transcript("explain how databases work")[0] == "Reasoned response."
    ensure.assert_called_once()
    assert cm.handle_transcript("explain binary search")[0] == "Reasoned response."
    ensure.assert_called_once()


class FakeTimer:
    def __init__(self, interval, callback):
        self.interval, self.callback, self.cancelled = interval, callback, False
        self.daemon = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


class OwnedServer:
    def __init__(self, owned=True):
        self.owned = owned
        self.stops = 0

    def is_owned(self):
        return self.owned

    def stop(self):
        self.stops += 1
        self.owned = False


def test_idle_reclaim_stops_owned_server_and_ignores_stale_callbacks():
    server = OwnedServer()
    lifecycle = ManagedModelIdle(server, governor(), timer_factory=FakeTimer)
    lifecycle.begin_turn()
    lifecycle.end_turn()
    old = lifecycle._timer
    assert old.interval == 90 and old.daemon
    lifecycle.begin_turn()
    old.callback()  # even a cancelled timer racing execution can't stop the model
    assert server.stops == 0 and old.cancelled
    lifecycle.end_turn()
    lifecycle._timer.callback()
    assert server.stops == 1


def test_mode_switch_releases_idle_owned_model_but_not_external():
    g = governor()
    server = OwnedServer()
    lifecycle = ManagedModelIdle(server, g, timer_factory=FakeTimer)
    lifecycle.begin_turn()
    g.command("gaming mode")
    lifecycle.end_turn()
    assert server.stops == 1 and lifecycle._timer is None
    external = OwnedServer(owned=False)
    lifecycle = ManagedModelIdle(external, g, timer_factory=FakeTimer)
    lifecycle.begin_turn()
    lifecycle.end_turn()
    lifecycle.close()
    assert external.stops == 0


def test_shutdown_cancels_pending_idle_callback():
    server = OwnedServer()
    lifecycle = ManagedModelIdle(server, governor(), timer_factory=FakeTimer)
    lifecycle.begin_turn()
    lifecycle.end_turn()
    timer = lifecycle._timer
    lifecycle.close()
    timer.callback()
    assert timer.cancelled and server.stops == 0


def test_repeated_server_start_preserves_owned_process_and_thread_limit(monkeypatch):
    from friday.reasoning.llamacpp_server import LlamaCppServerManager
    from unittest.mock import patch
    m = LlamaCppServerManager(threads=4)
    proc = Mock()
    proc.poll.return_value = None
    monkeypatch.setattr(m, "is_already_running", Mock(side_effect=[False, True]))
    monkeypatch.setattr(m, "_find_executable", lambda: "llama-server")
    monkeypatch.setattr(m, "_wait_until_ready", lambda: True)
    with patch("friday.reasoning.llamacpp_server.Path.is_file", return_value=True), \
         patch("friday.reasoning.llamacpp_server.subprocess.Popen", return_value=proc) as launch:
        assert m.start()
        args = launch.call_args.args[0]
        assert args[args.index("--threads") + 1] == "4"
        assert m.start()
        assert m.is_owned()
        launch.assert_called_once()


def test_dead_owned_server_can_restart(monkeypatch):
    from friday.reasoning.llamacpp_server import LlamaCppServerManager
    from unittest.mock import patch
    m = LlamaCppServerManager()
    dead = Mock()
    dead.poll.return_value = 1
    m._process = dead
    m.started_by_friday = True
    new = Mock()
    monkeypatch.setattr(m, "is_already_running", lambda: False)
    monkeypatch.setattr(m, "_find_executable", lambda: "llama-server")
    monkeypatch.setattr(m, "_wait_until_ready", lambda: True)
    with patch("friday.reasoning.llamacpp_server.Path.is_file", return_value=True), \
         patch("friday.reasoning.llamacpp_server.subprocess.Popen", return_value=new):
        assert m.start() and m.is_owned()
        assert m._process is new


def test_nvidia_success_does_not_start_fallback_and_error_starts_once():
    from friday.core.assistant import _FallbackReasoner
    primary, fallback = Mock(), Mock()
    primary.request.return_value = {"type": "response", "text": "hosted"}
    fallback.request.return_value = {"type": "response", "text": "local"}
    router = _FallbackReasoner(primary, fallback)
    router.ensure_fallback_ready = Mock(return_value=True)
    assert router.request("hello", None)["text"] == "hosted"
    router.ensure_fallback_ready.assert_not_called()
    primary.request.return_value = {"type": "error", "error": "offline"}
    assert router.request("hello", None)["text"] == "local"
    router.ensure_fallback_ready.assert_called_once()


def test_nvidia_fallback_is_not_called_when_resource_admission_fails():
    from friday.core.assistant import _FallbackReasoner
    primary, fallback = Mock(), Mock()
    primary.request.return_value = {"type": "error", "error": "offline"}
    router = _FallbackReasoner(primary, fallback)
    router.ensure_fallback_ready = Mock(return_value=False)
    assert router.request("hello", None)["type"] == "error"
    fallback.request.assert_not_called()


def test_dashboard_heavy_endpoints_respect_active_mode(tmp_path):
    from friday.web.runtime import DashboardRuntime
    config = tmp_path / "config.yaml"
    config.write_text("resources:\n  enabled: true\n  mode: gaming\n")
    runtime = DashboardRuntime(str(config), str(tmp_path / "activity.json"))
    runtime.image_manager = Mock()
    runtime.research_agent = Mock()
    for fn in (runtime.generate_image, runtime.run_research):
        with pytest.raises(RuntimeError, match="gaming mode"):
            fn("test")
    runtime.image_manager.assert_not_called()
    runtime.research_agent.assert_not_called()
    assert runtime._assistant is None


def test_idle_lifecycle_used_for_direct_conversation_call():
    idle = Mock()
    cm, _ = manager(governor(), model_idle=idle)
    cm.handle_transcript("what time is it")
    idle.begin_turn.assert_called_once()
    idle.end_turn.assert_called_once()


def test_low_ram_allows_network_reasoning_but_not_local_inference():
    g = governor(mb=2240, cpu=62)
    assert g.denial("hosted reasoning") is None
    assert g.denial("live research") is None
    assert "RAM" in g.denial("model inference")
    assert "RAM" in g.denial("knowledge retrieval")
    assert "RAM" in g.denial("local fallback")


def test_hosted_chat_in_gaming_mode_skips_local_rag_and_starts_no_local_model():
    reasoner = RecordingReasoner()
    reasoner.resource_operation = "hosted reasoning"
    ensure = Mock(return_value=True)
    cm, _ = manager(governor("gaming", mb=2240, cpu=62),
                    reasoner=reasoner, ensure_reasoner_ready=ensure)
    assert cm.handle_transcript("explain how databases work")[0] == "Reasoned response."
    ensure.assert_not_called()
    assert reasoner.calls == 1


def test_screen_question_uses_local_window_never_research(monkeypatch):
    from friday.system_control.foreground import ForegroundWindow
    reader = Mock(return_value=ForegroundWindow("Expense Tracker - Chrome", "chrome.exe"))
    monkeypatch.setattr("friday.system_control.foreground.get_foreground_window", reader)
    cm, reasoner = manager(governor(mb=1000), permissions={"take_screenshot": True})
    cm.dry_run = False
    cm.allow_real_execution = True
    response, _ = cm.handle_transcript("what you see on my screen.")
    assert "Expense Tracker" in response and "not the screen contents" in response
    reader.assert_called_once()
    assert reasoner.calls == 0
    cm.permissions["take_screenshot"] = False
    assert "don't currently have access" in cm.handle_transcript("what do you see on my screen")[0]
    reader.assert_called_once()
