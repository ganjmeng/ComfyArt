# Shared mobile image inspection

ComfyArt issue #911 and MCoT #1226. The canvas preview uses the same viewport and touch handling for all images, including artwork created with built-in or imported skills.

## Review sources

- LinkedIn skill #37 uses the archived 1584 × 396 editable C preview from #1118. Its 390 px crop has a separate avatar-occlusion HOLD and the right direction remains unselected.
- YouTube skill #29 uses the archived 2560 × 1440 local typesetting of a real Lovart text-free image from #1110. The separately paid right direction board still has clipped copy and the right direction remains unselected.

The two sheets show actual Chromium screens with touch input at 320 px and 390 px. At 305%, the centered view clips the right edge. Dragging toward the left brings it into view. Chromium is automated. Physical phone testing and the original Lovart viewer gesture comparison remain pending. No supplier call was made for this UI replay.

## Replay

Use source `961793da9933329bc4aff560c9832d0e6c58f9d0` with dependencies and Chromium available. Fetch each PNG from the pinned links and verify SHA-256 against `receipt.json`.

- `bash run-lightbox.sh CHECKOUT OUTPUT_DIR IMAGE.png` exercises the standard canvas preview, touch dragging, edge bounds, zoom reset, navigation, and byte-identical download at both widths.
- `python assemble-lightbox.py OUTPUT_DIR comparison.png 'Review title'` creates a sheet from the four recorded Chromium screens.

[LinkedIn input and avatar audit](https://github.com/ganjmeng/ComfyArt/tree/97dfadde6e4b8f423c3e57ac546e262581039958/qa/1118-linkedin-viewport-avatar-audit) · [YouTube input PNG](https://raw.githubusercontent.com/ganjmeng/ComfyArt/46e346b24500195fa87443768c62155b0fc8c037/qa/youtube-banner-833169d/lossless-rgb/06-final.png)
