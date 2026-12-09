# SONA 320px subtitle line balance

Same 320×748 native artboard from #1241, with the one editable English subtitle broken after `sound`. The wording and punctuation are retained. A normally imported external `SKILL.md` ZIP uses the shared canvas tools to perform the edit. The photo, CTA and the rest of the raster outside the subtitle region match the original export pixel for pixel.

Browser-measured line widths were 286.15px and 30.84px before the edit and 129.36px and 184.01px afterward. The second line ends 12.02px above the photograph. The final PNG matches the actual 1× toolbar download after closing and reopening the project. The test records one `update_shapes` call and one `export_artboard` call.

## Replay

Use a clean ComfyArt checkout at `9e146cf5031d39a951b532988e08426cdfca7469` with its built `dist`, Playwright, Pillow, Chromium at `/usr/bin/chromium`, and the same font configuration. Set `COMFYART_CHECKOUT`, `PROVIDER_BINDINGS` and `SUPPLIER_PHOTO` to local paths. The photo must match SHA-256 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`. The binding supplies the WaveSpeed text key. The test blocks binary photo payloads and verifies zero media task submissions.

From the archive's `replay` directory, run the following. Set `SONA_TEST_PYTHON` and `SONA_TEST_PYTHONPATH` if the test environment needs them.

```bash
export SONA_EXPECTED_HEAD="$(git -C "$COMFYART_CHECKOUT" rev-parse HEAD)"
export SONA_TEST_FIXTURE="$PWD"
SONA_REVISION_BASELINE="$PWD/before" SONA_SKILL_ZIP="$PWD/editable-text-line-balance.zip" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replay-320" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
```

`copy-polish-receipt.json` contains the actual result hashes, rendered measurements, provider usage and exterior pixel guard. The `before` and `after` directories contain the editable records and original-sized composed PNGs.
