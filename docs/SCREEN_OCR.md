# Screen-grounded video selection (Windows)

FRIDAY can resolve an explicit ordinal video command against visible YouTube
search results or the visible YouTube home feed rather than a remembered search. The supported commands are
`play the first video` through `play the fifth video`, or the same with
"song", numeric ordinals (e.g. 2nd), and optional "on my screen".

## Install

1. Activate the same Python environment you use to run FRIDAY.
2. Install the optional Windows dependencies:

   ```powershell
   python -m pip install -r requirements-ocr.txt
   ```

3. Install the English-language Tesseract 5 Windows binary. The
   [Tesseract installation documentation](https://tesseract-ocr.github.io/tessdoc/Installation.html)
   links to the third-party UB Mannheim installer. If Winget offers its package:

   ```powershell
   winget install --id UB-Mannheim.TesseractOCR -e
   ```

   FRIDAY discovers `tesseract.exe` on PATH or in the usual
   `C:\Program Files\Tesseract-OCR` installation directory. Restart the terminal
   if PATH changed. English trained data (`eng.traineddata`) is required.

4. Keep both `tools.permissions.take_screenshot` and
   `tools.permissions.play_video` true in your local config. Real execution
   must be enabled, and dry-run disabled. No additional API keys are required.

## Try it

Run FRIDAY in voice mode, open YouTube in Chrome, Brave, Edge or Firefox, search
for a topic (recommended) or remain on a clear home-feed row, and leave the browser
focused (not the FRIDAY terminal). Say "Hey Friday, play the second song",
"play the second video on my screen", or "open YouTube and play the second song
which you have seen on screen". The last phrase deliberately does not open a
new tab or perform a literal search, because either would destroy the target.
Count fully visible ordinary video titles top-to-bottom on a search list, and
left-to-right then top-to-bottom on aligned home-feed rows. It does not classify
whether a video is actually a song. Duplicated thumbnail/title links count once.
An address-bar/dialog overlay, sponsored shelf, Shorts shelf, ambiguous row,
clipping or unclear title can prevent safe selection; scroll to a clear view.

Ask "what do you see on my screen" to read a verified prefix of visible YouTube
titles without playing anything. Outside a supported browser, only the active
window title is returned.

## Diagnose installation

```powershell
python -m friday.system_control.screen_ocr --check
```

This only checks dependencies; look for `windows`, `english_data`, `pillow` and
`pywinauto` all true and a real Tesseract path. If setup is good but the
voice command still fails, share the `[SCREEN_OCR]` selection status and the
spoken error. Do not run real actions against unrelated desktop windows.

FRIDAY verifies the foreground browser and supported YouTube address, reads the
visible document pixels through Pillow, then sends an in-memory PNG to Tesseract
with one OCR CPU thread. It compares recognized title text against Windows UI
Automation hyperlink bounds and validated YouTube watch URLs. It checks the
foreground window, page, and candidate list again, invokes only the matched
accessible link, then checks that the browser navigated to the matching URL.
It does not move the mouse, use blind coordinate clicks, send pixels externally,
persist screenshots, or launch a web search to compensate for missing evidence.
The worker exits after the request (18-second parent timeout; 6-second OCR timeout).
It refuses a request below 512 MB available RAM or at 95%+ sampled CPU.

## Limitations

- This release is deliberately scoped to foreground YouTube ordinary search
  results and aligned home-feed rows (first–fifth fully visible titles); other
  pages/apps, ambiguous grids and general desktop OCR actions are unsupported.
  The browser must expose the address, link URLs and an accessible Invoke or
  legacy default-action pattern. Actual exposure varies by browser,
  version, accessibility mode and display settings.
- OCR uses English data; stylized, non-English or partly obscured titles may be
  rejected. FRIDAY will not silently fall back to old search results for an
  explicit real ordinal video command.
- An "Opened" response means the browser address matches the selected video:
  autoplay, ads, sound, or playback state are not verified. Navigation delays
  may produce an uncertain response even if the browser eventually opens.
- The automated regression tests include a real Tesseract synthetic image
  case when the engine is installed, with mocked Windows/browser controls.
  Test this feature on your own Windows desktop before relying on it.
- To disable capture, set `take_screenshot: false` in local permissions, or
  uninstall the optional OCR dependencies. FRIDAY does not continuously capture.
