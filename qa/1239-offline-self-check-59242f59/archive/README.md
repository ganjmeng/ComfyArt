# SONA Mini 2 spacing and native export

Same product brief, 1280×720 editable board, and original supplier photo as #1236 and #1238. The two images show actual canvas exports, including the Lovart photo-matched comparison. Keep the original supplier photo local. The replay takes that photo by file path and verifies SHA-256 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`.

## Replay

Use a clean ComfyArt checkout at the candidate being reviewed, the repository's test and Node dependencies, Playwright, Chromium at `/usr/bin/chromium`, Pillow, and Chinese typography available to Chromium. The test routes the browser to its local app and uses the real WaveSpeed text model with a local provider binding file. Only `WAVESPEED_API_KEY` is read from the binding file. The runner rejects image payloads to the text model and expects zero paid-media quotes, uploads and submissions.

From this artifact's `replay` directory, set `COMFYART_CHECKOUT`, `PROVIDER_BINDINGS`, and `SUPPLIER_PHOTO` to local paths. `SONA_TEST_PYTHON` and `SONA_TEST_PYTHONPATH` can point to the local test interpreter and its packages.

```bash
export SONA_EXPECTED_HEAD="$(git -C "$COMFYART_CHECKOUT" rev-parse HEAD)"
export SONA_TEST_FIXTURE="$PWD"
SONA_REVISION_BASELINE="$PWD/frozen-typography" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replayed-spacing" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
SONA_SPACING_PHASE=vertical-fit SONA_REVISION_BASELINE="$PWD/frozen-spacing-first" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replayed-vertical-fit" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
```

The first replay verifies navigation, CTA spacing and the first vertical adjustment. The second uses the frozen first result and verifies the remaining two-pixel edit. Each stage checks the original photo and text IDs, preserves typography, limits raster changes to the approved rectangles, and checks identical PNG bytes after the project is reopened. Real model wording and usage can vary. The fixed QA fixtures contain composed panel exports and editable records. The original photo file and full runtime chat logs remain local.

## Regression

The uncorrected vertical run moved only the English sell point, produced PNG `c4fde5b6`, and reopened with the same bytes. The shared self-check counted two exports when it read `2 个画板像素` and reported a missing board. The fix excludes pixel and coordinate measurements in Chinese and English while preserving real multi-board requests and existing receipt checks.
