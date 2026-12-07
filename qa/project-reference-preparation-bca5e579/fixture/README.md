# #41 Project References native Chromium replay

The desktop test extends the published #41 crayon portrait replay to exercise file staging and composer-only attachment. It verifies a single shelf entry, no input canvas shape, a stable original URL in the chip after reattaching with Composer `@`, a `/send` receipt with `loose:0`, the same loose content reference in quote and generation, and one native Start. The quote-routing observer checks the exact saved source URL. The price adapter calls the loopback HTTP pricing endpoint before Start and is expected to emit a quote-classified amount. The paid gate records one canonical key for the approved step; the loopback media wire must be price → upload → submit → result. The fixture’s price amount is not an externally signed supplier quote. The loopback supplier must receive the original image bytes. After delivery the test reloads the project and checks both the restored reference with its purpose note and the historical result. The test then uses the menu to place the original on canvas, checking that it neither selects the new shape nor attaches it to the Composer. The independent 390×844 mobile test opens the shelf from the Composer, uses the visible Add to chat action, and checks that the Composer returns with the reference attached. It never sends the draft.

The archived `ref2-target-face.png` is an actual 864×1152 PNG. The historical output is a 1664×2224 PNG. Both are reused directly with the existing SHA-256 checks. The candidate checkout stays clean. Linux, Chromium at `/usr/bin/chromium`, a C compiler and the project's Python test dependencies are needed. The runner has an empty environment, local app and supplier stubs, a shared loopback socket guard, and no provider credentials.

```bash
REFERENCE_PANEL_CHECKOUT=/path/to/ComfyArt \
REFERENCE_PANEL_ARCHIVE=/path/to/review-assets/qa/pr1132-f612bcb6 \
REFERENCE_PANEL_BASELINE=/path/to/review-assets/qa/1132-current-main-9db92755/fixture \
REFERENCE_PANEL_LOOPBACK=/path/to/review-assets/qa/product-packaging-native-befc01b/fixture \
REFERENCE_PANEL_PIN=/path/to/exact-pins.json \
REFERENCE_PANEL_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /tmp/project-reference-replay
```

Pass `desktop` or `mobile` as the second argument to run one case. `REFERENCE_PANEL_PYTHONPATH` adds any environment-specific test dependencies. The pin JSON takes `head`, `tree`, and `dist` Git object IDs. `REFERENCE_PANEL_TMP_ROOT` optionally places browser and test profiles on a writable temporary filesystem. The output directory must be new and live outside the candidate checkout. Raw browser receipts are retained locally and should be filtered before posting.
