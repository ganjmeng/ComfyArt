# QA offline recheck of #1236 on c12f765e

Exact tip `c12f765eb98037463726619973fbd7ff8699b2d8`.
Tree `3e689cd2d611c33750e82df34ce57e23c0cc14f1`.
Dist `a41783faa3bae71e5dcfcd4a735865412c30d4f1`.
Parent of the tip is archive candidate `0208a2f8d8123c429d0d5e2f7f440a358e68d15a`. The tip only updates the pinned SHA-256 of `bot/self_check.py` in `tests/test_product_packaging_flow.py` to `15ad5c57d09ed59bf181c6997b1161b4db508e3180653fc2bd73454caf1acb30`.

Archive baseline is `402ac6047cd36610b4da86d0a5d30dbc038a69c5`, the parent of `0208a2f8`.

The archived live replay used real WaveSpeed and was not rerun.

Candidate export bytes `73dbbe39f12f1866090052b7630fffefe627b38f5c2e5e5b98155226dbcf74b8` were taken from the later typography archive, which records the same hash. The live-delivery archive itself stores the hash in receipt.json and shows the delivery in `comfyart-native-delivery.jpg`. Baseline export `b93ced4eaa26617686377d29c33e49f2e1ebafe6b37ebfbc165a5fba9eba2f32` is not stored as a loose PNG in that archive.

Offline results on the tip:
- `tests/test_native_artboard_self_check.py` plus `tests/test_product_packaging_flow.py`: 125 passed.
- Focused new cases: 5 passed.

Baseline `402ac604` original self-check file: 45 passed.
The five new cases copied onto baseline `402ac604`: 5 failed.
- Three `test_selected_native_hero_does_not_restart_after_a_valid_png` cases continued past the second model turn: `native delivery must finish without a generation retry`.
- Chinese `交付一张 1280×720 可编辑画板和 1× PNG。不调用图片生成。` was not treated as a native export (`from_native_export` false).
- English `Export the editable artboard at 1280x720 as a 1× PNG.` was treated as a native export and passed even though the live frame and receipt were 2048×1152.
