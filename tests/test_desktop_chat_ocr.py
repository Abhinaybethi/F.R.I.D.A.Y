"""Regression coverage for observed desktop voice transcripts, no live clicks."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from friday.core.natural_conversation import NaturalConversationRouter
from friday.core.resource_governor import ResourceGovernor, ResourceSnapshot
from friday.system_control import screen_ocr as ocr
from friday.voice.wake import WakeMatcher

URL1 = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
URL2 = "https://www.youtube.com/watch?v=bbbbbbbbbbb"
VIEW = ocr.Rect(0, 0, 1200, 800)
EXACT = "open youtube and play the second song which you have seen on screen"


@pytest.mark.parametrize("text,expected", [
    ("hey freddy!", ""), ("Hey Freddie, what are you doing?", "what are you doing"),
    ("Friday, hello, how are you?", "hello, how are you"),
    ("I asked Freddy about Excel", "I asked Freddy about Excel"),
])
def test_shared_wake_alias_stripping(text, expected):
    assert WakeMatcher().strip_prefix(text) == expected


def test_cli_bare_alias_acknowledges_instead_of_reasoning():
    from friday.core.assistant import Friday
    dummy = SimpleNamespace(config={"wake_word": "friday", "listening": {"wake_command_attempts": 2}},
                            logger=Mock(), voice_state=Mock(), _ack_wake=Mock(),
                            _strip_wake_prefix=WakeMatcher().strip_prefix,
                            _is_legible=lambda text: bool(text and text.strip()),
                            session_manager=SimpleNamespace(listen_once=Mock(return_value="Hey Freddie, how are you?")))
    assert Friday._command_after_wake(dummy, "hey freddy!") == "how are you"
    dummy._ack_wake.assert_called_once()


def test_cli_one_shot_preserves_conversation_clauses():
    from friday.core.assistant import Friday
    dummy = SimpleNamespace(config={"wake_word":"friday"}, logger=Mock(), _ack_wake=Mock(),
                            _strip_wake_prefix=WakeMatcher().strip_prefix, _is_legible=lambda text: bool(text))
    assert Friday._command_after_wake(dummy, "Hey FredDy, hi, how are you?") == "hi, how are you"
    dummy._ack_wake.assert_not_called()


@pytest.mark.parametrize("phrase", [
    "yeah sure, can you tell me how are you, what are you doing?",
    "how are you and what are you doing",
    "can you tell me what are you doing now",
    "what are you up to",
    "I'm tired today", "I'm doing great", "can we just chat", "are you listening to me"
])
def test_social_dialogue_no_models(phrase):
    from friday.core.conversation import ConversationManager
    reasoner = Mock()
    governor = ResourceGovernor({"enabled": True}, sampler=lambda: ResourceSnapshot(765, 20))
    cm = ConversationManager(dry_run=True, reasoner=reasoner, resource_governor=governor)
    cm.start_session()
    response, _ = cm.handle_transcript(phrase)
    assert response and "deferred" not in response.lower()
    reasoner.request.assert_not_called()
    reasoner.is_available.assert_not_called()


@pytest.mark.parametrize("phrase", [
    "can you tell me how are you and open chrome",
    "how are you, play a song",
    "can you tell me what is the capital of India",
    "I feel tired and remind me at five",
    "I want to chat with you and delete a file",
])
def test_social_layer_never_swallows_real_requests(phrase):
    assert NaturalConversationRouter().route(phrase) is None


def _manager(perms=None, dry_run=False, allow=True):
    from friday.core.conversation import ConversationManager
    cm = ConversationManager(dry_run=dry_run, allow_real_execution=allow,
                             permissions=perms or {"take_screenshot": True, "play_video": True, "open_website": True},
                             reasoner=Mock())
    cm.start_session()
    return cm


@pytest.mark.parametrize("phrase,choice", [
    (EXACT, 2), ("play the third video that you can see on my screen", 3),
    ("open YouTube then play first song", 1),
    ("select the 2nd video which is visible on screen", 2),
])
def test_screen_phrase_recognized(phrase, choice):
    assert ocr.ordinal_video_request(phrase) == choice


def test_compound_screen_command_does_not_open_new_tab_or_search(monkeypatch):
    from friday.tools import registry
    cm = _manager()
    cm.context.last_search_results = [{"title": "Stale context", "url": URL1}]
    select = Mock(return_value=ocr.Selection("opened", "Opened visible video number 2.", "Second visible video", URL2))
    execute = Mock(side_effect=AssertionError("a screen selection must never perform a regular tool search"))
    monkeypatch.setattr(ocr, "select_visible_video", select)
    monkeypatch.setattr(registry, "execute", execute)
    response, _ = cm.handle_transcript(EXACT)
    assert "Opened visible video number 2." == response
    select.assert_called_once_with(2)
    execute.assert_not_called()
    assert cm.context.current_media["url"] == URL2


@pytest.mark.parametrize("phrase", [
    "play the sixth song on my screen",
    "open youtube and play the second song which you can identify on my screen",
])
def test_unclear_screen_request_never_searches(phrase, monkeypatch):
    from friday.tools import registry
    cm = _manager()
    execute = Mock(side_effect=AssertionError("no web fallback"))
    monkeypatch.setattr(registry, "execute", execute)
    response, _ = cm.handle_transcript(phrase)
    assert "clear screen selection" in response
    execute.assert_not_called()


def test_compound_permission_gates(monkeypatch):
    cm = _manager({"take_screenshot": False, "play_video": True})
    select = Mock()
    monkeypatch.setattr(ocr, "select_visible_video", select)
    response, _ = cm.handle_transcript(EXACT)
    assert "permissions" in response
    select.assert_not_called()


def test_read_only_screen_question_no_play_permission(monkeypatch):
    from friday.system_control import foreground
    cm = _manager({"take_screenshot": True, "play_video": False})
    monkeypatch.setattr(foreground, "get_foreground_window",
                        lambda: SimpleNamespace(application="chrome.exe", title="YouTube"))
    inspect = Mock(return_value=ocr.Selection("observed", "I can verify these visible video titles: Demo."))
    select = Mock()
    monkeypatch.setattr(ocr, "describe_visible_videos", inspect)
    monkeypatch.setattr(ocr, "select_visible_video", select)
    response, _ = cm.handle_transcript("i don't know what you seen on my screen")
    assert "Demo" in response
    inspect.assert_called_once()
    select.assert_not_called()


def _link(url, title, x, y):
    return ocr.VideoLink(title, url, ocr.Rect(x,y,x+240,y+35))


def _words(link):
    return [ocr.Word(w, 97, ocr.Rect(link.rect.left+i*50, link.rect.top+3,
                                     link.rect.left+i*50+45, link.rect.top+25))
            for i,w in enumerate(link.title.split())]


def test_home_grid_orders_left_to_right_then_down():
    first = _link(URL1, "First tile", 200, 200)
    second = _link(URL2, "Second tile", 520, 190)  # small baseline offset must not reverse row order
    words = _words(first)+_words(second)
    assert ocr.choose_video([second,first],words,VIEW,2,layout="grid") == second
    assert ocr.choose_video([second,first],words,VIEW,2,layout="list") is None
    assert ocr.is_home_page("www.youtube.com")
    assert not ocr.is_home_page(URL1)


def test_home_grid_wont_skip_unreadable_tile():
    first = _link(URL1, "First tile", 200, 200)
    second = _link(URL2, "Second tile", 520, 200)
    assert ocr.choose_video([first,second],_words(second),VIEW,2,layout="grid") is None


def test_read_only_worker_never_activates(monkeypatch):
    links = [_link(URL1, "First tile", 200, 200), _link(URL2, "Second tile", 520, 200)]
    controls = [Mock(), Mock()]
    monkeypatch.setattr(ocr, "_page", lambda *_: ("https://www.youtube.com/", object(), VIEW))
    monkeypatch.setattr(ocr, "_links", lambda *_: list(zip(links, controls)))
    reply = ocr.select_in_worker(0, desktop=Mock(), active_window=lambda: 123,
                                  read_screen=lambda _: sum([_words(i) for i in links], []))
    assert reply.status == "observed" and "2. Second tile" in reply.message
    for c in controls:
        c.iface_invoke.Invoke.assert_not_called()


def test_legacy_link_action_only_when_invoke_unavailable(monkeypatch):
    links = [_link(URL1, "First tile", 200, 200), _link(URL2, "Second tile", 520, 200)]
    first_control, second_control = Mock(), Mock()
    class Legacy:
        iface_legacy_iaccessible = Mock()
        @property
        def iface_invoke(self):
            raise RuntimeError("Invoke not supported")
    second_control = Legacy()
    monkeypatch.setattr(ocr, "_page", lambda *_: ("https://www.youtube.com/", object(), VIEW))
    monkeypatch.setattr(ocr, "_links", lambda *_: list(zip(links,[first_control,second_control])))
    monkeypatch.setattr(ocr, "_address", lambda *_: URL2)
    reply = ocr.select_in_worker(2, desktop=Mock(), active_window=lambda: 123,
                                  read_screen=lambda _: sum([_words(i) for i in links], []))
    assert reply.status == "opened"
    second_control.iface_legacy_iaccessible.DoDefaultAction.assert_called_once()
    first_control.iface_invoke.Invoke.assert_not_called()


def test_low_memory_background_index_skipped_but_sqlite_persists(tmp_path):
    from friday.memory.service import MemoryService
    from friday.memory.config import MemoryConfig
    vectors = Mock()
    admit = Mock(return_value=False)
    memory = MemoryService(MemoryConfig(db_path=str(tmp_path/"memory.db")), vectors=vectors,
                           vector_worker=False, vector_admission=admit)
    try:
        record = memory.record_turn(raw_text="how are you", response_text="I'm here.")
        assert record is not None
        assert memory.store.query_one("SELECT raw_text FROM messages WHERE id = ?", (record.id,))["raw_text"] == "how are you"
        vectors.add.assert_not_called()
        admit.return_value = True
        memory.record_turn(raw_text="What is Python?", response_text="A programming language.")
        vectors.add.assert_called_once()
    finally:
        memory.close()


def test_short_ambiguous_fragment_does_not_rewrite_previous_question():
    cm = _manager()
    cm.handle_transcript("what are you doing")
    reply, _ = cm.handle_transcript("live it up")
    assert "live it up" in reply and "chatting" in reply
    cm.reasoner.request.assert_not_called()


def test_read_only_page_change_is_reported(monkeypatch):
    links = [_link(URL1, "First tile", 200, 200), _link(URL2, "Second tile", 520, 200)]
    controls = [Mock(), Mock()]
    monkeypatch.setattr(ocr, "_page", Mock(side_effect=[
        ("https://www.youtube.com/", object(), VIEW),
        ("https://www.youtube.com/results?search_query=else", object(), VIEW)
    ]))
    monkeypatch.setattr(ocr, "_links", lambda *_: list(zip(links, controls)))
    reply = ocr.select_in_worker(0, desktop=Mock(), active_window=lambda: 123,
                                  read_screen=lambda _: sum([_words(i) for i in links], []))
    assert reply.status == "changed"
    for c in controls:
        c.iface_invoke.Invoke.assert_not_called()


def test_ordinary_screen_question_can_read_verified_browser_titles(monkeypatch):
    from friday.system_control import foreground
    cm = _manager({"take_screenshot": True, "play_video": False})
    monkeypatch.setattr(foreground, "get_foreground_window",
                        lambda: SimpleNamespace(application="brave.exe", title="YouTube"))
    read = Mock(return_value=ocr.Selection("observed", "Verified title."))
    monkeypatch.setattr(ocr, "describe_visible_videos", read)
    assert cm.handle_transcript("what is on my screen")[0] == "Verified title."
    read.assert_called_once()
