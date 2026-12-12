# #1238 offline typography recheck on d4bd12dd

Exact checkout `d4bd12ddea7ea5b9479ee94953c202d5eda016d6`, tree `e0a6b9f8189d7255471fa924f4e61a2781ccf3f6`, dist `e255e5d9d1cf0fae87586ac978aa1203f393f47d`.

The archived typography replay uses the real WaveSpeed text model. It was not rerun.

Before export `73dbbe39f12f1866090052b7630fffefe627b38f5c2e5e5b98155226dbcf74b8`.
After export `f6c92bd179b90c46ce09ccab2987fa51cc535413e4e27e5b9339e43d98608302`, copied from `qa/1226-sona-native-spacing/replay/frozen-typography/model-export.png`.

Pixel comparison: 20347 changed pixels, bbox inclusive x 80–580, y 53–660, all inside receipt bounds `[80, 53, 581, 661)`, right half x>=640 changed 0.

27 shape ids are the same before and after. 11 `ca-text` records changed only `props.size`.

Offline: `tests/test_native_artboard_export_1226.py` with Google Chrome, `6 passed in 7.77s`. Combined local run `37 passed, 22 skipped`: 2 browser tests skipped before the Chrome override, and node tests skipped because node_modules is absent.

Archived gate `gate-48221829198.json` pins candidate `d4bd12dd`, gate_exit 0.
