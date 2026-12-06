# PNG metadata and SVG detection

ComfyArt #1109 used the frozen Lovart SONA reference to replay a provider download. The reference is a valid 3,923,424-byte RGB PNG at 2048 × 1536. A C2PA `caBX` ancillary chunk contains an SVG marker at byte 305. The input SHA-256 is `5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2`. Its archive commit is `c16b4c56898fff161ef2c2657dd96c46656fdac5`, with blob `1fcc485edb5db9bd979d5faca413dbf0e4ae0bd8`.

| ComfyArt source | Production download of the frozen PNG | Full `test_svg_826` in the same Cloud |
|---|---|---|
| `9db927553255a86a232e4efd698da977db7cac9e` | Inferred `.svg` and returned `svgRejected` | 39 passed, 3 failed |
| `5a30b9d27e6c0fb6801c488cac18cea9fee2bec5` | Saved the original bytes as `.png` and returned a valid output locator | 41 passed, same 3 failures |

The patch stops SVG content sniffing after a PNG signature. Explicit SVG MIME, SVG URL and requested SVG job checks still apply. The regression uses a generated 1 × 1 RGB PNG with a standard `tEXt` field. A separate test checks that a genuine SVG with raster headers reaches SVG classification. Focused coverage passed all 16 cases, including normal paints, transparent previews, original SVG bytes and unsafe-content rejection. The three existing failures require the worker to establish a network namespace and filesystem restriction. The local worker reports `isolation_unavailable` and `network_probe=map` in this Cloud. The tests used synthetic network responses and made zero vendor requests.

From each exact ComfyArt checkout with its test dependencies installed, run the same saved PNG against the same downloader probe. `evidence_dir` and `original_png` should be absolute paths. Use `rejected` at the base and `raster` at the fixed commit.

```sh
PYTHONPATH="$PWD/tests:$PWD/.." python "$evidence_dir/sona_probe.py" "$original_png" raster
COMFYART_SKIP_NODE_TESTS=1 python -m pytest -q tests/test_svg_826.py -k 'png_with_svg_text_metadata or svg_content_is_detected' -p no:cacheprovider
```

The original failed #1109 Chromium trace belongs to source `94dcc27fd906bdb7ad1f4903fb00c67b1fd4e83b`. This archive verifies the downloader with the same original bytes and leaves the Chromium replay to the #1109 integrated candidate.
