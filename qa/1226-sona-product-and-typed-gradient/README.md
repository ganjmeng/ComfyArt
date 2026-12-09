# SONA product composition and shared gradient tools

The starting artwork is the native 1280×720 SONA board from #1239. The archive contains its exact PNG, the larger photograph and corrected eyebrow revision, and editable fades from the same photograph. The Lovart panel is from the same brief and source. The supplier photograph remains local. Replays verify its SHA-256 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`.

At 640px the photo grew from 280×209.5 to 318×238, and the product silhouette measured about 117px in width, close to Lovart at about 116–118px. The original brief's desktop-speaker eyebrow rose from 6px to 10px of rendered ink. The unmasked enlarged photo is the recommended styling candidate. It leaves the shadows sharper with a deliberate photographic rectangle. Its hard cold-to-warm transition and the shadow ending at the board edge remain under review.

The three editable gradients reduce the top outer seam p90 luminance step from 113.55 to 1.00. The 380×274 subject rectangle and the area outside the allowed strips are byte-identical to the unmasked photo board at the same size. A soft gray surround remains and the top transition has an 18.21 luminance peak over 4px. The fade is a tool capability result with aesthetic review still open.

## Replay

Use a clean exact source checkout with the built `dist`, repository dependencies, Playwright, Chromium at `/usr/bin/chromium`, and the same font setup. Set `COMFYART_CHECKOUT`, `PROVIDER_BINDINGS`, and `SUPPLIER_PHOTO` to local paths. The binding file supplies only the WaveSpeed text key. The test blocks binary image input to the provider and verifies zero media quotes, uploads and submissions. Run from this archive's `replay` directory.

```bash
export SONA_TEST_FIXTURE="$PWD"
export SONA_EXPECTED_HEAD="$(git -C "$COMFYART_CHECKOUT" rev-parse HEAD)"
SONA_PRODUCT_PHASE=scale SONA_REVISION_BASELINE="$PWD/frozen-before" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replayed-scale" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
SONA_PRODUCT_PHASE=fade SONA_GRADIENT_TOOL=add_gradient_shape SONA_REVISION_BASELINE="$PWD/frozen-scale" \
  bash run.sh "$COMFYART_CHECKOUT" "$PWD/replayed-fades" "$PROVIDER_BINDINGS" "$SUPPLIER_PHOTO"
```

Add `SONA_PRODUCT_DRIVER=mcp` to the second command for an offline render without language requests. The test reconstructs the original frame and its records, verifies the before PNG, runs ordinary Compose or public canvas MCP, validates authorized edit regions and live records, and compares the PNG with an additional 1× UI export after reopening. Provider responses can vary. The trial summary records both the default shape path that failed to reach an export and the three true canvas fade exports that produced identical final bytes.
