# SONA photo inset and shadow edge

The same SONA artwork from #1240 was restored at exact 1280×720 and revised through the live WaveSpeed text agent and shared canvas tools. The original supplier photograph stays local and its SHA-256 is verified. The artboard, photo ID and crop, 17 text layer IDs and authored typography are retained. The photo remains 318×238 at a displayed width of 640px. Both inset boards leave 14px of page margin on the right.

The neutral paper version `daf15e91…` is the preferred evidence from independent visual review. It retains the crisp photo rectangle. Across a fixed left border sample, the p90 change in the red-minus-blue difference dropped from 18 to 6 channel levels compared with the warm inset. The large luminance transition remains, so the top and left hard edge is still visible. The real shadow reaches the edge of the original photograph. A wider source would be needed to show its complete natural falloff.

The narrow editable edge trial `9a82184b…` changes only the rightmost 48 native photo pixels of width. The p90 single-pixel luma jump at the photo's right boundary dropped from 125.92 to 1.00. All 279,888 pixels on the protected photo side are byte-identical to the neutral inset, and only the approved strip changes in the board. There is a pale strip visible at 640px. It is retained as an editing comparison while the neutral hard-edged photo is the product-first candidate. No new image was generated.

The same edge trial also ran through a generic external `SKILL.md` ZIP imported and selected in the normal Skill shelf. The agent read the selected package then used the same shared gradient tool in four real WaveSpeed responses. It produced the same `9a82184b…` PNG bytes, including the toolbar export after reopening.

## Reproduce

Use a clean ComfyArt checkout with the built `dist`, repository dependencies, Pillow, NumPy, Playwright, Chromium at `/usr/bin/chromium`, and the same font setup. The binding file supplies the WaveSpeed text key to the test. The original PNG must match `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`. The test blocks binary image payloads to the provider before transmission and checks zero media quotes, uploads or submissions.

From the archive's `replay` directory, set `COMFYART_CHECKOUT`, `PROVIDER_BINDINGS`, and `SUPPLIER_PHOTO` to local paths. Set `SONA_TEST_PYTHON` and `SONA_TEST_PYTHONPATH` if the test environment needs them.

```bash
export SONA_EXPECTED_HEAD="$(git -C "$COMFYART_CHECKOUT" rev-parse HEAD)"
export SONA_TEST_FIXTURE="$PWD"
SONA_INSET_VARIANT=warm SONA_REVISION_BASELINE="$PWD/before" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replay-warm" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
SONA_INSET_VARIANT=neutral SONA_REVISION_BASELINE="$PWD/before" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replay-neutral" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
SONA_INSET_VARIANT=shadow SONA_REVISION_BASELINE="$PWD/neutral" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replay-shadow" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
SONA_INSET_VARIANT=shadow SONA_REVISION_BASELINE="$PWD/neutral" \
  SONA_SKILL_ZIP="$PWD/non-destructive-photo-finishing.zip" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replay-external" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
```

Each replay verifies the baseline restored from local records before applying a live revision. It then closes the project, reopens it and uses the 1× native toolbar download to verify the same PNG bytes. The two layout revisions have 238 differing interior pixels among 300,516 after compensating for translation, confined to two rendering columns, with a maximum difference of eight channel levels. The edge-only trial checks exact equality outside the edited strip. `visual-and-run-receipts.json` records usage, intermediate trials and the actual export fingerprints.
