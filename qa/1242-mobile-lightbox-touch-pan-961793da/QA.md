# QA replay of #1242 mobile lightbox touch pan

Exact source `961793da9933329bc4aff560c9832d0e6c58f9d0`, tree `074291f745bba423a00a3fd479049a34414898fa`, dist `2ee1a4ffcdddfd4dd2a15782eec77f3118db3f25`. Checkout was clean.

Archive replay instructions are review-assets `9d5b9c49b72b6117ed779a66f429628e24a5df1c`, path `qa/1226-mobile-lightbox-touch-pan/`.

Inputs matched the receipt:

- LinkedIn `direction-c-native-preview.png` `69d73c81a79343f196b49985181d26d0452d68546c11b557eaed7471026a4314`, 1584×396
- YouTube `06-final.png` `f9b57981f4a37c6e2e5f5649c4cf54afb9d96d52898ec1d9d6db66ea57df8615`, 2560×1440

Runs, all `$0`, no supplier call:

- synthetic: `2 passed in 9.65s`
- LinkedIn: `2 passed in 9.64s`
- YouTube: `2 passed in 11.80s`

Each run covers 320 and 390. The assertions require the 305% centered view to clip the right edge, touch drags to move the image left until the right edge meets the viewport, zoom reset to recenter, keyboard navigation, and a byte-identical download.

Environment notes, not product failures:

- Playwright's bundled headless Chromium was missing, so `chrome_launch.py` made `chromium.launch()` use `/usr/bin/google-chrome` 157.0.8103.78. The archive recorded Chromium 156.0.8078.79.
- `COMFYART_SKIP_NODE_TESTS=1` was set because this checkout has no `node_modules`. The lightbox test drives the committed `dist/` through Playwright and does not build the frontend.

Assembled sheets used the archive titles. Their file hashes differ from the archive sheets, but the difference is confined to the title band (y 21–41). Everything below y 45 is pixel-identical to the archive sheets:

- local LinkedIn sheet `6bd5aea8d6d78468fa6c0c1eb4e05ecfec0804a8b9e72064e97f2774be16294c`
- archive LinkedIn sheet `15ea31d21a08d07bb9d2dc8b08d099ad02d0deb754f9c91c7fc8aea0b8147a9b`
- local YouTube sheet `d3aa6bdf7b53a033db50001fc87ac8d2418d97dd1599a4f3cb94a2a5acced940`
- archive YouTube sheet `744381025730dc8da517f46df3a80a59c883a5df67da75bd90f498f8d7b83c9b`

Visual check of the local sheets: at 320 and 390, LinkedIn before dragging cuts the right side around “Creative”, and after dragging the cyan grid on the right is visible. YouTube before dragging cuts the right end of the brush stroke, and after dragging the stroke end and splashes are visible.

LinkedIn avatar occlusion and YouTube clipped copy remain HOLD and are outside this pan check. Physical phone testing and the Lovart gesture comparison remain pending.
