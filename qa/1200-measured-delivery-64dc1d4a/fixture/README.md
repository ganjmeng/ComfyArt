# Native replay of the requested and delivered sizes

This test reuses the #1200 review archive at `7f779a84aaddf7d414a13f0a76239c9df971e040`, including the published #1198 browser replay and its frozen ordinary-Agent brief. The original reference is `911/lovart-ai/portrait-studio/person-input.png` from the round-four asset archive. The loopback supplier serves the already purchased `qa/1108-paid-full-capture-5eb2cd61/full-capture-original.png`. The replay checks both originals’ SHA-256, the browser-decoded pixels, the HTTP original download and the media asset referenced by `wait_generation`.

On Linux, provide `/usr/bin/chromium`, a C compiler, Git, `sha256sum`, Playwright, ComfyArt test dependencies and loopback TCP. `REVIEW_ASSETS` points to the review-archive root and `COMFYART` to the clean product checkout for the `REPLAY_PIN` JSON. `COMFYART_QA_PYTHON` defaults to `python3`. Set `COMFYART_QA_PYTHONPATH` only if installed dependencies are outside that interpreter’s normal paths.

```sh
REVIEW_ASSETS=/path/to/review-archive \
COMFYART=/path/to/pinned-ComfyArt \
PORTRAIT_SOURCE=/path/to/round-four-archive/911/lovart-ai/portrait-studio/person-input.png \
REPLAY_PIN="$PWD/baseline-pin.json" \
COMFYART_QA_PYTHON=/path/to/test-venv/bin/python \
./run.sh /tmp/1200-delivered-size-baseline
```

The requested client pixel box is 3072×4096. The provider request specifies 3:4 and the 4K tier. The existing PNG is 2480×3312. The ordinary Agent takes one native Start and uploads one original reference. The test intentionally gives both pins the same mistaken scripted Done line with the requested numbers. The product must emit the real dimensions while preserving a separate proposed request-size sentence. It may use the ordinary `wait_generation` shape and URL association; trusted staging fields are observed when present. The replay never generates media externally or incurs charges.

The baseline `d6170daf` correctly placed the original, displayed `2480 × 3312` on the canvas selection label, and closed with Done 1/1. Its underlying wait omitted measured `delivered_size`, so the visible completion claimed `3072×4096`. The final oracle fails only after screenshots of the request, chat completion and selected canvas asset are saved. The code and `ARCHIVE_SHA256SUMS` can be reused for the corrected candidate by changing only the pin and checkout.
