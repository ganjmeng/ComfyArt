# SONA editable phone layouts and native image export

The two phone artboards use the same supplier photograph, edited desktop project and generic external Skill ZIP. The Skill was imported and selected from the ordinary shelf and read by the live WaveSpeed agent. The 390×760 and 320×748 artboards each have 17 native text layers, one editable image using the original asset with a normalized crop, and two 48px-high button shapes. The 320px actions stack. Both actual toolbar downloads after closing and reopening match the exported PNG byte for byte. Each run built and exported exactly one phone artboard, while the desktop exported to its earlier SHA-256 `daf15e91…`.

The comparison's left panel is the official same-brief 1280×720 Lovart desktop PNG scaled to a 390px display width. The original Lovart archive HTML fits a fixed desktop artboard to the viewport. The published screenshot demonstrates static phone composition and readability. Live links and browser layout behaviour are outside this static-artboard evaluation. At 320px the English subtitle wraps `body.` onto its second line.

The shared export checks count only dimensions and scale from the brief. The test explicitly imports and uses a source shape ID containing `7x`, matching the live context that originally triggered a spurious generation nudge. Both corrected runs complete without extra frames. Local still photo exports use the original image before tldraw caches it per asset, preserving original visual identity across different placement widths and export order. Interactive thumbnails and the existing SVG and animated image paths remain active. The first same-board mobile and desktop exports can embed or decode more data on this path because the original still photo is used. A native Chromium regression tests the small and large renders in opposite order after reopening and checks an actual visible same-asset crop.

## Replay

Use a clean checkout at `9e146cf5031d39a951b532988e08426cdfca7469` with its checked-in `dist`, repository test dependencies, Pillow, Playwright, and Chromium at `/usr/bin/chromium`. Set `COMFYART_CHECKOUT`, `PROVIDER_BINDINGS`, and `SUPPLIER_PHOTO` to local paths. The supplier PNG remains local and must match `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`. The binding supplies the WaveSpeed text key and the test prevents binary payloads from being sent to the provider. Use `SONA_TEST_PYTHON` and `SONA_TEST_PYTHONPATH` to point at the available test environment if needed.

Run from `replay`.

```bash
export SONA_EXPECTED_HEAD="$(git -C "$COMFYART_CHECKOUT" rev-parse HEAD)"
export SONA_TEST_FIXTURE="$PWD"
export SONA_SKILL_ZIP="$PWD/editable-portrait-adaptation.zip"
export SONA_REVISION_BASELINE="$PWD/desktop"
SONA_PHONE_WIDTH=390 bash run.sh "$COMFYART_CHECKOUT" "$PWD/replayed-390" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
SONA_PHONE_WIDTH=320 bash run.sh "$COMFYART_CHECKOUT" "$PWD/replayed-320" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
```

The archive contains the complete composed exports, editable shape records and provider usage receipts. Exact outputs can vary with new model tool parameters. The replay validates geometry, copy, source binding, crop, physical sizes, export completion and its own byte-identical toolbar download.
