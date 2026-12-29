"""On-demand, screen-grounded ordinal video selection.

The worker is isolated from the assistant, uses a single CPU OCR thread, and
never sends pixels to a model, writes screenshots to disk, or clicks arbitrary
coordinates. OCR text is evidence, not instructions.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from friday.intent.normalizer import normalize

_ORDINALS = dict(zip(("first", "second", "third", "fourth", "fifth"), range(1, 6)))
_ORDINALS.update({"1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5})
# A compound "open YouTube and play the second ... on screen" means the
# currently visible list, not a new tab/homepage and a literal web search.
_ORDINAL_WORD = r"(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)"
_OPEN_YOUTUBE = r"(?:(?:open|go to|switch to) youtube (?:and|then) )?"
_SCREEN_SUFFIX = (r"(?:on (?:my |the )?screen|on youtube|from (?:my |the )?screen|"
                  r"(?:which|that) (?:you (?:have )?(?:seen|see|can see)|is(?: visible| shown)?)"
                  r"(?: on (?:my |the )?screen)?|visible (?:on (?:my |the )?screen)?)")
_COMMAND = re.compile(_OPEN_YOUTUBE + r"(?:play|select|open) (?:the )?" + _ORDINAL_WORD
                      + r" (?:song|video)(?: " + _SCREEN_SUFFIX + r")?")
_SCREEN_REFERENCE = re.compile(
    r"\b(?:play|select|open) (?:the )?(?:first|second|third|fourth|fifth|sixth|seventh|"
    r"eighth|ninth|tenth|\d+(?:st|nd|rd|th)?|next|last) (?:song|video)\b"
)
_SCREEN_QUESTION = re.compile(
    r"^(?:what (?:(?:can|do|did) )?you (?:see|read)|what (?:is|s)(?: visible| shown)?|"
    r"i (?:dont|do not) know what you (?:seen|see|saw|have seen)) (?:on|from) (?:my |the )?screen$"
)
_BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"}
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
_ADDRESS_NAMES = {"address and search bar", "address bar", "search or enter address",
                  "search with google or enter address"}
_ADDRESS_IDS = {"addresseditbox", "omnibox", "urlbar-input"}


def ordinal_video_request(text: str) -> int | None:
    match = _COMMAND.fullmatch(normalize(text).strip(" .!?"))
    return _ORDINALS[match[1]] if match else None


def explicit_screen_request(text: str) -> bool:
    normalized = normalize(text)
    return bool(_SCREEN_REFERENCE.search(normalized) and
                re.search(r"\b(?:screen|visible|shown)\b", normalized))


def is_screen_question(text: str) -> bool:
    return bool(_SCREEN_QUESTION.fullmatch(normalize(text)))


def _url(value: str):
    value = value.strip()
    if value.lower() in _HOSTS:
        value = "https://" + value + "/"
    elif value.startswith(("www.youtube.com/", "youtube.com/", "m.youtube.com/")):
        value = "https://" + value
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.netloc.lower() not in _HOSTS
                or parsed.username or parsed.password):
            return None
        return parsed._replace(path=parsed.path or "/")
    except ValueError:
        return None


def is_results_page(value: str) -> bool:
    parsed = _url(value)
    return bool(parsed and parsed.path == "/results" and parse_qs(parsed.query).get("search_query"))


def is_home_page(value: str) -> bool:
    parsed = _url(value)
    return bool(parsed and parsed.path == "/")


def watch_url(value: str) -> str:
    # Relative links are accepted only by callers that already verified the page.
    if value.startswith("/watch?"):
        value = "https://www.youtube.com" + value
    parsed = _url(value)
    if not parsed or parsed.path != "/watch":
        return ""
    query = parse_qs(parsed.query)
    ids = query.get("v", [])
    if len(ids) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{11}", ids[0]):
        return ""
    return "https://www.youtube.com/watch?v=" + ids[0]


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def valid(self) -> bool:
        return self.right > self.left and self.bottom > self.top

    def contains(self, other: "Rect", pad: int = 0) -> bool:
        return (self.left - pad <= other.left < other.right <= self.right + pad
                and self.top - pad <= other.top < other.bottom <= self.bottom + pad)

    def bbox(self):
        return self.left, self.top, self.right, self.bottom


@dataclass(frozen=True)
class Word:
    text: str
    confidence: float
    rect: Rect


@dataclass(frozen=True)
class VideoLink:
    title: str
    url: str
    rect: Rect


@dataclass(frozen=True)
class Selection:
    status: str
    message: str
    title: str = ""
    url: str = ""


def parse_tsv(tsv: str, origin: Rect) -> list[Word]:
    """Tesseract word boxes in desktop coordinates; malformed rows ignored."""
    words = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        try:
            if row["level"] != "5" or not row["text"].strip():
                continue
            score = float(row["conf"])
            if not 45 <= score <= 100:
                continue
            x, y = int(row["left"]) + origin.left, int(row["top"]) + origin.top
            rect = Rect(x, y, x + int(row["width"]), y + int(row["height"]))
            if origin.contains(rect):
                words.append(Word(row["text"].strip(), score, rect))
        except (KeyError, TypeError, ValueError):
            continue
    return words


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _title_score(link: VideoLink, words: list[Word]) -> float:
    expected = _tokens(link.title)
    observed = set()
    for word in words:
        if link.rect.contains(word.rect, pad=6):
            if len(expected) == 1 and word.confidence < 85:
                continue
            observed.update(_tokens(word.text))
    if not expected or not observed:
        return 0.0
    # Require both title coverage and purity; an unrelated nearby label cannot
    # satisfy a title just because one generic word overlaps.
    common = len(expected & observed)
    return min(common / len(expected), common / len(observed))


def choose_video(links: list[VideoLink], words: list[Word], viewport: Rect,
                 ordinal: int, *, layout: str = "list") -> VideoLink | None:
    """Only select a uniquely ordered, OCR-confirmed title in a visible list.

    Deduplicate thumbnail/title hyperlinks by video ID. Never silently skip an
    earlier unidentified video: that would change the meaning of an ordinal.
    """
    if not 1 <= ordinal <= 5:
        return None
    groups: dict[str, list[VideoLink]] = {}
    for link in links:
        url = watch_url(link.url)
        if url and viewport.contains(link.rect) and link.title.strip():
            groups.setdefault(url, []).append(VideoLink(link.title, url, link.rect))
    rows = []
    for group in groups.values():
        matched = [link for link in group if _title_score(link, words) >= 0.75
                   and not re.fullmatch(r"[0-9:\s]+", link.title)]
        if matched:
            matched.sort(key=lambda link: (-_title_score(link, words), link.rect.top, link.rect.left))
            rows.append((matched[0], True))
        else:
            rows.append((min(group, key=lambda link: link.rect.top), False))
    rows.sort(key=lambda row: (row[0].rect.top, row[0].rect.left))
    if len(rows) < ordinal or layout not in ("list", "grid"):
        return None
    if layout == "grid":
        # A home feed is read left-to-right within each visibly aligned row,
        # then top-to-bottom. Reject overlapping titles or staggered ambiguities.
        bands = []
        for row in rows:
            y = row[0].rect.top
            if not bands or y - bands[-1][0][0].rect.top > 28:
                bands.append([row])
            else:
                bands[-1].append(row)
        ordered = []
        for band in bands:
            band.sort(key=lambda row: row[0].rect.left)
            for a, b in zip(band, band[1:]):
                if b[0].rect.left < a[0].rect.right - 5:
                    return None
            ordered.extend(band)
        for above, below in zip(bands, bands[1:]):
            if min(r[0].rect.top for r in below) < max(r[0].rect.bottom for r in above) - 4:
                return None
        rows = ordered
    else:
        # Search lists cannot have interleaved titles; don't impose grid order.
        for i, (link, _) in enumerate(rows):
            if i + 1 < len(rows) and i < ordinal:
                following = rows[i + 1][0]
                if following.rect.top < link.rect.bottom - 4:
                    return None
    prefix = rows[:ordinal]
    candidate = prefix[-1][0]
    if not all(confirmed for _, confirmed in prefix):
        return None
    # A sponsored/special shelf in the result column before the target means
    # displayed positions and organic video positions may differ. Do not guess.
    column_left = min(row.rect.left for row, _ in prefix) - 20
    prefix_bottom = max(row.rect.bottom for row, _ in prefix)
    # Missing hrefs in the result column may conceal an earlier video. A known
    # channel/navigation link is fine, but an OCR-matched unknown title is not.
    for link in links:
        if (not link.url and column_left <= link.rect.left
                and viewport.top <= link.rect.top <= prefix_bottom
                and _title_score(link, words) >= 0.75):
            return None
    for word in words:
        if (column_left <= word.rect.left and viewport.top <= word.rect.top <= prefix_bottom
                and _tokens(word.text) & {"sponsored", "advertisement", "shorts"}):
            return None
    return candidate


def _rect(control) -> Rect:
    r = control.rectangle()
    return Rect(r.left, r.top, r.right, r.bottom)


def _values(control) -> list[str]:
    values = []
    try:
        values.append(str(control.iface_value.CurrentValue or ""))
    except Exception:
        pass
    try:
        values.append(str(control.legacy_properties().get("Value") or ""))
    except Exception:
        pass
    return values


def _active_window():
    import ctypes
    from ctypes import wintypes
    import psutil
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if psutil.Process(pid.value).name().lower() not in _BROWSERS:
        return None
    return int(hwnd)


def _inside_document(control) -> bool:
    # BaseWrapper.parent() is supported by both UIA and Win32 backends.
    for _ in range(64):
        control = control.parent()
        if control is None:
            return False
        kind = control.element_info.control_type
        if kind == "Document":
            return True
        if kind == "Window":
            return False
    return True


def _address(window, *, require_unfocused: bool = False) -> str:
    addresses = []
    for edit in window.descendants(control_type="Edit"):
        info = edit.element_info
        if (str(info.automation_id).lower() not in _ADDRESS_IDS
                and str(info.name).lower() not in _ADDRESS_NAMES):
            continue
        if _inside_document(edit) or not edit.is_visible():
            continue
        # An address being typed is not evidence of the loaded page.
        if require_unfocused and edit.has_keyboard_focus():
            return ""
        addresses.extend(value for value in _values(edit) if value)
    urls = {_url(value).geturl() for value in addresses if _url(value)}
    return urls.pop() if len(urls) == 1 and all(_url(value) for value in addresses) else ""


def _page(desktop, hwnd):
    """Read a verified browser address and the active document only."""
    window = desktop.window(handle=hwnd).wrapper_object()
    address = _address(window, require_unfocused=True)
    if not (is_results_page(address) or is_home_page(address)):
        return None
    docs = [doc for doc in window.descendants(control_type="Document")
            if doc.is_visible() and not _inside_document(doc) and _rect(doc).valid
            and _rect(window).contains(_rect(doc), pad=2)]
    if len(docs) != 1:
        return None
    # Some browsers expose the document's current URL too. When they do, it
    # must agree with the toolbar, never a different loaded web page.
    doc_urls = [value for value in _values(docs[0])
                if value.startswith(("https://", "http://", "www.youtube.com/"))]
    if any(not _url(value) or _url(value).geturl() != address for value in doc_urls):
        return None
    return address, docs[0], _rect(docs[0])


def _links(doc, viewport):
    result = []
    for control in doc.descendants(control_type="Hyperlink"):
        if not control.is_visible() or not control.is_enabled():
            continue
        rect = _rect(control)
        if not viewport.contains(rect):
            continue
        values = [value for value in _values(control) if value.strip()]
        urls = {url for value in values if (url := watch_url(value))}
        title = " ".join(str(control.element_info.name or "").split())[:300]
        if not title:
            continue
        if len(urls) == 1:
            result.append((VideoLink(title, urls.pop(), rect), control))
        elif not values or len(urls) > 1:
            result.append((VideoLink(title, "", rect), control))
        # Known non-video destinations, e.g. channel links, do not count.
    return result


def _tesseract_path() -> str | None:
    found = shutil.which("tesseract")
    if found:
        return found
    # The common UB Mannheim Windows installation path, without modifying PATH.
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if root:
            candidate = Path(root) / "Tesseract-OCR" / "tesseract.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def _read_screen(executable: str, viewport: Rect) -> list[Word]:
    from PIL import ImageGrab
    width, height = viewport.right - viewport.left, viewport.bottom - viewport.top
    if width * height > 9_000_000 or min(width, height) < 100:
        raise ValueError("Unsupported viewport")
    # Image data stays in memory and flows through stdin, not a screenshot file.
    with ImageGrab.grab(bbox=viewport.bbox(), all_screens=True,
                        include_layered_windows=True) as image:
        if image.size != (width, height):
            raise ValueError("Screenshot coordinate mismatch")
        with io.BytesIO() as buf:
            image.save(buf, "PNG")
            result = subprocess.run(
                [executable, "stdin", "stdout", "-l", "eng", "--psm", "11", "tsv"],
                input=buf.getvalue(), capture_output=True, timeout=6, check=True,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    return parse_tsv(result.stdout.decode("utf-8", errors="replace"), viewport)


def select_in_worker(ordinal: int, *, desktop, active_window, read_screen) -> Selection:
    """Read, select, then re-read the same page and links before invoking."""
    hwnd = active_window()
    if not hwnd:
        return Selection("unavailable", "Open YouTube search results in your foreground browser first.")
    page = _page(desktop, hwnd)
    if not page:
        return Selection("unavailable", "Keep YouTube's home feed or search results visible in the foreground, then try again.")
    address, doc, viewport = page
    links = _links(doc, viewport)
    if not any(link.url for link, _ in links):
        return Selection("unavailable", "I can see the browser, but it didn't expose the video links. Try Chrome or Edge with accessibility enabled. I won't guess.")
    if active_window() != hwnd:
        return Selection("changed", "Your active window changed. Please try again.")
    words = read_screen(viewport)
    original = [link for link, _ in links]
    layout = "grid" if is_home_page(address) else "list"
    if ordinal == 0:
        # A read-only request can report only a contiguous, verified prefix.
        seen = []
        for index in range(1, 6):
            item = choose_video(original, words, viewport, index, layout=layout)
            if item is None:
                break
            seen.append(item.title)
        if active_window() != hwnd:
            return Selection("changed", "Your active window changed. Please try again.")
        current = _page(desktop, hwnd)
        if (not current or current[0] != address or current[2] != viewport
                or set(link for link, _ in _links(current[1], viewport)) != set(original)
                or active_window() != hwnd):
            return Selection("changed", "The visible page changed while I was reading it. Please try again.")
        if not seen:
            return Selection("ambiguous", "I couldn't confidently read a visible video title. I won't guess.")
        return Selection("observed", "I can verify these visible video titles: " +
                         "; ".join(f"{i}. {title}" for i, title in enumerate(seen, 1)) + ".")
    target = choose_video(original, words, viewport, ordinal, layout=layout)
    if not target:
        return Selection("ambiguous", f"I couldn't reliably identify visible video number {ordinal}. Scroll to a clear list or row and try again.")
    if active_window() != hwnd:
        return Selection("changed", "Your active window changed. Please try again.")
    current = _page(desktop, hwnd)
    if not current or current[0] != address or current[2] != viewport:
        return Selection("changed", "The results page changed. Please try again.")
    refreshed = _links(current[1], viewport)
    now = [link for link, _ in refreshed]
    # Exact title, URL, layout, and order-independent fingerprint.
    if set(now) != set(original) or active_window() != hwnd:
        return Selection("changed", "The visible results changed. Please try again.")
    matching = [control for link, control in refreshed if link == target]
    if len(matching) != 1:
        return Selection("ambiguous", "The video target is no longer unique. I won't click it.")
    try:
        # Accessibility invocation avoids moving the user's mouse. Never fall
        # back to an unverified coordinate click or a fresh web search.
        activate = matching[0].iface_invoke.Invoke
    except Exception:
        # Some Chromium accessibility providers expose the standard legacy
        # link action rather than UIA Invoke. It is still the exact verified link.
        try:
            activate = matching[0].iface_legacy_iaccessible.DoDefaultAction
        except Exception:
            return Selection("unavailable", "Your browser doesn't expose a safe way to activate that video.")
    if active_window() != hwnd:
        return Selection("changed", "Your active window changed. Please try again.")
    try:
        activate()
    except Exception:
        return Selection("uncertain", "I couldn't confirm the video opened. Check your browser before retrying.")
    # Invoke success alone does not prove navigation, let alone audio playback.
    for _ in range(5):
        if active_window() != hwnd:
            break
        try:
            window = desktop.window(handle=hwnd).wrapper_object()
            if watch_url(_address(window)) == target.url:
                return Selection("opened", f"Opened visible video number {ordinal}: {target.title}.",
                                 target.title, target.url)
        except Exception:
            break
        time.sleep(0.3)
    return Selection("uncertain", "I selected the video, but couldn't verify navigation. Check your browser.")


def _worker(ordinal: int) -> Selection:
    if sys.platform != "win32":
        return Selection("unavailable", "Screen video selection is supported on Windows only.")
    if not 0 <= ordinal <= 5:
        return Selection("unavailable", "Choose a video from first to fifth.")
    try:
        import psutil
        if psutil.virtual_memory().available < 512 * 1024**2:
            return Selection("unavailable", "Not enough free memory for screen reading. Please free 512 MB and retry.")
        if psutil.cpu_percent(interval=0.1) >= 95:
            return Selection("unavailable", "Your CPU is very busy. Please try screen selection again in a moment.")
        executable = _tesseract_path()
        if not executable:
            return Selection("setup", "Install Tesseract OCR to enable screen video selection.")
        from pywinauto import Desktop
        from PIL import ImageGrab  # noqa: F401
        return select_in_worker(ordinal, desktop=Desktop(backend="uia"),
                                active_window=_active_window,
                                read_screen=lambda rect: _read_screen(executable, rect))
    except ImportError:
        return Selection("setup", "Install the optional requirements-ocr.txt dependencies first.")
    except Exception:
        return Selection("uncertain", "I couldn't complete screen selection safely. Check your browser and try again.")


def select_visible_video(ordinal: int) -> Selection:
    """A bounded one-shot worker, with no resident OCR or GPU allocation."""
    if not 1 <= ordinal <= 5:
        return Selection("unavailable", "Choose a video from first to fifth.")
    return _run_worker(ordinal)


def describe_visible_videos() -> Selection:
    """Read titles only, never activate a link."""
    return _run_worker(0)


def _run_worker(ordinal: int) -> Selection:
    if sys.platform != "win32":
        return Selection("unavailable", "Screen video selection is supported on Windows only.")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "friday.system_control.screen_ocr", str(ordinal)],
            capture_output=True, text=True, encoding="utf-8", timeout=18, check=True,
            cwd=Path(__file__).resolve().parents[2],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(result.stdout.strip().splitlines()[-1])
        return Selection(**data)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, IndexError):
        return Selection("uncertain", "Screen selection did not finish. Check your browser before retrying.")


def diagnostics() -> dict:
    """Dependency diagnostics only: no screen reads or browser actions."""
    import importlib.util
    executable = _tesseract_path()
    english = False
    if executable:
        try:
            check = subprocess.run([executable, "--list-langs"], capture_output=True,
                                   text=True, timeout=5, check=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            english = "eng" in check.stdout.splitlines()
        except (OSError, subprocess.SubprocessError):
            pass
    return {"windows": sys.platform == "win32",
            "tesseract": executable or "not found", "english_data": english,
            "pillow": importlib.util.find_spec("PIL") is not None,
            "pywinauto": importlib.util.find_spec("pywinauto") is not None}


if __name__ == "__main__":
    from dataclasses import asdict
    if "--check" in sys.argv:
        print(json.dumps(diagnostics(), indent=2))
        raise SystemExit(0)
    try:
        choice = int(sys.argv[1])
    except (IndexError, ValueError):
        choice = -1
    print(json.dumps(asdict(_worker(choice)), ensure_ascii=True))
