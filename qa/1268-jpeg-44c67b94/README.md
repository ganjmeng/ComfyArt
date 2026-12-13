# #1268 · Explicit JPEG placement and project reload

This is a local Chromium regression using the same reference drawer and explicit “Place on canvas” flow as #1217. The two runs used identical inputs and different application builds. Each pins.txt records the full commit, tree and dist IDs.

| Run | Commit | Asset MIME after placement | After reload | HTTP Content-Type at both stages | Result |
| --- | --- | --- | --- | --- | --- |
| baseline | 205266619c7248e21fdfeab0218eb4b270002ddd | image/png | image/png | image/jpeg | Failed the asset MIME assertion |
| candidate | 44c67b94066d4293bf6e70507025cbbf7f4d2fce | image/jpeg | image/jpeg | image/jpeg | Passed |

Both used the original #1214 Dihua Street reference.jpg (SHA-256 `395aae432cfebaedbf8677feb87cdaad4e2966de45d6aebc28ae2534fa3b7a75`, 1,596,320 bytes). No image was regenerated or edited.

- prepared.png shows a reference attached to the draft while the canvas is still empty.
- placed.png shows a single explicit placement, 400 × 300 on canvas from a 2400 × 1800 source.
- reopened.png shows the same project after a page reload in the same browser context and opening the reference drawer if needed. The image remains fully visible and selectable. Its on-screen position moves right in both runs.
- receipt.json records the canvas asset metadata and the original bytes fetched by the asset URL. The shape and asset IDs survive reload. The source bytes match at both stages. The prepared and placed screenshot pairs are byte-identical across builds. The MIME change is visible in the receipt.
- Each run uploaded one file to a loopback endpoint, sent no chat message and made no supplier quote or submission. No generation, export or old-project migration was tested.

## Local replay

The runner uses the workspace Git object archive, system Chromium 156.0.8078.79, the existing Python test environment, the #1214 source and the #1111 loopback fixture. It extracts each pinned build to a temporary directory, adds the test, serves the built application using its aiohttp test fixtures and blocks nonlocal browser requests. The local API fixtures supply file storage and a mock supplier. Run from this browser directory with unused output names. A local socket is required.

```sh
bash run.sh 205266619c7248e21fdfeab0218eb4b270002ddd baseline-repeat
bash run.sh 44c67b94066d4293bf6e70507025cbbf7f4d2fce candidate-repeat
```

The first command is a negative control and is expected to exit 1. A preliminary attempt without local socket access stopped during server setup before launching the browser. It was excluded from the two application runs.
