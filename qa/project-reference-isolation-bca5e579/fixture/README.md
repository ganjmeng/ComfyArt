# #1195 Clipboard and project-isolation reproduction

Use the clean `ComfyArt` commit pinned in `pins.json`, a Linux Chromium at `/usr/bin/chromium`, a C compiler, and the project's Python test dependencies. The test imports the published #41 frozen replay and the same candidate's reference-panel test helpers. Both the app and browser remain on loopback. The browser additionally blocks chat, approval, and generation POSTs if they are attempted. No provider credentials are loaded.

```bash
REFERENCE_PANEL_CHECKOUT=/path/to/ComfyArt \
REFERENCE_PANEL_ARCHIVE=/path/to/review-assets/qa/pr1132-f612bcb6 \
REFERENCE_PANEL_BASELINE=/path/to/review-assets/qa/1132-current-main-9db92755/fixture \
REFERENCE_PANEL_FIXTURE=/path/to/review-assets/qa/project-reference-preparation-bca5e579/fixture \
REFERENCE_PANEL_LOOPBACK=/path/to/review-assets/qa/product-packaging-native-befc01b/fixture \
REFERENCE_PANEL_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /tmp/comfyart-reference-isolation
```

`REFERENCE_PANEL_PYTHONPATH` can add environment-specific test dependencies when needed. `REFERENCE_PANEL_TMP_ROOT` can point to a writable temporary filesystem. Use a fresh output directory outside the checkout. The test produces a JSON receipt, log, and JUnit XML without screenshots.

The test dispatches a synthetic browser `ClipboardEvent` with the archived PNG's exact bytes to the visible Composer. It tests the real browser handler without adding an OS clipboard permission dependency. A new empty project is opened from the native Home rail. The initial project is then reopened by its application URL in the same page and browser context.
