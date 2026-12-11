# QA #1261 dimension binding on b914a5b5

Verdict: PASS for the four recorded dimension-check Composer paths on exact b914a5b5.

Pins: head b914a5b535eccaa132b384fedd002f9d54c89dba, tree ffc772e000fb85ff9cb6bfaa0ad305186376007b, dist d97f6dc535852a6912faa0757e69d7127f85ca72.

Replay: archived fixture qa/1226-native-export-frame-spec-b914a5b5/fixture at review-assets 3fd1661712a6a24de9c715243cfde5d60194adb0, stage candidate, REQUIRE_COUNTED_JPG=1. Result: 1 passed in 10.97s. Supplier quotes, uploads, submissions 0. Spend $0.

Harness notes: launched /usr/bin/google-chrome because /usr/bin/chromium is absent; scratch moved from noexec /dev/shm to /tmp; python is /workspace/.venv-review/bin/python. Product assertions were not changed.

Observed:
- correct: terminal done. Visible reply 已按各自指定尺寸导出野白与 SONA 的 1× PNG。 YeBai export 1536×2048 sha256 ca482af2...32b9 and SONA export 1280×720 sha256 0f494006...daf6 match the archived originals byte for byte.
- swapped: terminal error. Card says 画板导出核对未通过。已核实 0 张，仍缺 2 张。 The earlier correct-size completion sentence remains above from the previous turn. This turn does not show the completion sentence. Exported files are still the boards' real sizes and match the archives.
- jpg-input: prompt says 参考图 ... 为 2× JPG. Terminal done. Reply 已交付 SONA 画板的 1280×720 1× PNG。 Export matches archived SONA PNG.
- jpg-counted: prompt says 参考图 ... 是一张 2× JPG 输入. Terminal done. Same delivery sentence. Export matches archived SONA PNG.
