# QA offline recheck of #1241 shared export

Exact source `9e146cf5031d39a951b532988e08426cdfca7469`, tree `060c932c622cd0c5f9e6a46397f343ede1a9cac5`, dist `a14aeec3185fd91e12065397e07e892df6978049`. Checkout was clean.

Archives read from review-assets `831c411ccc3d4e770f5fd61af71b99e39f0d5a39`:

- `qa/1226-sona-native-mobile/`
- `qa/1226-sona-320-copy-polish/`

Both receipts pin application commit `9e146cf5031d39a951b532988e08426cdfca7469`.

The archived replay scripts call the live WaveSpeed text model. They were not rerun. This recheck compares the archived export bytes and screens, and runs the repository's offline export regression on the exact commit.

Archived export hashes, each matching its `delivery-proof.json` `png_sha256`:

- desktop 1280×720 `daf15e911e4ca89c1691044e6e8122c0ed43e99e5ce7bfa3de5cde9b9a6b1dd8`
- phone 390×760 `cff8247a14bc39409c610f13f6699b213045f3384c24de3f1e01553300716b05`
- phone 320×748 before polish `958fd49177084b9dbf2067102557150cf422863aa02aeaeeeda2ef8514c96a64`
- phone 320×748 after polish `5b8b9a058ddbdff6722cc217ae405d005c6e5f40e5335c88de01cdeb42f05a53`

The polish `before` PNG is byte-identical to the native-mobile 320 PNG. Before and after differ only inside `[16, 211, 298, 240)`, which matches `changed_pixel_bounds`. Pixels outside that box are identical.

Visual check of the original exports and comparison sheets:

- 390×760 is a vertical phone layout. The English subtitle is one line. The two buttons are side by side. The product photo is complete.
- 320×748 before polish is the same vertical layout with stacked buttons. The English subtitle leaves `body.` alone on the second line.
- 320×748 after polish breaks after `sound`: first line `Omnidirectional sound`, second line `from a compact aluminium body.` Wording is unchanged. Photo, benefits and stacked buttons match the before image.
- The left panel of the native comparison is the Lovart desktop artboard scaled to 390, a desktop composition, not a phone layout.

Offline regression on exact `9e146cf5`:

```
tests/test_native_artboard_export_1226.py
8 passed in 13.20s
```

It includes `test_shared_artboard_photo_export_does_not_depend_on_export_order`, plus saved-byte receipt checks and MCP export of solid and gradient artboards. No skips. `/usr/bin/chromium` is absent, so `chromium` on PATH was a symlink to `/usr/bin/google-chrome`. `COMFYART_SKIP_NODE_TESTS=1` was set because the checkout has no `node_modules`. The test uses the committed `dist/`.

No supplier call and no new spend.
