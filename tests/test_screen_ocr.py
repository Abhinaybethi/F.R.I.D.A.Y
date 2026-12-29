"""Offline selection/permission regressions; no live desktop or network."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from friday.system_control import screen_ocr as ocr

VIEW = ocr.Rect(100, 100, 1200, 900)
URLS = [f"https://www.youtube.com/watch?v={letter * 11}" for letter in "abcde"]


def link(index, title, y, x=460):
    return ocr.VideoLink(title, URLS[index], ocr.Rect(x, y, x + 400, y + 40))


def words_for(item):
    return [ocr.Word(word, 95, ocr.Rect(item.rect.left + i * 60, item.rect.top + 5,
                                       item.rect.left + i * 60 + 55, item.rect.top + 24))
            for i, word in enumerate(item.title.split())]


FIRST = link(0, "First visible video", 180)
SECOND = link(1, "Second visible video", 370)
THIRD = link(2, "Third visible video", 560)
WORDS = [word for item in (FIRST, SECOND, THIRD) for word in words_for(item)]


@pytest.mark.parametrize("phrase,ordinal", [
    ("play the second song", 2), ("Please play first video.", 1),
    ("okay play the 3rd video", 3), ("play fifth song on my screen", 5),
    ("play the fourth video on youtube", 4),
    ("what is the second song", None), ("play second song by artist", None),
    ("don't play the second song", None), ("play the second song and close Chrome", None),
])
def test_request_is_precise(phrase, ordinal):
    assert ocr.ordinal_video_request(phrase) == ordinal


@pytest.mark.parametrize("url,valid", [
    (URLS[0], URLS[0]), ("/watch?v=aaaaaaaaaaa", URLS[0]),
    (URLS[0] + "&t=3", URLS[0]),
    ("https://www.youtube.com.evil.test/watch?v=aaaaaaaaaaa", ""),
    ("https://www.youtube.com@evil.test/watch?v=aaaaaaaaaaa", ""),
    ("https://www.youtube.com/shorts/aaaaaaaaaaa", ""),
    ("https://www.youtube.com/watch?v=aaaaaaaaaaa&v=bbbbbbbbbbb", ""),
    ("http://www.youtube.com/watch?v=aaaaaaaaaaa", ""),
    ("file:///watch?v=aaaaaaaaaaa", ""),
])
def test_only_verified_watch_urls(url, valid):
    assert ocr.watch_url(url) == valid


def test_results_page_requires_search_url():
    assert ocr.is_results_page("www.youtube.com/results?search_query=demo")
    assert not ocr.is_results_page(URLS[0])
    assert not ocr.is_results_page("https://evil.example/results?search_query=demo")


def test_tsv_coordinates_absolute_and_low_confidence_filtered():
    data = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t1\t10\t20\t30\t15\t88.4\tHello\n"
            "5\t1\t1\t1\t1\t2\t10\t20\t30\t15\t19\tNoise\n"
            "5\t1\t1\t1\t1\t3\t9999\t20\t30\t15\t99\tOutside\n")
    assert ocr.parse_tsv(data, VIEW) == [ocr.Word("Hello", 88.4, ocr.Rect(110,120,140,135))]


def test_sort_screen_order_and_deduplicate_thumbnail():
    thumbnail = ocr.VideoLink("01:30", SECOND.url, ocr.Rect(170, 350, 420, 470))
    assert ocr.choose_video([THIRD, thumbnail, SECOND, FIRST], WORDS, VIEW, 2) == SECOND


def test_never_skip_earlier_unconfirmed_video():
    assert ocr.choose_video([FIRST, SECOND, THIRD], words_for(SECOND)+words_for(THIRD), VIEW, 2) is None


def test_insufficient_visible_links():
    assert ocr.choose_video([FIRST], WORDS, VIEW, 2) is None


def test_ignores_offscreen():
    hidden = link(3, "Hidden video", -100)
    assert ocr.choose_video([hidden, FIRST, SECOND], WORDS, VIEW, 2) == SECOND


def test_grid_ambiguity_refuses():
    other = link(3, "Another video", 370, 790)
    assert ocr.choose_video([FIRST, SECOND, other], WORDS+words_for(other), VIEW, 2) is None


def test_sponsored_row_before_target_refuses():
    ad = ocr.Word("Sponsored", 99, ocr.Rect(480, 300, 560, 320))
    assert ocr.choose_video([FIRST, SECOND], WORDS+[ad], VIEW, 2) is None


def test_sidebar_shorts_does_not_block():
    sidebar = ocr.Word("Shorts", 99, ocr.Rect(130, 300, 180, 320))
    assert ocr.choose_video([FIRST, SECOND], WORDS+[sidebar], VIEW, 2) == SECOND


def test_unknown_accessibility_destination_before_target_refuses():
    unknown = ocr.VideoLink("Unverified title", "", ocr.Rect(470, 260, 820, 300))
    assert ocr.choose_video([FIRST, unknown, SECOND], WORDS+words_for(unknown), VIEW, 2) is None


def test_single_word_title_requires_high_confidence():
    one = link(0, "Demo", 180)
    assert ocr.choose_video([one], words_for(one), VIEW, 1) == one
    assert ocr.choose_video([one], [ocr.Word("Demo", 70, words_for(one)[0].rect)], VIEW, 1) is None


@pytest.fixture
def fake_browser(monkeypatch):
    doc = object()
    desktop = Mock()
    page_url = "https://www.youtube.com/results?search_query=demo"
    monkeypatch.setattr(ocr, "_page", Mock(return_value=(page_url, doc, VIEW)))
    controls = [Mock(), Mock(), Mock()]
    exposed = list(zip([FIRST, SECOND, THIRD], controls))
    monkeypatch.setattr(ocr, "_links", Mock(return_value=exposed))
    monkeypatch.setattr(ocr, "_address", Mock(return_value=SECOND.url))
    monkeypatch.setattr(ocr.time, "sleep", lambda _: None)
    return desktop, controls, exposed


def test_rechecks_and_invokes_exact_second_link(fake_browser):
    desktop, controls, _ = fake_browser
    result = ocr.select_in_worker(2, desktop=desktop, active_window=lambda: 123,
                                  read_screen=Mock(return_value=WORDS))
    assert result.status == "opened"
    assert result.url == SECOND.url
    controls[1].iface_invoke.Invoke.assert_called_once()
    controls[0].iface_invoke.Invoke.assert_not_called()
    controls[2].iface_invoke.Invoke.assert_not_called()


def test_window_change_prevents_capture(fake_browser):
    desktop, controls, _ = fake_browser
    capture = Mock(return_value=WORDS)
    result = ocr.select_in_worker(2, desktop=desktop,
                                  active_window=Mock(side_effect=[123, 456]),
                                  read_screen=capture)
    assert result.status == "changed"
    capture.assert_not_called()
    controls[1].iface_invoke.Invoke.assert_not_called()


def test_result_scroll_prevents_invocation(fake_browser, monkeypatch):
    desktop, controls, exposed = fake_browser
    changed = [(FIRST, controls[0]), (link(1, SECOND.title, 470), controls[1]), exposed[2]]
    monkeypatch.setattr(ocr, "_links", Mock(side_effect=[exposed, changed]))
    result = ocr.select_in_worker(2, desktop=desktop, active_window=lambda: 123,
                                  read_screen=Mock(return_value=WORDS))
    assert result.status == "changed"
    controls[1].iface_invoke.Invoke.assert_not_called()


def test_non_browser_does_not_capture():
    capture = Mock()
    result = ocr.select_in_worker(2, desktop=Mock(), active_window=lambda: None, read_screen=capture)
    assert result.status == "unavailable"
    capture.assert_not_called()


def test_invoke_success_not_claimed_when_navigation_unverified(fake_browser, monkeypatch):
    desktop, controls, _ = fake_browser
    monkeypatch.setattr(ocr, "_address", Mock(return_value="https://www.youtube.com/results?search_query=demo"))
    result = ocr.select_in_worker(2, desktop=desktop, active_window=lambda: 123,
                                  read_screen=Mock(return_value=WORDS))
    assert result.status == "uncertain" and not result.url
    controls[1].iface_invoke.Invoke.assert_called_once()


def _manager(**kwargs):
    from friday.core.conversation import ConversationManager
    return ConversationManager(dry_run=kwargs.pop("dry_run", False),
                               allow_real_execution=kwargs.pop("allow_real_execution", True),
                               reasoner=Mock(), **kwargs)


def test_screen_path_beats_stale_cached_search_and_sets_evidence(monkeypatch):
    cm = _manager(permissions={"take_screenshot": True, "play_video": True})
    cm.context.last_search_results = [{"title": "Stale", "url": URLS[0]}]
    select = Mock(return_value=ocr.Selection("opened", "Opened visible video number 2.",
                                             SECOND.title, SECOND.url))
    monkeypatch.setattr(ocr, "select_visible_video", select)
    response, _ = cm.handle_transcript("play the second song")
    assert response == "Opened visible video number 2."
    select.assert_called_once_with(2)
    assert cm.context.current_media["url"] == SECOND.url
    assert cm.context.last_search_results == []


@pytest.mark.parametrize("permissions", [
    {"take_screenshot": False, "play_video": True},
    {"take_screenshot": True, "play_video": False}, {}, None,
])
def test_permission_denial_does_not_capture_or_fall_back(monkeypatch, permissions):
    cm = _manager(permissions=permissions)
    select = Mock()
    monkeypatch.setattr(ocr, "select_visible_video", select)
    response, _ = cm.handle_transcript("play the second song")
    assert "permissions" in response.lower()
    select.assert_not_called()


@pytest.mark.parametrize("dry_run,allow", [(True, True), (False, False)])
def test_real_execution_gates(monkeypatch, dry_run, allow):
    cm = _manager(dry_run=dry_run, allow_real_execution=allow,
                  permissions={"take_screenshot": True, "play_video": True})
    select = Mock()
    monkeypatch.setattr(ocr, "select_visible_video", select)
    response, _ = cm.handle_transcript("play the second video on my screen")
    assert "disabled" in response.lower()
    select.assert_not_called()


def test_failure_does_not_fabricate_current_media(monkeypatch):
    cm = _manager(permissions={"take_screenshot": True, "play_video": True})
    cm.context.current_media = {"title": "Earlier", "url": URLS[0]}
    monkeypatch.setattr(ocr, "select_visible_video",
                        Mock(return_value=ocr.Selection("ambiguous", "Cannot verify video.")))
    response, _ = cm.handle_transcript("play the second song")
    assert response == "Cannot verify video."
    assert cm.context.current_media["title"] == "Earlier"


def test_browser_worker_timeout_no_retry(monkeypatch):
    monkeypatch.setattr(ocr, "sys", SimpleNamespace(platform="win32", executable="python"))
    run = Mock(side_effect=ocr.subprocess.TimeoutExpired("worker", 18))
    monkeypatch.setattr(ocr.subprocess, "run", run)
    assert ocr.select_visible_video(2).status == "uncertain"
    run.assert_called_once()


def test_real_tesseract_on_synthetic_results(monkeypatch):
    """Exercise actual OCR process with generated pixels, not a live desktop."""
    executable = ocr.shutil.which("tesseract")
    if not executable:
        pytest.skip("Tesseract CLI not installed")
    from PIL import Image, ImageDraw, ImageFont, ImageGrab
    image = Image.new("RGB", (1100, 800), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    for item in (FIRST, SECOND, THIRD):
        draw.text((item.rect.left - VIEW.left + 6, item.rect.top - VIEW.top + 5),
                  item.title, fill="black", font=font)
    monkeypatch.setattr(ImageGrab, "grab", lambda **kw: image.copy())
    words = ocr._read_screen(executable, VIEW)
    assert ocr.choose_video([FIRST, SECOND, THIRD], words, VIEW, 2) == SECOND


def test_browser_address_rejects_page_edit_and_typing():
    window, document, edit, spoof = Mock(), Mock(), Mock(), Mock()
    window.element_info = SimpleNamespace(control_type="Window")
    document.element_info = SimpleNamespace(control_type="Document")
    document.parent.return_value = window
    edit.parent.return_value = window
    spoof.parent.return_value = document
    edit.element_info = spoof.element_info = SimpleNamespace(
        automation_id="addressEditBox", name="Address and search bar", control_type="Edit"
    )
    actual = "https://www.youtube.com/results?search_query=demo"
    edit.iface_value.CurrentValue = actual
    edit.legacy_properties.return_value = {"Value": actual.removeprefix("https://")}
    spoof.iface_value.CurrentValue = "https://www.youtube.com/results?search_query=spoof"
    spoof.legacy_properties.return_value = {}
    edit.has_keyboard_focus.return_value = False
    window.descendants.return_value = [edit, spoof]
    assert ocr._address(window, require_unfocused=True) == actual
    edit.has_keyboard_focus.return_value = True
    assert ocr._address(window, require_unfocused=True) == ""
